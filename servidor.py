"""
Servidor de la CENTRAL de Armador de Casos (Flask). Pensado para Railway:  gunicorn servidor:app --workers 1 ...
(UN solo worker: el estado de los PC vive en memoria y solo puede haber un lector de mensajes de Telegram.)

Variables de entorno (Railway → Variables):
  TELEGRAM_TOKEN        token del bot (BotFather)                              [obligatoria]
  CLAVE_PCS             clave que usan los PC para reportar                     [obligatoria]
  CODIGO_VINCULACION    código para que un chat se vincule con /vincular        [obligatoria]
  CHATS_AUTORIZADOS     ids de chat separados por coma (opcional, permanente)
  CLAVES_PCS            claves por PC:  "Valle 1=clave1;Valle 2=clave2" (opcional; tiene prioridad sobre CLAVE_PCS)
  ANTHROPIC_API_KEY     clave de Claude para preguntas abiertas (opcional)  ·  MODELO_IA (por defecto claude-haiku-5-5)
  DATA_DIR              carpeta de un Volume (p. ej. /data) para recordar chats y PC entre reinicios (opcional)
  AVISAR_CADA_CASOS=25 · RESUMEN_CADA_MIN=30 · ALERTA_SIN_AVANCE_MIN=5 · ALERTA_OFFLINE_MIN=3 · EXCEL_AL_FINAL=1
  ALERTA_CASO_MIN=10 (mismo caso sin cambiar) · RECORDATORIO_MIN=15 (PC caído con corrida sin terminar)
  MAX_AVISOS=15         avisos por PC con problema (sin reportar, sin avance, mismo caso) antes del ÚLTIMO AVISO (también: /avisos N)
  REPO_ARMADOR=Cartera-SNet/ArmadorEsculapioTelegram  repositorio de GitHub donde se publican las versiones del Armador (el bot avisa si sale una nueva)
  SILENCIO_DESDE=22 · SILENCIO_HASTA=6  horario de silencio (hora de Colombia): solo llegan avisos graves; lo demás se junta (igual desde=hasta = sin silencio). También: /silencio 22 6
  ZONA_HORARIA=America/Bogota  zona de las horas que muestra el bot
  REVISAR_VERSION_HORAS=6     cada cuántas horas consulta si hay una versión nueva del Armador (0 = no avisar de versiones)
  AHORRO=1              modo ahorro (por defecto activo): Railway puede dormir la central cuando ningún PC corre; AHORRO=0 lo apaga
  REPOSO_MIN=30         cada cuántos minutos reporta un PC en reposo (solo modo ahorro)  ·  REPOSO_TRAS_MIN=20 minutos «despierto» tras terminar una corrida
  URL_PUBLICA           dirección pública de la central (se toma sola de Railway; solo si falla)  ·  AVISAR_ARRANQUE=0 no avisar «arrancó» en cada publicación
  OCULTAR_TERMINADOS_MIN=120  minutos después de terminar para quitar solo un PC ✅ terminado de /estado (0 = no se quita solo)
"""
import hmac
import json
import os
import threading
import time
import zlib

from flask import Flask, jsonify, request

from central import Central, id_de_pc, id_texto, nombre_pc_valido, sanear_snap

VERSION = "2.17.1"      # versión de la central: se ve en /salud para comprobar que Railway publicó el cambio

MAX_BODY = 12 * 1024 * 1024            # tamaño máximo de lo que se recibe (comprimido)
MAX_DESCOMPRIMIDO = 30 * 1024 * 1024   # y descomprimido (evita "bombas" gzip)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_BODY

def _entero(nombre, defecto):
    try:
        return int(os.environ.get(nombre, defecto))
    except ValueError:
        return defecto

def _pares(texto):
    out = {}
    for par in (texto or "").split(";"):
        if "=" in par:
            k, v = par.split("=", 1)
            if k.strip() and v.strip():
                out[k.strip()] = v.strip()
    return out

