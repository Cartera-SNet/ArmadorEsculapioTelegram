"""
CENTRAL de Armador de Casos (multi-PC).

 - Recibe de cada PC (HTTP) una foto de su estado y le devuelve órdenes pendientes (detener, pedir Excel, listar archivos).
 - Es la ÚNICA que habla con Telegram: avisos con el nombre del PC, preguntas en lenguaje libre sobre uno o todos los PC.
 - Detecta PC que dejan de reportar (apagados, sin internet, programa cerrado).
 - Solo responde a los chats vinculados con el código de vinculación. El token vive solo aquí (variable de entorno).
"""
import base64
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import manual as MANUAL
from motor import (API, ErrorTelegram, Formateador, KB, SISTEMA_IA, _norm, _fmt_dur, _limpiar_rutas,
                   etapa_desde_logs, numeros_caso, puntuar, mejor_faq)

# ─────────────────────────────────────────────────────────────
# Saneamiento de lo que manda un PC (por si llega algo raro o enorme)
# ─────────────────────────────────────────────────────────────
def _txt(v, n=300):
    return str(v if v is not None else "")[:n]

def _ent(v, defecto=0):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return defecto

def _flt(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None

def sanear_snap(s) -> dict:
    """Foto de estado de un PC → dict con tipos y tamaños acotados. Lanza ValueError si no es una foto."""
    if not isinstance(s, dict):
        raise ValueError("snap inválido")
    def lista(k, maximo):
        v = s.get(k)
        return v[-maximo:] if isinstance(v, list) else []
    def dicts(k, maximo):
        return [e for e in lista(k, maximo) if isinstance(e, dict)]
    return {
        "running": bool(s.get("running")), "stopping": bool(s.get("stopping")), "finished": bool(s.get("finished")),
        "total": _ent(s.get("total")), "ok": _ent(s.get("ok")), "err": _ent(s.get("err")),
        "inicio_ts": _flt(s.get("inicio_ts")), "fin_ts": _flt(s.get("fin_ts")),
        "eta_seg": (_flt(s.get("eta_seg")) if (_flt(s.get("eta_seg")) or 0) >= 0 else None),       # Armador 3.8 en adelante: cuánto falta, con su propio ritmo
        "repetidos": _ent(s.get("repetidos")),
        "caso_actual": _txt(s.get("caso_actual"), 12) or None,
        "indice_actual": _ent(s.get("indice_actual"), None) if s.get("indice_actual") is not None else None,
        "lista": [_txt(c, 12) for c in lista("lista", 20000)],
        "completadas": [_txt(c, 12) for c in lista("completadas", 20000)],
        "exitosos": [{"caso": _txt(e.get("caso"), 12), "tiempo": _txt(e.get("tiempo"), 12), "detalle": _txt(e.get("detalle"), 120)} for e in dicts("exitosos", 5000)],
        "errores": [{"caso": _txt(e.get("caso"), 12), "motivo": _limpiar_rutas(_txt(e.get("motivo"), 300)),
                     "codigo": _txt(e.get("codigo"), 12), "ips": _txt(e.get("nombre"), 80)} for e in dicts("errores", 2000)],
        "descargas": [{"caso": _txt(e.get("caso"), 12), "codigo": _txt(e.get("codigo"), 12), "ips": _txt(e.get("nombre"), 80), "ts": _flt(e.get("ts"))}
                      for e in dicts("descargas", 300) if _flt(e.get("ts"))],
        "tiene_descargas": isinstance(s.get("descargas"), list),          # Armador 3.3 en adelante: cuenta cada descarga terminada
        "ips_actual": ({"codigo": _txt(s["ips_actual"].get("codigo"), 12), "nombre": _txt(s["ips_actual"].get("nombre"), 80)}
                       if isinstance(s.get("ips_actual"), dict) and (s["ips_actual"].get("codigo") or s["ips_actual"].get("nombre")) else None),
        "advertencias": [{"caso": _txt(e.get("caso"), 12), "detalle": _limpiar_rutas(_txt(e.get("detalle"), 300))} for e in dicts("advertencias", 2000)],
        "faltantes": [{"caso": _txt(e.get("caso"), 12), "falta": _txt(e.get("falta"), 160)} for e in dicts("faltantes", 5000)],
        "logs": [{"ts": _txt(e.get("ts"), 8), "msg": _limpiar_rutas(_txt(e.get("msg"), 300)), "level": _txt(e.get("level"), 8)} for e in dicts("logs", 120)],
        "log_total": _ent(s.get("log_total")),
        "log_sesion": _ent(s.get("log_sesion")),                           # Armador 3.12 en adelante: líneas del log por entregar (log general)
        "log_lote": [{"n": _ent(e.get("n")), "t": _flt(e.get("t")), "level": _txt(e.get("level"), 8), "msg": _limpiar_rutas(_txt(e.get("msg"), 300))}
                     for e in dicts("log_lote", 400) if _ent(e.get("n")) > 0],
        "ruta_descargas": _limpiar_rutas(_txt(s.get("ruta_descargas"), 200)),
        "causa_parada": _limpiar_rutas(_txt(s.get("causa_parada"), 300)),   # Armador 3.15: por qué se detuvo el robot (vacío si lo detuvo el usuario)
        "pantalla_bloqueada": bool(s.get("pantalla_bloqueada")),            # Armador 3.15: Windows está bloqueada y el robot espera quieto
        "listado_oficial": ({k: _ent(s["listado_oficial"].get(k)) for k in ("casos", "archivos", "repetidas", "revisar")}   # Armador 3.17: lo que hay de verdad en las carpetas
                            if isinstance(s.get("listado_oficial"), dict) and _ent(s["listado_oficial"].get("casos")) else {}),
    }

def snap_vacia():
    return sanear_snap({})

def nombre_pc_valido(n) -> str:
    n = re.sub(r"[^\w .\-]+", "", str(n or "")).strip()[:40]
    return n

def id_de_pc(nombre) -> str:
    """El ID de un PC es lo que va antes del nombre: «SNET018 - PC VICTOR» → «SNET18» (los ceros de la izquierda no cuentan).
    Si el nombre no empieza con letras y número («Valle 1» sí, «Auditoria» no), el ID es el nombre completo."""
    n = re.sub(r"\s+", " ", str(nombre or "").strip())
    m = re.match(r"^([A-Za-z]{2,})[ _\-]?(\d+)\b", n)
    return (m.group(1).upper() + str(int(m.group(2)))) if m else n.lower()

def id_texto(nombre) -> str:
    """El ID tal como está escrito en el nombre («SNET018» en «SNET018 - PC VICTOR»), para mostrarlo."""
    n = re.sub(r"\s+", " ", str(nombre or "").strip())
    m = re.match(r"^[A-Za-z]{2,}[ _\-]?\d+\b", n)
    return m.group(0) if m else n

def _clave_natural(t):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", str(t))]

SEP_MSG = "\n\x00\n"          # separa mensajes distintos dentro de un mismo texto (p. ej. /estado partido por grupos)
SIN_CONFIRMAR_SEG = 600       # corrida COMPLETA + más de 10 min en silencio = «completó sin confirmar»
MAX_AVISOS_DEFECTO = 15       # avisos de «sin reportar» por PC antes del ÚLTIMO AVISO
ZONA_DEFECTO = "America/Bogota"     # la central corre en un servidor de otro país: todas las horas que muestra y el silencio usan esta zona
SILENCIO_DESDE = 22                # horario de silencio: de 10 p. m. ...
SILENCIO_HASTA = 6                 # ... a 6 a. m. (solo llegan los avisos graves; lo demás se junta en un resumen al terminar)
MAX_ERR_AV = 400                # errores ya avisados que se recuerdan por PC (para no repetir el aviso)
ERROR_REPETIDO_S = 3600         # el mismo error del mismo caso (aunque cambie un poco el texto) no se vuelve a avisar antes de 1 hora, aunque la corrida se reinicie
TOPE_AVISOS_PC = 5              # avisos de error/advertencia que un PC puede mandar...
VENTANA_AVISOS_S = 600          # ...dentro de 10 minutos; al pasarse, el bot avisa UNA vez y calla ese tipo de aviso del PC...
SILENCIO_AVISOS_S = 1800        # ...por 30 minutos
BLOQUEO_AVISO_S = 1800          # «🔒 pantalla bloqueada»: un solo aviso por bloqueo, y no más de uno cada 30 minutos por PC (aunque la bloqueen y desbloqueen seguido)
MAX_RETENIDOS = 80                 # avisos que se guardan durante el silencio (los más antiguos se descartan)
MAX_DOCS_RETENIDOS = 12
REPO_ARMADOR_DEFECTO = "Cartera-SNet/ArmadorEsculapioTelegram"   # donde se publican las versiones del Armador (releases)
REVISAR_VERSION_HORAS = 6          # cada cuánto se pregunta a GitHub si hay una versión nueva del Armador (0 = no revisar)
MAX_RECORDATORIOS_VERSION = 3      # recordatorios (1 por día) mientras haya PC sin actualizar, después del primer aviso
DIAS_PC_ABANDONADO = 7             # un PC que lleva más de esto sin reportar no cuenta como «falta actualizar»
OCULTAR_TERMINADOS_MIN = 120  # un PC ✅ terminado se quita solo de /estado a las 2 h de terminar (0 = no se quita solo)
_SI = ("si", "confirmo", "dale", "ok", "yes", "claro", "hazlo", "si borrar", "si borra", "si por favor")
_NO = ("no", "cancelar", "cancela", "no gracias", "mejor no")

_TZ = None

def _fijar_zona(nombre):
    global _TZ
    try:
        from zoneinfo import ZoneInfo
        _TZ = ZoneInfo(nombre or ZONA_DEFECTO)
    except Exception:                                          # sin base de zonas en el servidor: Colombia es UTC-5 todo el año
        _TZ = timezone(timedelta(hours=-5))

def _local(ts):
    """datetime en hora de Colombia (o la zona configurada), no la del servidor."""
    return datetime.fromtimestamp(ts, _TZ or timezone(timedelta(hours=-5)))

def _id_pc(nombre) -> str:
    """Identificador corto y estable de un PC para los botones (sirve aunque la central se reinicie)."""
    return hashlib.md5(str(nombre).encode("utf-8")).hexdigest()[:6]

MIN_VERSION_ID_FIJO = (3, 3, 0, 0)           # desde esta versión del Armador el ID de un PC no se puede cambiar (la central lo comprueba)
MAX_DESCARGAS_MEM = 20000                    # sin base de datos, cuántas descargas se guardan en el archivo de la central
OCULTOS_HORAS = 24                           # cuánto tiempo se guardan los PC terminados que se quitaron de la lista (para verlos con /terminados)
ORDEN_VENCE_S = {"reanudar": 300, "reiniciar": 300, "pantalla": 300, "plantilla": 300}    # cuánto espera una orden antes de darla por perdida (las demás, 120 s)
LOG_DIAS = 30                                # cuántos días se guarda el log general (después se borra solo)
MAX_LOG_MEM = 20000                          # sin base de datos, cuántas líneas del log general se guardan en el archivo de la central
MAX_LOG_LINEAS = 30000                       # tope de líneas que arma un /log (si hay más, quedan las más nuevas)
# Líneas de nivel «info» que SÍ entran al log general (las de aviso, error y éxito entran siempre). Lo demás es detalle técnico del robot.
_LOG_INFO_RELEVANTE = re.compile(
    r"^(\[\d+/\d+\]|Nueva sesión|Reanudando sesión|Fin de sesión|Total\b|Tiempo total|Resultados:|Reporte Excel|Excel de resultados|"
    r"Carpeta de destino|Carpeta del caso|Separación por aseguradora|Hay \d+ número|Plantilla diferente|Iniciando(?! descarga de soportes)|"
    r"Señal de parada|Sesiones eliminadas)")
# Líneas que el robot repite en CADA caso y que no le sirven a nadie en el registro (aunque vengan marcadas como aviso o éxito). Los errores nunca se descartan.
_LOG_RUTINA = re.compile(
    r"^[\W_]*(Label 'No Factura' no encontrado|Popup durante descarga|Popup '[^']*' cerrado \(sin mover el mouse\)|Popup de ruta (?:cerrado|detectado)|"
    r"Ventana externa detectada|Descarga completada — popup detectado|Árbol de Soportes cargado|Iniciando descarga de soportes)")

def _log_relevante(nivel, msg) -> bool:
    if nivel != "error" and _LOG_RUTINA.match(str(msg)):
        return False
    return nivel in ("warn", "error", "ok") or bool(_LOG_INFO_RELEVANTE.match(msg))

def _txt_ips(ia) -> str:
    """«CMVS · Centro Medico y Rehabilitacion Valle Salud S.A.S» (o solo el código) de un diccionario {codigo, nombre}; '' si no hay."""
    if not isinstance(ia, dict):
        return ""
    cod, nom = str(ia.get("codigo") or "").strip(), str(ia.get("nombre") or ia.get("ips") or "").strip()
    return f"{cod} · {nom}" if cod and nom else (cod or nom)

BASE_REGISTRO = "3.1"                  # el registro de PC empieza de cero una sola vez en esta base (ver _reiniciar_registro)
MIN_VERSION_ID_UNICO = (3, 1, 0, 0)          # desde esta versión del Armador, el ID de un PC no se puede repetir

def _version_tupla(texto) -> tuple:
    """'v2.5.0' -> (2, 5, 0, 0). Ignora sufijos como '-beta'."""
    base = re.split(r"[-+ ]", str(texto or "").strip().lstrip("vV"), maxsplit=1)[0]
    nums = [int(n) for n in re.findall(r"\d+", base)][:4]
    return tuple(nums + [0] * (4 - len(nums)))

def _fmt_limite(minutos) -> str:
    """120 → '2 h', 90 → '1 h 30 min', 45 → '45 min'."""
    m = int(max(minutos or 0, 0))
    if m < 60:
        return f"{m} min"
    return f"{m // 60} h" + (f" {m % 60} min" if m % 60 else "")

def _fmt_hm(seg) -> str:
    """'menos de 1 min', '12 min', '5 h 12 min'."""
    seg = int(max(seg or 0, 0))
    if seg < 60:
        return "menos de 1 min"
    if seg < 3600:
        return f"{seg // 60} min"
    h, m = divmod(seg // 60, 60)
    return f"{h} h {m:02d} min"

def _barra(pct, ancho=10) -> str:
    llenos = max(0, min(ancho, int(round(ancho * pct / 100))))
    return "▓" * llenos + "░" * (ancho - llenos)

def _nombre_corto(nombre) -> str:
    return str(nombre).replace(" - ", " · ")

def _codigo_pc(nombre) -> str:
    m = re.match(r"^\s*([A-Za-z]+\d+)\b", str(nombre))
    return m.group(1) if m else str(nombre)

# grupos de /estado, en orden. Los dos últimos solo salen si hay PC así (para que ninguno desaparezca de la lista)
GRUPOS = [("marcha", "🔄", "EN MARCHA", "en marcha", "en marcha"),
          ("terminado", "✅", "TERMINADOS", "terminado", "terminados"),
          ("sin_confirmar", "🏁", "COMPLETARON SIN CONFIRMAR", "sin confirmar", "sin confirmar"),
          ("sin_reportar", "⚠️", "SIN REPORTAR (revisar)", "sin reportar", "sin reportar"),
          ("detenido", "⏸️", "DETENIDOS O INTERRUMPIDOS", "detenido", "detenidos"),
          ("reposo", "💤", "EN REPOSO", "en reposo", "en reposo")]

def _clave_error(e) -> str:
    """Identifica un error de un PC (caso + motivo) para no avisarlo dos veces."""
    return (str(e.get("caso", "")) + "|" + str(e.get("motivo", ""))[:80])[:120]

def _clave_error_estable(e) -> str:
    """Igual, pero sin contar números ni más de 40 letras del motivo: el mismo error con el texto un poco distinto cuenta como el mismo."""
    return (str(e.get("caso", "")) + "|" + re.sub(r"\d+", "#", str(e.get("motivo", "")))[:40])[:80]

class Pc:
    def __init__(self, nombre):
        self.nombre = nombre
        self.snap = None
        self.last_seen = None
        self.version = ""
        self.av = None                  # línea base de los avisos de este PC
        self.offline = False
        self.avisar_offline = False     # no avisar "dejó de reportar" de un PC en reposo que solo conocemos del disco
        self.corria = False             # ¿tenía una corrida en marcha? (sobrevive a un reinicio de la central)
        self.t_aviso_off = 0.0
        self.n_avisos_off = 0           # avisos de «sin reportar» ya mandados en esta caída (el 1.º es «dejó de reportar»)
        self.agotado = False            # ya se mandó el ÚLTIMO AVISO: no se manda nada más de este PC
        self.silenciado = False         # 🔕 el usuario pidió no recibir avisos automáticos de este PC (se guarda)
        self.oculto = False             # borrado con /borrar mientras seguía reportando (reaparece si arranca una corrida nueva)
        self.oculto_firma = None
        self.mostrar_hasta = 0.0        # «👁 Mostrar» desde /terminados: hasta cuándo no se vuelve a quitar solo (no se guarda)
        self.fin_visto = None           # cuándo vimos por primera vez que terminó (si el PC no manda su hora de fin)
        self.inicio_visto = None        # cuándo vimos arrancar la corrida (si el PC no manda su hora de inicio)
        self.t_marcha = None            # última vez que se vio una corrida en marcha (no se guarda): decide cuánto tardar en pedir el siguiente reporte
        self.vistas = set()             # descargas/errores de este PC que ya se registraron (no se cuentan dos veces)
        self.cmds = []                  # órdenes por entregar
        self.enviados = {}              # id → orden entregada, esperando resultado

class Central:
    def __init__(self, cfg: dict, ahora=time.time, log=None):
        self.cfg = dict(cfg)
        self.ahora = ahora
        self.log = log or (lambda m, l="info": print(f"[{l}] {m}"))
        self.f = Formateador(ahora)
        self.api = API(cfg["token"], cfg.get("telegram_api", "https://api.telegram.org")) if cfg.get("token") else None
        self.lock = threading.RLock()
        self.pcs = {}
        self.chats_env = set(cfg.get("chats_env") or [])
        self.chats_dato = set()
        self.avisos_activos = True
        self._tl = threading.local()                                   # PC al que pertenece el aviso que se está armando (para 🔕 silenciar un PC)
        self.estado = {"conectado": False, "bot": "", "ultimo_error": "", "webhook": False}
        # modo ahorro: la central deja dormir a Railway cuando nada corre (Telegram avisa por webhook, los PC en reposo reportan poco)
        self.ahorro = bool(cfg.get("ahorro"))
        self._t_red, self._upd_vistos, self._lock_upd = 0.0, [], threading.Lock()
        self.despliegue_actual, self._despliegue_guardado = str(cfg.get("despliegue") or ""), ""
        self._webhook_msg = ""
        self._stop = threading.Event()
        self._salida = queue.Queue()
        self._pend_detener = {}
        self._pend_nombre = {}                                          # /renombrar paso a paso: chat → {"fase": "nombre"|"confirmar", "viejo", "nuevo", "t"}
        self._pend_reanudar = {}                                   # chat → (hora, nombre del PC, «reanudar» | «reiniciar»): esperando que pulse «Sí»
        self._err_av_hora = {}                                     # (PC, error estable) → hora del último aviso (tope de 1 aviso por hora, aunque la corrida se reinicie)
        self._avs_pc = {}                                          # PC → {"t": horas de los últimos avisos, "hasta": hasta cuándo está callado por exceso}
        self._bloq_av = {}                                         # PC → hora del último aviso de «pantalla bloqueada»
        self._foto_par_t = {}                                      # PC → hora de la última foto automática al detenerse (máximo una por minuto)
        self.n_recuperados = 0
        _fijar_zona(cfg.get("zona_horaria"))
        self.retenidos, self.ret_docs, self.ret_omitidos = [], [], 0    # avisos guardados durante el horario de silencio
        self._teclado_resp = None                                        # botones que acompañan la respuesta que se está armando
        self.ver = {"ultima": "", "etiqueta": "", "notas": "", "t_consulta": 0.0, "error": "",      # versión nueva del Armador
                    "avisada": "", "n_rec": 0, "t_aviso": 0.0}
        self.traer_release = self._traer_release_http         # (las pruebas lo reemplazan por uno falso)
        self._ver_hilo, self._t_prox_ver, self._t_arranque = False, None, self.ahora()
        self._pend_borrar, self._ult_borrar = {}, {}          # confirmaciones de /borrar (token → datos) y la última de cada chat
        self._intentos, self._aviso_privado, self._aviso_bloqueo = {}, {}, {}
        self._hist, self._ult_ia = {}, {}
        self._ia_uso = {"fecha": "", "n": 0}
        self._t_msg = ahora()
        self._t_inicio, self._arranque_avisado = ahora(), False
        self._sucio, self._t_guardado = False, 0.0
        self.almacen, self._bd_ok, self._t_reintento_bd = None, True, 0.0
        self.huellas, self._base_registro, self._nota_reinicio, self._avisados_id = {}, "", "", {}
        self.huellas2 = {}                                         # nombre → huella fina del equipo (código de Windows + nombre + tarjeta de red): ata el ID a su PC
        self.descargas_mem = []                                    # (pc, caso, codigo, ips, resultado, ts): solo se usa SIN base de datos
        self._desc_claves, self._desc_pend, self._desc_hilo = set(), [], None
        self._desc_lock = threading.Lock()
        self.logs_mem = []                                         # (pc, sesion, n, ts, nivel, msg): solo se usa SIN base de datos
        self._log_claves, self._log_pend, self._log_hilo = set(), [], None
        self._log_lock = threading.Lock()
        self.alias = {}                                            # nombre viejo → nombre nuevo (/renombrar): el PC sigue mandando el viejo y se muestra el nuevo   # huella del equipo de cada PC registrado
        self.registrados, self._reg_sync, self._reg_nuevos = {}, set(), set()    # PC registrados (solo se borran a mano en la base)
        self._t_sync_reg, self._sync_reg_activo = 0.0, False
        if self.cfg.get("database_url"):
            from almacen import AlmacenPg
            self.almacen = AlmacenPg(self.cfg["database_url"], self.log)
        self._cargar()
        self._reiniciar_registro()
        self._cargar_registro(primera=True)

    # ── persistencia (base de datos Neon si hay DATABASE_URL; si no, Volume; si no, solo en memoria) ──
    def _ruta_datos(self):
        d = self.cfg.get("data_dir")
        return Path(d) / "central.json" if d else None

    def _persistente(self) -> bool:
        """¿Lo que se guarda sobrevive a un push? (base de datos Neon o Volume)"""
        return bool(self.almacen or self.cfg.get("data_dir"))

    def _donde_guarda(self) -> str:
        return "neon" if self.almacen else ("disco" if self.cfg.get("data_dir") else "no")

    def _leer_texto(self):
        """Texto guardado. Con base de datos: de ahí (y si está vacía, de un central.json viejo del Volume, si lo hay).
        Si la base no responde, NO se guarda nada hasta poder leerla: así nunca se pisa lo guardado con un estado vacío."""
        if self.almacen:
            ok, texto = self.almacen.leer()
            self._bd_ok = ok
            if not ok:
                self.log(f"No pude leer la base de datos al arrancar: {self.almacen.ultimo_error}. Seguiré intentando; mientras tanto no guardo nada.", "warn")
                return None
            if texto is not None:
                return texto
        ruta = self._ruta_datos()
        if ruta and ruta.exists():
            try:
                return ruta.read_text(encoding="utf-8")
            except Exception:
                return None
        return None

    def _cargar(self, fusionar=False):
        texto = self._leer_texto()
        if not texto:
            return
        try:
            d = json.loads(texto)
        except Exception:
            return
        self.chats_dato = set(int(c) for c in d.get("chats", []) if str(c).lstrip("-").isdigit())
        self._despliegue_guardado = _txt(d.get("despliegue"), 80)
        aj = d.get("ajustes", {})
        for k in ("avisar_cada_casos", "latido_minutos", "alerta_sin_avance_minutos", "max_avisos_off", "silencio_desde", "silencio_hasta"):
            if k in aj:
                self.cfg[k] = _ent(aj[k], self.cfg.get(k))
        self.avisos_activos = bool(aj.get("avisos_activos", True))
        self.retenidos = [{"t": _flt(r.get("t")) or 0.0, "txt": _txt(r.get("txt"), 1500)} for r in (d.get("retenidos") or []) if isinstance(r, dict)][-MAX_RETENIDOS:]
        va = d.get("version_armador") or {}
        self.ver.update(avisada=_txt(va.get("avisada"), 20), n_rec=_ent(va.get("n_rec")), t_aviso=_flt(va.get("t_aviso")) or 0.0)
        ahora = self.ahora()
        for nombre, v in (d.get("pcs") or {}).items():
            if not isinstance(v, dict) or (fusionar and nombre in self.pcs):
                continue
            pc = Pc(nombre)
            pc.last_seen, pc.version = _flt(v.get("last_seen")), _txt(v.get("version"), 20)
            pc.corria = bool(v.get("corriendo"))
            pc.avisar_offline = bool(v.get("avisar_offline", pc.corria))
            # desde la 1.7 también se guarda la foto completa del PC y todo lo que se había hecho con él
            # (ocultos con /borrar o por las 2 h, contadores de avisos): un push a Railway ya no los pierde
            if isinstance(v.get("snap"), dict):
                try:
                    pc.snap = sanear_snap(v["snap"])
                except ValueError:
                    pc.snap = None
            pc.oculto, pc.oculto_firma = bool(v.get("oculto")), _flt(v.get("oculto_firma"))
            pc.silenciado = bool(v.get("silenciado"))
            pc.fin_visto, pc.inicio_visto = _flt(v.get("fin_visto")), _flt(v.get("inicio_visto"))
            pc.offline = bool(v.get("offline")) and pc.snap is not None
            pc.n_avisos_off, pc.agotado = max(0, _ent(v.get("n_avisos_off"))), bool(v.get("agotado"))
            pc.t_aviso_off = ahora                                 # el tiempo que la central estuvo apagada no cuenta para los recordatorios
            if pc.snap is not None and isinstance(v.get("av"), dict):
                pc.av = self._av_desde_disco(pc.snap, v["av"], ahora)
            self.pcs[nombre] = pc
        self.registrados.update({str(k): (_flt(v) or 0.0) for k, v in (d.get("registrados") or {}).items()})
        self.huellas.update({str(k): _txt(v, 40) for k, v in (d.get("huellas") or {}).items() if _txt(v, 40)})
        self.huellas2.update({str(k): _txt(v, 40) for k, v in (d.get("huellas2") or {}).items() if _txt(v, 40)})
        if not self.almacen:                                       # sin base de datos las descargas viajan en el archivo de la central
            for r in (d.get("descargas") or []):
                try:
                    pc_, caso, cod, ips, res, ts = r
                    fila = (_txt(pc_, 60), _txt(caso, 12), _txt(cod, 12), _txt(ips, 80), "error" if res == "error" else "ok", float(ts))
                except (TypeError, ValueError):
                    continue
                clave = (fila[0], fila[1], fila[5], fila[4])
                if clave not in self._desc_claves:
                    self._desc_claves.add(clave); self.descargas_mem.append(fila)
            self.descargas_mem = self.descargas_mem[-MAX_DESCARGAS_MEM:]
        if not self.almacen:                                       # sin base de datos el log general viaja en el archivo de la central
            for r in (d.get("logs") or []):
                try:
                    pc_, ses, n, ts, niv, msg = r
                    fila = (_txt(pc_, 60), int(ses), int(n), float(ts), _txt(niv, 8), _txt(msg, 300))
                except (TypeError, ValueError):
                    continue
                if fila[:3] not in self._log_claves:
                    self._log_claves.add(fila[:3]); self.logs_mem.append(fila)
            self.logs_mem = self.logs_mem[-MAX_LOG_MEM:]
        self._base_registro = _txt(d.get("base_registro"), 10)
        self.alias.update({str(k): _txt(v, 60) for k, v in (d.get("alias") or {}).items() if _txt(v, 60)})
        self.n_recuperados = len(self.pcs)

    def _reiniciar_registro(self):
        """Desde el Armador 3.1 el registro de PC empieza de cero (una sola vez): se borran todos los PC registrados y su historial
        de versiones; cada PC se registra al reportar y desde ahí queda fijo, sin IDs repetidos. Los PC con una corrida en marcha
        no se pierden (se registran solos en silencio). Si la base no responde no se hace nada y se reintenta en el próximo arranque."""
        if self.almacen:
            if not self._bd_ok:
                return
            ok, hizo = self.almacen.reiniciar_registro(BASE_REGISTRO)
            if not ok:
                return
        else:
            hizo = self._base_registro != BASE_REGISTRO
        self._base_registro = BASE_REGISTRO
        if not hizo:
            return
        ahora = self.ahora()
        with self.lock:
            antes = len(self.registrados | {n: 0 for n in self.pcs})
            self.registrados.clear(); self.huellas.clear(); self.huellas2.clear(); self._reg_nuevos.clear(); self.alias.clear()
            vivos = sorted((p for p in self.pcs.values() if p.last_seen is not None and ahora - p.last_seen < 600 and self._corriendo(p)),
                           key=lambda p: -(p.last_seen or 0))
            quedan, ids = {}, set()
            for p in vivos:                                        # un solo PC por ID (el que reportó más reciente)
                i = id_de_pc(p.nombre)
                if i not in ids:
                    ids.add(i); quedan[p.nombre] = p
            self.pcs.clear(); self.pcs.update(quedan)
            self._sucio = True
        self._nota_reinicio = (f"\n🧹 Registro de PC reiniciado a cero (Armador 3.1): borré {antes} PC registrado(s). Cada PC se registra de nuevo al reportar "
                               "y desde ahí queda fijo; ya no se permiten dos nombres con el mismo ID.")

    def _cargar_registro(self, primera=False):
        """Lee la tabla pcs_registrados (base de datos) y la aplica. Sin base de datos, todo PC recuperado cuenta como registrado."""
        if not self.almacen:
            for n in self.pcs:
                self.registrados.setdefault(n, self.ahora())
            return
        ok, regs = self.almacen.leer_registrados()
        if ok:
            self._aplicar_registro(regs, primera)
            self.n_recuperados = len(self.pcs)

    def _aplicar_registro(self, regs, primera=False):
        """La tabla manda. Un PC que se borró con un script desaparece de la lista (salvo que siga reportando: entonces
        se vuelve a registrar solo). Si la tabla está vacía en el primer arranque (venías de la 2.1) todo queda registrado."""
        ahora = self.ahora()
        with self.lock:
            if not regs and primera:
                for n in self.pcs:
                    self.registrados.setdefault(n, ahora)
                    self._reg_nuevos.add(n)
            else:
                for n in list(self.pcs):
                    if n in regs:
                        continue
                    p = self.pcs[n]
                    if n in self._reg_nuevos or (p.last_seen is not None and ahora - p.last_seen < 600):
                        self._reg_nuevos.add(n)
                        self.registrados.setdefault(n, ahora)
                    else:
                        self.pcs.pop(n, None)
                        self._sucio = True
                for n in list(self.registrados):
                    if n not in regs and n not in self._reg_nuevos:
                        self.registrados.pop(n, None)
            for n in regs:
                self.registrados.setdefault(n, ahora)
            self._reg_nuevos -= set(regs)
            self._reg_sync = set(regs)
            for n in list(self.huellas):                           # una huella sin PC registrado ya no sirve
                if n not in self.registrados:
                    self.huellas.pop(n, None)
            for n in list(self.huellas2):
                if n not in self.registrados:
                    self.huellas2.pop(n, None)

    # ── modo ahorro ───────────────────────────────────────────
    def _hay_trabajo(self) -> bool:
        """¿Hay algo que vigilar? Una corrida en marcha, o un PC que se calló con una corrida sin terminar y aún se le avisa
        (después del ÚLTIMO AVISO ya no hay nada que vigilar y la central puede dormir). También cuenta un resumen del horario de silencio por mandar."""
        if self.retenidos or self.ret_docs:                       # avisos guardados por el horario de silencio: se queda despierta hasta mandar el resumen
            return True
        return any(self._corriendo(p) and not p.agotado and not p.oculto for p in list(self.pcs.values()))

    def _intervalo_para(self, pc, snap) -> int:
        """Cada cuántos segundos debe reportar este PC. Normal: 5 s con corrida y 15 s sin ella. En modo ahorro, un PC en reposo
        reporta cada rato largo, salvo que haya trabajo en alguno o él haya trabajado hace poco (por si piden su Excel)."""
        if snap["running"]:
            return 5
        if not self.ahorro:
            return 15
        reciente = max(0, int(self.cfg.get("reposo_tras_min") or 20)) * 60
        if (pc.t_marcha is not None and self.ahora() - pc.t_marcha < reciente) or self._hay_trabajo():
            return 15
        return max(60, min(3600, int(self.cfg.get("reposo_s") or 1800)))

    def _umbral_silencio(self, pc, off_min) -> float:
        """Segundos sin reportar para darlo por caído. Un PC en reposo en modo ahorro reporta cada rato largo: no se le exige más."""
        u = off_min * 60
        if self.ahorro and not self._corriendo(pc):
            u = max(u, 2 * max(60, min(3600, int(self.cfg.get("reposo_s") or 1800))) + 60)
        return u

    def _latido_red(self):
        """Con trabajo pendiente y sin tráfico (p. ej. un PC caído), una llamada barata cada 2 min impide que Railway duerma a la central
        justo cuando tiene que mandar recordatorios."""
        if not (self.ahorro and self.api) or self.ahora() - self._t_red < 120 or not self._hay_trabajo():
            return
        self._t_red = self.ahora()
        def ping():
            try:
                self.api.get_me()
            except Exception:
                pass
        threading.Thread(target=ping, daemon=True).start()

    def secreto_webhook(self) -> str:
        tok = (self.cfg.get("token") or "")
        return hashlib.sha256(("armador-webhook:" + tok).encode()).hexdigest()[:40]

    def _activar_webhook(self) -> bool:
        """Modo ahorro: Telegram llama a la central cuando hay un mensaje (no hace falta preguntarle sin parar). False = seguir preguntando."""
        if not self.ahorro:
            return False
        url = str(self.cfg.get("url_publica") or "").strip().rstrip("/")
        if not url:
            self._webhook_msg = "no encontré la dirección pública (falta URL_PUBLICA o dominio de Railway)"
            self.log("Modo ahorro: " + self._webhook_msg, "warn")
            return False
        if not url.startswith("http"):
            url = "https://" + url
        sec = self.secreto_webhook()
        try:
            self.api.llamar("setWebhook", {"url": f"{url}/telegram/{sec}", "secret_token": sec, "max_connections": 4,
                                           "allowed_updates": ["message", "callback_query"], "drop_pending_updates": False}, timeout=20)
        except Exception as e:
            self._webhook_msg = f"Telegram no aceptó el webhook ({_limpiar_rutas(str(e))[:80]})"
            self.log("Modo ahorro: " + self._webhook_msg, "warn")
            return False
        self.estado["webhook"] = True
        self.log("Modo ahorro: Telegram me avisa por webhook (ya no pregunto sin parar).", "info")
        return True

    def recibir_update(self, upd) -> bool:
        """Llega por el webhook. Se atiende en segundo plano y de a uno (igual que cuando la central preguntaba a Telegram)."""
        if not isinstance(upd, dict):
            return False
        uid = upd.get("update_id")
        with self._lock_upd:
            if uid is not None and uid in self._upd_vistos:
                return True                                   # Telegram reintenta si tardamos: no se atiende dos veces
            if uid is not None:
                self._upd_vistos = (self._upd_vistos + [uid])[-300:]
        def atender():
            with self._lock_upd:
                try:
                    self._procesar_update(upd)
                except Exception as e:
                    self.log(f"Error atendiendo un mensaje: {e}", "warn")
        threading.Thread(target=atender, daemon=True).start()
        return True

    def _sincronizar_registro(self):
        """Cada minuto, en segundo plano: si borraste un PC de la tabla con un script, el bot lo quita de su lista."""
        if not self.almacen or not self._bd_ok or self._sync_reg_activo or self.ahora() - self._t_sync_reg < 60:
            return
        if self.ahorro and not self._hay_trabajo():                # en modo ahorro no se toca la base si no hay trabajo: la central puede dormir
            return
        self._t_sync_reg, self._sync_reg_activo = self.ahora(), True

        def trabajo():
            try:
                ok, regs = self.almacen.leer_registrados()
                if ok:
                    self._aplicar_registro(regs)
            except Exception as e:
                self.log(f"No pude revisar el registro de PC: {e}", "warn")
            finally:
                self._sync_reg_activo = False
        threading.Thread(target=trabajo, daemon=True).start()

    def _av_desde_disco(self, snap, guardado, ahora):
        """Línea base de avisos recuperada del disco. Los relojes (sin avance, mismo caso) arrancan de cero: lo que duró el
        reinicio no cuenta como atasco."""
        base = self._linea_base(snap, self.f._num(snap), ahora)
        for k, v0 in base.items():
            if k not in guardado or k in ("t_act", "t_aviso", "t_caso"):
                continue
            v = guardado[k]
            if k == "caso":
                v = tuple(v) if isinstance(v, (list, tuple)) and len(v) == 2 else v0
            elif k == "err_av":
                v = [str(x)[:120] for x in v][-MAX_ERR_AV:] if isinstance(v, list) else v0
            elif k == "t_aviso_caso":
                v = ahora if v is not None else None
            elif isinstance(v0, bool):
                v = bool(v)
            elif isinstance(v0, int) and not isinstance(v0, bool):
                v = _ent(v, v0)
            elif k == "inicio":
                v = _flt(v)
            base[k] = v
        return base

    def estado_disco(self) -> dict:
        """Para /salud: ¿lo que se guarda sobrevive a un push? (base de datos Neon o Volume)"""
        return {"modo_ahorro": self.ahorro, "webhook": bool(self.estado.get("webhook")), "hay_trabajo": self._hay_trabajo(),
                "guarda_en_disco": self._persistente(), "guarda_en": self._donde_guarda(), "pcs_recuperados": self.n_recuperados,
                "guardado_hace_seg": (int(self.ahora() - self._t_guardado) if self._t_guardado else None),
                **({"base_de_datos": "ok" if self._bd_ok and not self.almacen.ultimo_error else ("error: " + (self.almacen.ultimo_error or "sin leer"))} if self.almacen else {})}

    def _guardar(self, forzar=False):
        ruta = self._ruta_datos()
        if not (ruta or self.almacen) or not (self._sucio or forzar):
            return
        if not forzar and self.ahora() - self._t_guardado < (15 if self.almacen else 10):
            return
        if self.almacen and not self._bd_ok:                       # la base no respondió al arrancar: intenta leerla otra vez antes de escribir
            if self.ahora() - self._t_reintento_bd < 60 and not forzar:
                return
            self._t_reintento_bd = self.ahora()
            self._cargar(fusionar=True)
            if self._bd_ok:
                self._cargar_registro()
            if not self._bd_ok:
                return
        try:
            if ruta and not self.almacen:
                ruta.parent.mkdir(parents=True, exist_ok=True)
            with self.lock:
                d = {"chats": sorted(self.chats_dato),
                     "ajustes": {"avisos_activos": self.avisos_activos, **{k: self.cfg.get(k) for k in ("avisar_cada_casos", "latido_minutos", "alerta_sin_avance_minutos", "max_avisos_off", "silencio_desde", "silencio_hasta")}},
                     "retenidos": self.retenidos[-MAX_RETENIDOS:],
                     "registrados": self.registrados, "huellas": self.huellas, "huellas2": self.huellas2, "alias": self.alias,
                     **({} if self.almacen else {"descargas": self.descargas_mem[-MAX_DESCARGAS_MEM:], "logs": self.logs_mem[-MAX_LOG_MEM:]}), "base_registro": self._base_registro,
                     "despliegue": self.despliegue_actual,
                     "version_armador": {k: self.ver[k] for k in ("avisada", "n_rec", "t_aviso")},
                     "pcs": {n: {"last_seen": p.last_seen, "version": p.version, "corriendo": self._corriendo(p), "avisar_offline": p.avisar_offline,
                                 "snap": (dict(p.snap, descargas=[], log_lote=[]) if p.snap else p.snap), "av": p.av, "oculto": p.oculto, "silenciado": p.silenciado, "oculto_firma": p.oculto_firma, "fin_visto": p.fin_visto,
                                 "inicio_visto": p.inicio_visto, "offline": p.offline, "n_avisos_off": p.n_avisos_off, "agotado": p.agotado}
                             for n, p in self.pcs.items()}}
                texto = json.dumps(d, ensure_ascii=False, separators=(",", ":"))   # se arma dentro del lock: el estado no cambia a medias
                versiones = [(n, p.version, p.last_seen) for n, p in self.pcs.items() if p.version]
                ahora_g = self.ahora()
                registro = [(n, p.version, p.last_seen) for n, p in self.pcs.items()
                            if n in self._reg_nuevos or (p.last_seen is not None and ahora_g - p.last_seen < 600)]
            if self.almacen:
                if forzar:
                    self.almacen.escribir_ya(texto, versiones, registro)
                else:
                    self.almacen.encolar(texto, versiones, registro)
            else:
                tmp = Path(str(ruta) + ".tmp")
                tmp.write_text(texto, encoding="utf-8")
                os.replace(tmp, ruta)
            self._sucio, self._t_guardado = False, self.ahora()
        except Exception as e:
            self.log(f"No se pudo guardar el estado: {e}", "warn")

    # ── chats y mensajes salientes ────────────────────────────
    def chats(self):
        return sorted(self.chats_env | self.chats_dato)

    def _enviar(self, chat, texto, botones=None):
        self._salida.put(("msg", chat, texto, botones))

    def _enviar_doc(self, chat, nombre, datos, caption=""):
        self._salida.put(("doc", chat, nombre, datos, caption))

    def _enviar_foto(self, chat, nombre, datos, caption=""):
        self._salida.put(("foto", chat, nombre, datos, caption))

    def notificar(self, texto, forzar=False, grave=False, botones=None):
        """grave=True: llega siempre (PC caído con corrida, sin avance, último aviso). Lo demás, en el horario de silencio,
        se guarda y se manda junto cuando termina."""
        if not forzar and not self.avisos_activos:
            return
        if not forzar and self._pc_silenciado(getattr(self._tl, "pc", None)):
            return                                             # 🔕 ese PC está silenciado: no se manda nada automático (ni los graves)
        if not forzar and not grave and self._en_silencio():
            self._retener(texto)
            return
        for chat in self.chats():
            self._enviar(chat, texto, botones)
        self._t_msg = self.ahora()

    def _pc_silenciado(self, nombre) -> bool:
        p = self.pcs.get(nombre) if nombre else None
        return bool(p is not None and p.silenciado)

    class _EnPc:
        """with self._en_pc(pc): …  Los avisos que se mandan dentro pertenecen a ese PC (si está silenciado, no salen)."""
        def __init__(self, central, nombre):
            self.c, self.n = central, nombre
        def __enter__(self):
            self.antes = getattr(self.c._tl, "pc", None)
            self.c._tl.pc = self.n
        def __exit__(self, *a):
            self.c._tl.pc = self.antes

    def _en_pc(self, pc):
        return Central._EnPc(self, pc.nombre)

    # ── horario de silencio ───────────────────────────────────
    def _rango_silencio(self):
        d, h = self.cfg.get("silencio_desde", SILENCIO_DESDE), self.cfg.get("silencio_hasta", SILENCIO_HASTA)
        try:
            d, h = int(d), int(h)
        except (TypeError, ValueError):
            return None
        return (d, h) if (0 <= d <= 23 and 0 <= h <= 23 and d != h) else None     # desde = hasta → sin silencio

    def _en_silencio(self, ts=None) -> bool:
        r = self._rango_silencio()
        if not r:
            return False
        d, h = r
        hr = _local(self.ahora() if ts is None else ts).hour
        return (d <= hr < h) if d < h else (hr >= d or hr < h)

    def _retener(self, texto):
        with self.lock:
            self.retenidos.append({"t": self.ahora(), "txt": str(texto)[:1500]})
            if len(self.retenidos) > MAX_RETENIDOS:
                self.ret_omitidos += len(self.retenidos) - MAX_RETENIDOS
                self.retenidos = self.retenidos[-MAX_RETENIDOS:]
            self._sucio = True

    def _vaciar_retenidos(self):
        """Terminó el silencio: UN solo mensaje con lo que pasó mientras tanto (y los Excel que llegaron)."""
        if self._en_silencio() or not (self.retenidos or self.ret_docs):
            return
        with self.lock:
            items, docs, omitidos = self.retenidos, self.ret_docs, self.ret_omitidos
            self.retenidos, self.ret_docs, self.ret_omitidos = [], [], 0
            self._sucio = True
        if not self.avisos_activos or not self.chats():
            return
        if items:
            d, h = self._rango_silencio() or (SILENCIO_DESDE, SILENCIO_HASTA)
            L = [f"🌅 Resumen del horario de silencio ({d}:00 a {h}:00) · {len(items)} aviso{'s' if len(items) != 1 else ''}:"]
            if omitidos:
                L.append(f"(se omitieron {omitidos} avisos más antiguos)")
            for r in items:
                linea = " ".join(str(r["txt"]).split())
                L.append(f"• {_local(r['t']).strftime('%H:%M')} — " + (linea if len(linea) <= 230 else linea[:227] + "…"))
            for chat in self.chats():
                self._enviar(chat, "\n".join(L))
        for nombre, raw, caption in docs:
            for chat in self.chats():
                self._enviar_doc(chat, nombre, raw, caption)
        self._t_msg = self.ahora()

    def _bucle_salida(self, stop):
        while not stop.is_set():
            try:
                item = self._salida.get(timeout=0.5)
            except queue.Empty:
                continue
            self._entregar(item, stop)

    def _entregar(self, item, stop):
        """Envía con reintentos (unos 4 min en total): un corte breve de Telegram no debe perder una alerta."""
        espera, hechas = 1.5, 0
        for intento in range(10):
            try:
                if item[0] == "msg":
                    partes = [t for t in str(item[2]).split(SEP_MSG) if t.strip()] or [""]
                    for i, parte in enumerate(partes):             # un texto puede traer varios mensajes (p. ej. /estado)
                        if i < hechas:                              # si hubo un reintento, no se repiten los que ya salieron
                            continue
                        self.api.send_message(item[1], parte, item[3] if (len(item) > 3 and i == len(partes) - 1) else None)
                        hechas = i + 1
                elif item[0] == "foto":
                    self.api.send_photo(item[1], item[2], item[3], item[4])
                else:
                    self.api.send_document(item[1], item[2], item[3], item[4])
                return
            except Exception as e:                                  # cualquier fallo: este hilo no puede morir
                if intento == 9 or getattr(e, "codigo", None) in (400, 403):    # chat inexistente / bot bloqueado: no insistir
                    self.log(f"No se pudo enviar a {item[1]}: {self.api._limpio(e)}", "warn")
                    return
                if stop.wait(espera):
                    return
                espera = min(espera * 2, 60)

    # ── ciclo de vida ─────────────────────────────────────────
    def verificar(self):
        if not self.api:
            return False, "Falta TELEGRAM_TOKEN."
        try:
            me = self.api.get_me()
            self.estado.update(conectado=True, bot="@" + (me.get("username") or ""), ultimo_error="")
            try:
                self.api.llamar("setMyCommands", {"commands": [
                    {"command": "estado", "description": "Cómo van todos los PC"}, {"command": "pcs", "description": "PC conectados"}, {"command": "infopcregistrados", "description": "Todos los PC registrados y sus avisos"},
                    {"command": "errores", "description": "Errores de la corrida"}, {"command": "faltantes", "description": "Casos sin HS/OGA"},
                    {"command": "excel", "description": "Pedir el Excel"}, {"command": "detener", "description": "Detener un PC"},
                    {"command": "borrar", "description": "Quitar un PC de la lista"}, {"command": "renombrar", "description": "Cambiar el nombre de un PC"}, {"command": "cantidad", "description": "Descargas de cada PC (hoy, ayer, mes…)"}, {"command": "log", "description": "Registro (log) de todos los PC"},
                    {"command": "terminados", "description": "PC terminados (también los quitados)"}, {"command": "pendientes", "description": "Excel de casos por volver a cargar"},
                    {"command": "reanudar", "description": "Retomar un PC donde quedó"}, {"command": "reiniciar", "description": "Reiniciar un PC pegado"}, {"command": "pantalla", "description": "Foto de la pantalla de un PC"}, {"command": "version", "description": "Versión del Armador en cada PC"},
                    {"command": "avisos", "description": "Silenciar o activar avisos (todos o un PC)"}, {"command": "manual", "description": "Manual del bot, explicado paso a paso"}, {"command": "ayuda", "description": "Qué puedo preguntar"}]}, timeout=15)
            except ErrorTelegram:
                pass
            return True, f"Conectado como @{me.get('username')}"
        except ErrorTelegram as e:
            self.estado.update(conectado=False, ultimo_error=str(e))
            return False, ("Token inválido." if e.codigo in (401, 404) else f"No se pudo conectar: {e}")

    def iniciar(self):
        self._stop.set()
        self._stop = threading.Event()
        if not self.api:
            return False
        for objetivo in (self._bucle_updates, self._bucle_avisos, self._bucle_salida):
            threading.Thread(target=objetivo, args=(self._stop,), daemon=True).start()
        return True

    def detener(self):
        self._stop.set()

    def _bucle_updates(self, stop):
        espera, offset = 2, 0
        while not stop.is_set():
            try:
                if not self.estado["conectado"]:
                    ok, msg = self.verificar()
                    if not ok:
                        self.log(f"Telegram: {msg}", "warn")
                        if "inválido" in msg:
                            return
                        stop.wait(min(espera, 60)); espera = min(espera * 2, 60)
                        continue
                    self.log(f"Telegram conectado ({self.estado['bot']}).", "info")
                    espera = 2
                    if self._activar_webhook():
                        self._avisar_arranque()
                        return                                     # modo ahorro: no hace falta preguntar a Telegram, él nos llama
                    try:
                        self.api.llamar("deleteWebhook", {"drop_pending_updates": False}, timeout=15)   # por si antes se usó el webhook
                    except Exception:
                        pass
                    self._avisar_arranque()
                for upd in self.api.get_updates(offset, 20):
                    offset = max(offset, upd["update_id"] + 1)
                    try:
                        self._procesar_update(upd)
                    except Exception as e:
                        self.log(f"Error atendiendo un mensaje: {e}", "warn")
            except ErrorTelegram as e:
                self.estado.update(conectado=False, ultimo_error=str(e))
                if e.codigo in (401, 404):
                    self.log("Telegram rechazó el token; se detiene.", "warn")
                    return
                stop.wait(min(espera, 60)); espera = min(espera * 2, 60)    # incluye 409 (dos instancias a la vez al redesplegar)
            except Exception as e:
                self.log(f"Telegram: {e}", "warn")
                stop.wait(5)

    def _avisar_arranque(self):
        """Una vez por proceso: si la central se reinicia, el supervisor se entera."""
        if self._arranque_avisado:
            return
        self._arranque_avisado = True
        if self.ahorro and (not self.cfg.get("avisar_arranque", True)
                            or (self.despliegue_actual and self.despliegue_actual == self._despliegue_guardado and self._bd_ok)):
            return                       # en modo ahorro la central se duerme y despierta sola: solo se avisa cuando es una publicación nueva
        if self.despliegue_actual != self._despliegue_guardado:
            self._sucio = True
        if self.almacen and not self._bd_ok:
            disco = "\n⚠️ No pude leer mi base de datos (Neon). No voy a guardar nada hasta lograrlo, para no borrar lo que ya había. Revisa la variable DATABASE_URL en Railway."
        elif self.almacen and self.n_recuperados:
            disco = f"\n💾 Recuperé de la base de datos (Neon) el estado de {self.n_recuperados} PC (lo terminado y lo que borraste sigue igual)."
        elif self.almacen:
            disco = "\n💾 Guardo todo en la base de datos (Neon): un push o un reinicio ya no borra nada."
        elif not self.cfg.get("data_dir"):
            disco = "\n⚠️ No tengo disco permanente (Volume en Railway): al reiniciarme pierdo la lista de PC, lo que borraste y los chats vinculados con /vincular. Los PC reaparecen solos al reportar. Escribe /vinculados para dejar los chats fijos."
        elif self.n_recuperados:
            disco = f"\n💾 Recuperé el estado de {self.n_recuperados} PC (lo terminado y lo que borraste sigue igual)."
        else:
            disco = "\n💾 Guardo el estado en disco: un reinicio ya no borra nada."
        if self.ahorro:
            if self.estado.get("webhook"):
                disco += (f"\n😴 Modo ahorro: me duermo cuando ningún PC está corriendo (los PC en reposo reportan cada {max(1, int(self.cfg.get('reposo_s') or 1800) // 60)} min). "
                          "Si un PC se cae con una corrida a medias, sigo despierta avisándote.")
            else:
                disco += f"\n⚠️ Modo ahorro activado, pero {self._webhook_msg or 'no pude usar el webhook'}: sigo preguntando a Telegram y no podré dormir."
        self.notificar("🟢 La central de avisos arrancó (o se reinició). Vigilo los PC y te aviso sola; no necesitas escribir comandos." + disco + self._nota_reinicio)
        self._nota_reinicio = ""

    def _bucle_avisos(self, stop):
        while not stop.wait(5):
            try:
                self._tick()
                self._guardar()
            except Exception as e:
                self.log(f"Error en avisos: {e}", "warn")

    # ── entrada desde los PC ──────────────────────────────────
    def clave_valida(self, nombre, clave) -> bool:
        esperada = (self.cfg.get("claves_pcs") or {}).get(nombre) or self.cfg.get("clave_pcs")
        return bool(esperada) and bool(clave) and hmac.compare_digest(str(clave), str(esperada))

    def recibir_reporte(self, nombre, snap, version="", probar=False, huella="", huella2="") -> dict:
        ahora = self.ahora()
        with self.lock:
            pc = self.pcs.get(nombre)
            if pc is None:
                pc = self.pcs[nombre] = Pc(nombre)
            if nombre not in self.registrados:                       # solo es «nuevo» la primera vez que se registra; no cuando vuelve tras un /olvidar
                otro = self.nombre_con_mismo_id(nombre)
                self.registrados[nombre] = ahora
                self._reg_nuevos.add(nombre)
                if self.chats():
                    if otro:
                        self.notificar(f"⚠️ «{nombre}» se conectó con el mismo ID ({id_texto(nombre)}) que «{otro}», que ya estaba registrado. "
                                       "Si es el mismo PC, corrige el nombre en el Armador (botón Telegram → «¿Eres tú?»).")
                    else:
                        self.notificar(f"🆕 Se conectó un PC nuevo: {nombre}.")
            huella = _txt(huella, 40)
            if huella:                                              # qué equipo es: si el nombre pasa a otro equipo, se avisa
                vieja = self.huellas.get(nombre)
                if vieja and vieja != huella:
                    self._avisar_una_vez(("equipo", nombre), f"⚠️ «{nombre}» ahora reporta desde OTRO equipo (huella distinta). "
                                                             "Normal si reinstalaron o cambiaron el PC; si no, hay dos PC con el mismo nombre.")
                if vieja != huella:
                    self.huellas[nombre] = huella
                    self._sucio = True
            huella2 = _txt(huella2, 40)
            if huella2 and self.huellas2.get(nombre) != huella2:
                self.huellas2[nombre] = huella2; self._sucio = True
            filas_desc = self._descargas_nuevas(pc, snap)
            lote_log = snap.pop("log_lote", None) or []                 # no se guarda dentro de la foto del PC (solo en el log general)
            filas_log, log_hasta = self._logs_nuevos(pc, snap, lote_log, ahora)
            volvio = pc.offline
            pc.snap, pc.last_seen, pc.version = snap, ahora, _txt(version, 20)
            if snap["running"]:
                pc.t_marcha = ahora
            pc.avisar_offline, pc.offline = True, False
            if pc.oculto and (snap["running"] or snap["inicio_ts"] != pc.oculto_firma):
                pc.oculto = False                                  # un PC borrado reaparece solo si arranca una corrida nueva
            if snap["running"]:
                if snap["inicio_ts"] is None and pc.inicio_visto is None:
                    pc.inicio_visto = ahora                        # el PC no manda su hora de inicio: se guarda desde ahora
            else:
                pc.inicio_visto = None
            if volvio:
                if pc.av:
                    pc.av.update(t_act=ahora, t_caso=ahora)
                nn = self.f._num(snap)
                avisado_caida = pc.n_avisos_off > 0
                pc.n_avisos_off, pc.agotado = 0, False             # el contador de «sin reportar» empieza de cero
                if avisado_caida:                                  # si no se avisó que se había callado, tampoco se avisa que volvió
                    with self._en_pc(pc):
                        self.notificar(f"✅ {_nombre_corto(nombre)} volvió a reportar" + (f" (avance {nn['procesados']}/{nn['total']})." if snap["total"] else "."))
            with self._en_pc(pc):
                self._tick_pc(pc)       # se evalúa CADA foto: un inicio o un fin no se escapa entre dos revisiones
            cmds, pc.cmds = pc.cmds, []
            for c in cmds:
                c["entregado"] = ahora
                pc.enviados[c["id"]] = c
            self._sucio = True
        self._guardar_descargas(filas_desc)
        self._guardar_logs(filas_log)
        if probar:
            self.notificar(f"✅ Prueba desde «{nombre}»: la central recibe sus reportes ({len(self.chats())} chat(s) vinculado(s)).", forzar=True)
        return {"ok": True, "hora": ahora, "intervalo": self._intervalo_para(pc, snap),
                "log_ok": True, "log_sesion": snap.get("log_sesion") or 0, "log_hasta": log_hasta,      # le dice al PC hasta qué línea del log ya quedó guardada
                "comandos": [{"id": c["id"], "tipo": c["tipo"], "args": c["args"]} for c in cmds]}

    # ── log general: las líneas importantes de todos los PC, con hora y nombre del PC (se pide con /log) ──
    def _logs_nuevos(self, pc, snap, lote, ahora):
        """(filas, hasta): las filas (pc, sesion, n, ts, nivel, msg) relevantes de este reporte y el número de línea más alto recibido
        (el PC lo usa para saber qué ya no hace falta reenviar). Se llama con self.lock tomado."""
        sesion, filas, hasta = _ent(snap.get("log_sesion")), [], None
        if not sesion or not lote:
            return filas, hasta
        for e in lote:
            n = e["n"]
            hasta = n if hasta is None or n > hasta else hasta
            if not _log_relevante(e["level"], e["msg"]):
                continue
            t = e["t"] if (e["t"] and 1.5e9 < e["t"] < ahora + 86400) else ahora
            filas.append((pc.nombre, sesion, n, t, e["level"] or "info", e["msg"]))
        return filas, hasta

    def _guardar_logs(self, filas):
        """Igual que las descargas: a la base en segundo plano (si no responde quedan en cola y se reintentan); sin base, en el archivo de la central."""
        if not filas:
            if self.almacen and self._log_pend and (self._log_hilo is None or not self._log_hilo.is_alive()):
                self._log_hilo = threading.Thread(target=self._vaciar_logs, daemon=True)
                self._log_hilo.start()
            return
        with self._log_lock:
            if self.almacen:
                self._log_pend.extend(filas)
                del self._log_pend[:-MAX_LOG_MEM]
                if self._log_hilo is None or not self._log_hilo.is_alive():
                    self._log_hilo = threading.Thread(target=self._vaciar_logs, daemon=True)
                    self._log_hilo.start()
            else:
                for f in filas:
                    if f[:3] not in self._log_claves:
                        self._log_claves.add(f[:3]); self.logs_mem.append(f)
                lim = self.ahora() - LOG_DIAS * 86400
                self.logs_mem[:] = [f for f in self.logs_mem if f[3] >= lim][-MAX_LOG_MEM:]
                self._log_claves = {f[:3] for f in self.logs_mem}
                self._sucio = True

    def _vaciar_logs(self):
        with self._log_lock:
            lote = list(self._log_pend)
        if not lote:
            return
        if self.almacen.insertar_logs(lote, LOG_DIAS):
            with self._log_lock:
                del self._log_pend[:len(lote)]
        else:
            self.log(f"No pude guardar {len(lote)} línea(s) del log general en la base ahora; se reintenta con el próximo reporte.", "warn")

    def vaciar_logs_ya(self, timeout=6.0):
        """Al apagarse la central: manda a la base lo que quedó en cola."""
        h = self._log_hilo
        if h is not None and h.is_alive():
            h.join(timeout)
        if self.almacen and self._log_pend:
            self._vaciar_logs()

    def _renombrar_logs_mem(self, viejo, nuevo):
        with self._log_lock:
            self._log_pend[:] = [(nuevo,) + tuple(f[1:]) if f[0] == viejo else f for f in self._log_pend]
            self.logs_mem[:] = [(nuevo,) + tuple(f[1:]) if f[0] == viejo else f for f in self.logs_mem]
            self._log_claves = {f[:3] for f in self.logs_mem}

    def _filas_logs(self, desde, hasta, pcs=None):
        """(ok, [(pc, ts, nivel, msg)]) del log general entre dos instantes (epoch). Con «pcs» (nombres exactos), solo esos PC: así el tope de líneas
        se aplica a ese PC y no a todos juntos."""
        extra = []
        with self._log_lock:
            pend = [(f[0], f[3], f[4], f[5]) for f in self._log_pend if (desde is None or f[3] >= desde) and (hasta is None or f[3] < hasta)
                    and (not pcs or f[0] in pcs)]
        if self.almacen:
            ok, filas = (self.almacen.leer_logs(desde, hasta, MAX_LOG_LINEAS, list(pcs)) if pcs else self.almacen.leer_logs(desde, hasta, MAX_LOG_LINEAS))
            if not ok:
                return False, []
            vistos = {(f[0], round(f[1], 3), f[3]) for f in filas}
            extra = [f for f in pend if (f[0], round(f[1], 3), f[3]) not in vistos]       # lo que aún no llegó a la base
            filas = filas + extra
        else:
            with self._log_lock:
                filas = [(f[0], f[3], f[4], f[5]) for f in self.logs_mem if (desde is None or f[3] >= desde) and (hasta is None or f[3] < hasta)
                         and (not pcs or f[0] in pcs)]
        filas = [f for f in filas if _log_relevante(f[2], f[3])]        # también se ocultan las líneas rutinarias que ya estaban guardadas
        filas.sort(key=lambda f: f[1])
        return True, filas[-MAX_LOG_LINEAS:]

    # ── control de descargas: cada descarga terminada de cada PC queda registrada (y se cuenta con /cantidad) ──
    def _descargas_nuevas(self, pc, snap):
        """Filas (pc, caso, codigo, ips, resultado, ts) que este reporte trae y todavía no se habían registrado. Se llama con self.lock tomado.
          · Armador 3.3 en adelante: una fila «ok» por cada descarga de soportes TERMINADA (aunque luego falle el armado o el PC se apague).
          · Armador anterior: no manda descargas; se cuentan los casos terminados bien (sin empresa), una vez por corrida.
          · Todos: una fila «error» por cada caso con error de la corrida."""
        ahora, filas, vistas = self.ahora(), [], pc.vistas
        if len(vistas) > 60000:
            vistas.clear()
        def nueva(clave):
            if clave in vistas:
                return False
            vistas.add(clave)
            return True
        inicio = snap.get("inicio_ts")
        if snap.get("tiene_descargas"):
            for d in snap["descargas"]:
                ts = d["ts"] if 1.5e9 < d["ts"] < ahora + 86400 else ahora
                if nueva(("ok", d["caso"], d["ts"])):
                    filas.append((pc.nombre, d["caso"], d["codigo"], d["ips"], "ok", ts))
        elif inicio and 1.5e9 < inicio < ahora + 86400:
            for e in snap["exitosos"]:
                det = str(e.get("detalle") or "")
                if det.startswith(("Procesado en ejecución anterior", "Documentos ya descargados")) or not e.get("caso"):
                    continue
                if nueva(("ok", e["caso"], inicio)):
                    filas.append((pc.nombre, e["caso"], "", "", "ok", inicio))
        if inicio and 1.5e9 < inicio < ahora + 86400:
            for e in snap["errores"]:
                if e.get("caso") and nueva(("error", e["caso"], inicio)):
                    filas.append((pc.nombre, e["caso"], e.get("codigo", ""), e.get("ips", ""), "error", inicio))
        return filas

    def _guardar_descargas(self, filas):
        """Las manda a la base en segundo plano (si la base no responde quedan en cola y se reintentan en el próximo reporte);
        sin base de datos quedan en el archivo de la central."""
        with self._desc_lock:
            if self.almacen:
                self._desc_pend.extend(filas)
                del self._desc_pend[:-MAX_DESCARGAS_MEM]
                if self._desc_pend and (self._desc_hilo is None or not self._desc_hilo.is_alive()):
                    self._desc_hilo = threading.Thread(target=self._vaciar_descargas, daemon=True)
                    self._desc_hilo.start()
            elif filas:
                for f in filas:
                    clave = (f[0], f[1], f[5], f[4])
                    if clave not in self._desc_claves:
                        self._desc_claves.add(clave); self.descargas_mem.append(f)
                del self.descargas_mem[:-MAX_DESCARGAS_MEM]
                self._sucio = True

    def _vaciar_descargas(self):
        with self._desc_lock:
            lote = list(self._desc_pend)
        if not lote:
            return
        if self.almacen.insertar_descargas(lote):
            with self._desc_lock:
                del self._desc_pend[:len(lote)]
        else:
            self.log(f"No pude guardar {len(lote)} descarga(s) en la base ahora; se reintenta con el próximo reporte.", "warn")

    def _esperar_descargas(self, timeout=6.0):
        h = self._desc_hilo
        if h is not None and h.is_alive():
            h.join(timeout)

    def _renombrar_descargas_mem(self, viejo, nuevo):
        with self._desc_lock:
            self._desc_pend[:] = [(nuevo if f[0] == viejo else f[0],) + tuple(f[1:]) for f in self._desc_pend]
            if not self.almacen:
                self.descargas_mem[:] = [(nuevo if f[0] == viejo else f[0],) + tuple(f[1:]) for f in self.descargas_mem]
                self._desc_claves = {(f[0], f[1], f[5], f[4]) for f in self.descargas_mem}
        p = self.pcs.get(nuevo)
        if p is not None:
            p.vistas = {tuple(k) for k in p.vistas}

    def _filas_descargas(self, desde, hasta):
        """(ok, filas agregadas): [(pc, codigo, ips, resultado, cantidad, ultima)] entre dos instantes (epoch)."""
        if self.almacen:
            self._esperar_descargas(8)
            with self._desc_lock:
                hay_pend = bool(self._desc_pend)
            ok, filas = self.almacen.contar_descargas(desde, hasta)
            if not ok:
                return False, []
            if hay_pend:                                           # lo que la base aún no recibió también cuenta
                with self._desc_lock:
                    extra = [f for f in self._desc_pend if (desde is None or f[5] >= desde) and (hasta is None or f[5] < hasta)]
                agg = {(a, b, c, d): [n, u] for a, b, c, d, n, u in filas}
                for f in extra:
                    k = (f[0], f[2], f[3], f[4])
                    agg.setdefault(k, [0, 0.0]); agg[k][0] += 1; agg[k][1] = max(agg[k][1], f[5])
                filas = [k + (v[0], v[1]) for k, v in agg.items()]
            return True, filas
        agg = {}
        with self._desc_lock:
            for pc_, _caso, cod, ips, res, ts in self.descargas_mem:
                if (desde is None or ts >= desde) and (hasta is None or ts < hasta):
                    a = agg.setdefault((pc_, cod, ips, res), [0, 0.0]); a[0] += 1; a[1] = max(a[1], ts)
        return True, [k + (v[0], v[1]) for k, v in agg.items()]

    # ── terminados, pendientes, reanudar / reiniciar y foto de la pantalla ──
    @staticmethod
    def _texto_version_vieja(nombre) -> str:
        return (f"🖥️ «{_nombre_corto(nombre)}» tiene una versión del Armador anterior a la 3.14 y todavía no sabe hacer esto. "
                "Actualízalo (publica el release y espera a que se actualice) e inténtalo otra vez.")

    @staticmethod
    def _pend_y_err(s):
        """(con error, pendientes): casos con error que no se completaron después, y casos de la lista que nadie ha hecho todavía."""
        hechos = set(s.get("completadas") or [])
        errs = {e["caso"] for e in s.get("errores") or [] if e.get("caso")} - hechos
        pend = [c for c in (s.get("lista") or []) if c not in hechos and c not in errs]
        return sorted(errs, key=_clave_natural), list(dict.fromkeys(pend))

    _MENU_ACCION = {"pantalla": "pt", "reanudar": "rz", "reiniciar": "rr", "pendientes": "pe", "renombrar": "rs"}
    _MENU_TITULO = {"pantalla": "🖼 ¿De qué PC quieres ver la pantalla? Toca uno:",
                    "reanudar": "▶️ ¿Cuál PC quieres retomar donde quedó? Toca uno:",
                    "reiniciar": "🔄 ¿Cuál PC quieres reiniciar (está pegado)? Toca uno:",
                    "pendientes": "📋 ¿De qué PC quieres el Excel con los casos por volver a cargar? Toca uno:",
                    "renombrar": "✏️ ¿A cuál PC le quieres cambiar el nombre? Toca uno:"}

    def _menu_pcs(self, verbo, con_todos=False):
        """Un botón por cada PC (con su estado y su nombre completo) para elegir sin escribir. Devuelve el texto; los botones quedan en _teclado_resp."""
        acc = self._MENU_ACCION[verbo]
        iconos = {g[0]: g[1] for g in GRUPOS}
        botones = [{"text": f"{iconos.get(self._estado_pc(p), '🖥️')} {_nombre_corto(p.nombre)}"[:60], "callback_data": f"pc:{acc}:{_id_pc(p.nombre)}"}
                   for p in self._visibles()]
        filas = [[b] for b in botones] if len(botones) <= 8 else [botones[i:i + 2] for i in range(0, len(botones), 2)]
        if con_todos:
            filas.append([{"text": "👥 Todos los PC", "callback_data": f"pc:{acc}:todos"}])
        self._teclado_resp = filas[:45] or None
        return self._MENU_TITULO[verbo]

    def _un_pc(self, arg, verbo):
        """(pc, mensaje): el PC al que se refiere el texto. Sin texto vale si hay uno solo; si hay varios, muestra un botón por PC."""
        arg = str(arg or "").strip()
        if arg:
            cands = self._buscar_pcs(arg)
            if not cands:
                return None, f"No encontré ningún PC que coincida con «{arg}». Escribe /estado para ver la lista."
            if len(cands) > 1:
                return None, self._opciones(arg, cands)
            return cands[0], ""
        vis = self._visibles()
        if len(vis) == 1:
            return vis[0], ""
        if not vis:
            return None, "No hay ningún PC en la lista."
        return None, self._menu_pcs(verbo)

    def _teclado_acciones(self, pc):
        ident = _id_pc(pc.nombre)
        marcha = self._estado_pc(pc) == "marcha"
        fila = [{"text": "🔄 Reiniciar" if marcha else "▶️ Reanudar", "callback_data": f"pc:{'rr' if marcha else 'rz'}:{ident}"},
                {"text": "🖼 Pantalla", "callback_data": f"pc:pt:{ident}"}]
        return ([fila, [{"text": "📋 Casos pendientes", "callback_data": f"pc:pe:{ident}"}, {"text": "✏️ Renombrar", "callback_data": f"pc:rs:{ident}"}],
                 [{"text": "📄 Registro (log)", "callback_data": f"pc:lg:{ident}"}]] + self._teclado_silenciar(pc))

    def _avisos_menu(self):
        """/avisos: estado de los avisos y botones para silenciar o activar todos, o uno solo (sin escribir nada)."""
        tope = max(2, int(self.cfg.get("max_avisos_off") or MAX_AVISOS_DEFECTO))
        visibles = self._orden_pcs(p for p in self.pcs.values() if not p.oculto)
        mudos = [p for p in self._orden_pcs(self.pcs.values()) if p.silenciado]          # también los que ya terminaron y no salen en /estado
        ocultos_mudos = [p for p in mudos if p.oculto]
        L = [f"Avisos automáticos: {'🔔 activados' if self.avisos_activos else '🔕 silenciados (de todos los PC)'}."]
        if mudos and self.avisos_activos:
            L.append("🔕 Sin avisos de: " + ", ".join(_nombre_corto(p.nombre) for p in mudos) + ".")
            L.append("(Ver todos los PC registrados, con o sin proceso, y activar sus avisos: /infopcregistrados)")
        L.append("Toca un botón para cambiarlo. Los PC siguen trabajando igual; solo dejo de avisar, y sigo respondiendo lo que me preguntes.")
        L.append(f"(De cada PC con problema mando hasta {tope} avisos y luego un ÚLTIMO AVISO. Para cambiar ese número: /avisos 20.)")
        filas = [[{"text": "🔕 Silenciar los de TODOS los PC" if self.avisos_activos else "🔔 Volver a activar los avisos",
                   "callback_data": "avs:off" if self.avisos_activos else "avs:on"}]]
        if self.avisos_activos:
            for p in visibles + ocultos_mudos:
                filas.append([{"text": ("🔔 Volver a avisar de " if p.silenciado else "🔕 Silenciar solo ") + _nombre_corto(p.nombre)[:36],
                               "callback_data": f"pc:{'av' if p.silenciado else 'sl'}:{_id_pc(p.nombre)}"}])
        return "\n".join(L), filas

    def _teclado_silenciar(self, pc):
        """Una fila con «🔕 Silenciar este PC» (o «🔔 Volver a avisar» si ya está silenciado)."""
        ident = _id_pc(pc.nombre)
        if pc.silenciado:
            return [[{"text": "🔔 Volver a avisar de este PC", "callback_data": f"pc:av:{ident}"}]]
        return [[{"text": "🔕 Silenciar este PC", "callback_data": f"pc:sl:{ident}"}]]

    def _cmd_registrados(self):
        """/infopcregistrados: TODOS los PC que conoce el bot (con o sin proceso, mostrados u ocultos), con su estado, su versión y si tienen avisos
        o están silenciados, y un botón por PC para silenciar / volver a avisar. Sirve cuando /avisos no ofrece un PC porque no tiene proceso."""
        todos = self._orden_pcs(self.pcs.values())
        if not todos:
            return ("Todavía no hay ningún PC registrado. En cada PC: botón Telegram → URL de la central, clave y un nombre (ej. «Valle 1»).")
        iconos = {g[0]: (g[1], g[3]) for g in GRUPOS}
        mudos = [p for p in todos if p.silenciado]
        L = [f"🗂 PC registrados ({len(todos)}) — con o sin proceso corriendo",
             ("🔕 Silenciados: " + ", ".join(_nombre_corto(p.nombre) for p in mudos) + "." if mudos else "🔔 Ninguno está silenciado: de todos te llegan los avisos."),
             "🔔 = te aviso de ese PC · 🔕 = no te aviso (ni errores ni caídas ni su resumen final)", ""]
        filas = []
        for p in todos:
            ic, txt = iconos.get(self._estado_pc(p), ("🖥️", ""))
            vista = ""
            if p.last_seen is not None:
                dt = _local(p.last_seen)
                vista = " · visto " + (dt.strftime("%H:%M") if dt.date() == _local(self.ahora()).date() else dt.strftime("%d/%m %H:%M"))
            L.append(f"{'🔕' if p.silenciado else '🔔'} {p.nombre} — {ic} {txt}" + (f" · v{p.version}" if p.version else "") + vista + (" · 🙈 oculto en /estado" if p.oculto else ""))
            ident = _id_pc(p.nombre)
            filas.append([{"text": "🔎 " + _codigo_pc(p.nombre)[:14], "callback_data": f"pc:d:{ident}"},
                          {"text": ("🔔 Volver a avisar" if p.silenciado else "🔕 Silenciar") + " · " + _codigo_pc(p.nombre)[:14], "callback_data": f"pc:ka:{ident}"}])
        if mudos:
            filas.append([{"text": "🔔 Volver a avisar de TODOS", "callback_data": "pc:kt:todos"}])
        ausentes = sorted(n for n in self.registrados if n not in self.pcs)
        if ausentes:
            L.append("\n📋 Registrados antes y quitados de la lista (reaparecen solos cuando su Armador vuelva a reportar): " + ", ".join(_nombre_corto(n) for n in ausentes[:12]) + (" …" if len(ausentes) > 12 else ""))
        L.append("\nToca 🔔/🔕 para cambiar los avisos de ese PC. Los PC siguen trabajando igual; solo cambia si te aviso.")
        self._teclado_resp = filas[:45] or None
        return "\n".join(L)

    def _cmd_terminados(self):
        """/terminados: los PC que ya terminaron, también los que se quitaron de /estado (se guardan 24 h)."""
        self._purgar_ocultos()
        ahora = self.ahora()
        fin = [p for p in self._orden_pcs(self.pcs.values()) if p.snap is not None and self._estado_pc(p) in ("terminado", "sin_confirmar")]
        if not fin:
            return ("No hay PC terminados guardados. Los que terminan salen en /estado; cuando los quitas (con /borrar o solos a las 2 horas) "
                    f"quedan aquí {OCULTOS_HORAS} horas.")
        L, filas = [f"✅ PC terminados ({len(fin)}) — también los que ya quité de /estado (se guardan {OCULTOS_HORAS} h)"], []
        for p in fin:
            s = p.snap
            err, pend = self._pend_y_err(s)
            ref = s.get("fin_ts") or p.fin_visto or p.last_seen
            cuando = ""
            if ref:
                dt = _local(ref)
                cuando = " · terminó " + (dt.strftime("%H:%M") if dt.date() == _local(ahora).date() else dt.strftime("%d/%m %H:%M"))
            falta = (f" · ❌ {len(err)} con error" if err else "") + (f" · ⏳ {len(pend)} sin hacer" if pend else "")
            L.append(f"• {_nombre_corto(p.nombre)} — {s['ok']}/{s['total']} bien{falta}{cuando}" + (" · 🙈 oculto" if p.oculto else ""))
            ident = _id_pc(p.nombre)
            fila = []
            if self._con_resultados(p):
                fila.append({"text": "📎 Excel", "callback_data": f"pc:x:{ident}"})
            if err or pend:
                fila.append({"text": "📋 Pendientes", "callback_data": f"pc:pe:{ident}"})
            fila.append({"text": "👁 Mostrar" if p.oculto else "🗑 Quitar", "callback_data": f"pc:{'m' if p.oculto else 'b'}:{ident}"})
            filas.append([{"text": "🔎 " + _codigo_pc(p.nombre)[:14], "callback_data": f"pc:d:{ident}"}] + fila)
        L.append("\n📎 Excel = el reporte de ese PC · 📋 Pendientes = Excel con los casos para volver a cargar · 👁 Mostrar = vuelve a salir en /estado · 🗑 Quitar = lo oculta.")
        self._teclado_resp = filas[:12] or None
        return "\n".join(L)

    def _plantilla_central(self, chat, pc, aviso=""):
        """Excel de casos para volver a cargar armado por la central con lo último que reportó el PC (solo números de caso)."""
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Font, PatternFill
        except Exception:
            return "No puedo armar el Excel: falta el componente openpyxl en la central (revisa requirements.txt)."
        s = self._snap_de(pc)
        err, pend = self._pend_y_err(s)
        if not err and not pend:
            return f"«{_nombre_corto(pc.nombre)}» no tiene casos con error ni pendientes que volver a cargar."
        motivos = {}
        for e in s.get("errores") or []:
            motivos[e["caso"]] = e.get("motivo", "")
        wb = Workbook()
        ws = wb.active; ws.title = "Plantilla"; ws.append(["Numero_Caso"])
        for c in err + pend:
            ws.append([int(c) if str(c).isdigit() else c])
        if err:
            w2 = wb.create_sheet("No descargados"); w2.append(["Numero_Caso", "Motivo"])
            for c in err:
                w2.append([int(c) if str(c).isdigit() else c, motivos.get(c, "")])
        if pend:
            w3 = wb.create_sheet("Pendientes"); w3.append(["Numero_Caso"])
            for c in pend:
                w3.append([int(c) if str(c).isdigit() else c])
        for w in wb.worksheets:
            for cel in w[1]:
                cel.font = Font(bold=True, color="FFFFFF"); cel.fill = PatternFill("solid", fgColor="1B7F3B")
            w.column_dimensions["A"].width = 16
            if w.max_column > 1:
                w.column_dimensions["B"].width = 90
        import io
        buf = io.BytesIO(); wb.save(buf)
        nombre = f"casos_para_volver_a_cargar_{_codigo_pc(pc.nombre)}_{_local(self.ahora()).strftime('%Y%m%d_%H%M')}.xlsx"
        pie = (f"📋 Casos para volver a cargar de «{_nombre_corto(pc.nombre)}»: ❌ {len(err)} no descargados · ⏳ {len(pend)} pendientes\n"
               "Solo trae el número de caso (la ruta y la aseguradora hay que volver a ponerlas al cargarlo). Cárgalo en el Armador con «Elegir Excel»."
               + (f"\n{aviso}" if aviso else ""))
        self._enviar_doc(chat, nombre, buf.getvalue(), pie[:1000])
        return ""

    def _cmd_pendientes(self, chat, arg):
        """/pendientes [PC]: Excel listo para volver a cargar con los casos que no se descargaron y los que quedaron pendientes."""
        arg = str(arg or "").strip()
        if arg and _norm(arg) not in ("todos", "todas", "todo"):
            pc, msg = self._un_pc(arg, "pendientes")
            if pc is None:
                return msg
            pcs = [pc]
        else:
            pcs = [p for p in self._orden_pcs(self.pcs.values()) if p.snap is not None and not p.oculto]
            if not arg and len(pcs) > 1:
                return self._menu_pcs("pendientes", con_todos=True)
        resumen, pedidos = [], 0
        for p in pcs:
            err, pend = self._pend_y_err(p.snap)
            if not err and not pend:
                if len(pcs) == 1:
                    return f"«{_nombre_corto(p.nombre)}» no tiene casos con error ni pendientes: todo lo de su lista está hecho."
                continue
            linea = f"• {_nombre_corto(p.nombre)}: ❌ {len(err)} no descargados · ⏳ {len(pend)} pendientes"
            if not p.offline and p.last_seen is not None and (p.version == "" or _version_tupla(p.version) >= (3, 12, 0, 0)):
                self._encolar(p.nombre, "plantilla", chat)                      # el PC arma el Excel completo (con aseguradora y ruta)
                linea += " — pidiéndolo al PC…"
            else:
                extra = self._plantilla_central(chat, p)                                # apagado o versión vieja: solo números de caso
                linea += f" — {extra}" if extra else " — armado aquí con lo último que reportó (solo números de caso)"
            resumen.append(linea); pedidos += 1
        if not pedidos:
            return "No hay casos con error ni pendientes en ningún PC."
        return "📋 Casos para volver a cargar:\n" + "\n".join(resumen) + "\nTe llega un Excel por PC en unos segundos."

    def _cmd_reanudar(self, chat, arg, tipo):
        """/reanudar y /reiniciar: piden confirmación y luego mandan la orden al PC."""
        verbo = "reanudar" if tipo == "reanudar" else "reiniciar"
        pc, msg = self._un_pc(arg, verbo)
        if pc is None:
            return msg
        est = self._estado_pc(pc)
        s = self._snap_de(pc)
        if pc.offline or est == "sin_reportar" or pc.last_seen is None:
            return (f"«{_nombre_corto(pc.nombre)}» no está reportando ahora mismo, así que no le puedo mandar la orden. "
                    "Hace falta que el PC esté encendido y con el Armador abierto.")
        err, pend = self._pend_y_err(s)
        if tipo == "reanudar":
            if est == "marcha":
                return f"«{_nombre_corto(pc.nombre)}» ya está trabajando. Si lo ves pegado, usa /reiniciar {_codigo_pc(pc.nombre)} (o mira su /pantalla)."
            if est in ("terminado", "sin_confirmar") and not err and not pend:
                return f"«{_nombre_corto(pc.nombre)}» ya terminó todos sus casos sin errores: no hay nada que retomar."
        if est == "marcha":
            n = self.f._num(s)
            estado_txt = f"Va en el caso {s.get('caso_actual') or '?'} ({n['procesados']} de {s['total']})."
        elif s["total"]:
            n = self.f._num(s)
            estado_txt = f"Quedó en {n['procesados']} de {s['total']}" + (f" (❌ {len(err)} con error)" if err else "") + "."
        else:
            estado_txt = "No veo una corrida cargada en el programa; si quedó una sesión guardada en el PC, la retomo."
        if tipo == "reanudar":
            titulo = f"▶️ ¿Retomar «{_nombre_corto(pc.nombre)}»?"
            que = ("Sigue donde quedó: los casos ya terminados NO se tocan; solo se repite el que quedó a medias" + (" y se reintentan los que dieron error" if err else "") + ".")
        else:
            titulo = f"🔄 ¿Reiniciar «{_nombre_corto(pc.nombre)}»?"
            que = "Corta con calma el caso que está haciendo (lo ya terminado queda guardado) y lo retoma enseguida desde ahí. Sirve cuando se quedó pegado."
        self._pend_reanudar[chat] = (self.ahora(), pc.nombre, tipo)
        self._teclado_resp = [[{"text": "✅ Sí, " + ("retomar" if tipo == "reanudar" else "reiniciar"), "callback_data": f"pc:ry:{_id_pc(pc.nombre)}"},
                               {"text": "❌ Cancelar", "callback_data": f"pc:rn:{_id_pc(pc.nombre)}"}]]
        return (f"{titulo}\n{estado_txt}\n{que}\n\n"
                "⚠️ El robot empieza unos 10 segundos después de recibir la orden y moverá el mouse y el teclado de ese PC: "
                "que nadie lo esté usando y que Esculapio esté abierto con la sesión iniciada. Si dudas, mira primero su /pantalla.\n"
                "Pulsa un botón (tienes 2 minutos).")

    def _ejecutar_reanudar(self, chat, nombre, tipo):
        pc = self.pcs.get(nombre)
        if pc is None or pc.snap is None or pc.offline:
            return f"«{nombre}» ya no está reportando; no mandé nada."
        self._encolar(nombre, tipo, chat)
        self.log(f"Orden de {tipo} desde Telegram: {nombre}", "warn")
        espera = self._intervalo_para(pc, pc.snap)
        nota = (f"\n⏳ Ese PC estaba en reposo: consulta cada ~{max(1, round(espera / 60))} min, así que la orden puede tardar en llegar "
                "(si pasan 5 minutos sin respuesta, te aviso que venció y no se hizo nada).") if espera > 30 else ""
        return f"📨 Orden de {'retomar' if tipo == 'reanudar' else 'reiniciar'} enviada a «{_nombre_corto(nombre)}». Te aviso en cuanto la reciba." + nota

    def _cmd_pantalla(self, chat, arg):
        """/pantalla PC: foto de lo que se ve ahora en la pantalla de ese PC (solo cuando se pide)."""
        pc, msg = self._un_pc(arg, "pantalla")
        if pc is None:
            return msg
        if pc.offline or pc.last_seen is None or pc.snap is None:
            return f"«{_nombre_corto(pc.nombre)}» no está reportando ahora mismo; no puedo ver su pantalla."
        self._encolar(pc.nombre, "pantalla", chat)
        return (f"🖼 Pidiendo la foto de la pantalla de «{_nombre_corto(pc.nombre)}»… llega en unos segundos.\n"
                "(Solo se toma cuando tú la pides; puede mostrar datos de pacientes: no la reenvíes.)")

    def _log_sin_registro(self, filtro, titulo, nombres, ini_hoy, un_dia, ya_busque_todo):
        """Mensaje cuando no hay registro de un PC: dice de qué días sí hay, o por qué puede no haber nada."""
        ok, filas = (True, []) if ya_busque_todo else self._filas_logs((ini_hoy - LOG_DIAS * un_dia).timestamp(), (ini_hoy + un_dia).timestamp(), nombres or None)
        q = filtro
        dias = sorted({_local(f[1]).date() for f in filas if q in _norm(f[0]) or q == _norm(_codigo_pc(f[0]))}) if ok else []
        if dias:
            lista = ", ".join(d.strftime("%d/%m") for d in dias[-10:])
            return (f"No encontré registro de «{filtro.upper()}» en {titulo}. Sí tengo registro de ese PC de estos días: {lista}. "
                    f"Pide uno con la fecha, por ejemplo /log {filtro} {dias[-1].day}/{dias[-1].month}, o /log {filtro} para todo lo guardado.")
        pc = next((p for p in self.pcs.values() if q in _norm(p.nombre) or q == _norm(_codigo_pc(p.nombre))), None)
        if pc is not None and pc.version and _version_tupla(pc.version) < (3, 14, 0, 0):
            return (f"No tengo registro guardado de «{_nombre_corto(pc.nombre)}». Ese PC tiene el Armador {pc.version} y solo guardo el registro de los PC con el "
                    f"Armador 3.14 o más nuevo (desde que lo actualices, queda guardado). Mientras tanto puedes pedir /log {filtro} detalle.")
        return (f"No tengo ningún registro guardado de «{filtro.upper()}» en los últimos {LOG_DIAS} días. Solo guardo el de los PC con el Armador 3.14 o más nuevo; "
                f"si ese PC ya lo tiene y corrió, vuelve a pedirlo en unos minutos. También puedes probar /log {filtro} detalle.")

    def _log_menu_pc(self):
        """/log sin nada: un botón por cada PC (y «Todos») para elegir sin escribir. Con un solo PC, pasa directo a elegir el periodo."""
        vis = self._visibles()
        if len(vis) == 1:
            texto, self._teclado_resp = self._log_periodos(vis[0])
            return texto
        if not vis:
            return "No hay ningún PC en la lista."
        iconos = {g[0]: g[1] for g in GRUPOS}
        botones = [{"text": f"{iconos.get(self._estado_pc(p), '🖥️')} {_nombre_corto(p.nombre)}"[:60], "callback_data": f"pc:lg:{_id_pc(p.nombre)}"} for p in vis]
        filas = [[b] for b in botones] if len(botones) <= 8 else [botones[i:i + 2] for i in range(0, len(botones), 2)]
        filas.append([{"text": "👥 Todos los PC", "callback_data": "pc:lg:todos"}])
        self._teclado_resp = filas[:45]
        return "📄 ¿De qué PC quieres el registro (log)? Toca uno:"

    def _log_periodos(self, pc):
        """(texto, botones) para elegir de qué días quieres el registro de un PC (pc=None: de todos)."""
        ident = _id_pc(pc.nombre) if pc is not None else "todos"
        quien = f"«{_nombre_corto(pc.nombre)}»" if pc is not None else "todos los PC"
        filas = [[{"text": "🗂 Todo lo guardado", "callback_data": f"lp:t:{ident}"}],
                 [{"text": "Hoy", "callback_data": f"lp:h:{ident}"}, {"text": "Ayer", "callback_data": f"lp:a:{ident}"},
                  {"text": "Semana", "callback_data": f"lp:s:{ident}"}, {"text": "Mes", "callback_data": f"lp:m:{ident}"}]]
        if pc is not None:
            filas.append([{"text": "🔬 Detalle técnico (últimas líneas)", "callback_data": f"lp:d:{ident}"}])
        texto = (f"📄 Registro de {quien}: ¿de qué días lo quieres?\n"
                 f"• Todo lo guardado: lo de los últimos {LOG_DIAS} días.\n"
                 + ("• Detalle técnico: las últimas líneas con todo el detalle (sirve aunque el PC tenga un Armador viejo).\n" if pc is not None else "")
                 + "Llega en un archivo de texto.")
        return texto, filas

    def _boton_log(self, chat, periodo, ident, contestar):
        """Botones «Hoy / Ayer / Semana / Mes / Todo lo guardado / Detalle técnico» del registro."""
        palabra = {"t": "todo", "h": "hoy", "a": "ayer", "s": "semana", "m": "mes", "d": "detalle"}[periodo]
        if ident == "todos":
            if periodo == "d":
                contestar("Elige un PC")
                self._enviar(chat, "El detalle técnico es de un PC a la vez. Escribe /log y elige el PC.")
                return
            contestar("Armando el registro…")
            self._enviar(chat, self._cmd_log(chat, f"todos {palabra}"))
            return
        pc = next((p for p in self.pcs.values() if _id_pc(p.nombre) == ident), None)
        if pc is None:
            contestar("Ese PC ya no está en la lista")
            self._enviar(chat, "Ese PC ya no está en la lista. Escribe /estado para ver los actuales.")
            return
        contestar("Armando el registro…")
        self._enviar(chat, self._cmd_log(chat, f"{_norm(_codigo_pc(pc.nombre))} {palabra}"))

    def _cmd_log(self, chat, arg):
        """/log [hoy|ayer|semana|mes|2026-12-02|2/12] [PC] [detalle]: arma un archivo con el log de todos los PC (o de uno) y lo manda."""
        ahora = self.ahora()
        hoy = _local(ahora)
        dia0 = lambda dt: dt.replace(hour=0, minute=0, second=0, microsecond=0)
        ini_hoy, un_dia = dia0(hoy), timedelta(days=1)
        texto = " ".join(str(arg).replace(",", " ").split())
        if not texto:
            return self._log_menu_pc()                              # /log solo: botones para elegir el PC
        desde, hasta, titulo = ini_hoy, ini_hoy + un_dia, f"hoy ({ini_hoy.strftime('%d/%m')})"
        todo = (ini_hoy - LOG_DIAS * un_dia, ini_hoy + un_dia, f"todo lo guardado (últimos {LOG_DIAS} días)")
        m = re.search(r"\b(20\d\d)-(\d{1,2})-(\d{1,2})\b", texto)
        m2 = None if m else re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", texto)
        fecha = None
        try:
            if m:
                fecha = ini_hoy.replace(year=int(m.group(1)), month=int(m.group(2)), day=int(m.group(3)))
                texto = texto.replace(m.group(0), " ")
            elif m2:
                anio = int(m2.group(3)) if m2.group(3) else hoy.year
                anio += 2000 if anio < 100 else 0
                fecha = ini_hoy.replace(year=anio, month=int(m2.group(2)), day=int(m2.group(1)))
                if not m2.group(3) and fecha > ini_hoy:
                    fecha = fecha.replace(year=anio - 1)
                texto = texto.replace(m2.group(0), " ")
        except ValueError:
            return "Esa fecha no existe. Usa el formato 2026-12-02 o 2/12."
        resto, detalle, hecho = [], False, False
        for w in _norm(texto).split():
            if w == "hoy":
                hecho = True
            elif w == "ayer":
                desde, hasta, titulo = ini_hoy - un_dia, ini_hoy, f"ayer ({(ini_hoy - un_dia).strftime('%d/%m')})"; hecho = True
            elif w in ("semana", "7dias", "semanal"):
                desde, hasta, titulo = ini_hoy - 6 * un_dia, ini_hoy + un_dia, "los últimos 7 días"; hecho = True
            elif w in ("mes", "mensual"):
                desde, hasta, titulo = ini_hoy.replace(day=1), ini_hoy + un_dia, f"{hoy.strftime('%m/%Y')} (mes)"; hecho = True
            elif w in ("todo", "siempre", "historial", "guardado", "guardados"):
                desde, hasta, titulo = todo; hecho = True
            elif w in ("detalle", "detallado", "completo", "ultimas", "ultimo", "vivo", "tecnico"):
                detalle = True
            elif w in ("de", "del", "la", "el", "pc", "pcs", "log", "logs", "registro", "todos", "todas"):
                continue
            else:
                resto.append(w)
        if fecha is not None and not hecho:
            desde, hasta, titulo = fecha, fecha + un_dia, fecha.strftime("%d/%m/%Y")
        filtro = " ".join(resto)
        if filtro and fecha is None and not hecho:                 # un PC sin decir el día: todo lo que haya guardado de él
            desde, hasta, titulo = todo
        marca = _local(ahora).strftime("%Y%m%d_%H%M")
        if detalle:
            if not filtro:
                return "Dime de qué PC quieres el detalle, por ejemplo: /log SNET018 detalle"
            cands = self._buscar_pcs(filtro)
            if not cands:
                return f"No encontré ningún PC que coincida con «{filtro}». Escribe /estado para ver todos."
            if len(cands) > 1:
                return self._opciones(filtro, cands)
            pc = cands[0]
            lineas = (pc.snap or {}).get("logs") or []
            if not lineas:
                return f"«{_nombre_corto(pc.nombre)}» todavía no me ha mandado líneas de su registro."
            ic = {"ok": "✅", "warn": "⚠️", "error": "❌"}
            L = [f"REGISTRO CON TODO EL DETALLE — {pc.nombre}",
                 f"Son las últimas {len(lineas)} líneas que el PC me reportó (hora del PC; el día no viene en cada línea). Pedido el {_local(ahora).strftime('%d/%m/%Y %H:%M')}.",
                 "=" * 60]
            L += [f"{e['ts']}  {ic.get(e['level'], '•')} {e['msg']}" for e in lineas]
            self._enviar_doc(chat, f"Log_detalle_{_codigo_pc(pc.nombre)}_{marca}.txt", ("\ufeff" + "\r\n".join(L) + "\r\n").encode("utf-8"),
                             f"📄 Últimas {len(lineas)} líneas con todo el detalle de {_nombre_corto(pc.nombre)}")
            return f"📄 Armé las últimas {len(lineas)} líneas con todo el detalle de «{_nombre_corto(pc.nombre)}». Te llega en unos segundos."
        self.vaciar_logs_ya(3)
        q = filtro
        coincide = (lambda nom: q in _norm(nom) or q == _norm(_codigo_pc(nom))) if filtro else None
        nombres = [p.nombre for p in self.pcs.values() if coincide(p.nombre)] if filtro else []
        ok, filas = self._filas_logs(desde.timestamp(), hasta.timestamp(), nombres or None)
        if not ok:
            return "No pude leer el registro de la base de datos ahora (no responde). Inténtalo de nuevo en un momento."
        if filtro:
            filas = [f for f in filas if coincide(f[0])]
            if not filas:
                return self._log_sin_registro(filtro, titulo, nombres, ini_hoy, un_dia, (desde, hasta) == (todo[0], todo[1]))
        if not filas:
            return (f"No hay registro guardado en {titulo}. Solo guardo las líneas de los PC con el Armador 3.14 o más nuevo, "
                    f"y los últimos {LOG_DIAS} días.")
        por_pc = {}
        for pc_, ts, nivel, msg in filas:
            d = por_pc.setdefault(pc_, {"n": 0, "warn": 0, "error": 0})
            d["n"] += 1
            if nivel in ("warn", "error"):
                d[nivel] += 1
        un_dia_solo = (hasta - desde) <= un_dia
        ic = {"ok": "✅", "warn": "⚠️", "error": "❌"}
        una = len(por_pc) == 1
        L = [("REGISTRO (LOG) DE " + (next(iter(por_pc)) if una else "TODOS LOS PC") + f" — {titulo}"),
             f"Armado el {_local(ahora).strftime('%d/%m/%Y %H:%M')} (hora de Colombia) · {len(filas)} líneas · {len(por_pc)} PC",
             "Solo están las líneas importantes (inicio y fin de cada caso, avisos, errores y resultados), no todo el detalle técnico.",
             "-" * 60]
        for nom in sorted(por_pc, key=_clave_natural):
            d = por_pc[nom]
            L.append(f"  {nom}: {d['n']} líneas" + (f" · ⚠️ {d['warn']} aviso{'s' if d['warn'] != 1 else ''}" if d["warn"] else "") + (f" · ❌ {d['error']} error{'es' if d['error'] != 1 else ''}" if d["error"] else ""))
        L.append("=" * 60)
        for pc_, ts, nivel, msg in filas:
            dt = _local(ts)
            hora = dt.strftime("%H:%M:%S") if un_dia_solo else dt.strftime("%d/%m %H:%M:%S")
            ya_icono = msg.lstrip()[:1] in ("⚠", "✅", "❌", "⛔", "✔", "📄", "📎")
            L.append(f"{hora}  " + ("" if una else f"[{pc_}]  ") + ("" if ya_icono else f"{ic.get(nivel, '•')} ") + msg)
        cuerpo = ("\ufeff" + "\r\n".join(L) + "\r\n").encode("utf-8")
        nom_arch = f"Log_{_codigo_pc(next(iter(por_pc))) if una else 'todos_los_PC'}_{marca}.txt"
        tw, te = sum(d["warn"] for d in por_pc.values()), sum(d["error"] for d in por_pc.values())
        resumen = (f"{len(filas)} línea{'s' if len(filas) != 1 else ''} de {len(por_pc)} PC" + (f" · ⚠️ {tw} aviso{'s' if tw != 1 else ''}" if tw else "")
                   + (f" · ❌ {te} error{'es' if te != 1 else ''}" if te else ""))
        self._enviar_doc(chat, nom_arch, cuerpo, f"📄 Registro de {titulo}: {resumen}"[:1000])
        return f"📄 Armé el registro de {titulo}: {resumen}. Te llega en unos segundos."

    def _cmd_cantidad(self, arg):
        """/cantidad [hoy|ayer|semana|mes|total|2026-12-02|2/12] [ips] [PC]: cuántas descargas hizo cada PC (usuario)."""
        ahora = self.ahora()
        hoy = _local(ahora)
        dia0 = lambda dt: dt.replace(hour=0, minute=0, second=0, microsecond=0)
        ini_hoy = dia0(hoy)
        un_dia = timedelta(days=1)
        texto = " ".join(str(arg).replace(",", " ").split())
        periodo, desde, hasta = "hoy", ini_hoy, ini_hoy + un_dia
        titulo = f"hoy ({ini_hoy.strftime('%d/%m')})"
        m = re.search(r"\b(20\d\d)-(\d{1,2})-(\d{1,2})\b", texto) or None
        m2 = None if m else re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", texto)
        fecha = None
        try:
            if m:
                fecha = ini_hoy.replace(year=int(m.group(1)), month=int(m.group(2)), day=int(m.group(3)))
                texto = texto.replace(m.group(0), " ")
            elif m2:
                anio = int(m2.group(3)) if m2.group(3) else hoy.year
                anio += 2000 if anio < 100 else 0
                fecha = ini_hoy.replace(year=anio, month=int(m2.group(2)), day=int(m2.group(1)))
                if not m2.group(3) and fecha > ini_hoy:
                    fecha = fecha.replace(year=anio - 1)
                texto = texto.replace(m2.group(0), " ")
        except ValueError:
            return "Esa fecha no existe. Usa el formato 2026-12-02 o 2/12."
        palabras = _norm(texto).split()
        resto = []
        por_ips, hecho = False, False
        for w in palabras:
            if w in ("hoy",):
                hecho = True
            elif w == "ayer":
                desde, hasta, titulo = ini_hoy - un_dia, ini_hoy, f"ayer ({(ini_hoy - un_dia).strftime('%d/%m')})"; hecho = True
            elif w in ("semana", "7dias", "semanal"):
                desde, hasta, titulo = ini_hoy - 6 * un_dia, ini_hoy + un_dia, "últimos 7 días"; hecho = True
            elif w in ("mes", "mensual"):
                desde, hasta, titulo = ini_hoy.replace(day=1), ini_hoy + un_dia, f"{hoy.strftime('%m/%Y')} (mes)"; hecho = True
            elif w in ("total", "todo", "todos", "todas", "historico", "siempre", "acumulado"):
                desde, hasta, titulo = None, None, "total acumulado"; hecho = True
            elif w in ("ips", "empresa", "empresas"):
                por_ips = True
            elif w in ("por", "de", "del", "la", "el", "usuario", "usuarios", "pc", "pcs"):
                continue
            else:
                resto.append(w)
        if fecha is not None and not hecho:
            desde, hasta, titulo = fecha, fecha + un_dia, fecha.strftime("%d/%m/%Y")
        filtro = " ".join(resto)
        ok, filas = self._filas_descargas(desde.timestamp() if desde else None, hasta.timestamp() if hasta else None)
        if not ok:
            return "No pude consultar la base de datos ahora (no responde). Intenta de nuevo en un momento."
        if filtro:
            filas = [f for f in filas if filtro in _norm(f[0]) or filtro in _norm(_codigo_pc(f[0]))]
            if not filas:
                return f"No encontré descargas de «{filtro}» en {titulo}."
        sin_dato = "sin dato"
        L = [f"📥 Descargas · {titulo}"]
        tot_ok = sum(f[4] for f in filas if f[3] == "ok")
        tot_err = sum(f[4] for f in filas if f[3] == "error")
        if por_ips:
            ips = {}
            for pc_, cod, nom, res, n, u in filas:
                a = ips.setdefault((cod, nom), {"ok": 0, "error": 0, "pcs": set(), "ult": 0.0})
                a[res] += n; a["pcs"].add(pc_); a["ult"] = max(a["ult"], u)
            orden = sorted(ips.items(), key=lambda kv: (-kv[1]["ok"], -kv[1]["error"], kv[0]))
            for i, ((cod, nom), a) in enumerate(orden[:40], 1):
                nombre = f"{cod} · {nom}" if cod and nom else (cod or nom or sin_dato)
                L.append(f"{i}. {nombre} — {a['ok']} descarga{'s' if a['ok'] != 1 else ''}" + (f" · ❌ {a['error']}" if a["error"] else "")
                         + f" · {len(a['pcs'])} PC")
            if len(orden) > 40:
                L.append(f"…y {len(orden) - 40} empresa(s) más.")
        else:
            pcs = {}
            for pc_, cod, nom, res, n, u in filas:
                a = pcs.setdefault(pc_, {"ok": 0, "error": 0, "ult": 0.0, "ips": {}})
                a[res] += n; a["ult"] = max(a["ult"], u)
                if res == "ok":
                    k = cod or sin_dato
                    a["ips"][k] = a["ips"].get(k, 0) + n
            if not filtro and desde is not None:                  # los PC registrados sin descargas en el periodo también salen (con 0)
                for n_ in set(self.registrados) | set(self.pcs):
                    pcs.setdefault(n_, {"ok": 0, "error": 0, "ult": 0.0, "ips": {}})
            orden = sorted(pcs.items(), key=lambda kv: (-kv[1]["ok"], -kv[1]["error"], _norm(kv[0])))
            for i, (nombre, a) in enumerate(orden[:60], 1):
                dia = ""
                if a["ult"]:
                    ul = _local(a["ult"])
                    dia = f" · última {ul.strftime('%H:%M') if ul.date() == hoy.date() else ul.strftime('%d/%m %H:%M')}"
                L.append(f"{i}. {_nombre_corto(nombre)} — {a['ok']} descarga{'s' if a['ok'] != 1 else ''}" + (f" · ❌ {a['error']}" if a["error"] else "") + dia)
                if filtro and a["ips"]:
                    top = sorted(a["ips"].items(), key=lambda kv: -kv[1])[:15]
                    L.append("    " + " · ".join(f"{k} {v}" for k, v in top))
            if len(orden) > 60:
                L.append(f"…y {len(orden) - 60} PC más.")
        L.append(f"\nTotal: {tot_ok} descarga{'s' if tot_ok != 1 else ''}" + (f" · ❌ {tot_err} caso(s) con error" if tot_err else "")
                 + f" · {len({f[0] for f in filas if f[4]})} PC con actividad")
        if not filas:
            L = [f"📥 Descargas · {titulo}", "Todavía no hay descargas registradas en ese periodo."]
        L.append("Otras formas: /cantidad ayer · semana · mes · total · 2026-12-02 · ips (por empresa) · /cantidad SNET018 (un PC)")
        out = "\n".join(L)
        return out[:3900]

    def _error_ya_avisado(self, pc, e) -> bool:
        """True si ese error de ese PC ya se avisó hace menos de 1 hora (aunque la corrida se haya reiniciado). Si no, lo anota como avisado ahora."""
        ahora = self.ahora()
        k = (pc.nombre, _clave_error_estable(e))
        t = self._err_av_hora.get(k)
        if t is not None and ahora - t < ERROR_REPETIDO_S:
            return True
        self._err_av_hora[k] = ahora
        if len(self._err_av_hora) > 2000:                       # limpieza: se olvidan los de más de 1 hora
            self._err_av_hora = {kk: tt for kk, tt in self._err_av_hora.items() if ahora - tt < ERROR_REPETIDO_S}
        return False

    def _tope_avisos(self, pc, prefijo) -> bool:
        """¿Puede este PC mandar otro aviso de error/advertencia ahora? Máximo TOPE_AVISOS_PC en VENTANA_AVISOS_S; al pasarse manda UN mensaje
        («hay muchos avisos repetidos») y calla esos avisos de ese PC por SILENCIO_AVISOS_S. No pierde nada: todo sigue en /errores y /log."""
        ahora = self.ahora()
        d = self._avs_pc.setdefault(pc.nombre, {"t": [], "hasta": 0.0})
        if ahora < d["hasta"]:
            return False
        d["t"] = [t for t in d["t"] if ahora - t <= VENTANA_AVISOS_S]
        if len(d["t"]) >= TOPE_AVISOS_PC:
            d["hasta"], d["t"] = ahora + SILENCIO_AVISOS_S, []
            self.notificar(prefijo + f"🔇 Hay muchos avisos repetidos de este PC; los dejo en silencio por {SILENCIO_AVISOS_S // 60} minutos para no llenarte el chat. "
                           "No se pierde nada: pregunta «errores de " + _codigo_pc(pc.nombre) + "» o pide su /log. Si el problema sigue, revisa ese PC (/pantalla).",
                           botones=self._teclado_silenciar(pc))
            return False
        d["t"].append(ahora)
        return True

    def _avisar_una_vez(self, clave, texto, cada_s=3600):
        """Avisos de ID repetido: el mismo PC reintenta cada pocos segundos, no se manda el mismo aviso más de una vez por hora."""
        ahora = self.ahora()
        if ahora - self._avisados_id.get(clave, -1e9) < cada_s:
            return
        self._avisados_id[clave] = ahora
        if self.chats():
            self.notificar(texto)

    def resolver_pc(self, nombre, version, huella="", huella2=""):
        """Desde el Armador 3.1 el ID de un PC es único. Devuelve (nombre_a_usar, bloqueado_por):
          · nombre ya registrado, ID libre o Armador viejo → (nombre, None), como siempre;
          · ID usado por otro nombre pero es el MISMO equipo (misma huella) → (nombre_registrado, None): se conserva el nombre guardado;
          · ID usado por otro nombre y otro equipo (o sin huella que lo pruebe) → (nombre, nombre_registrado): se rechaza."""
        with self.lock:
            nuevo = self.alias.get(nombre)
        if nuevo:                                                  # /renombrar: el PC sigue mandando el nombre viejo y aquí se usa el nuevo
            return nuevo, None
        if _version_tupla(version) < MIN_VERSION_ID_UNICO:
            return nombre, None
        propio = self.id_propio(nombre, huella2) if _version_tupla(version) >= MIN_VERSION_ID_FIJO else None
        if propio:                                                 # este equipo ya tiene su ID y no puede reportar con otro
            self._avisar_una_vez(("fijo", nombre), f"⛔ Rechacé a «{nombre}»: ese equipo ya está registrado como «{propio}» y el ID no se puede cambiar "
                                                   f"({id_texto(propio)}). Si de verdad le toca otro ID: /olvidar {propio}, bórralo en la base y que lo escriban de nuevo.")
            return nombre, "ID:" + propio
        with self.lock:
            if nombre in self.registrados:
                return nombre, None
        otro = self.nombre_con_mismo_id(nombre)
        if not otro:
            return nombre, None
        if huella and self.huellas.get(otro) == huella:
            self._avisar_una_vez(("mismo", nombre), f"ℹ️ Un PC se conectó como «{nombre}», pero es el mismo equipo que «{_nombre_corto(otro)}»: sigo mostrándolo como «{_nombre_corto(otro)}». "
                                                    f"Para que no vuelva a avisar, en ese PC abre el Armador → Telegram, escribe «{otro}» como nombre y pulsa Conectar.", cada_s=86400)
            return otro, None
        self._avisar_una_vez(("bloq", nombre), f"⛔ Rechacé a «{nombre}»: su ID ({id_texto(nombre)}) ya está registrado como «{otro}» y no es el mismo equipo. "
                                               "Si es otro PC, revisa su número; si es el mismo, que en el Armador elija «Sí, soy yo».")
        return nombre, otro

    def id_propio(self, nombre, huella2):
        """Si el equipo con esa huella fina ya está registrado con OTRO ID distinto del de `nombre`, devuelve el nombre con que está registrado."""
        if not huella2:
            return None
        with self.lock:
            for n, h in self.huellas2.items():
                if h == huella2 and n in self.registrados and id_de_pc(n) != id_de_pc(nombre):
                    return n
        return None

    def mismo_equipo(self, registrado, huella) -> bool:
        return bool(huella and registrado and self.huellas.get(registrado) == huella)

    def nombre_con_mismo_id(self, nombre):
        """Nombre ya registrado con el mismo ID que `nombre` pero escrito distinto (el último que reportó), o None.
        Si `nombre` ya está registrado tal cual, no hay conflicto."""
        with self.lock:
            conocidos = dict(self.registrados)
            for n, p in self.pcs.items():
                conocidos[n] = max(conocidos.get(n, 0.0), p.last_seen or 0.0)
        if nombre in conocidos and nombre in self.registrados:
            return None
        mi, mejor, t_mejor = id_de_pc(nombre), None, -1.0
        for n, t in conocidos.items():
            if n != nombre and id_de_pc(n) == mi and t >= t_mejor:
                mejor, t_mejor = n, t
        return mejor

    def recibir_foto_parada(self, nombre, archivo_b64, nombre_archivo="pantalla.jpg", motivo="", por_error=False) -> dict:
        """Armador 3.17.3: foto de la pantalla de un PC tomada justo cuando el robot se detuvo (por un error o porque lo paró una persona).
        Se reenvía a los chats vinculados con el motivo; NO se guarda en ningún lado. Respeta los avisos apagados, el PC silenciado y el
        horario de silencio (solo las paradas por error pasan de noche). Una por minuto como máximo por PC."""
        with self.lock:
            pc = self.pcs.get(nombre)
        if pc is None:
            return {"ok": False, "error": "PC desconocido"}
        try:
            raw = base64.b64decode(archivo_b64, validate=True)
        except Exception:
            raw = b""
        if not raw.startswith(b"\xff\xd8\xff") or len(raw) > 2_000_000:
            return {"ok": False, "error": "foto dañada"}
        if not self.avisos_activos or not self.chats() or pc.silenciado:
            return {"ok": True, "enviada": False}
        if not por_error and self._en_silencio():
            return {"ok": True, "enviada": False}
        ahora = self.ahora()
        with self.lock:
            if ahora - self._foto_par_t.get(nombre, 0.0) < 60:
                return {"ok": True, "enviada": False}
            self._foto_par_t[nombre] = ahora
        hora = _local(ahora).strftime("%H:%M:%S")
        mot = _limpiar_rutas(_txt(motivo, 200)) or ("se detuvo por un error" if por_error else "lo detuvo una persona")
        pie = f"🖼 Pantalla de «{_nombre_corto(nombre)}» al detenerse, a las {hora}\nMotivo: {mot}"[:900]
        for chat in self.chats():
            self._enviar_foto(chat, _txt(nombre_archivo, 80) or "pantalla.jpg", raw, pie)
        return {"ok": True, "enviada": True}

    def recibir_resultado(self, nombre, cmd_id, ok, datos, archivo_b64=None, nombre_archivo="reporte.xlsx") -> dict:
        with self.lock:
            pc = self.pcs.get(nombre)
            c = pc.enviados.pop(cmd_id, None) if pc else None
        if not c:
            return {"ok": False, "error": "orden desconocida o vencida"}
        chats = [c["chat"]] if c.get("chat") is not None else self.chats()
        datos = datos if isinstance(datos, dict) else {}
        tipo = c["tipo"]
        if tipo == "excel":
            if ok and archivo_b64:
                try:
                    raw = base64.b64decode(archivo_b64, validate=True)
                except Exception:
                    raw = b""
                if c.get("chat") is None and self._en_silencio():          # el Excel automático del final también espera al fin del silencio
                    with self.lock:
                        self.ret_docs.append((_txt(nombre_archivo, 80) or "reporte.xlsx", raw, f"📎 Reporte de «{nombre}»"))
                        self.ret_docs = self.ret_docs[-MAX_DOCS_RETENIDOS:]
                else:
                    for chat in chats:
                        self._enviar_doc(chat, _txt(nombre_archivo, 80) or "reporte.xlsx", raw, f"📎 Reporte de «{nombre}»")
            else:
                for chat in chats:
                    self._enviar(chat, f"🖥️ {nombre}: {_txt(datos.get('mensaje'), 200) or 'todavía no hay resultados para el Excel.'}")
        elif tipo == "archivos_caso":
            caso = _txt(c["args"].get("caso"), 12)
            if ok and datos.get("pdfs") is not None:
                pdfs = [_txt(p, 90) for p in datos.get("pdfs", [])][:40]
                txt = (f"📁 Caso {caso} en el disco de «{nombre}»: {len(pdfs)} PDF" + (": " + ", ".join(pdfs[:10]) + (" …" if len(pdfs) > 10 else "") if pdfs else "")
                       + (f" · {len(datos.get('jsons', []))} JSON" if datos.get("jsons") else ""))
            else:
                txt = f"📁 Caso {caso}: no encontré su carpeta en el disco de «{nombre}»."
            for chat in chats:
                self._enviar(chat, txt)
        elif tipo == "pantalla":
            desconocida = "desconocida" in _txt(datos.get("mensaje"), 80)
            if ok and archivo_b64:
                try:
                    raw = base64.b64decode(archivo_b64, validate=True)
                except Exception:
                    raw = b""
                hora = _local(self.ahora()).strftime("%H:%M:%S")
                for chat in chats:
                    if raw:
                        self._enviar_foto(chat, _txt(nombre_archivo, 80) or "pantalla.jpg", raw, f"🖼 Pantalla de «{_nombre_corto(nombre)}» a las {hora}")
                    else:
                        self._enviar(chat, f"🖥️ {nombre}: la foto llegó dañada. Pídela otra vez con /pantalla.")
            else:
                for chat in chats:
                    self._enviar(chat, self._texto_version_vieja(nombre) if desconocida else f"🖥️ {nombre}: {_txt(datos.get('mensaje'), 200) or 'no pude tomar la foto.'}")
        elif tipo == "plantilla":
            desconocida = "desconocida" in _txt(datos.get("mensaje"), 80)
            if ok and archivo_b64:
                try:
                    raw = base64.b64decode(archivo_b64, validate=True)
                except Exception:
                    raw = b""
                nd, pe, cf = _ent(datos.get("no_descargados")), _ent(datos.get("pendientes")), _ent(datos.get("con_faltantes"))
                pie = (f"📋 Casos para volver a cargar de «{_nombre_corto(nombre)}»: ❌ {nd} no descargado{'s' if nd != 1 else ''} · ⏳ {pe} pendiente{'s' if pe != 1 else ''}"
                       + (f"\n(Hoja aparte «Con faltantes»: {cf} caso{"s" if cf != 1 else ""} descargado{"s" if cf != 1 else ""} al que{"s" if cf != 1 else ""} le{"s" if cf != 1 else ""} faltan soportes; no está{"n" if cf != 1 else ""} en la plantilla.)" if cf else "")
                       + "\nCárgalo en el Armador con «Elegir Excel»: la primera hoja es la plantilla.")
                for chat in chats:
                    if raw:
                        self._enviar_doc(chat, _txt(nombre_archivo, 80) or "casos_para_volver_a_cargar.xlsx", raw, pie[:1000])
                    else:
                        self._enviar(chat, f"🖥️ {nombre}: el Excel llegó dañado. Pídelo otra vez con /pendientes.")
            elif desconocida:                                      # Armador anterior a 3.12: la central lo arma con lo último que reportó (solo números de caso)
                pc = self.pcs.get(nombre)
                for chat in chats:
                    texto = (self._plantilla_central(chat, pc, aviso="Ese PC tiene una versión anterior del Armador, así que armé el Excel solo con los números de caso.")
                             if pc else f"🖥️ {nombre}: ya no está en la lista.")
                    if texto:
                        self._enviar(chat, texto)
            else:
                for chat in chats:
                    self._enviar(chat, f"🖥️ {_nombre_corto(nombre)}: {_txt(datos.get('mensaje'), 200) or 'no hay casos que volver a cargar.'}")
        elif tipo in ("reanudar", "reiniciar"):
            desconocida = "desconocida" in _txt(datos.get("mensaje"), 80)
            for chat in chats:
                if ok:
                    self._enviar(chat, f"{'▶️' if tipo == 'reanudar' else '🔄'} «{_nombre_corto(nombre)}»: {_txt(datos.get('mensaje'), 200)}\n"
                                       "Mira cómo va con /estado (avisa cuando arranque).")
                elif desconocida:
                    self._enviar(chat, self._texto_version_vieja(nombre))
                else:
                    self._enviar(chat, f"⚠️ «{_nombre_corto(nombre)}» no pudo: {_txt(datos.get('mensaje'), 200) or 'no se pudo ejecutar la orden.'}\n"
                                       "Si hace falta, mira su pantalla con /pantalla.")
        elif tipo == "detener":
            for chat in chats:
                self._enviar(chat, f"🛑 «{nombre}» recibió la orden de detener. El caso en curso se corta y el progreso queda guardado para reanudar." if ok
                             else f"No pude detener «{nombre}»: {_txt(datos.get('mensaje'), 150)}")
        return {"ok": True}

    def _encolar(self, nombre, tipo, chat, args=None):
        with self.lock:
            pc = self.pcs[nombre]
            pc.cmds.append({"id": secrets.token_hex(4), "tipo": tipo, "args": args or {}, "chat": chat, "t": self.ahora()})

    # ── mensajes de Telegram ──────────────────────────────────
    @staticmethod
    def _comando(texto):
        m = re.match(r"^/(\w+)(?:@\w+)?\s*(.*)$", texto.strip(), re.S)
        return (m.group(1).lower(), m.group(2).strip()) if m else (None, "")

    def _procesar_update(self, upd):
        if upd.get("callback_query"):
            self._procesar_boton(upd["callback_query"])
            return
        msg = upd.get("message") or {}
        chat = (msg.get("chat") or {}).get("id")
        texto = (msg.get("text") or "").strip()
        if chat is None or not texto:
            return
        if chat not in self.chats():
            self._no_autorizado(chat, texto)
            return
        self._teclado_resp = None
        r = self.responder(chat, texto)
        if r:
            teclado, self._teclado_resp = self._teclado_resp, None
            self._enviar(chat, r, teclado)

    def _procesar_boton(self, cb):
        """Alguien pulsó un botón del bot (hoy: «Sí, borrar» / «Cancelar» de /borrar)."""
        cid = cb.get("id")
        mensaje = cb.get("message") or {}
        chat, msg_id = (mensaje.get("chat") or {}).get("id"), mensaje.get("message_id")
        def contestar(txt=""):
            try:
                self.api.responder_boton(cid, txt)
            except Exception:
                pass
        if chat is None or chat not in self.chats():
            contestar("No autorizado")
            return
        datos = str(cb.get("data") or "")
        ma = re.fullmatch(r"avs:(on|off)", datos)
        if ma:                                                     # 🔔 / 🔕 todos los avisos
            self.avisos_activos = ma.group(1) == "on"
            self._sucio = True
            contestar("Avisos activados" if self.avisos_activos else "Avisos silenciados")
            texto, kb = self._avisos_menu()
            self._enviar(chat, ("🔔 Avisos automáticos activados." if self.avisos_activos else "🔕 Avisos automáticos silenciados (sigo respondiendo tus preguntas).") + "\n\n" + texto, kb)
            return
        mm = re.fullmatch(r"mn:([a-z]{2,12})", datos)
        if mm:                                                     # 📖 tema del manual
            self._boton_manual(chat, mm.group(1), contestar)
            return
        ml = re.fullmatch(r"lp:(t|h|a|s|m|d):([0-9a-f]{6}|todos)", datos)
        if ml:                                                     # 📄 periodo elegido del registro
            self._boton_log(chat, ml.group(1), ml.group(2), contestar)
            return
        mp = re.fullmatch(r"pc:(d|x|s|y|n|xa|b|m|pe|rz|rr|pt|ry|rn|rs|nk|nc|sl|av|lg|ka|kt):([0-9a-f]{6}|todos)", datos)
        if mp:
            self._boton_pc(chat, msg_id, mp.group(1), mp.group(2), contestar)
            return
        m = re.fullmatch(r"borrar:(si|no):([0-9a-f]{6})", datos)
        if not m:
            contestar()
            return
        try:
            self.api.quitar_botones(chat, msg_id)                  # que no se pueda pulsar dos veces
        except Exception:
            pass
        accion, token = m.groups()
        contestar("Listo" if accion == "si" else "Cancelado")
        self._enviar(chat, self._resolver_borrado(chat, token, accion == "si"))

    def _boton_pc(self, chat, msg_id, accion, ident, contestar):
        """Botones de /estado: detalle, Excel, detener (con confirmación) y Excel de todos."""
        if accion == "xa":
            contestar("Armando el Excel…")
            self._enviar(chat, self._r_excel_todos(chat))
            return
        if accion == "kt":                                         # 🔔 Volver a avisar de TODOS los PC silenciados (desde /infopcregistrados)
            with self.lock:
                n = 0
                for p in self.pcs.values():
                    if p.silenciado:
                        p.silenciado = False
                        n += 1
                self._sucio = True
            contestar("Listo")
            texto = self._cmd_registrados()
            self._enviar(chat, (f"🔔 Listo: vuelvo a avisarte de {n} PC." if n else "🔔 Ya estaban todos con avisos.") + "\n\n" + texto, self._teclado_resp)
            return
        if accion == "lg" and ident == "todos":                   # 👥 Todos, desde el menú de /log
            contestar()
            texto, kb = self._log_periodos(None)
            self._enviar(chat, texto, kb)
            return
        if accion == "pe" and ident == "todos":                   # 👥 Todos, desde el menú de /pendientes
            contestar("Armando los casos pendientes…")
            self._enviar(chat, self._cmd_pendientes(chat, "todos"))
            return
        if accion in ("nk", "nc"):                                 # ✅ / ❌ del cambio de nombre
            try:
                self.api.quitar_botones(chat, msg_id)
            except Exception:
                pass
            pend = self._pend_nombre.get(chat)
            if accion == "nc":
                self._pend_nombre.pop(chat, None)
                contestar("Cancelado")
                self._enviar(chat, "👍 Listo, no cambio el nombre.")
            elif pend and pend.get("fase") == "confirmar" and self.ahora() - pend["t"] < 300 and _id_pc(pend["viejo"]) == ident:
                self._pend_nombre.pop(chat, None)
                contestar("Cambiando…")
                self._enviar(chat, self._renombrar_a(pend["viejo"], pend["nuevo"]))
            else:
                self._pend_nombre.pop(chat, None)
                contestar("Venció")
                self._enviar(chat, "⌛ Esa confirmación ya venció. Escribe /renombrar otra vez.")
            return
        pc = next((p for p in self.pcs.values() if _id_pc(p.nombre) == ident), None)
        if accion == "b":                                          # 🗑 Borrar: igual que /borrar NOMBRE (un PC sin reportar pide confirmación)
            contestar("Borrando…" if pc else "Ese PC ya no está")
            if pc:
                self._enviar(chat, self._cmd_borrar(chat, pc.nombre))
            return
        if accion in ("ry", "rn"):                                 # respuesta a «¿retomar / reiniciar?»
            try:
                self.api.quitar_botones(chat, msg_id)
            except Exception:
                pass
            pend = self._pend_reanudar.pop(chat, None)
            if accion == "rn":
                contestar("Cancelado")
                self._enviar(chat, "👍 Listo, no toco ese PC.")
            elif pend and self.ahora() - pend[0] < 120 and _id_pc(pend[1]) == ident:
                contestar("Enviando la orden…")
                self._enviar(chat, self._ejecutar_reanudar(chat, pend[1], pend[2]))
            else:
                contestar("Venció")
                self._enviar(chat, "⌛ Esa confirmación ya venció. Pídelo otra vez.")
            return
        if accion in ("y", "n"):                                   # respuesta a «¿detener?»
            try:
                self.api.quitar_botones(chat, msg_id)
            except Exception:
                pass
            pend = self._pend_detener.pop(chat, None)
            if accion == "n":
                contestar("Cancelado")
                self._enviar(chat, "👍 Listo, no detengo nada.")
            elif pend and self.ahora() - pend[0] < 60:
                contestar("Deteniendo…")
                self._enviar(chat, self._ejecutar_detener(chat, pend[1]))
            else:
                contestar("Venció")
                self._enviar(chat, "⌛ Esa confirmación ya venció. Pulsa 🛑 Detener otra vez.")
            return
        if pc is None:
            contestar("Ese PC ya no está en la lista")
            self._enviar(chat, "Ese PC ya no está en la lista. Escribe /estado para ver los actuales.")
            return
        if accion == "m":                                          # 👁 Mostrar un terminado que estaba oculto
            contestar("Mostrando…")
            with self.lock:
                pc.oculto, pc.mostrar_hasta = False, self.ahora() + 2 * 3600
                self._sucio = True
            self._enviar(chat, f"👁 «{_nombre_corto(pc.nombre)}» vuelve a salir en /estado (se quita solo otra vez en 2 horas).")
        elif accion == "lg":                                       # 📄 de qué días quieres el registro de este PC
            contestar()
            texto, kb = self._log_periodos(pc)
            self._enviar(chat, texto, kb)
        elif accion == "ka":                                       # 🔔/🔕 desde /infopcregistrados: cambia los avisos de ese PC y muestra la lista actualizada
            with self.lock:
                pc.silenciado = not pc.silenciado
                self._sucio = True
            contestar("Silenciado" if pc.silenciado else "Activado")
            cab = (f"🔕 Listo: no te aviso más de «{_nombre_corto(pc.nombre)}»." if pc.silenciado
                   else f"🔔 Listo: vuelvo a avisarte de «{_nombre_corto(pc.nombre)}».")
            texto = self._cmd_registrados()
            self._enviar(chat, cab + "\n\n" + texto, self._teclado_resp)
        elif accion in ("sl", "av"):                               # 🔕 silenciar / 🔔 volver a avisar de UN PC
            with self.lock:
                pc.silenciado = accion == "sl"
                self._sucio = True
            contestar("Silenciado" if pc.silenciado else "Activado")
            texto, kb = self._avisos_menu()
            if pc.silenciado:
                cab = (f"🔕 Listo: no te aviso más de «{_nombre_corto(pc.nombre)}» (errores, sin avance, caídas ni su resumen final). "
                       "Los demás PC siguen avisando. Para volver a recibir los suyos, toca «🔔 Volver a avisar» abajo.")
            else:
                cab = f"🔔 Listo: vuelvo a avisarte de «{_nombre_corto(pc.nombre)}»."
            self._enviar(chat, cab + "\n\n" + texto, kb)
        elif accion in ("rz", "rr"):
            contestar()
            self._teclado_resp = None
            self._enviar(chat, self._cmd_reanudar(chat, pc.nombre, "reanudar" if accion == "rz" else "reiniciar"), self._teclado_resp)
            self._teclado_resp = None
        elif accion == "rs":
            contestar()
            self._enviar(chat, self._iniciar_renombre(chat, pc))
        elif accion == "pt":
            contestar("Pidiendo la foto…")
            self._enviar(chat, self._cmd_pantalla(chat, pc.nombre))
        elif accion == "pe":
            contestar("Armando los casos pendientes…")
            self._enviar(chat, self._cmd_pendientes(chat, pc.nombre))
        elif accion == "d":
            contestar()
            self._teclado_resp = None
            self._enviar(chat, self._estado_uno(pc.nombre), self._teclado_resp)
            self._teclado_resp = None
        elif accion == "x":
            contestar("Pidiendo el Excel…")
            self._enviar(chat, self._r_excel(chat, [pc]))
        elif accion == "s":
            contestar()
            txt = self._r_detener(chat, [pc], True)
            if chat in self._pend_detener:
                self._enviar(chat, txt, [[{"text": "✅ Sí, detener", "callback_data": f"pc:y:{ident}"},
                                          {"text": "❌ Cancelar", "callback_data": f"pc:n:{ident}"}]])
            else:
                self._enviar(chat, txt)

    def _no_autorizado(self, chat, texto):
        cmd, arg = self._comando(texto)
        ahora = self.ahora()
        if cmd in ("vincular", "start") and arg:
            hist = [t for t in self._intentos.get(chat, []) if ahora - t < 600]
            if len(hist) >= 5:                                   # anti fuerza bruta: 5 intentos / 10 min
                if ahora - self._aviso_bloqueo.get(chat, 0) > 600:
                    self._aviso_bloqueo[chat] = ahora
                    self._enviar(chat, "⛔ Demasiados intentos. Espera unos minutos y vuelve a probar.")
                return
            codigo = str(self.cfg.get("codigo_vinculacion") or "")
            if codigo and hmac.compare_digest(arg.strip(), codigo):
                with self.lock:
                    self.chats_dato.add(chat)
                    self._sucio = True
                self._guardar(forzar=True)
                self._enviar(chat, "✅ Chat vinculado. Ya recibes los avisos de todos los PC y puedes preguntarme lo que quieras.\n"
                                   + (f"(Quedó guardado: no se pierde al actualizar el bot.)\n\n" if self._persistente() else
                                    f"(Tu chat id es {chat}. Como no tengo base de datos ni Volume, agrégalo a la variable CHATS_AUTORIZADOS para que no se pierda al reiniciar.)\n\n") + self._r_ayuda())
                self.log("Chat vinculado.", "info")
                return
            self._intentos[chat] = hist + [ahora]
            self._enviar(chat, "❌ Código incorrecto." if codigo else "La vinculación no está habilitada en la central (falta CODIGO_VINCULACION).")
            return
        if ahora - self._aviso_privado.get(chat, 0) > 600:
            self._aviso_privado[chat] = ahora
            self._enviar(chat, "🔒 Este bot es privado. Para vincular este chat escribe /vincular CÓDIGO (te lo da el administrador).")

    # ── intérprete ────────────────────────────────────────────
    def _snap_de(self, pc):
        return pc.snap if pc.snap is not None else snap_vacia()

    def _orden_pcs(self, pcs):
        return sorted(pcs, key=lambda p: _clave_natural(p.nombre))

    def _pcs_mencionados(self, n):
        pcs = list(self.pcs.values())
        def esta(txt):
            return re.search(r"(?<![a-z0-9])" + re.escape(txt) + r"(?![a-z0-9])", n)
        exactos = [p for p in pcs if esta(_norm(p.nombre))]
        if exactos:
            return exactos
        cands = []
        for p in pcs:
            toks = [t for t in re.findall(r"[a-z0-9]+", _norm(p.nombre)) if len(t) >= 3 and not t.isdigit()]
            if any(esta(t) for t in toks):
                cands.append(p)
        return cands

    def _objetivos(self, n):
        """(PC a los que se refiere la pregunta, ¿lo dijo explícitamente?)."""
        m = self._pcs_mencionados(n)
        if m:
            return self._orden_pcs(m), True
        todos = bool(re.search(r"\b(todos|todas|ambos|ambas|cada (pc|equipo|uno))\b", n))
        return self._orden_pcs(self.pcs.values()), todos

    def responder(self, chat, texto) -> str:
        t = (texto or "").strip()
        if not t:
            return ""
        pn = self._pend_nombre.get(chat)
        if pn:                                                      # ¿está escribiendo el nombre nuevo de un PC (o confirmándolo)?
            if t.startswith("/") or self.ahora() - pn["t"] >= 300:
                self._pend_nombre.pop(chat, None)
            else:
                return self._seguir_renombre(chat, pn, t)
        if chat in self._pend_detener:                              # ¿confirma detener?
            desde, nombres = self._pend_detener.pop(chat)
            n = _norm(t)
            if self.ahora() - desde < 60:
                if n in ("si", "confirmo", "dale", "ok", "yes", "claro", "hazlo", "si detener", "si deten", "si para", "si por favor", "si detenlo", "si detenlos"):
                    return self._ejecutar_detener(chat, nombres)
                if n in ("no", "cancelar", "cancela", "no gracias", "mejor no"):
                    return "👍 Listo, no detengo nada."
        tok = self._ult_borrar.get(chat)
        if tok and tok in self._pend_borrar and not t.startswith("/"):    # ¿confirma /borrar escribiendo SÍ o NO?
            nn = _norm(t)
            if nn in _SI or nn in _NO:
                return self._resolver_borrado(chat, tok, nn in _SI)
        if t.startswith("/"):
            cmd, arg = self._comando(t)
            return self._por_comando(chat, cmd, arg)
        n = _norm(t)
        if n in ("manual", "ver manual", "el manual", "manual de usuario", "manual del bot", "instrucciones", "guia", "guia de uso", "como se usa", "como funciona el bot"):
            return self._cmd_manual(chat, "")
        r = self._ajustes_por_texto(n)
        if r:
            return r
        return self._por_texto(chat, t, n)

    def _por_comando(self, chat, cmd, arg):
        n_arg = _norm(arg)
        if cmd in ("start", "ayuda", "help", "menu"):
            return self._r_ayuda()
        if cmd in ("manual", "guia", "instrucciones", "manualdeusuario"):
            return self._cmd_manual(chat, arg)
        if cmd == "vincular":
            return "Este chat ya está vinculado ✅"
        if cmd in ("vinculados", "chats"):
            return self._r_vinculados()
        if cmd == "desvincular":
            with self.lock:
                self.chats_dato.discard(chat); self._sucio = True
            self._guardar(forzar=True)
            return "🔓 Chat desvinculado. Ya no recibirás avisos." + ("" if chat not in self.chats_env else " (Sigue autorizado por la variable CHATS_AUTORIZADOS de Railway.)")
        if cmd == "olvidar":
            return self._cmd_olvidar(arg, n_arg)
        if cmd == "caso":
            c = numeros_caso(arg)
            return self._r_casos(chat, c) if c else "Escribe el número: /caso 499330"
        if cmd == "ia":
            return self._ia(chat, arg) or "No hay clave de IA configurada en la central (variable ANTHROPIC_API_KEY)."
        if cmd in ("estado", "status", "resumen"):
            return self._estado_uno(arg) if arg.strip() else self._estado_todos()
        if cmd == "excel" and re.fullmatch(r"(todos|todas|todo|juntos|junto|unico|unir|uno)", n_arg.strip()):
            return self._r_excel_todos(chat)
        if cmd == "silencio":
            return self._cmd_silencio(arg)
        if cmd in ("version", "versiones", "actualizacion", "actualizaciones"):
            return self._r_version()
        if cmd in ("borrar", "eliminar", "quitar"):
            return self._cmd_borrar(chat, arg)
        if cmd in ("renombrar", "nombre"):
            return self._cmd_renombrar(arg, chat)
        if cmd in ("cantidad", "consulta", "descargas", "porusuario", "usuarios", "cantidades"):
            return self._cmd_cantidad(arg)
        if cmd in ("log", "logs", "registro", "bitacora"):
            return self._cmd_log(chat, arg)
        if cmd in ("terminados", "finalizados", "listos", "terminado"):
            return self._cmd_terminados()
        if cmd in ("infopcregistrados", "infopcsregistrados", "pcregistrados", "pcsregistrados", "registrados", "infopc", "infopcs"):
            return self._cmd_registrados()
        if cmd in ("pendientes", "pendiente", "reintentar", "fallidos"):
            return self._cmd_pendientes(chat, arg)
        if cmd in ("quedan", "faltan", "listapendientes"):                 # la lista de números en el chat que antes daba /pendientes
            targets, explicit = self._objetivos(n_arg)
            return self._intencion(chat, "pendientes", targets, explicit)
        if cmd in ("reanudar", "retomar", "continuar"):
            return self._cmd_reanudar(chat, arg, "reanudar")
        if cmd in ("reiniciar", "reinicia"):
            return self._cmd_reanudar(chat, arg, "reiniciar")
        if cmd in ("pantalla", "foto", "captura"):
            return self._cmd_pantalla(chat, arg)
        if cmd == "avisos":
            a = arg.lower().strip()
            if a.isdigit() and a != "0":                          # /avisos 20 → tope de avisos de «sin reportar» por PC
                v = int(a)
                if v < 2:
                    return "El mínimo es 2 avisos (el primero y el último). Usa /avisos 2 o más."
                self.cfg["max_avisos_off"] = min(v, 99); self._sucio = True
                nota = "" if self._persistente() else " (Sin Volume en Railway, si me reinicio vuelvo al valor de la variable MAX_AVISOS.)"
                return (f"👌 Listo: de cada PC sin reportar con una corrida sin terminar mandaré hasta {min(v, 99)} avisos y luego un ÚLTIMO AVISO. Vale para «sin reportar», «sin avance» y «mismo caso»." + nota)
            if a in ("on", "si", "sí", "activar"):
                self.avisos_activos = True; self._sucio = True
                texto, self._teclado_resp = self._avisos_menu()
                return "🔔 Avisos automáticos activados.\n\n" + texto
            if a in ("off", "no", "silenciar", "0"):
                self.avisos_activos = False; self._sucio = True
                texto, self._teclado_resp = self._avisos_menu()
                return "🔕 Avisos automáticos silenciados (sigo respondiendo tus preguntas).\n\n" + texto
            texto, self._teclado_resp = self._avisos_menu()
            return texto
        mapa = {"estado": "estado", "status": "estado", "resumen": "estado", "actual": "actual", "eta": "eta", "tiempo": "eta",
                "errores": "errores", "exitosos": "exitosos", "faltantes": "faltantes", "advertencias": "advertencias",
                "pendientes": "pendientes", "excel": "excel", "detener": "detener", "log": "log", "ruta": "ruta",
                "transcurrido": "transcurrido", "pcs": "pcs", "equipos": "pcs"}
        if cmd in mapa:
            targets, explicit = self._objetivos(n_arg)
            return self._intencion(chat, mapa[cmd], targets, explicit)
        return "No conozco ese comando. " + self._r_ayuda()

    def _por_texto(self, chat, t, n):
        casos = numeros_caso(t)
        targets, explicit = self._objetivos(n)
        punt_d = puntuar(n)
        if explicit and re.match(r"^(para|parar|deten|detener|detenga|detenlo|frena|frenar|cancela|cancelar|stop)\b(?! (que|cuando|donde|como|cuanto|quien|cual)\b)", n):
            punt_d["detener"] = max(punt_d.get("detener", 0), 6)        # «para valle 1», «detén todos»…
        punt = sorted(punt_d.items(), key=lambda x: -x[1])
        faq_id, faq_s, faq_txt = mejor_faq(n)
        elegidas = [(k, v) for k, v in punt if v >= 3]
        if casos:
            elegidas = [(k, v) for k, v in elegidas if k not in ("errores", "exitosos", "faltantes", "advertencias", "pendientes", "actual", "log", "saludo", "gracias", "ayuda", "pcs")]
        if elegidas and faq_id and faq_s > elegidas[0][1]:
            elegidas = []
        elegidas = elegidas[:2]
        if len(elegidas) == 2 and elegidas[1][1] < elegidas[0][1] * 0.6:
            elegidas = elegidas[:1]
        partes = []
        if casos:
            partes.append(self._r_casos(chat, casos[:5]))
        for k, _ in elegidas:
            partes.append(self._intencion(chat, k, targets, explicit))
        if not partes and faq_id and faq_s >= 2:
            partes.append("ℹ️ " + faq_txt)
        if not partes:
            ia = self._ia(chat, t)
            if ia:
                return ia
            return self._r_no_entendi()
        return "\n\n".join(p for p in partes if p)

    def _ajustes_por_texto(self, n):
        if re.search(r"(silencia|silenciar|desactiva|desactivar|apaga|quita|no (me )?(mandes|envies|avises|molestes))\b.*(aviso|notificacion|mensaje)", n):
            self.avisos_activos = False; self._sucio = True
            return "🔕 Listo, silencié los avisos automáticos. Sigo respondiendo tus preguntas. (Para reactivarlos: «activa los avisos»)"
        if re.search(r"(activa|activar|prende|enciende|reactiva|vuelve a mandar)\b.*(aviso|notificacion)", n):
            self.avisos_activos = True; self._sucio = True
            return "🔔 Avisos automáticos activados."
        m = re.search(r"(avisa|avisame|notifica|notificame|reporta|reportame|mandame|dime).*cada (\d{1,4}) casos?", n)
        if m and int(m.group(2)) > 0:
            self.cfg["avisar_cada_casos"] = int(m.group(2)); self._sucio = True
            return f"👌 Listo: te aviso el avance de cada PC cada {m.group(2)} casos."
        m = re.search(r"(resumen|latido|sigo vivo|vivo).*cada (\d{1,4}) min", n)
        if m and int(m.group(2)) > 0:
            self.cfg["latido_minutos"] = int(m.group(2)); self._sucio = True
            return f"👌 Listo: resumen de los PC en marcha cada {m.group(2)} minutos."
        m = re.search(r"(alerta|avisa|avisame).*(sin avance|se (trabe|pegue|quede)).*?(\d{1,3}) min", n)
        if m and int(m.group(4)) > 0:
            self.cfg["alerta_sin_avance_minutos"] = int(m.group(4)); self._sucio = True
            return f"👌 Listo: te alerto si un PC pasa {m.group(4)} minutos sin avance."
        return ""

    # ── respuestas ────────────────────────────────────────────
    # ── /estado (todos y uno) y /borrar ───────────────────────
    def _visibles(self):
        return [p for p in self._orden_pcs(self.pcs.values()) if not p.oculto]

    def _inicio_pc(self, pc):
        return (pc.snap or {}).get("inicio_ts") or pc.inicio_visto

    def _eta_pc(self, pc):
        """Segundos que faltan, con el ritmo del PC (promedio de sus últimos casos; si no hay, el ritmo desde que empezó)."""
        s = pc.snap
        if not s or not s["running"]:
            return None
        n = self.f._num(s)
        if n["eta"] is not None:
            return n["eta"]
        ini = self._inicio_pc(pc)
        if ini and n["procesados"] > 0 and n["restantes"] > 0:
            return (self.ahora() - ini) / n["procesados"] * n["restantes"]
        return None

    def _bloque_pc(self, pc, est):
        s = self._snap_de(pc)
        n = self.f._num(s)
        sin = (self.ahora() - pc.last_seen) if pc.last_seen is not None else None
        completo = est in ("terminado", "sin_confirmar")
        hechos = s["total"] if completo else n["procesados"]
        pct = 100 if completo else n["pct"]
        tope = max(2, int(self.cfg.get("max_avisos_off") or MAX_AVISOS_DEFECTO))
        L = [f"▸ {_nombre_corto(pc.nombre)}"]
        if est == "reposo":
            if pc.offline:
                L.append("  💤 sin corrida · 🔌 apagado o cerrado" + (f" (último reporte hace {_fmt_hm(sin)})" if sin is not None else ""))
                L.append(f"  🗑 /borrar {_codigo_pc(pc.nombre)}")
            else:
                L.append("  💤 sin corrida" + (f" · reportó hace {_fmt_hm(sin)}" if sin is not None else ""))
            return L
        L.append(f"  {_barra(pct)} {pct:>3} %  ·  {hechos}/{s['total']}")
        conteo = f"✅{n['ok']}  ❌{n['err']}"
        if est == "marcha":
            L.append(f"  {conteo}" + (f"  ·  reportó hace {_fmt_hm(sin)}" if sin is not None else ""))
            if _txt_ips(s.get("ips_actual")):
                L.append(f"  🏥 {_txt_ips(s['ips_actual'])}")
            eta = self._eta_pc(pc)
            if eta is not None:
                L.append(f"  ⏳ Termina en ~{_fmt_hm(eta)}")
        elif est == "terminado":
            L.append(f"  {conteo}  ·  " + (f"duró {_fmt_hm(n['transcurrido'])}" if n["transcurrido"] is not None else "terminó"))
        elif est == "sin_confirmar":
            L.append(f"  {conteo}  ·  último reporte hace {_fmt_hm(sin)}")
        elif est == "detenido":
            L.append(f"  {conteo}  ·  se detuvo en el caso {s.get('caso_actual') or '?'}")
        else:                                                      # sin reportar
            L.append("  " + (f"hace {_fmt_hm(sin)} sin reportar" if sin is not None else "sin datos") + f"  ·  avisos: {pc.n_avisos_off} de {tope}")
        if est in ("terminado", "sin_confirmar", "detenido", "sin_reportar"):
            L.append(f"  🗑 /borrar {_codigo_pc(pc.nombre)}")
        return L

    def _estado_todos(self, targets=None):
        pcs = [p for p in (targets if targets is not None else self._visibles()) if not p.oculto]
        if not pcs:
            return self._r_pcs()
        pcs = self._orden_pcs(pcs)
        grupos = {g[0]: [] for g in GRUPOS}
        for p in pcs:
            grupos[self._estado_pc(p)].append(p)
        hora = _local(self.ahora()).strftime("%H:%M")
        cuentas = []
        for k, icono, _t, sing, plural in GRUPOS:
            c = len(grupos[k])
            if c:
                cuentas.append(f"{icono} {c} {sing if c == 1 else plural}")
        cabecera = f"📊 Estado · {hora}\n{len(pcs)} PC · " + " · ".join(cuentas)
        dup = self._aviso_ids_repetidos(pcs)
        if dup:
            cabecera += "\n\n" + dup
        linea, limite = "\n──────────────\n", 3500
        mensajes, actual, solo_resumen = [], cabecera, True
        for k, icono, titulo, _s, _p in GRUPOS:
            if not grupos[k]:
                continue
            bloques = ["\n".join(self._bloque_pc(p, k)) for p in grupos[k]]
            encabezado = f"{icono} {titulo} ({len(bloques)})"
            lim_h = int(self.cfg.get("ocultar_terminados_min", OCULTAR_TERMINADOS_MIN) or 0)
            if k == "terminado" and lim_h > 0:
                encabezado += f" · se quitan solos a las {_fmt_limite(lim_h)} de terminar"
            texto = encabezado + "\n\n" + "\n\n".join(bloques)
            if len(actual) + len(linea) + len(texto) <= limite:
                actual += linea + texto
                solo_resumen = False
                continue
            prefijo = ""
            if solo_resumen:                                       # el resumen nunca va solo: se queda pegado al primer grupo
                prefijo = actual + linea
            else:
                mensajes.append(actual)                            # no cabe: el grupo empieza otro mensaje
            solo_resumen = False
            if len(prefijo) + len(texto) <= limite:
                actual = prefijo + texto
                continue
            trozo = prefijo + encabezado + "\n\n"                 # un grupo enorme se parte por bloques
            for b in bloques:
                if len(trozo) + len(b) > limite and trozo.strip():
                    mensajes.append(trozo.rstrip())
                    trozo = f"{encabezado} (cont.)\n\n"
                trozo += b + "\n\n"
            actual = trozo.rstrip()
        extra = self._linea_version_estado()
        if extra:
            actual += "\n\n" + extra
        self._teclado_resp = self._teclado_estado(pcs)            # botones bajo el último mensaje (los pone _procesar_update)
        mensajes.append(actual)
        return SEP_MSG.join(m for m in mensajes if m.strip())

    @staticmethod
    def _con_resultados(p) -> bool:
        return bool(p.snap and (p.snap["exitosos"] or p.snap["errores"] or p.snap["advertencias"]))

    def _teclado_estado(self, pcs):
        """Una fila de botones por PC: 🔎 detalle · 📎 Excel · 🛑 detener (solo si está en marcha), y al final el Excel de todos."""
        filas = []
        for p in pcs[:12]:
            ident = _id_pc(p.nombre)
            fila = [{"text": "🔎 " + _codigo_pc(p.nombre)[:14], "callback_data": f"pc:d:{ident}"}]
            if self._con_resultados(p) and not p.offline:
                fila.append({"text": "📎 Excel", "callback_data": f"pc:x:{ident}"})
            if self._estado_pc(p) == "marcha":
                fila.append({"text": "🛑 Detener", "callback_data": f"pc:s:{ident}"})
            else:
                fila.append({"text": "🗑 Borrar", "callback_data": f"pc:b:{ident}"})
            filas.append(fila)
        if sum(1 for p in pcs if self._con_resultados(p)) >= 2:
            filas.append([{"text": "📎 Excel de TODOS en uno", "callback_data": "pc:xa:todos"}])
        return filas or None

    def _ids_repetidos(self, pcs=None):
        """Grupos de PC visibles que comparten el mismo ID (SNET018 y SNET018 - PC VICTOR…): casi siempre es el mismo PC con el nombre escrito distinto."""
        grupos = {}
        for p in (pcs if pcs is not None else self._visibles()):
            grupos.setdefault(id_de_pc(p.nombre), []).append(p.nombre)
        return [sorted(v) for v in grupos.values() if len(v) > 1]

    def _aviso_ids_repetidos(self, pcs=None) -> str:
        g = self._ids_repetidos(pcs)
        if not g:
            return ""
        txt = "\n".join("• " + "  ↔  ".join(f"«{n}»" for n in grupo) for grupo in g[:5])
        return ("⚠️ Mismo ID repetido (casi seguro es el mismo PC con el nombre escrito distinto):\n" + txt +
                "\nQuita el que sobra con /olvidar NOMBRE COMPLETO y corrige el nombre en el Armador.")

    def _buscar_pcs(self, arg):
        """PC visibles cuyo nombre o código coincide (una parte basta). Exacto primero."""
        q = _norm(arg)
        if not q:
            return []
        vis = self._visibles()
        exactos = [p for p in vis if q in (_norm(p.nombre), _norm(_codigo_pc(p.nombre)))]
        return exactos or [p for p in vis if q in _norm(p.nombre)]

    def _opciones(self, arg, cands):
        return (f"Hay {len(cands)} PC que coinciden con «{arg}»:\n" + "\n".join(f"• {_nombre_corto(p.nombre)}" for p in cands)
                + f"\nEscribe el nombre completo o el código (ej. {_codigo_pc(cands[0].nombre)}).")

    def _estado_uno(self, arg):
        cands = self._buscar_pcs(arg)
        if not cands:
            return f"No encontré ningún PC que coincida con «{arg}». Escribe /estado para ver todos."
        if len(cands) > 1:
            return self._opciones(arg, cands)
        pc = cands[0]
        est = self._estado_pc(pc)
        if not pc.offline and pc.last_seen is not None and pc.snap is not None:
            self._teclado_resp = self._teclado_acciones(pc)                # ▶️ Reanudar / 🔄 Reiniciar · 🖼 Pantalla · 📋 Casos pendientes
        s = self._snap_de(pc)
        n = self.f._num(s)
        ahora = self.ahora()
        icono, titulo = next((i, t) for k, i, t, _a, _b in GRUPOS if k == est)
        completo = est in ("terminado", "sin_confirmar")
        pct, hechos = (100, s["total"]) if completo else (n["pct"], n["procesados"])
        tope = max(2, int(self.cfg.get("max_avisos_off") or MAX_AVISOS_DEFECTO))
        L = [f"🖥️ {_nombre_corto(pc.nombre)} — {icono} {titulo}"]
        if est != "reposo":
            L += [f"{_barra(pct)} {pct} %  ·  {hechos}/{s['total']}", f"✅{n['ok']}  ❌{n['err']}"]
        ini = self._inicio_pc(pc)
        if ini:
            dt = _local(ini)
            dia = "hoy" if dt.date() == _local(ahora).date() else dt.strftime("%d/%m")
            L.append(f"Inicio: {dia} {dt.strftime('%H:%M')}" + (f"  ·  lleva {_fmt_hm(ahora - ini)}" if est == "marcha" else ""))
        if est == "terminado" and n["transcurrido"] is not None:
            L.append(f"Duración: {_fmt_hm(n['transcurrido'])}")
        if pc.last_seen is not None:
            L.append(f"Último reporte: hace {_fmt_hm(ahora - pc.last_seen)} ({_local(pc.last_seen).strftime('%H:%M')})")
        L.append(f"Avisos enviados: {pc.n_avisos_off} de {tope}")
        if est == "marcha":
            L.append(f"Caso actual: {s.get('caso_actual') or '?'} — {etapa_desde_logs(s['logs'])}")
            if _txt_ips(s.get("ips_actual")):
                L.append(f"🏥 IPS: {_txt_ips(s['ips_actual'])}")
            eta = self._eta_pc(pc)
            if eta is not None:
                L.append(f"⏳ Termina en ~{_fmt_hm(eta)}")
        if est == "sin_confirmar":
            L.append("El programa no mandó el aviso final, pero ya hizo todos los casos.")
        if est != "marcha":
            L.append(f"🗑 /borrar {_codigo_pc(pc.nombre)}")
        return "\n".join(L)

    def _quitar(self, pc):
        """Lo saca de la lista. Si sigue reportando (terminado y abierto) queda oculto hasta que arranque una corrida nueva;
        si no, se olvida del todo."""
        with self.lock:
            en_linea = (not pc.offline) and pc.last_seen is not None and (self.ahora() - pc.last_seen) < 120 and pc.snap is not None
            terminado = pc.snap is not None and self._estado_pc(pc) in ("terminado", "sin_confirmar")
            if en_linea or terminado:                              # un terminado se guarda oculto (24 h) para poder verlo con /terminados
                pc.oculto, pc.oculto_firma = True, pc.snap.get("inicio_ts")
                pc.mostrar_hasta = 0.0
            else:
                self.pcs.pop(pc.nombre, None)
            self._sucio = True

    def _purgar_ocultos(self):
        """Los terminados que se quitaron de la lista se guardan OCULTOS_HORAS horas; después se olvidan (si el PC sigue reportando, no)."""
        ahora = self.ahora()
        with self.lock:
            for n, pc in list(self.pcs.items()):
                if not pc.oculto or pc.snap is None:
                    continue
                ref = pc.snap.get("fin_ts") or pc.last_seen or 0
                en_linea = (not pc.offline) and pc.last_seen is not None and ahora - pc.last_seen < 600
                if not en_linea and ahora - ref > OCULTOS_HORAS * 3600:
                    self.pcs.pop(n, None); self._sucio = True

    def _ejecutar_borrado(self, nombres):
        borrados, en_marcha = [], []
        for nombre in nombres:
            pc = self.pcs.get(nombre)
            if pc is None:
                continue
            if self._estado_pc(pc) == "marcha":                    # NUNCA se borra un PC en marcha
                en_marcha.append(_nombre_corto(nombre))
                continue
            self._quitar(pc)
            borrados.append(_nombre_corto(nombre))
        if borrados:
            self._guardar(forzar=True)                             # un push justo después no debe «des-borrar»
        partes = [f"🗑️ Borré {len(borrados)} PC: " + ", ".join(borrados) + "." if borrados else "No borré ningún PC."]
        if en_marcha:
            partes.append("No borré (están en marcha): " + ", ".join(en_marcha) + ".")
        return "\n".join(partes)

    @staticmethod
    def _tiene_codigo(nombre) -> bool:
        return bool(re.match(r"^[A-Za-z]{2,}[ _\-]?\d+\b", re.sub(r"\s+", " ", str(nombre or "").strip())))

    def _iniciar_renombre(self, chat, pc):
        """Paso 1 del cambio de nombre: pide solo lo que va después del código."""
        if not self._tiene_codigo(pc.nombre):
            return (f"«{pc.nombre}» no tiene un código al inicio (como SNET018), así que su nombre es su identificación y no se puede cambiar desde aquí. "
                    "Si lo necesitas, usa /olvidar y que el PC se conecte con otro nombre.")
        cod = id_texto(pc.nombre)
        self._pend_nombre[chat] = {"fase": "nombre", "viejo": pc.nombre, "t": self.ahora()}
        return (f"✏️ Escribe el nombre nuevo para «{_nombre_corto(pc.nombre)}».\n"
                f"Escribe solo lo que va después del código ({cod}), por ejemplo: Oficina 2 — quedaría «{cod} · Oficina 2».\n"
                "Para dejarlo como está, escribe «cancelar» (o espera 5 minutos).")

    def _seguir_renombre(self, chat, pn, t):
        n = _norm(t)
        if n in _NO:
            self._pend_nombre.pop(chat, None)
            return "👍 Listo, no cambio el nombre."
        viejo = pn["viejo"]
        if pn["fase"] == "confirmar":
            if n in _SI or n in ("si cambiar", "si cambia"):
                self._pend_nombre.pop(chat, None)
                return self._renombrar_a(viejo, pn["nuevo"])
            self._pend_nombre.pop(chat, None)                  # escribió otra cosa: se toma como un nombre nuevo
            pn = {"fase": "nombre", "viejo": viejo, "t": self.ahora()}
        escrito = " ".join(t.replace(" · ", " - ").split())
        cod = id_texto(viejo)
        if id_de_pc(escrito) == id_de_pc(viejo) and re.match(r"^[A-Za-z]{2,}[ _\-]?\d+\b", escrito):
            nuevo = escrito[:60]                                # ya escribió el nombre completo con el código
        else:
            nuevo = f"{cod} - {escrito}"[:60]
        if not escrito or nuevo == viejo:
            self._pend_nombre[chat] = {"fase": "nombre", "viejo": viejo, "t": self.ahora()}
            return f"Ese es el nombre que ya tiene «{_nombre_corto(viejo)}». Escribe otro, o «cancelar»."
        if nuevo in self.pcs:
            self._pend_nombre[chat] = {"fase": "nombre", "viejo": viejo, "t": self.ahora()}
            return f"Ya hay un PC llamado «{_nombre_corto(nuevo)}». Escribe otro nombre, o «cancelar»."
        self._pend_nombre[chat] = {"fase": "confirmar", "viejo": viejo, "nuevo": nuevo, "t": self.ahora()}
        ident = _id_pc(viejo)
        self._teclado_resp = [[{"text": "✅ Sí, cambiar", "callback_data": f"pc:nk:{ident}"}, {"text": "❌ Cancelar", "callback_data": f"pc:nc:{ident}"}]]
        return (f"¿Cambiar «{_nombre_corto(viejo)}» a «{_nombre_corto(nuevo)}»?\n"
                "Solo cambia cómo lo ves en el bot y en los registros; el PC sigue funcionando igual. Pulsa un botón (o escribe SÍ / NO).")

    def _cmd_renombrar(self, arg, chat=None):
        """/renombrar SNET107 SNET107 - Victor: cambia el nombre con que se muestra y se registra un PC, sin tocar el ejecutable ni la base a mano.
        El PC puede seguir mandando su nombre viejo: la central lo traduce (alias) y, si su Armador es 3.1, lo adopta solo."""
        partes = str(arg).strip().split(None, 1)
        if chat is not None and len(partes) < 2:
            if not partes:                                         # sin nada: botones para elegir el PC
                return self._menu_pcs("renombrar")
            cands = [p for p in self.pcs.values() if _norm(partes[0]) in (_norm(p.nombre), _norm(_codigo_pc(p.nombre)))] or self._buscar_pcs(partes[0])
            if len(cands) == 1:                                    # solo dijo cuál PC: le pregunta el nombre nuevo
                return self._iniciar_renombre(chat, cands[0])
        if len(partes) < 2:
            return ("Escribe el PC y el nombre nuevo, ej.:\n/renombrar SNET107 SNET107 - Victor\n"
                    "(primero el código o nombre actual, después el nombre nuevo completo; el ID —SNET107— debe ser el mismo). "
                    "O escribe solo /renombrar y elige el PC con un botón.")
        buscado, nuevo = partes[0], " ".join(partes[1].replace(" · ", " - ").split())[:60]
        cands = [p for p in self.pcs.values() if _norm(buscado) in (_norm(p.nombre), _norm(_codigo_pc(p.nombre)))] or self._buscar_pcs(buscado)
        if not cands:
            return f"No encontré ningún PC que coincida con «{buscado}». Escribe /pcs para ver los nombres."
        if len(cands) > 1:
            return self._opciones(buscado, cands)
        return self._renombrar_a(cands[0].nombre, nuevo)

    def _renombrar_a(self, viejo, nuevo):
        """Cambia el nombre de un PC ya elegido (el ID —lo que va antes del nombre— debe ser el mismo)."""
        if viejo not in self.pcs:
            return "Ese PC ya no está en la lista. Escribe /estado para ver los actuales."
        if id_de_pc(nuevo) != id_de_pc(viejo):
            return (f"El nombre nuevo debe conservar el ID de «{viejo}» ({id_texto(viejo)}). Ej.: /renombrar {_codigo_pc(viejo)} {_codigo_pc(viejo)} - Victor\n"
                    "Para cambiar de ID hay que /olvidar el PC y borrarlo en la base.")
        if nuevo == viejo:
            return f"«{viejo}» ya se llama así."
        ok, err = self.renombrar_pc(viejo, nuevo, alias=True)
        if not ok:
            return err
        return (f"✏️ Listo: «{_nombre_corto(viejo)}» ahora es «{_nombre_corto(nuevo)}».\n"
                f"El PC puede seguir mandando «{viejo}»: la central lo muestra como «{_nombre_corto(nuevo)}». "
                "Con el Armador 3.1 el PC además adopta el nombre nuevo solo." + err)

    def avisar_renombrado(self, viejo, nuevo, mismo_equipo):
        if not self.chats():
            return
        self.notificar(f"✏️ «{_nombre_corto(viejo)}» ahora se llama «{_nombre_corto(nuevo)}» (cambio hecho desde el Armador de ese PC)."
                       + ("" if mismo_equipo else "\n⚠️ Ojo: no pude comprobar que sea el mismo equipo (huella distinta o sin huella). Si no fuiste tú, usa /renombrar para corregirlo."))

    def renombrar_pc(self, viejo, nuevo, alias=True):
        """Cambia el nombre de un PC en la lista, el registro fijo, las huellas y Neon. alias=True (comando /renombrar): el PC puede seguir
        mandando el nombre viejo y se le traduce. alias=False (el propio Armador pidió el cambio al darle «Conectar»): el PC ya manda el nombre
        nuevo, no hace falta traducir. Devuelve (ok, texto): si ok, el texto es un aviso opcional (base de datos); si no, el motivo."""
        with self.lock:
            if nuevo != viejo and nuevo in self.pcs:
                return False, f"Ya hay un PC llamado «{nuevo}»: quita primero ese con /olvidar {nuevo}."
            pc = self.pcs.pop(viejo, None)
            if pc is not None:
                pc.nombre = nuevo; self.pcs[nuevo] = pc
            if viejo in self.registrados:
                self.registrados[nuevo] = self.registrados.pop(viejo)
            if viejo in self.huellas:
                self.huellas[nuevo] = self.huellas.pop(viejo)
            if viejo in self.huellas2:
                self.huellas2[nuevo] = self.huellas2.pop(viejo)
            self._renombrar_descargas_mem(viejo, nuevo)
            if viejo in self._reg_nuevos:
                self._reg_nuevos.discard(viejo); self._reg_nuevos.add(nuevo)
            if viejo in self._reg_sync:
                self._reg_sync.discard(viejo); self._reg_sync.add(nuevo)
            self.alias.pop(nuevo, None)                            # el nombre nuevo nunca debe traducirse a otro
            for k, v in list(self.alias.items()):                  # cadenas: lo que apuntaba al nombre viejo apunta al nuevo
                if v == viejo:
                    self.alias[k] = nuevo
            if alias:
                self.alias[viejo] = nuevo
            self._sucio = True
        base = ""
        self._esperar_descargas(6)
        self.vaciar_logs_ya(6)
        self._renombrar_logs_mem(viejo, nuevo)
        if self.almacen and not self.almacen.renombrar_pc(viejo, nuevo):
            base = "\n⚠️ No pude cambiarlo en la base de datos ahora (no responde); el cambio quedó guardado en la central y se reintenta al guardar."
        self._guardar(forzar=True)
        return True, base

    def _cmd_olvidar(self, arg, n_arg):
        """Saca un PC de la lista (incluso uno oculto). Si el texto coincide con varios, no adivina: pide el nombre exacto."""
        if not str(arg).strip():
            return "Dime cuál: /olvidar SNET018 - PC VICTOR (el nombre completo, como sale en /pcs)."
        todos = list(self.pcs.values())
        q = _norm(arg).strip()
        crudo = " ".join(str(arg).split()).lower()                 # nombre escrito tal cual (con guiones y espacios): distingue «SNET018 - X» de «SNET018 X»
        cands = ([p for p in todos if " ".join(p.nombre.split()).lower() == crudo]
                 or [p for p in todos if q == _norm(p.nombre)] or self._pcs_mencionados(n_arg))
        if not cands:
            return f"No encontré ningún PC que coincida con «{arg}». Escribe /pcs para ver los nombres."
        if len(cands) > 1:
            return (f"Hay {len(cands)} PC que coinciden con «{arg}»:\n" + "\n".join(f"• {p.nombre}" for p in cands)
                    + "\nEscribe el nombre completo del que quieres quitar, ej.: /olvidar " + cands[0].nombre)
        p = cands[0]
        with self.lock:
            self.pcs.pop(p.nombre, None); self._sucio = True
            for k in [k for k, v in self.alias.items() if v == p.nombre or k == p.nombre]:
                self.alias.pop(k, None)
        self._guardar(forzar=True)
        sql = "DELETE FROM public.pcs_registrados WHERE pc = '" + p.nombre.replace("'", "''") + "';"
        return (f"🗑️ Quité el PC «{p.nombre}» de la lista. Sigue registrado: si vuelve a reportar aparece otra vez, sin aviso de PC nuevo.\n\n"
                "Para borrarlo del todo, en Neon → SQL Editor ejecuta:\n" + sql + "\n"
                "(Si ese PC sigue con el Armador abierto, vuelve a registrarse: corrige antes su nombre en el Armador o ciérralo.)")

    def _cmd_borrar(self, chat, arg):
        vis = self._visibles()
        sin_rep = [p for p in vis if self._estado_pc(p) == "sin_reportar"]
        nota = (f"\nQuedan {len(sin_rep)} ⚠️ sin reportar: se borran de a uno con /borrar NOMBRE (te pido confirmación)." if sin_rep else "")
        if not arg.strip():
            fuera = [p for p in vis if self._estado_pc(p) in ("terminado", "sin_confirmar")]
            if not fuera:
                return "No hay PC terminados ni «completó sin confirmar» para borrar." + nota
            return self._ejecutar_borrado([p.nombre for p in fuera]) + nota
        cands = self._buscar_pcs(arg)
        if not cands:
            return f"No encontré ningún PC que coincida con «{arg}». Escribe /estado para ver la lista."
        if len(cands) > 1:
            return self._opciones(arg, cands)
        pc = cands[0]
        est = self._estado_pc(pc)
        if est == "marcha":
            return f"No borro «{_nombre_corto(pc.nombre)}»: está en marcha. Solo se borran los que no están corriendo."
        if est != "sin_reportar":
            return self._ejecutar_borrado([pc.nombre])
        token = secrets.token_hex(3)                                # sin reportar: confirmación con botones
        self._pend_borrar[token] = {"chat": chat, "nombres": [pc.nombre], "t": self.ahora()}
        self._ult_borrar[chat] = token
        s = self._snap_de(pc)
        sin = _fmt_hm(self.ahora() - pc.last_seen) if pc.last_seen is not None else "mucho tiempo"
        self._enviar(chat, f"⚠️ ¿Seguro que quieres borrar «{_nombre_corto(pc.nombre)}» de la lista?\n"
                           f"Lleva {sin} sin reportar (último dato: {self.f._num(s)['procesados']}/{s['total']}). Si vuelve a reportar, aparecerá de nuevo.\n"
                           "Pulsa un botón (o responde SÍ / NO).",
                     [{"text": "Sí, borrar", "callback_data": f"borrar:si:{token}"}, {"text": "Cancelar", "callback_data": f"borrar:no:{token}"}])
        return ""

    def _resolver_borrado(self, chat, token, acepta) -> str:
        pend = self._pend_borrar.pop(token, None)
        if self._ult_borrar.get(chat) == token:
            self._ult_borrar.pop(chat, None)
        if not pend or pend["chat"] != chat or self.ahora() - pend["t"] > 300:
            return "⌛ Esa confirmación ya venció. Vuelve a escribir /borrar NOMBRE."
        if not acepta:
            return "👍 Listo, no borré nada."
        return self._ejecutar_borrado(pend["nombres"])

    def _cmd_silencio(self, arg):
        a = _norm(arg).strip()
        if a in ("off", "no", "apagar", "desactivar", "quitar"):
            self.cfg["silencio_desde"] = self.cfg["silencio_hasta"] = 0
            self._sucio = True
            return "🔔 Horario de silencio apagado: todos los avisos llegan a toda hora."
        if a in ("on", "si", "activar", "defecto"):
            self.cfg["silencio_desde"], self.cfg["silencio_hasta"] = SILENCIO_DESDE, SILENCIO_HASTA
            self._sucio = True
            a = ""
        m = re.fullmatch(r"(\d{1,2})\D+(\d{1,2})", a)
        if m:
            d, h = int(m.group(1)), int(m.group(2))
            if not (0 <= d <= 23 and 0 <= h <= 23) or d == h:
                return "Escribe dos horas distintas entre 0 y 23. Ej.: /silencio 22 6 (de 10 p. m. a 6 a. m.)."
            self.cfg["silencio_desde"], self.cfg["silencio_hasta"] = d, h
            self._sucio = True
        elif a:
            return "No entendí. Usa /silencio 22 6 (de 10 p. m. a 6 a. m.), /silencio off o /silencio on."
        r = self._rango_silencio()
        ahora = _local(self.ahora()).strftime("%H:%M")
        if not r:
            return f"🔔 No hay horario de silencio: todos los avisos llegan a toda hora. (Hora actual: {ahora}.) Para activarlo: /silencio 22 6."
        return (f"🌙 Horario de silencio: de {r[0]}:00 a {r[1]}:00 (hora de Colombia; ahora son las {ahora}"
                f"{', y estoy en silencio' if self._en_silencio() else ''}).\n"
                "Durante el silencio solo llegan los avisos graves: PC caído con corrida en marcha, sin avance y últimos avisos. "
                f"Lo demás se junta en un solo mensaje cuando termina ({len(self.retenidos)} guardado{'s' if len(self.retenidos) != 1 else ''} ahora).\n"
                "Cambiar: /silencio 23 5 · apagar: /silencio off.")

    def _r_vinculados(self):
        """Qué chats están vinculados y cuáles sobreviven a un push/reinicio. Da la línea lista para pegar en Railway."""
        con_disco = self._persistente()
        donde = "la base de datos (Neon)" if self.almacen else "el disco (Volume)"
        l = [f"🔗 Chats vinculados ({len(self.chats())}):"]
        temporales = []
        for c in self.chats():
            if c in self.chats_env:
                l.append(f"• {c} — 🔒 fijo (variable CHATS_AUTORIZADOS): nunca se pierde")
            elif con_disco:
                l.append(f"• {c} — 💾 guardado en {donde}: se conserva en cada push")
            else:
                temporales.append(c)
                l.append(f"• {c} — ⚠️ temporal: se pierde en el próximo push o reinicio")
        if temporales:
            todos = ",".join(str(c) for c in self.chats())
            l.append("\nPara dejarlos FIJOS (sin Volume): en Railway → tu servicio → Variables → CHATS_AUTORIZADOS, y pega exactamente:\n"
                     f"{todos}\n"
                     "Guarda y Railway se vuelve a publicar solo. También sirve crear un Volume en /data (lo guarda todo, no solo los chats).")
        elif not con_disco:
            l.append("\n(Todos están fijos por la variable CHATS_AUTORIZADOS.)")
        return "\n".join(l)

    def _cmd_manual(self, chat, arg):
        """/manual: índice con botones; /manual TEMA (número o palabra): ese tema; /manual todo: todos los temas seguidos."""
        a = _norm(arg or "").strip()
        if not a:
            self._teclado_resp = MANUAL.botones()
            return MANUAL.INDICE
        if a in ("todo", "todos", "completo", "entero", "todo el manual"):
            return self._manual_todo(chat)
        clave = MANUAL.buscar(a)
        if clave:
            self._teclado_resp = MANUAL.botones_tema()
            return MANUAL.texto_de(clave)
        self._teclado_resp = MANUAL.botones()
        return "No encontré ese tema 🤔. Elige uno de la lista:\n\n" + MANUAL.INDICE

    def _manual_todo(self, chat):
        """Manda todos los temas, uno tras otro (cada uno es un mensaje); devuelve el último mensaje con el botón del índice."""
        for _k, _n, _t, _p, texto in MANUAL.TEMAS:
            self._enviar(chat, texto)
        self._teclado_resp = MANUAL.botones_tema()
        return "📖 Fin del manual. Escribe /manual cuando quieras volver a verlo, o toca el botón."

    def _boton_manual(self, chat, clave, contestar):
        contestar("Mandando todo el manual…" if clave == "todo" else "")
        if clave == "indice":
            self._enviar(chat, MANUAL.INDICE, MANUAL.botones())
        elif clave == "todo":
            ultimo = self._manual_todo(chat)
            kb, self._teclado_resp = self._teclado_resp, None
            self._enviar(chat, ultimo, kb)
        elif MANUAL.texto_de(clave):
            self._enviar(chat, MANUAL.texto_de(clave), MANUAL.botones_tema())
        else:
            self._enviar(chat, MANUAL.INDICE, MANUAL.botones())

    def _r_ayuda(self):
        tope = max(2, int(self.cfg.get("max_avisos_off") or MAX_AVISOS_DEFECTO))
        lim = int(self.cfg.get("ocultar_terminados_min", OCULTAR_TERMINADOS_MIN) or 0)
        auto = (f"(Los ✅ terminados también se quitan solos {_fmt_limite(lim)} después de terminar.)\n" if lim > 0 else "")
        return ("🤖 Comandos:\n\n"
                "/estado — cómo van todos los PC, por grupos\n"
                "/estado NOMBRE — detalle de un PC (parte del nombre o el código, ej. /estado SNET100)\n"
                "/borrar — quita de la lista los PC terminados y los que completaron sin confirmar\n"
                + auto +
                "/borrar NOMBRE — quita solo ese PC (un PC en marcha nunca se borra). También sirve /eliminar, y cada PC tiene su botón 🗑 Borrar\n"
                "/renombrar CODIGO NOMBRE NUEVO — cambia cómo se llama un PC, ej.: /renombrar SNET107 SNET107 - Victor (sin tocar el ejecutable ni la base)\n"
                "/cantidad — cuántas descargas hizo cada PC hoy; también /cantidad ayer · semana · mes · total · 2026-12-02 · ips (por empresa) · /cantidad SNET018 (un PC). Alias: /consulta\n"
                "/log — el registro (log): te muestra un botón por cada PC y luego de qué días lo quieres (todo lo guardado, hoy, ayer, semana, mes). También escrito: /log SNET018 (todo lo guardado de ese PC) · /log SNET018 ayer · /log hoy (todos los PC) · /log SNET018 detalle (últimas líneas con todo el detalle)\n"
                "/terminados — los PC que ya terminaron, también los que quité de /estado (se guardan 24 h); con botones para ver su Excel, mostrarlos o quitarlos\n"
                "/pendientes — un Excel por PC con los casos que NO se descargaron y los que quedaron pendientes, listo para volver a cargar en el Armador. Para ver los números en el chat: /quedan\n"
                "/reanudar — retoma un PC donde quedó (sin tocar lo ya hecho) · /reiniciar — corta el caso en curso y lo retoma · /pantalla — foto de su pantalla ahora mismo · /renombrar — cambia el nombre de un PC. En todos, si no dices cuál PC, te muestro un botón por cada uno para tocarlo\n"
                "/olvidar NOMBRE COMPLETO — saca un PC de la lista y te da el comando para borrarlo de la base de datos\n"
                "/excel todos — un solo Excel con los resultados de todos los PC\n"
                "/silencio — horario de silencio de noche (solo avisos graves); /silencio 22 6 · /silencio off\n"
                "/vinculados — qué chats reciben los avisos y si se conservan al actualizar\n"
                "/version — qué versión del Armador tiene cada PC y si hay una nueva (yo aviso solo cuando sale una)\n"
                f"/avisos — silenciar o activar los avisos, de todos los PC o de uno solo, con botones (el aviso de cada error también trae «🔕 Silenciar este PC»). /avisos N — cuántos avisos se mandan por PC con problema antes del último (ahora: {tope})\n"
                "/manual — el manual del bot explicado paso a paso (qué significa cada mensaje, cómo silenciar, cómo controlar un PC, qué hacer si algo falla), por temas con botones\n"
                "/ayuda — este mensaje\n\n"
                "También puedes escribirme con tus palabras (ej. «cómo van todos», «pásame el Excel de SNET018»).\n"
                "Otros comandos: /pcs /errores /faltantes /pendientes /caso N /excel /log /detener /avisos on|off")

    def _r_no_entendi(self):
        extra = "" if self.cfg.get("anthropic_api_key") else "\n(Si la central tiene una clave de IA, también respondo preguntas más abiertas.)"
        return ("No estoy seguro de qué me preguntas 🤔. Puedo contarte el estado de los PC, el caso actual, cuánto falta, los errores, los faltantes, "
                "un caso concreto (escribe su número), el Excel, o explicarte cómo funciona el proceso. Escribe «ayuda» para ver ejemplos." + extra)

    def _estado_conexion(self, pc):
        if pc.last_seen is None:
            return "sin datos"
        sin = self.ahora() - pc.last_seen
        return f"reporta hace {_fmt_dur(sin)}" if not pc.offline else f"🔌 sin reportar hace {_fmt_dur(sin)}"

    def _encabezado(self, pc):
        base = f"🖥️ {pc.nombre}"
        if pc.offline:
            return base + f" · ⚠️ {self._estado_conexion(pc)} (último dato)"
        return base

    def _linea_pc(self, pc):
        return self._linea_pc0(pc) + (" · 🔕 sin avisos" if pc.silenciado else "")

    def _linea_pc0(self, pc):
        if pc.snap is None:
            return f"• {pc.nombre} — sin datos ({self._estado_conexion(pc)})"
        s = pc.snap
        n = self.f._num(s)
        if pc.offline:
            if self._estado_pc(pc) == "sin_confirmar":
                return f"• {pc.nombre} — 🏁 completó {n['total']}/{n['total']}, sin confirmación final ({self._estado_conexion(pc)})"
            return f"• {pc.nombre} — {self._estado_conexion(pc)} · último dato: {n['procesados']}/{n['total']}"
        if s["running"]:
            extra = f" · quedan ~{n['restantes']} ≈ {_fmt_dur(n['eta'])}" if n["eta"] else ""
            ips = (" · 🏥 " + (s["ips_actual"].get("codigo") or s["ips_actual"].get("nombre"))) if s.get("ips_actual") else ""
            return f"• {pc.nombre} — 🔄 caso {s.get('caso_actual') or '?'} ({s.get('indice_actual') or '?'}/{n['total']}){ips} · ✅{n['ok']} ❌{n['err']}{extra}"
        if s["total"]:
            return f"• {pc.nombre} — {'🏁 terminó' if s['finished'] else '⏸️ detenido'}: {n['procesados']}/{n['total']} · ✅{n['ok']} ❌{n['err']}"
        return f"• {pc.nombre} — 💤 en reposo"

    def _r_pcs(self):
        pcs = self._visibles()
        if not pcs:
            return ("Todavía no se ha conectado ningún PC. En cada PC: botón Telegram → URL de la central, clave y un nombre (ej. «Valle 1»).")
        en_linea = [p for p in pcs if not p.offline and p.last_seen is not None and p.snap is not None]
        marcha = [p for p in en_linea if p.snap["running"]]
        l = [f"🖥️ {len(pcs)} PC registrado(s): {len(en_linea)} en línea ({len(marcha)} en marcha), {len(pcs) - len(en_linea)} sin reportar."]
        for p in pcs:
            l.append(self._linea_pc(p) + (f" · {self._estado_conexion(p)}" if not p.offline and p.last_seen is not None else "") + (f" · v{p.version}" if p.version else ""))
        dup = self._aviso_ids_repetidos(pcs)
        if dup:
            l.append("\n" + dup)
        ausentes = sorted(n for n in self.registrados if n not in self.pcs)
        if ausentes:
            l.append("📋 Registrados que no están en la lista (no han reportado desde que se quitaron): " + ", ".join(_nombre_corto(n) for n in ausentes[:12]) + (" …" if len(ausentes) > 12 else ""))
        return "\n".join(l)

    def _intencion(self, chat, k, targets, explicit):
        if k == "pcs":
            return self._r_pcs()
        if k == "ayuda":
            return self._r_ayuda()
        if k == "gracias":
            return "¡Con gusto! 🙌 Aquí sigo pendiente."
        if k == "saludo":
            return "¡Hola! 👋 " + (self._intencion(chat, "estado", self._orden_pcs(self.pcs.values()), False) if self.pcs else "Aún no hay PC conectados; cuando se conecten te aviso.")
        if k == "excel":
            return self._r_excel(chat, targets)
        if k == "detener":
            return self._r_detener(chat, targets, explicit)
        if not self.pcs:
            return self._r_pcs()
        multi = len(self.pcs) > 1
        if k == "estado" and len(targets) > 1:
            return self._estado_todos(targets)
        f = self.f
        fn = {"estado": f._r_estado, "actual": f._r_actual, "eta": f._r_eta, "transcurrido": f._r_transcurrido,
              "errores": (lambda s: f._r_errores(s, maximo=6 if len(targets) > 1 else 15)), "exitosos": f._r_exitosos,
              "faltantes": f._r_faltantes, "advertencias": f._r_advertencias, "pendientes": f._r_pendientes,
              "log": f._r_log, "ruta": f._r_ruta}[k]
        bloques, sin_nada = [], []
        vacios = {"errores": "errores", "faltantes": "faltantes", "advertencias": "advertencias"}
        for p in targets:
            s = self._snap_de(p)
            if len(targets) > 1 and k in vacios and not s[vacios[k]]:
                sin_nada.append(p.nombre)
                continue
            txt = fn(s)
            bloques.append((self._encabezado(p) + "\n" if (multi or p.offline) else "") + txt)
        if sin_nada:
            bloques.append(f"Sin {k}: " + ", ".join(sin_nada))
        return "\n\n".join(bloques)

    def _r_casos(self, chat, casos):
        salida = []
        for caso in casos:
            hallados = []
            for p in self._orden_pcs(self.pcs.values()):
                s = p.snap
                if not s:
                    continue
                if (caso in s["lista"] or caso in s["completadas"] or s.get("caso_actual") == caso
                        or any(e["caso"] == caso for e in s["exitosos"] + s["errores"])):
                    hallados.append(p)
            if not hallados:
                salida.append(f"🤷 No veo el caso {caso} en ningún PC conectado." if self.pcs else self._r_pcs())
                continue
            for p in hallados:
                s = p.snap
                salida.append((self._encabezado(p) + "\n" if len(self.pcs) > 1 or p.offline else "") + self.f._r_caso(s, caso))
                if any(e["caso"] == caso for e in s["exitosos"]) and not p.offline:        # consulta asíncrona al disco del PC
                    self._encolar(p.nombre, "archivos_caso", chat, {"caso": caso})
                    salida[-1] += "\n📁 (consultando la carpeta en el disco del PC…)"
        return "\n\n".join(salida)

    def _r_excel(self, chat, targets):
        con = [p for p in targets if p.snap and (p.snap["exitosos"] or p.snap["errores"] or p.snap["advertencias"])]
        if not con:
            return "Todavía no hay resultados para armar el Excel" + (" en ese PC." if len(targets) == 1 else " en ningún PC.")
        off = [p for p in con if p.offline]
        con = [p for p in con if not p.offline]
        if not con:
            return self._r_excel_todos(chat, solo=off)             # apagado: la central arma el Excel con lo último que reportó
        for p in con:
            self._encolar(p.nombre, "excel", chat)
        return f"📎 Pidiendo el Excel a {', '.join('«' + p.nombre + '»' for p in con)}… te llega en unos segundos."

    def _r_excel_todos(self, chat, solo=None):
        """Un solo Excel con los resultados de TODOS los PC (columna «PC»), armado con lo último que reportó cada uno."""
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Alignment, Font, PatternFill
        except Exception:
            return "No puedo armar el Excel unido: falta el componente openpyxl en la central (revisa requirements.txt)."
        pcs = [p for p in self._orden_pcs(self.pcs.values()) if self._con_resultados(p) and (solo is None or p in solo)]
        if not pcs:
            return "Todavía no hay resultados en ningún PC para armar el Excel."
        wb = Workbook()
        negro = Font(bold=True, color="FFFFFF", size=11)
        centro = Alignment(horizontal="center", vertical="center")
        def hoja(ws, color, anchos):
            for celda in ws[1]:
                celda.font, celda.alignment = negro, centro
                celda.fill = PatternFill(start_color=color, end_color=color, fill_type="solid")
            for col, w in zip("ABCDEFG", anchos):
                ws.column_dimensions[col].width = w
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
        res = wb.active
        res.title = "Resumen por PC"
        res.append(["PC", "Casos de la corrida", "Descargados", "No descargados", "Con faltantes", "Estado"])
        d = wb.create_sheet("Descargados"); d.append(["PC", "Numero_Caso", "Observación"])
        e = wb.create_sheet("No descargados"); e.append(["PC", "Numero_Caso", "Motivo"])
        f = wb.create_sheet("Faltantes"); f.append(["PC", "Numero_Caso", "Qué falta"])
        tot = [0, 0, 0, 0]
        parciales = []
        for p in pcs:
            s, nom = p.snap, p.nombre                       # el nombre real del PC, tal como lo escribieron en el Armador
            obs = {a["caso"]: a["detalle"] for a in s["advertencias"]}
            for x in s["exitosos"]:
                d.append([nom, x["caso"], obs.get(x["caso"], "")])
            for x in s["errores"]:
                e.append([nom, x["caso"], x["motivo"]])
            for x in s["faltantes"]:
                f.append([nom, x["caso"], x["falta"]])
            est = self._estado_pc(p)
            etiqueta = next(sing for k, _i, _t, sing, _p in GRUPOS if k == est)
            if est == "marcha":
                parciales.append(nom)
            fila = [nom, s["total"], len(s["exitosos"]), len(s["errores"]), len(s["faltantes"]), etiqueta]
            res.append(fila)
            for i in range(4):
                tot[i] += fila[i + 1]
        res.append(["TOTAL", *tot, ""])
        res.cell(row=res.max_row, column=1).font = Font(bold=True)
        hoja(res, "0f4c5c", (30, 20, 16, 18, 16, 20)); hoja(d, "166534", (30, 16, 80)); hoja(e, "991b1b", (30, 16, 90)); hoja(f, "92400e", (30, 16, 70))
        import io
        buf = io.BytesIO()
        wb.save(buf)
        nombre = f"Reporte_todos_los_PC_{_local(self.ahora()).strftime('%Y%m%d_%H%M')}.xlsx"
        pie = (f"📎 Excel de {len(pcs)} PC · ✅ {tot[1]} descargados · ❌ {tot[2]} no descargados · 📌 {tot[3]} con faltantes")
        if parciales:
            pie += "\n⚠️ Todavía corriendo (resultado parcial): " + ", ".join(parciales)
        self._enviar_doc(chat, nombre, buf.getvalue(), pie[:1000])
        return f"📎 Armé el Excel de {len(pcs)} PC con lo último que reportó cada uno. Te llega en unos segundos."

    def _r_detener(self, chat, targets, explicit):
        corriendo = [p for p in targets if p.snap and p.snap["running"] and not p.offline]
        if not corriendo:
            return "No hay ninguna corrida en marcha en " + ("ese PC." if explicit else "los PC conectados.") + " No hay nada que detener."
        if len(corriendo) > 1 and not explicit:
            return ("Hay " + str(len(corriendo)) + " PC corriendo: " + ", ".join(p.nombre for p in corriendo) +
                    ". Dime cuál: «para " + corriendo[0].nombre + "» o «para todos».")
        self._pend_detener[chat] = (self.ahora(), [p.nombre for p in corriendo])
        det = "; ".join(f"{p.nombre} (caso {p.snap.get('caso_actual') or '?'}, {self.f._num(p.snap)['procesados']} de {p.snap['total']})" for p in corriendo)
        return (f"⚠️ ¿Seguro que quieres detener: {det}?\nEl progreso queda guardado para reanudar.\n"
                "Responde SÍ para confirmar (tienes 60 s) o NO para cancelar.")

    def _ejecutar_detener(self, chat, nombres):
        enviados = []
        for nombre in nombres:
            if nombre in self.pcs and self.pcs[nombre].snap and self.pcs[nombre].snap["running"]:
                self._encolar(nombre, "detener", chat)
                enviados.append(nombre)
        if not enviados:
            return "Esos PC ya no están corriendo; no envié nada."
        self.log(f"Orden de detener desde Telegram: {', '.join(enviados)}", "warn")
        return "🛑 Orden de detener enviada a " + ", ".join(f"«{n}»" for n in enviados) + ". Llega en unos segundos (cada PC consulta cada ~5 s)."

    # ── IA (opcional) ─────────────────────────────────────────
    def _ctx_pc(self, pc, detalle):
        s = self._snap_de(pc)
        n = self.f._num(s)
        L = [f"=== PC «{pc.nombre}» ({self._estado_conexion(pc)}) ===", self.f._titulo(s), self.f._linea_estado(s, n)]
        if s["running"]:
            L.append(f"Caso actual: {s.get('caso_actual')} ({s.get('indice_actual')} de {n['total']}), etapa: {etapa_desde_logs(s['logs'])}")
        if n["prom"]:
            L.append(f"Promedio por caso: {_fmt_dur(n['prom'])}; restantes ~{n['restantes']}; ETA {_fmt_dur(n['eta'])}")
        if not detalle:
            return L
        if s.get("ruta_descargas"):
            L.append(f"Ruta de descargas: {s['ruta_descargas']}")
        L.append(f"Errores ({len(s['errores'])}): " + "; ".join(f"{e['caso']}: {e['motivo'][:90]}" for e in s["errores"][-40:]))
        L.append(f"Faltantes ({len(s['faltantes'])}): " + "; ".join(f"{x['caso']}: {x['falta']}" for x in s["faltantes"][-40:]))
        L.append(f"Advertencias ({len(s['advertencias'])}): " + "; ".join(f"{a['caso']}: {a['detalle'][:90]}" for a in s["advertencias"][-20:]))
        L.append("Últimos descargados: " + ", ".join(f"{e['caso']} ({e['tiempo']})" for e in s["exitosos"][-12:]))
        if n["pend"]:
            L.append(f"Pendientes ({len(n['pend'])}), siguientes: " + ", ".join(n["pend"][:15]))
        L.append("Últimos mensajes del registro:\n" + "\n".join(f"[{e['ts']}] {e['msg'][:140]}" for e in s["logs"][-20:]))
        return L

    def _contexto_vivo(self, pregunta):
        pcs = self._orden_pcs(self.pcs.values())
        mencionados = self._pcs_mencionados(_norm(pregunta)) or (pcs if len(pcs) == 1 else [])
        L = [f"Hora actual: {_local(self.ahora()).strftime('%Y-%m-%d %H:%M')}", f"PC registrados: {len(pcs)}"]
        for p in pcs[:15]:
            L += self._ctx_pc(p, detalle=p in mencionados)
        for c in numeros_caso(pregunta)[:3]:
            L.append(f"Consulta del caso {c}:\n" + self._r_casos(None, [c]).replace("\n📁 (consultando la carpeta en el disco del PC…)", ""))
        return _limpiar_rutas("\n".join(L))

    def _ia(self, chat, pregunta):
        clave = self.cfg.get("anthropic_api_key", "")
        if not clave or not (pregunta or "").strip():
            return None
        ahora = self.ahora()
        if ahora - self._ult_ia.get(chat, 0) < 2:
            return "Dame un segundo entre preguntas 🙂"
        hoy = _local(ahora).strftime("%Y-%m-%d")
        if self._ia_uso["fecha"] != hoy:
            self._ia_uso = {"fecha": hoy, "n": 0}
        if self._ia_uso["n"] >= int(self.cfg.get("max_consultas_ia_dia", 200)):
            return "Llegué al límite diario de consultas con IA. Sigo respondiendo con comandos y preguntas básicas."
        self._ult_ia[chat] = ahora
        self._ia_uso["n"] += 1
        kb = "\n\n".join(f"[{kid}] {texto}" for kid, _p, texto in KB)
        sistema = SISTEMA_IA + "\n== CONOCIMIENTO DEL PROCESO ==\n" + kb + "\n\n== CONTEXTO EN VIVO ==\n" + self._contexto_vivo(pregunta)
        hist = self._hist.get(chat, [])[-6:]
        while hist and hist[0]["role"] != "user":
            hist = hist[1:]
        cuerpo = {"model": self.cfg.get("modelo", "claude-haiku-5-5"), "max_tokens": 700, "system": sistema,
                  "messages": hist + [{"role": "user", "content": pregunta}]}
        req = urllib.request.Request(self.cfg.get("anthropic_api", "https://api.anthropic.com").rstrip("/") + "/v1/messages",
                                     data=json.dumps(cuerpo).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json", "x-api-key": clave, "anthropic-version": "2023-06-01"})
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                j = json.loads(r.read())
            texto = "".join(b.get("text", "") for b in j.get("content", []) if b.get("type") == "text").strip()
        except Exception as e:
            self.log(f"IA: {str(e).replace(clave, '***')[:150]}", "warn")
            return None
        if not texto:
            return None
        self._hist[chat] = (hist + [{"role": "user", "content": pregunta}, {"role": "assistant", "content": texto}])[-8:]
        return texto

    # ── avisos automáticos ────────────────────────────────────
    def _tick(self):
        ahora = self.ahora()
        with self.lock:
            pcs = list(self.pcs.values())
        off_min = int(self.cfg.get("offline_minutos") or 0)
        recordar = int(self.cfg.get("recordatorio_minutos") or 0)
        for pc in pcs:
            with self.lock, self._en_pc(pc):
                self._vigilar_conexion(pc, ahora, off_min, recordar)
                self._tick_pc(pc)
                self._ocultar_terminado(pc, ahora)
        self._vencer_ordenes(pcs, ahora)
        self._purgar_ocultos()
        latido = int(self.cfg.get("latido_minutos") or 0)
        marcha = [p for p in pcs if p.snap and p.snap["running"] and not p.offline and not p.silenciado]
        if marcha and latido and ahora - self._t_msg >= latido * 60 and not self._en_silencio():
            self.notificar("💓 Resumen de los PC en marcha:\n" + "\n".join(self._linea_pc(p) for p in self._orden_pcs(marcha)))
        self._vigilar_version(ahora)
        self._vaciar_retenidos()
        self._sincronizar_registro()
        self._latido_red()

    # ── versión nueva del Armador (GitHub Releases) ───────────
    def _traer_release_http(self):
        """(etiqueta, novedades, ¿trae el .exe?) de la última release del Armador. Lanza excepción si no se pudo consultar."""
        repo = self.cfg.get("repo_armador") or REPO_ARMADOR_DEFECTO
        base = str(self.cfg.get("github_api") or "https://api.github.com").rstrip("/")
        req = urllib.request.Request(f"{base}/repos/{repo}/releases/latest",
                                     headers={"User-Agent": "ArmadoEsculapio-Central", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.loads(r.read(2_000_000).decode("utf-8", "replace"))
        assets = [a for a in (d.get("assets") or []) if isinstance(a, dict)]
        return str(d.get("tag_name") or "").strip(), str(d.get("body") or "").strip(), any(str(a.get("name") or "").lower().endswith(".exe") for a in assets)

    def _pcs_por_version(self):
        """(al día, desactualizados, sin dato) con respecto a la última versión conocida. Ignora PC abandonados."""
        ultima = _version_tupla(self.ver["ultima"])
        ahora, al_dia, viejos, sin = self.ahora(), [], [], []
        with self.lock:
            for p in self._orden_pcs(list(self.pcs.values())):
                if p.last_seen is None or ahora - p.last_seen > DIAS_PC_ABANDONADO * 86400:
                    continue
                if not p.version:
                    sin.append(p)
                elif _version_tupla(p.version) < ultima:
                    viejos.append(p)
                else:
                    al_dia.append(p)
        return al_dia, viejos, sin

    def _lista_viejos(self, viejos, tope=12):
        l = [f"• {_nombre_corto(p.nombre)} — v{p.version}" for p in viejos[:tope]]
        if len(viejos) > tope:
            l.append(f"… y {len(viejos) - tope} más")
        return "\n".join(l)

    def _texto_version_nueva(self, viejos, recordatorio=0):
        v = self.ver
        if recordatorio:
            ultimo = " (último recordatorio)" if recordatorio >= MAX_RECORDATORIOS_VERSION else ""
            cab = f"⏰ Recordatorio {recordatorio}/{MAX_RECORDATORIOS_VERSION}{ultimo}: la versión {v['ultima']} del Armador sigue sin instalarse en {len(viejos)} PC."
        else:
            cab = f"🆕 Hay una versión nueva del Armador: {v['ultima']}"
        notas = ("\n\nNovedades:\n" + v["notas"][:600] + ("…" if len(v["notas"]) > 600 else "")) if (v["notas"] and not recordatorio) else ""
        return (f"{cab}{notas}\n\nFalta actualizar ({len(viejos)}):\n{self._lista_viejos(viejos)}\n\n"
                "Cómo: en cada PC abre el Armador → botón Actualizaciones → Buscar actualizaciones. "
                "(No se puede actualizar con una corrida en marcha.)")

    def _revisar_version(self, forzar=False):
        """Pregunta a GitHub por la última versión. Si es nueva y hay PC sin actualizar: UN aviso y hasta 3 recordatorios
        (uno por día). `forzar` (el comando /version) solo actualiza el dato: no manda avisos."""
        ahora = self.ahora()
        try:
            etiqueta, notas, tiene_exe = self.traer_release()
        except Exception as e:
            with self.lock:
                self.ver.update(t_consulta=ahora, error="No pude consultar GitHub (" + _txt(e, 80) + ").")
            return False
        with self.lock:
            self.ver.update(t_consulta=ahora, error="")
            if not etiqueta or not tiene_exe:                  # una release sin .exe no es una versión del Armador
                self.ver["error"] = "La última release de GitHub no trae el .exe del Armador."
                return False
            ultima = etiqueta.lstrip("vV")
            self.ver.update(ultima=ultima, etiqueta=etiqueta, notas=notas)
        if forzar or not self.avisos_activos or not self.chats():
            return True
        _ok, viejos, _sin = self._pcs_por_version()
        if not viejos:
            return True
        with self.lock:
            if self.ver["avisada"] != ultima:                   # primera vez que se ve esta versión
                self.ver.update(avisada=ultima, n_rec=0, t_aviso=ahora)
                texto = self._texto_version_nueva(viejos)
            elif self.ver["n_rec"] < MAX_RECORDATORIOS_VERSION and ahora - self.ver["t_aviso"] >= 86400:
                self.ver["n_rec"] += 1
                self.ver["t_aviso"] = ahora
                texto = self._texto_version_nueva(viejos, self.ver["n_rec"])
            else:
                return True
            self._sucio = True
        self.notificar(texto)
        return True

    def _vigilar_version(self, ahora, en_hilo=True):
        horas = self.cfg.get("revisar_version_horas", REVISAR_VERSION_HORAS)
        if not horas or int(horas) <= 0 or self._ver_hilo:
            return
        if self._t_prox_ver is None:                            # tras arrancar se espera un poco: que los PC alcancen a reportar su versión
            self._t_prox_ver = self._t_arranque + 180
        if ahora < self._t_prox_ver:
            return
        self._t_prox_ver = ahora + int(horas) * 3600
        self._ver_hilo = True
        def trabajo():
            try:
                if not self._revisar_version():
                    self._t_prox_ver = self.ahora() + 1800      # si falló, reintenta en media hora
            except Exception as e:
                self.log(f"Revisión de versión: {e}", "warn")
            finally:
                self._ver_hilo = False
        if en_hilo:
            threading.Thread(target=trabajo, daemon=True).start()
        else:
            trabajo()

    def _r_version(self):
        v = self.ver
        if self.ahora() - v["t_consulta"] > 60:
            self._revisar_version(forzar=True)
        if not v["ultima"]:
            return "🔄 " + (v["error"] or "Todavía no sé cuál es la última versión del Armador.") + " Prueba de nuevo en un rato."
        al_dia, viejos, sin = self._pcs_por_version()
        hace = _fmt_dur(self.ahora() - v["t_consulta"]) if v["t_consulta"] else "?"
        L = ["🔄 Versión del Armador", f"Última publicada: {v['ultima']} (consultada hace {hace})" + (f"\n⚠️ {v['error']}" if v["error"] else "")]
        if viejos:
            L.append(f"\n🆕 Falta actualizar ({len(viejos)}):\n{self._lista_viejos(viejos, 20)}")
        if al_dia:
            L.append(f"\n✅ Al día ({len(al_dia)}): " + ", ".join(_nombre_corto(p.nombre) for p in al_dia[:20]))
        if sin:
            L.append(f"\n❔ Sin dato de versión ({len(sin)}): " + ", ".join(_nombre_corto(p.nombre) for p in sin[:20]))
        if not (viejos or al_dia or sin):
            L.append("\nNingún PC ha reportado todavía.")
        if viejos:
            L.append("\nCómo: en cada PC abre el Armador → Actualizaciones → Buscar actualizaciones.")
        return "\n".join(L)

    def _linea_version_estado(self):
        """Una línea para el final de /estado cuando hay una versión nueva sin instalar ('' si no hay nada que decir)."""
        if not self.ver["ultima"]:
            return ""
        _a, viejos, _s = self._pcs_por_version()
        if not viejos:
            return ""
        nombres = ", ".join(_nombre_corto(p.nombre) for p in viejos[:6]) + (f" y {len(viejos) - 6} más" if len(viejos) > 6 else "")
        return f"🆕 Armador {self.ver['ultima']} disponible · falta en {len(viejos)} PC: {nombres} (detalle: /version)"

    def _ocultar_terminado(self, pc, ahora):
        """Un PC ✅ terminado se quita solo de la lista cuando pasan OCULTAR_TERMINADOS_MIN minutos desde que terminó.
        Queda oculto (no borrado): reaparece solo cuando arranca una corrida nueva, igual que con /borrar.
        No toca a los 🏁 «completó sin confirmar», ⚠️ sin reportar, ⏸️ detenidos ni 💤 en reposo."""
        limite = int(self.cfg.get("ocultar_terminados_min", OCULTAR_TERMINADOS_MIN) or 0) * 60
        if self.ahora() < pc.mostrar_hasta:
            return
        if limite <= 0 or pc.oculto or pc.snap is None or self._estado_pc(pc) != "terminado":
            if pc.snap is None or pc.oculto or self._estado_pc(pc) != "terminado":
                pc.fin_visto = None
            return
        fin = pc.snap.get("fin_ts")
        if fin and fin <= ahora + 300:                       # la hora de fin que manda el PC (si no está en el futuro)
            ref = fin
        else:
            if pc.fin_visto is None:
                pc.fin_visto = ahora
            ref = pc.fin_visto
        if ahora - ref >= limite:
            pc.oculto, pc.oculto_firma = True, pc.snap.get("inicio_ts")
            self._sucio = True

    def _vencer_ordenes(self, pcs, ahora):
        """Órdenes que el PC nunca recogió o nunca contestó (apagado, sin internet): avisa y las descarta."""
        for pc in pcs:
            vence = lambda c: ORDEN_VENCE_S.get(c["tipo"], 120)
            vencidas = [c for c in pc.cmds if ahora - c["t"] > vence(c)] + [c for c in pc.enviados.values() if ahora - c["entregado"] > vence(c)]
            for c in vencidas:
                if c in pc.cmds:
                    pc.cmds.remove(c)
                pc.enviados.pop(c["id"], None)
                chats = [c["chat"]] if c.get("chat") is not None else self.chats()
                for chat in chats:
                    nombre_orden = {"reanudar": "retomar", "reiniciar": "reiniciar", "pantalla": "foto de pantalla", "plantilla": "casos pendientes"}.get(c["tipo"], c["tipo"])
                    self._enviar(chat, f"⌛ «{pc.nombre}» no respondió a la orden «{nombre_orden}» (¿sin conexión o con el programa cerrado?). "
                                       "No se hizo nada en ese PC; pídelo otra vez cuando vuelva a reportar.")

    @staticmethod
    def _corriendo(pc) -> bool:
        return bool(pc.snap["running"]) if pc.snap is not None else pc.corria

    def _tiene_pendientes(self, pc) -> bool:
        """¿Este PC tiene una corrida en marcha o casos pendientes (corrida detenida a medias)? Si no, un PC que se calla no merece aviso."""
        s = pc.snap
        if s is None:
            return bool(pc.corria)
        if s["running"]:
            return True
        return bool(s["total"]) and not (s["finished"] or self._completo(s))

    def _completo(self, snap) -> bool:
        """¿La corrida de este PC ya hizo todos sus casos? (también las reanudadas: se mira la lista de casos)"""
        if not snap or not snap["total"]:
            return False
        if snap["ok"] + snap["err"] >= snap["total"]:
            return True
        if snap["lista"]:
            hechos = set(snap["completadas"]) | {e["caso"] for e in snap["errores"]}
            return all(c in hechos for c in snap["lista"])
        return False

    def _estado_pc(self, pc) -> str:
        """marcha | terminado | sin_confirmar | sin_reportar | detenido | reposo."""
        s = pc.snap
        if s is None:
            return "sin_reportar"
        completo = self._completo(s)
        sin = (self.ahora() - pc.last_seen) if pc.last_seen is not None else 10 ** 9
        if pc.offline:
            if s["running"]:
                if completo:                                       # reportó todo pero nunca llegó el aviso final
                    return "sin_confirmar" if sin > SIN_CONFIRMAR_SEG else "marcha"
                return "sin_reportar"
            if s["total"] and (s["finished"] or completo):
                return "terminado"
            return "sin_reportar" if s["total"] else "reposo"      # sin corrida, apagado = descansando: no hay nada que revisar
        if s["running"]:
            return "marcha"
        if not s["total"]:
            return "reposo"
        return "terminado" if (s["finished"] or completo) else "detenido"

    def _vigilar_conexion(self, pc, ahora, off_min, recordar):
        """PC que deja de reportar. Con una corrida sin terminar: aviso, recordatorios y, al llegar al tope, un ÚLTIMO AVISO.
        Un PC que ya hizo todos sus casos no genera alertas (aparece como «completó sin confirmar»)."""
        if pc.last_seen is None or not off_min:
            return
        sin = ahora - pc.last_seen
        completo_sin_fin = self._corriendo(pc) and pc.snap is not None and self._completo(pc.snap)
        tope = max(2, int(self.cfg.get("max_avisos_off") or MAX_AVISOS_DEFECTO))
        if not pc.offline:
            # tras un reinicio de la central se da el mismo margen a los PC antes de darlos por caídos
            if ahora - max(pc.last_seen, self._t_inicio) <= self._umbral_silencio(pc, off_min):
                return
            pc.offline, pc.t_aviso_off = True, ahora
            if pc.avisar_offline and not completo_sin_fin and self._tiene_pendientes(pc):
                estado = ""
                pc.n_avisos_off, pc.agotado = 1, False             # se avisó: cuando vuelva, también se avisa
                if self._corriendo(pc):
                    estado = "\n⚠️ Tenía una corrida en marcha"
                    if pc.snap:
                        n = self.f._num(pc.snap)
                        estado += f": caso {pc.snap.get('caso_actual') or '?'}, {n['procesados']} de {n['total']}"
                    estado += "."
                self.notificar(f"🔌 «{pc.nombre}» dejó de reportar hace {_fmt_dur(sin)}. ¿Se apagó, perdió internet o cerraron el programa?{estado}", grave=True)
        elif (pc.avisar_offline and recordar and self._corriendo(pc) and not completo_sin_fin and not pc.agotado
              and ahora - pc.t_aviso_off >= recordar * 60):
            pc.t_aviso_off = ahora
            pc.n_avisos_off += 1
            if pc.n_avisos_off >= tope:                            # último aviso: después, silencio (sigue visible en /estado)
                pc.agotado = True
                self.notificar(f"🚨 ÚLTIMO AVISO: {_nombre_corto(pc.nombre)} lleva {_fmt_hm(sin)} sin reportar y dejó una corrida sin terminar. "
                               "Por favor revisar este proceso.", grave=True)
            else:
                self.notificar(f"🔌 «{pc.nombre}» sigue sin reportar (hace {_fmt_dur(sin)}) y dejó una corrida sin terminar. Revisa ese PC.", grave=True)

    def _linea_base(self, snap, n, ahora):
        return {"running": snap["running"], "n_err": len(snap["errores"]), "err_av": [_clave_error(e) for e in snap["errores"]][-MAX_ERR_AV:], "n_adv": len(snap["advertencias"]), "ult_n": n["procesados"],
                "nlog": snap["log_total"], "proc": n["procesados"], "total": n["total"], "inicio": snap["inicio_ts"],
                "t_act": ahora, "t_aviso": ahora, "stall": False, "n_stall": 0,
                "caso": (snap.get("caso_actual"), n["procesados"]), "t_caso": ahora, "t_aviso_caso": None, "n_caso": 0,
                "stop": bool(snap.get("stopping"))}

    def _tick_pc(self, pc):
        snap, ahora = pc.snap, self.ahora()
        if snap is None or pc.offline:
            return
        f, n = self.f, self.f._num(snap)
        p = f"🖥️ {pc.nombre}: "
        running, nlog = snap["running"], snap["log_total"]
        av = pc.av
        if av is None:                                         # primera lectura: no se repite lo viejo, pero sí lo vigente
            pc.av = self._linea_base(snap, n, ahora)
            if running:
                self.notificar(p + f"▶️ hay una corrida en marcha (caso {snap.get('caso_actual') or '?'}).\n" + f._linea_estado(snap, n, corta=True))
            elif pc.corria:                                    # terminó o se cortó mientras la central se reiniciaba
                self._avisar_fin(pc, snap, n, bool(snap.get("stopping")))
            pc.corria = running
            return

        era, antes = av["running"], (av["proc"], av["total"])
        otra_hora = (snap["inicio_ts"] is not None and av["inicio"] is not None and abs(snap["inicio_ts"] - av["inicio"]) > 1)
        inicio = running and (not era or otra_hora)
        relampago = (not running and not era and bool(snap["total"]) and snap["inicio_ts"] is not None
                     and (av["inicio"] is None or otra_hora))     # empezó y terminó entre dos reportes

        retomo = False
        if nlog != av["nlog"] or n["procesados"] != av["proc"]:
            retomo = av["stall"]
            av["stall"], av["t_act"], av["n_stall"] = False, ahora, 0
        caso = (snap.get("caso_actual"), n["procesados"])
        if caso != av["caso"]:
            retomo = retomo or av["t_aviso_caso"] is not None
            av.update(caso=caso, t_caso=ahora, t_aviso_caso=None, n_caso=0)
        av.update(nlog=nlog, proc=n["procesados"], total=n["total"], running=running)
        pc.corria = running

        if inicio or relampago:                                # ▶️ inicio
            retomo = False
            av.update(n_err=0, err_av=[], n_adv=0, ult_n=0, stall=False, n_stall=0, n_caso=0, stop=False, t_act=ahora, t_caso=ahora,
                      t_aviso_caso=None, inicio=snap["inicio_ts"])
            texto = f"▶️ corrida iniciada: {snap['total']} casos."
            if inicio and era:
                texto = f"🔁 la corrida anterior se cortó y arrancó otra: {snap['total']} casos."
            self.notificar(p + texto)
        elif running and snap["inicio_ts"] is not None:
            av["inicio"] = snap["inicio_ts"]
        if retomo and running:
            self.notificar(p + "✅ retomó actividad: " + etapa_desde_logs(snap["logs"]) + ".")
        if running:
            av["stop"] = av["stop"] or bool(snap.get("stopping"))

        errs = snap["errores"]
        vistos = av.setdefault("err_av", [])                   # errores que ya se avisaron: el mismo error no se avisa dos veces en una corrida
        nuevos = []
        for e in errs:
            k = _clave_error(e)
            if k not in vistos:
                vistos.append(k)
                nuevos.append(e)
        del vistos[:-MAX_ERR_AV]
        av["n_err"] = len(errs)
        nuevos = [e for e in nuevos if not self._error_ya_avisado(pc, e)]      # el mismo error no se repite en 1 hora, aunque el PC reinicie la corrida
        if nuevos and not self._tope_avisos(pc, p):            # demasiados avisos seguidos de este PC: se callan (un solo mensaje lo explica)
            nuevos = []
        if nuevos:                                             # ❌ errores nuevos
            if len(nuevos) <= 3:
                for e in nuevos:
                    self.notificar(p + f"❌ caso {e['caso']}" + (f" ({e['codigo']})" if e.get("codigo") else "") + f": {_limpiar_rutas(e['motivo'])[:200]}",
                                   botones=self._teclado_silenciar(pc))
            else:
                self.notificar(p + f"❌ {len(nuevos)} errores nuevos: " + ", ".join(e["caso"] for e in nuevos[:6]) + " … Pregunta «errores de " + pc.nombre + "» para el detalle.",
                               botones=self._teclado_silenciar(pc))
        adv = snap["advertencias"]
        if len(adv) < av["n_adv"]:
            av["n_adv"] = 0
        if len(adv) > av["n_adv"]:                             # ⚠️ advertencias nuevas
            nuevos = adv[av["n_adv"]:]
            av["n_adv"] = len(adv)
            if self._tope_avisos(pc, p):
                self.notificar(p + "⚠️ " + "\n⚠️ ".join(f"caso {a['caso']}: {_limpiar_rutas(a['detalle'])[:150]}" for a in nuevos[:3])
                               + (f"\n…y {len(nuevos) - 3} más." if len(nuevos) > 3 else ""))

        cada = int(self.cfg.get("avisar_cada_casos") or 0)
        if running and cada and n["procesados"] - av["ult_n"] >= cada:   # 📊 avance cada N
            av["ult_n"] = n["procesados"]
            self.notificar(p + "📊 " + f._r_estado(snap) + (f"\n🏥 IPS: {_txt_ips(snap.get('ips_actual'))}" if _txt_ips(snap.get("ips_actual")) else ""))

        if running and snap.get("pantalla_bloqueada"):         # 🔒 Windows bloqueada: el robot espera quieto; se avisa UNA vez por bloqueo
            if not av.get("bloq"):
                av["bloq"] = True
                if ahora - self._bloq_av.get(pc.nombre, -1e9) >= BLOQUEO_AVISO_S:
                    self._bloq_av[pc.nombre] = ahora
                    self.notificar(f"🔒 {_nombre_corto(pc.nombre)}: la pantalla está bloqueada; el robot espera. Desbloquea el PC para que siga.",
                                   grave=True, botones=self._teclado_acciones(pc))
        else:
            av["bloq"] = False

        if running and not snap.get("pantalla_bloqueada"):     # con la pantalla bloqueada ya se avisó la causa: no se suma la alerta de «sin avance»
            self._vigilar_atasco(pc, snap, av, ahora)

        if era and not running:                                # 🏁 / 🛑 / ⛔ fin de la corrida
            self._avisar_fin(pc, snap, n, av["stop"] or bool(snap.get("stopping")), antes)
            av["stop"] = False
        elif relampago:
            self._avisar_fin(pc, snap, n, bool(snap.get("stopping")))

    def _vigilar_atasco(self, pc, snap, av, ahora):
        """Dos formas de atasco: el registro se queda mudo, o sigue escribiendo pero el caso no cambia.
        Mientras dure, la alerta se repite."""
        p = f"🖥️ {pc.nombre}: "
        caso = snap.get("caso_actual") or "?"
        logs = snap["logs"]
        ultimo = _limpiar_rutas(logs[-1]["msg"])[:120] if logs else "—"

        tope_av = max(2, int(self.cfg.get("max_avisos_off") or MAX_AVISOS_DEFECTO))   # el mismo tope que /avisos N
        mudo = int(self.cfg.get("alerta_sin_avance_minutos") or 0)
        if mudo and ahora - av["t_act"] >= mudo * 60 and (not av["stall"] or ahora - av["t_aviso"] >= mudo * 60):
            if av.get("n_stall", 0) >= tope_av:                # ya se mandó el ÚLTIMO AVISO: silencio hasta que el PC avance
                return
            sigue = "sigue " if av["stall"] else ""
            av["stall"], av["t_aviso"] = True, ahora
            av["n_stall"] = av.get("n_stall", 0) + 1
            if av["n_stall"] >= tope_av:
                self.notificar(p + f"🚨 ÚLTIMO AVISO: lleva {_fmt_dur(ahora - av['t_act'])} sin avance (caso {caso}). "
                               "Por favor revisar este proceso. No mando más avisos de este PC mientras siga igual.", grave=True, botones=self._teclado_acciones(pc))
            else:
                self.notificar(p + f"🚨 {sigue}sin avance hace {_fmt_dur(ahora - av['t_act'])} (caso {caso}, {etapa_desde_logs(logs)}).\n"
                               f"Último mensaje: «{ultimo}». Puede haberse trabado o perdido el foco: revisa ese PC.", grave=True, botones=self._teclado_acciones(pc))
            return

        tope = int(self.cfg.get("alerta_caso_minutos") or 0)
        if (tope and not av["stall"] and ahora - av["t_caso"] >= tope * 60
                and (av["t_aviso_caso"] is None or ahora - av["t_aviso_caso"] >= tope * 60)):
            if av.get("n_caso", 0) >= tope_av:                 # ya se mandó el ÚLTIMO AVISO de este caso: silencio hasta que cambie
                return
            av["t_aviso_caso"] = ahora
            av["n_caso"] = av.get("n_caso", 0) + 1
            if av["n_caso"] >= tope_av:
                self.notificar(p + f"🚨 ÚLTIMO AVISO: lleva {_fmt_dur(ahora - av['t_caso'])} en el mismo caso ({caso}) sin avanzar. "
                               "Por favor revisar este proceso. No mando más avisos de este PC mientras siga igual.", grave=True)
            else:
                self.notificar(p + f"🐢 lleva {_fmt_dur(ahora - av['t_caso'])} en el mismo caso ({caso}): hay actividad pero no avanza.\n"
                               f"Último mensaje: «{ultimo}». Revisa ese PC.")

    def _texto_libre(self, pc) -> str:
        """«🆓 X quedó libre…»: cuántos casos les faltan a los demás PC, para saber a quién reasignar trabajo."""
        otros = []
        for q in self._orden_pcs(self.pcs.values()):
            if q is pc or q.snap is None or not q.snap["running"]:
                continue
            otros.append((q, self.f._num(q.snap)["restantes"]))
        libre = f"🆓 {_nombre_corto(pc.nombre)} quedó libre."
        if not otros:
            return libre + " Ya no hay ningún otro PC con casos corriendo."
        total = sum(r for _q, r in otros)
        detalle = ", ".join(f"{_codigo_pc(q.nombre)} ({r})" + (" ⚠️ sin reportar" if q.offline else "") for q, r in otros)
        return libre + f" A los otros les faltan {total} caso{'s' if total != 1 else ''}: {detalle}."

    def _avisar_fin(self, pc, snap, n, detenida, antes=None):
        p = f"🖥️ {pc.nombre}: "
        nombre = _nombre_corto(pc.nombre)
        if not snap["total"]:                                  # el programa volvió «en blanco»: se cerró, falló o se reinició
            iba = f" Iba en {antes[0]} de {antes[1]} casos." if antes else ""
            self.notificar(p + ("🛑 corrida detenida." if detenida else
                                "⛔ corrida INTERRUMPIDA: el programa se reinició o se borró la corrida sin terminarla.") + iba + " Revisa ese PC.", grave=not detenida)
            return
        hechos = set(snap["completadas"]) | {e["caso"] for e in snap["errores"]}
        incompleta = n["procesados"] < n["total"] and (not snap["lista"] or any(c not in hechos for c in snap["lista"]))
        dur = f"Duración: {_fmt_hm(n['transcurrido'])}" if n["transcurrido"] is not None else None
        if detenida or incompleta:
            titulo = "🛑 corrida detenida." if detenida else f"⛔ corrida INTERRUMPIDA antes de terminar (quedó en el caso {snap.get('caso_actual') or '?'}). Revisa ese PC."
            partes = [p + titulo, self.f._linea_estado(snap, n)]
            if snap.get("causa_parada"):                       # Armador 3.15: el robot dice por qué se detuvo (si lo detuvo una persona, viene vacío)
                partes.append("Motivo: " + snap["causa_parada"] + ".")
            if dur:
                partes.append(dur + ".")
            if snap["errores"]:
                partes.append("Errores: " + ", ".join(e["caso"] for e in snap["errores"][:10]) + (" …" if len(snap["errores"]) > 10 else ""))
        elif n["err"] == 0:                                    # 🎉 terminó sin errores
            partes = ["🎉✅✅✅ ¡PROCESO TERMINADO CON ÉXITO! ✅✅✅", nombre, f"{n['total']}/{n['total']} · ✅{n['ok']}  ❌{n['err']}"]
            if dur:
                partes.append(dur)
        else:                                                  # 🏁 terminó, pero con errores: mensaje distinto
            partes = [f"🏁 {nombre} terminó con {n['err']} error{'es' if n['err'] != 1 else ''}, revisar",
                      f"{n['total']}/{n['total']} · ✅{n['ok']}  ❌{n['err']}"]
            if dur:
                partes.append(dur)
            if snap["errores"]:
                partes.append("Errores: " + ", ".join(e["caso"] for e in snap["errores"][:10]) + (" …" if len(snap["errores"]) > 10 else ""))
        lo = snap.get("listado_oficial") or {}
        if lo.get("casos"):                                    # Armador 3.17: el Excel «listado oficial» con lo que de verdad hay en las carpetas
            partes.append(f"📋 Listado oficial: {lo['casos']} caso{'s' if lo['casos'] != 1 else ''} en las carpetas"
                          + (f" · ⚠️ {lo['revisar']} por revisar (hoja «Revisar»)" if lo.get("revisar") else " · nada por revisar"))
        if not (detenida or incompleta):
            partes.append(self._texto_libre(pc))
        self.notificar("\n".join(partes), grave=bool(incompleta and not detenida))
        if self.cfg.get("enviar_excel_al_final", True) and (snap["exitosos"] or snap["errores"]) and not pc.silenciado:
            self._encolar(pc.nombre, "excel", None)            # el PC lo recibe en su reporte y se manda a todos los chats