def cfg_desde_entorno() -> dict:
    data_dir = os.environ.get("DATA_DIR") or ("/data" if os.path.isdir("/data") and os.access("/data", os.W_OK) else "")
    return {
        "token": os.environ.get("TELEGRAM_TOKEN", "").strip(),
        "clave_pcs": os.environ.get("CLAVE_PCS", "").strip(),
        "claves_pcs": _pares(os.environ.get("CLAVES_PCS", "")),
        "codigo_vinculacion": os.environ.get("CODIGO_VINCULACION", "").strip(),
        "chats_env": [int(x) for x in os.environ.get("CHATS_AUTORIZADOS", "").replace(" ", "").split(",") if x.lstrip("-").isdigit()],
        "anthropic_api_key": os.environ.get("ANTHROPIC_API_KEY", "").strip(),
        "modelo": os.environ.get("MODELO_IA", "claude-haiku-5-5"),
        "avisar_cada_casos": _entero("AVISAR_CADA_CASOS", 25),
        "latido_minutos": _entero("RESUMEN_CADA_MIN", 30),
        "alerta_sin_avance_minutos": _entero("ALERTA_SIN_AVANCE_MIN", 5),
        "alerta_caso_minutos": _entero("ALERTA_CASO_MIN", 10),
        "recordatorio_minutos": _entero("RECORDATORIO_MIN", 15),
        "max_avisos_off": max(2, _entero("MAX_AVISOS", 15)),
        "ocultar_terminados_min": max(0, _entero("OCULTAR_TERMINADOS_MIN", 120)),
        "offline_minutos": _entero("ALERTA_OFFLINE_MIN", 3),
        "repo_armador": os.environ.get("REPO_ARMADOR", "").strip() or "Cartera-SNet/ArmadorEsculapioTelegram",
        "zona_horaria": os.environ.get("ZONA_HORARIA", "").strip() or "America/Bogota",
        "silencio_desde": _entero("SILENCIO_DESDE", 22),
        "silencio_hasta": _entero("SILENCIO_HASTA", 6),
        "revisar_version_horas": max(0, _entero("REVISAR_VERSION_HORAS", 6)),
        "enviar_excel_al_final": os.environ.get("EXCEL_AL_FINAL", "1") != "0",
        "telegram_api": os.environ.get("TELEGRAM_API", "https://api.telegram.org"),
        "anthropic_api": os.environ.get("ANTHROPIC_API", "https://api.anthropic.com"),
        "data_dir": data_dir,
        "ahorro": os.environ.get("AHORRO", "1").strip() != "0",          # modo ahorro: AHORRO=0 lo apaga
        "reposo_s": min(3600, max(60, _entero("REPOSO_MIN", 30) * 60)),    # cada cuánto reporta un PC en reposo (minutos)
        "reposo_tras_min": max(0, _entero("REPOSO_TRAS_MIN", 20)),         # minutos «despierto» (reporte cada 15 s) después de terminar una corrida
        "url_publica": (os.environ.get("URL_PUBLICA", "").strip() or os.environ.get("RAILWAY_PUBLIC_DOMAIN", "").strip()),
        "despliegue": os.environ.get("RAILWAY_DEPLOYMENT_ID", "").strip(),
        "avisar_arranque": os.environ.get("AVISAR_ARRANQUE", "1").strip() != "0",
        "database_url": os.environ.get("DATABASE_URL", "").strip(),     # base Neon/Postgres: la clave va SOLO en Railway, nunca en el código
    }

def _log(msg, lvl="info"):
    print(f"[{time.strftime('%H:%M:%S')}] [{lvl}] {msg}", flush=True)

central = Central(cfg_desde_entorno(), log=_log)

def _avisos_de_arranque():
    c = central.cfg
    if not c["token"]:
        _log("FALTA TELEGRAM_TOKEN: la central recibe reportes pero no puede hablar con Telegram.", "warn")
    if not (c["clave_pcs"] or c["claves_pcs"]):
        _log("FALTA CLAVE_PCS: ningún PC podrá reportar.", "warn")
    if not c["codigo_vinculacion"] and not central.chats():
        _log("FALTA CODIGO_VINCULACION (y no hay CHATS_AUTORIZADOS): nadie podrá vincular un chat.", "warn")
    if c["database_url"]:
        _log("Guardo el estado en la base de datos (DATABASE_URL).", "info")
    elif not c["data_dir"]:
        _log("Sin Volume (DATA_DIR): los chats vinculados con /vincular se pierden al reiniciar; usa CHATS_AUTORIZADOS o monta un Volume.", "info")
_avisos_de_arranque()

if os.environ.get("NO_AUTOSTART") != "1" and central.api:
    central.iniciar()

import atexit
atexit.register(lambda: central.vaciar_logs_ya(5))             # lo último del log general también llega a la base
atexit.register(lambda: central._guardar(forzar=True))     # al apagarse (push, reinicio) se guarda lo último

# ── límite de intentos con clave mala, por IP ─────────────────
_fallos, _fallos_lock = {}, threading.Lock()

def _ip():
    return (request.headers.get("X-Forwarded-For") or request.remote_addr or "?").split(",")[0].strip()

def _bloqueada(ip) -> bool:
    with _fallos_lock:
        recientes = [t for t in _fallos.get(ip, []) if time.time() - t < 600]
        _fallos[ip] = recientes
        return len(recientes) >= 10

def _fallo(ip):
    with _fallos_lock:
        _fallos.setdefault(ip, []).append(time.time())

def _leer_json() -> dict:
    raw = request.get_data()
    if request.headers.get("Content-Encoding", "").lower() == "gzip":
        d = zlib.decompressobj(31)
        raw = d.decompress(raw, MAX_DESCOMPRIMIDO)
        if d.unconsumed_tail:
            raise ValueError("demasiado grande")
    j = json.loads(raw.decode("utf-8"))
    if not isinstance(j, dict):
        raise ValueError("se esperaba un objeto JSON")
    return j

def _autenticar():
    """(datos, nombre) o (None, respuesta de error)."""
    ip = _ip()
    if _bloqueada(ip):
        return None, (jsonify({"ok": False, "error": "demasiados intentos"}), 429)
    try:
        datos = _leer_json()
    except Exception:
        return None, (jsonify({"ok": False, "error": "JSON inválido"}), 400)
    nombre = nombre_pc_valido(datos.get("pc"))
    clave = request.headers.get("X-Clave") or datos.get("clave") or ""
    if not nombre or not central.clave_valida(nombre, clave):
        _fallo(ip)
        return None, (jsonify({"ok": False, "error": "clave o nombre de PC incorrectos"}), 401)
    return (datos, nombre), None

@app.route("/")
@app.route("/salud")
def salud():
    return jsonify({"ok": True, "servicio": "Central de Armador de Casos", "version": VERSION, "pcs": len(central.pcs),
                    "telegram": central.estado["conectado"], "bot": central.estado["bot"], **central.estado_disco()})

@app.route("/telegram/<secreto>", methods=["POST"])
def telegram_webhook(secreto):
    """Modo ahorro: Telegram manda aquí cada mensaje o botón. Solo vale con el secreto que la central le dio (en la dirección y en la cabecera)."""
    if not central.api:
        return "no", 404
    esperado = central.secreto_webhook()
    cab = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not (hmac.compare_digest(secreto, esperado) and hmac.compare_digest(cab, esperado)):
        return "no", 404
    upd = request.get_json(silent=True)
    if not central.recibir_update(upd):
        return "mal", 400
    return "ok"

@app.route("/api/reportar", methods=["POST"])
def reportar():
    ok, err = _autenticar()
    if err:
        return err
    datos, nombre = ok
    try:
        snap = sanear_snap(datos.get("snap"))
    except ValueError:
        return jsonify({"ok": False, "error": "snap inválido"}), 400
    version, huella = str(datos.get("version") or ""), str(datos.get("huella") or "")[:40]
    huella2 = str(datos.get("huella2") or "")[:40]
    usar, otro = central.resolver_pc(nombre, version, huella, huella2)
    if otro and otro.startswith("ID:"):                            # ese equipo ya tiene su ID y no se puede cambiar
        propio = otro[3:]
        return jsonify({"ok": False, "conflicto": True, "id_propio": propio,
                        "error": f"Este equipo ya está registrado como «{propio}»: su ID ({id_texto(propio)}) no se puede cambiar."}), 409
    if otro:                                                       # ID repetido (Armador 3.1 en adelante) y es otro equipo: no se registra
        return jsonify({"ok": False, "conflicto": True, "registrado": otro,
                        "error": f"El ID {id_texto(nombre)} ya está registrado como «{otro}»."}), 409
    resp = central.recibir_reporte(usar, snap, version, bool(datos.get("probar")), huella, huella2)
    if usar != nombre:                                             # mismo equipo con otro nombre: el Armador adopta el nombre guardado
        resp = dict(resp, nombre_oficial=usar)
    return jsonify(resp)

@app.route("/api/renombrar", methods=["POST"])
def api_renombrar():
    """El Armador, al pulsar «Conectar» con un nombre nuevo para un PC que ya estaba registrado (mismo ID), pide que la central cambie
    el nombre registrado por el que escribió el usuario en ese PC."""
    ok, err = _autenticar()
    if err:
        return err
    datos, nuevo = ok
    desde = " ".join(str(datos.get("desde") or "").split())[:60]
    if not desde:
        return jsonify({"ok": False, "error": "falta el nombre registrado"}), 400
    if id_de_pc(nuevo) != id_de_pc(desde):
        return jsonify({"ok": False, "error": "el ID debe ser el mismo"}), 400
    if nuevo == desde:
        return jsonify({"ok": True, "cambiado": False})
    huella = str(datos.get("huella") or "")[:40]
    mismo = central.mismo_equipo(desde, huella)
    ok, err = central.renombrar_pc(desde, nuevo, alias=False)
    if not ok:
        return jsonify({"ok": False, "error": err}), 409
    central.avisar_renombrado(desde, nuevo, mismo)
    return jsonify({"ok": True, "cambiado": True, "mismo_equipo": mismo})

@app.route("/api/nombre", methods=["POST"])
def nombre_pc():
    """El Armador pregunta, al guardar el nombre de un PC: ¿ese ID ya está registrado con otro nombre? (el programa responde «¿eres tú?»)"""
    ok, err = _autenticar()
    if err:
        return err
    _datos, nombre = ok
    registrado = central.nombre_con_mismo_id(nombre)
    propio = central.id_propio(nombre, str(_datos.get("huella2") or "")[:40])      # ¿este equipo ya tiene registrado OTRO ID? (el ID no se cambia)
    return jsonify({"ok": True, "id": id_texto(nombre), "registrado": registrado,
                    "mismo_pc": central.mismo_equipo(registrado, str(_datos.get("huella") or "")[:40]), "id_propio": propio})

@app.route("/api/foto-parada", methods=["POST"])
def foto_parada():
    """Armador 3.17.3: el PC manda UNA foto de su pantalla en el instante en que el robot se detuvo (error o parada del usuario).
    La central la reenvía a los chats vinculados y NO la guarda."""
    ok, err = _autenticar()
    if err:
        return err
    datos, nombre = ok
    arch = datos.get("archivo_b64")
    if not isinstance(arch, str) or not arch or len(arch) > 3_000_000:
        return jsonify({"ok": False, "error": "foto inválida"}), 400
    return jsonify(central.recibir_foto_parada(nombre, arch, str(datos.get("nombre_archivo") or "pantalla.jpg"),
                                               str(datos.get("motivo") or ""), bool(datos.get("por_error"))))

@app.route("/api/resultado", methods=["POST"])
def resultado():
    ok, err = _autenticar()
    if err:
        return err
    datos, nombre = ok
    arch = datos.get("archivo_b64")
    if arch is not None and not isinstance(arch, str):
        return jsonify({"ok": False, "error": "archivo inválido"}), 400
    r = central.recibir_resultado(nombre, str(datos.get("id") or ""), bool(datos.get("ok")), datos.get("datos"),
                                  arch, str(datos.get("nombre_archivo") or "reporte.xlsx"))
    return jsonify(r)

if __name__ == "__main__":          # solo para pruebas locales; en Railway corre gunicorn (ver Procfile)
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
