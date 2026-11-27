"""
CENTRAL de Armador de Casos (multi-PC).

 - Recibe de cada PC (HTTP) una foto de su estado y le devuelve órdenes pendientes (detener, pedir Excel, listar archivos).
 - Es la ÚNICA que habla con Telegram: avisos con el nombre del PC, preguntas en lenguaje libre sobre uno o todos los PC.
 - Detecta PC que dejan de reportar (apagados, sin internet, programa cerrado).
 - Solo responde a los chats vinculados con el código de vinculación. El token vive solo aquí (variable de entorno).
"""
import base64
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
from datetime import datetime
from pathlib import Path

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
        "caso_actual": _txt(s.get("caso_actual"), 12) or None,
        "indice_actual": _ent(s.get("indice_actual"), None) if s.get("indice_actual") is not None else None,
        "lista": [_txt(c, 12) for c in lista("lista", 20000)],
        "completadas": [_txt(c, 12) for c in lista("completadas", 20000)],
        "exitosos": [{"caso": _txt(e.get("caso"), 12), "tiempo": _txt(e.get("tiempo"), 12), "detalle": _txt(e.get("detalle"), 120)} for e in dicts("exitosos", 5000)],
        "errores": [{"caso": _txt(e.get("caso"), 12), "motivo": _limpiar_rutas(_txt(e.get("motivo"), 300))} for e in dicts("errores", 2000)],
        "advertencias": [{"caso": _txt(e.get("caso"), 12), "detalle": _limpiar_rutas(_txt(e.get("detalle"), 300))} for e in dicts("advertencias", 2000)],
        "faltantes": [{"caso": _txt(e.get("caso"), 12), "falta": _txt(e.get("falta"), 160)} for e in dicts("faltantes", 5000)],
        "logs": [{"ts": _txt(e.get("ts"), 8), "msg": _limpiar_rutas(_txt(e.get("msg"), 300)), "level": _txt(e.get("level"), 8)} for e in dicts("logs", 120)],
        "log_total": _ent(s.get("log_total")),
        "ruta_descargas": _limpiar_rutas(_txt(s.get("ruta_descargas"), 200)),
    }

def snap_vacia():
    return sanear_snap({})

def nombre_pc_valido(n) -> str:
    n = re.sub(r"[^\w .\-]+", "", str(n or "")).strip()[:40]
    return n

def _clave_natural(t):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", str(t))]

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
        self.estado = {"conectado": False, "bot": "", "ultimo_error": ""}
        self._stop = threading.Event()
        self._salida = queue.Queue()
        self._pend_detener = {}
        self._intentos, self._aviso_privado, self._aviso_bloqueo = {}, {}, {}
        self._hist, self._ult_ia = {}, {}
        self._ia_uso = {"fecha": "", "n": 0}
        self._t_msg = ahora()
        self._t_inicio, self._arranque_avisado = ahora(), False
        self._sucio, self._t_guardado = False, 0.0
        self._cargar()

    # ── persistencia (si hay Volume en Railway; si no, solo vive en memoria) ──
    def _ruta_datos(self):
        d = self.cfg.get("data_dir")
        return Path(d) / "central.json" if d else None

    def _cargar(self):
        ruta = self._ruta_datos()
        if not ruta or not ruta.exists():
            return
        try:
            d = json.loads(ruta.read_text(encoding="utf-8"))
        except Exception:
            return
        self.chats_dato = set(int(c) for c in d.get("chats", []) if str(c).lstrip("-").isdigit())
        aj = d.get("ajustes", {})
        for k in ("avisar_cada_casos", "latido_minutos", "alerta_sin_avance_minutos"):
            if k in aj:
                self.cfg[k] = _ent(aj[k], self.cfg.get(k))
        self.avisos_activos = bool(aj.get("avisos_activos", True))
        for nombre, v in (d.get("pcs") or {}).items():
            pc = Pc(nombre)
            pc.last_seen, pc.version = _flt(v.get("last_seen")), _txt(v.get("version"), 20)
            pc.corria = pc.avisar_offline = bool(v.get("corriendo"))
            self.pcs[nombre] = pc

    def _guardar(self, forzar=False):
        ruta = self._ruta_datos()
        if not ruta or not (self._sucio or forzar):
            return
        if not forzar and self.ahora() - self._t_guardado < 10:
            return
        try:
            ruta.parent.mkdir(parents=True, exist_ok=True)
            with self.lock:
                d = {"chats": sorted(self.chats_dato),
                     "ajustes": {"avisos_activos": self.avisos_activos, **{k: self.cfg.get(k) for k in ("avisar_cada_casos", "latido_minutos", "alerta_sin_avance_minutos")}},
                     "pcs": {n: {"last_seen": p.last_seen, "version": p.version, "corriendo": self._corriendo(p)} for n, p in self.pcs.items()}}
            tmp = Path(str(ruta) + ".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, ruta)
            self._sucio, self._t_guardado = False, self.ahora()
        except Exception as e:
            self.log(f"No se pudo guardar el estado: {e}", "warn")

    # ── chats y mensajes salientes ────────────────────────────
    def chats(self):
        return sorted(self.chats_env | self.chats_dato)

    def _enviar(self, chat, texto):
        self._salida.put(("msg", chat, texto))

    def _enviar_doc(self, chat, nombre, datos, caption=""):
        self._salida.put(("doc", chat, nombre, datos, caption))

    def notificar(self, texto, forzar=False):
        if not forzar and not self.avisos_activos:
            return
        for chat in self.chats():
            self._enviar(chat, texto)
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
        espera = 1.5
        for intento in range(10):
            try:
                if item[0] == "msg":
                    self.api.send_message(item[1], item[2])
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
                    {"command": "estado", "description": "Cómo van todos los PC"}, {"command": "pcs", "description": "PC conectados"},
                    {"command": "errores", "description": "Errores de la corrida"}, {"command": "faltantes", "description": "Casos sin HS/OGA"},
                    {"command": "excel", "description": "Pedir el Excel"}, {"command": "detener", "description": "Detener un PC"},
                    {"command": "ayuda", "description": "Qué puedo preguntar"}]}, timeout=15)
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
        self.notificar("🟢 La central de avisos arrancó (o se reinició). Vigilo los PC y te aviso sola; no necesitas escribir comandos.")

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

    def recibir_reporte(self, nombre, snap, version="", probar=False) -> dict:
        ahora = self.ahora()
        with self.lock:
            pc = self.pcs.get(nombre)
            if pc is None:
                pc = self.pcs[nombre] = Pc(nombre)
                self.notificar(f"🆕 Se conectó un PC nuevo: {nombre}.") if self.chats() else None
            volvio = pc.offline
            pc.snap, pc.last_seen, pc.version = snap, ahora, _txt(version, 20)
            pc.avisar_offline, pc.offline = True, False
            if volvio:
                if pc.av:
                    pc.av.update(t_act=ahora, t_caso=ahora)
                self.notificar(f"✅ {nombre} volvió a reportar.")
            self._tick_pc(pc)           # se evalúa CADA foto: un inicio o un fin no se escapa entre dos revisiones
            cmds, pc.cmds = pc.cmds, []
            for c in cmds:
                c["entregado"] = ahora
                pc.enviados[c["id"]] = c
            self._sucio = True
        if probar:
            self.notificar(f"✅ Prueba desde «{nombre}»: la central recibe sus reportes ({len(self.chats())} chat(s) vinculado(s)).", forzar=True)
        return {"ok": True, "hora": ahora, "intervalo": 5 if snap["running"] else 15,
                "comandos": [{"id": c["id"], "tipo": c["tipo"], "args": c["args"]} for c in cmds]}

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
        msg = upd.get("message") or {}
        chat = (msg.get("chat") or {}).get("id")
        texto = (msg.get("text") or "").strip()
        if chat is None or not texto:
            return
        if chat not in self.chats():
            self._no_autorizado(chat, texto)
            return
        r = self.responder(chat, texto)
        if r:
            self._enviar(chat, r)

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
                                   f"(Tu chat id es {chat}. Si en Railway no tienes un Volume, agrégalo a la variable CHATS_AUTORIZADOS para que no se pierda al reiniciar.)\n\n" + self._r_ayuda())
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
        if chat in self._pend_detener:                              # ¿confirma detener?
            desde, nombres = self._pend_detener.pop(chat)
            n = _norm(t)
            if self.ahora() - desde < 60:
                if n in ("si", "confirmo", "dale", "ok", "yes", "claro", "hazlo", "si detener", "si deten", "si para", "si por favor", "si detenlo", "si detenlos"):
                    return self._ejecutar_detener(chat, nombres)
                if n in ("no", "cancelar", "cancela", "no gracias", "mejor no"):
                    return "👍 Listo, no detengo nada."
        if t.startswith("/"):
            cmd, arg = self._comando(t)
            return self._por_comando(chat, cmd, arg)
        n = _norm(t)
        r = self._ajustes_por_texto(n)
        if r:
            return r
        return self._por_texto(chat, t, n)

    def _por_comando(self, chat, cmd, arg):
        n_arg = _norm(arg)
        if cmd in ("start", "ayuda", "help", "menu"):
            return self._r_ayuda()
        if cmd == "vincular":
            return "Este chat ya está vinculado ✅"
        if cmd == "desvincular":
            with self.lock:
                self.chats_dato.discard(chat); self._sucio = True
            self._guardar(forzar=True)
            return "🔓 Chat desvinculado. Ya no recibirás avisos." + ("" if chat not in self.chats_env else " (Sigue autorizado por la variable CHATS_AUTORIZADOS de Railway.)")
        if cmd == "olvidar":
            for p in self._pcs_mencionados(n_arg):
                with self.lock:
                    self.pcs.pop(p.nombre, None); self._sucio = True
                return f"🗑️ Olvidé el PC «{p.nombre}» (volverá a aparecer si reporta de nuevo)."
            return "Dime cuál: /olvidar Valle 1"
        if cmd == "caso":
            c = numeros_caso(arg)
            return self._r_casos(chat, c) if c else "Escribe el número: /caso 499330"
        if cmd == "ia":
            return self._ia(chat, arg) or "No hay clave de IA configurada en la central (variable ANTHROPIC_API_KEY)."
        if cmd == "avisos":
            a = arg.lower()
            if a in ("on", "si", "sí", "activar", "1"):
                self.avisos_activos = True; self._sucio = True
                return "🔔 Avisos automáticos activados."
            if a in ("off", "no", "silenciar", "0"):
                self.avisos_activos = False; self._sucio = True
                return "🔕 Avisos automáticos silenciados (sigo respondiendo tus preguntas)."
            return f"Avisos: {'activados 🔔' if self.avisos_activos else 'silenciados 🔕'}. Usa /avisos on o /avisos off."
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
    def _r_ayuda(self):
        return ("🤖 Soy el asistente de Armador de Casos. Veo todos los PC conectados. Pregúntame con tus palabras, por ejemplo:\n"
                "• «¿cómo van todos?» / «¿cómo va Valle 1?» / «¿qué PC están en línea?»\n"
                "• «¿en qué caso está?» / «¿cuánto falta?» / «¿a qué hora termina?»\n"
                "• «¿hay errores?» / «¿qué casos no traen historia del servicio?»\n"
                "• «¿qué pasó con el 456269?» (te digo en qué PC está)\n"
                "• «pásame el Excel de Valle 1» · «últimos mensajes de Valle 2»\n"
                "• «para Valle 1» / «para todos» (pide confirmación)\n"
                "• «¿cómo funciona…?» / «¿qué significa…?»: te explico el proceso\n"
                "• «avísame cada 10 casos» · «silencia los avisos»\n"
                "Comandos: /estado /pcs /errores /faltantes /pendientes /caso N /excel /log /detener /avisos on|off")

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
        if pc.snap is None:
            return f"• {pc.nombre} — sin datos ({self._estado_conexion(pc)})"
        s = pc.snap
        n = self.f._num(s)
        if pc.offline:
            return f"• {pc.nombre} — 🔌 {self._estado_conexion(pc)} · último dato: {n['procesados']}/{n['total']}"
        if s["running"]:
            extra = f" · quedan ~{n['restantes']} ≈ {_fmt_dur(n['eta'])}" if n["eta"] else ""
            return f"• {pc.nombre} — 🔄 caso {s.get('caso_actual') or '?'} ({s.get('indice_actual') or '?'}/{n['total']}) · ✅{n['ok']} ❌{n['err']}{extra}"
        if s["total"]:
            return f"• {pc.nombre} — {'🏁 terminó' if s['finished'] else '⏸️ detenido'}: {n['procesados']}/{n['total']} · ✅{n['ok']} ❌{n['err']}"
        return f"• {pc.nombre} — 💤 en reposo"

    def _r_pcs(self):
        pcs = self._orden_pcs(self.pcs.values())
        if not pcs:
            return ("Todavía no se ha conectado ningún PC. En cada PC: botón Telegram → URL de la central, clave y un nombre (ej. «Valle 1»).")
        en_linea = [p for p in pcs if not p.offline and p.last_seen is not None and p.snap is not None]
        marcha = [p for p in en_linea if p.snap["running"]]
        l = [f"🖥️ {len(pcs)} PC registrado(s): {len(en_linea)} en línea ({len(marcha)} en marcha), {len(pcs) - len(en_linea)} sin reportar."]
        for p in pcs:
            l.append(self._linea_pc(p) + (f" · {self._estado_conexion(p)}" if not p.offline and p.last_seen is not None else "") + (f" · v{p.version}" if p.version else ""))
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
            en_marcha = sum(1 for p in targets if p.snap and p.snap["running"] and not p.offline)
            sin = sum(1 for p in targets if p.offline or p.snap is None)
            return f"🖥️ {len(targets)} PC · {en_marcha} en marcha · {sin} sin reportar\n" + "\n".join(self._linea_pc(p) for p in targets)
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
            return "Ese PC no está reportando ahora mismo (" + ", ".join(p.nombre for p in off) + "); no puedo pedirle el Excel."
        for p in con:
            self._encolar(p.nombre, "excel", chat)
        return f"📎 Pidiendo el Excel a {', '.join('«' + p.nombre + '»' for p in con)}… te llega en unos segundos."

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
        L = [f"Hora actual: {datetime.fromtimestamp(self.ahora()).strftime('%Y-%m-%d %H:%M')}", f"PC registrados: {len(pcs)}"]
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
        hoy = datetime.fromtimestamp(ahora).strftime("%Y-%m-%d")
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
            with self.lock:
                self._vigilar_conexion(pc, ahora, off_min, recordar)
                self._tick_pc(pc)
        self._vencer_ordenes(pcs, ahora)
        latido = int(self.cfg.get("latido_minutos") or 0)
        marcha = [p for p in pcs if p.snap and p.snap["running"] and not p.offline]
        if marcha and latido and ahora - self._t_msg >= latido * 60:
            self.notificar("💓 Resumen de los PC en marcha:\n" + "\n".join(self._linea_pc(p) for p in self._orden_pcs(marcha)))

    def _vencer_ordenes(self, pcs, ahora):
        """Órdenes que el PC nunca recogió o nunca contestó (apagado, sin internet): avisa y las descarta."""
        for pc in pcs:
            vencidas = [c for c in pc.cmds if ahora - c["t"] > 120] + [c for c in pc.enviados.values() if ahora - c["entregado"] > 120]
            for c in vencidas:
                if c in pc.cmds:
                    pc.cmds.remove(c)
                pc.enviados.pop(c["id"], None)
                chats = [c["chat"]] if c.get("chat") is not None else self.chats()
                for chat in chats:
                    self._enviar(chat, f"⌛ «{pc.nombre}» no respondió a la orden «{c['tipo']}» (¿sin conexión o con el programa cerrado?).")

    @staticmethod
    def _corriendo(pc) -> bool:
        return bool(pc.snap["running"]) if pc.snap is not None else pc.corria

    def _vigilar_conexion(self, pc, ahora, off_min, recordar):
        """PC que deja de reportar (y recordatorio mientras siga así con una corrida sin terminar)."""
        if pc.last_seen is None or not off_min:
            return
        sin = ahora - pc.last_seen
        if not pc.offline:
            # tras un reinicio de la central se da el mismo margen a los PC antes de darlos por caídos
            if ahora - max(pc.last_seen, self._t_inicio) <= off_min * 60:
                return
            pc.offline, pc.t_aviso_off = True, ahora
            if pc.avisar_offline:
                estado = ""
                if self._corriendo(pc):
                    estado = "\n⚠️ Tenía una corrida en marcha"
                    if pc.snap:
                        n = self.f._num(pc.snap)
                        estado += f": caso {pc.snap.get('caso_actual') or '?'}, {n['procesados']} de {n['total']}"
                    estado += "."
                self.notificar(f"🔌 «{pc.nombre}» dejó de reportar hace {_fmt_dur(sin)}. ¿Se apagó, perdió internet o cerraron el programa?{estado}")
        elif pc.avisar_offline and recordar and self._corriendo(pc) and ahora - pc.t_aviso_off >= recordar * 60:
            pc.t_aviso_off = ahora
            self.notificar(f"🔌 «{pc.nombre}» sigue sin reportar (hace {_fmt_dur(sin)}) y dejó una corrida sin terminar. Revisa ese PC.")

    def _linea_base(self, snap, n, ahora):
        return {"running": snap["running"], "n_err": len(snap["errores"]), "n_adv": len(snap["advertencias"]), "ult_n": n["procesados"],
                "nlog": snap["log_total"], "proc": n["procesados"], "total": n["total"], "inicio": snap["inicio_ts"],
                "t_act": ahora, "t_aviso": ahora, "stall": False,
                "caso": (snap.get("caso_actual"), n["procesados"]), "t_caso": ahora, "t_aviso_caso": None,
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
            av["stall"], av["t_act"] = False, ahora
        caso = (snap.get("caso_actual"), n["procesados"])
        if caso != av["caso"]:
            retomo = retomo or av["t_aviso_caso"] is not None
            av.update(caso=caso, t_caso=ahora, t_aviso_caso=None)
        av.update(nlog=nlog, proc=n["procesados"], total=n["total"], running=running)
        pc.corria = running

        if inicio or relampago:                                # ▶️ inicio
            retomo = False
            av.update(n_err=0, n_adv=0, ult_n=0, stall=False, stop=False, t_act=ahora, t_caso=ahora, t_aviso_caso=None,
                      inicio=snap["inicio_ts"])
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
        if len(errs) < av["n_err"]:
            av["n_err"] = 0
        if len(errs) > av["n_err"]:                            # ❌ errores nuevos
            nuevos = errs[av["n_err"]:]
            av["n_err"] = len(errs)
            if len(nuevos) <= 3:
                for e in nuevos:
                    self.notificar(p + f"❌ caso {e['caso']}: {_limpiar_rutas(e['motivo'])[:200]}")
            else:
                self.notificar(p + f"❌ {len(nuevos)} errores nuevos: " + ", ".join(e["caso"] for e in nuevos[:6]) + " … Pregunta «errores de " + pc.nombre + "» para el detalle.")
        adv = snap["advertencias"]
        if len(adv) < av["n_adv"]:
            av["n_adv"] = 0
        if len(adv) > av["n_adv"]:                             # ⚠️ advertencias nuevas
            nuevos = adv[av["n_adv"]:]
            av["n_adv"] = len(adv)
            self.notificar(p + "⚠️ " + "\n⚠️ ".join(f"caso {a['caso']}: {_limpiar_rutas(a['detalle'])[:150]}" for a in nuevos[:3])
                           + (f"\n…y {len(nuevos) - 3} más." if len(nuevos) > 3 else ""))

        cada = int(self.cfg.get("avisar_cada_casos") or 0)
        if running and cada and n["procesados"] - av["ult_n"] >= cada:   # 📊 avance cada N
            av["ult_n"] = n["procesados"]
            self.notificar(p + "📊 " + f._r_estado(snap))

        if running:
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

        mudo = int(self.cfg.get("alerta_sin_avance_minutos") or 0)
        if mudo and ahora - av["t_act"] >= mudo * 60 and (not av["stall"] or ahora - av["t_aviso"] >= mudo * 60):
            sigue = "sigue " if av["stall"] else ""
            av["stall"], av["t_aviso"] = True, ahora
            self.notificar(p + f"🚨 {sigue}sin avance hace {_fmt_dur(ahora - av['t_act'])} (caso {caso}, {etapa_desde_logs(logs)}).\n"
                           f"Último mensaje: «{ultimo}». Puede haberse trabado o perdido el foco: revisa ese PC.")
            return

        tope = int(self.cfg.get("alerta_caso_minutos") or 0)
        if (tope and not av["stall"] and ahora - av["t_caso"] >= tope * 60
                and (av["t_aviso_caso"] is None or ahora - av["t_aviso_caso"] >= tope * 60)):
            av["t_aviso_caso"] = ahora
            self.notificar(p + f"🐢 lleva {_fmt_dur(ahora - av['t_caso'])} en el mismo caso ({caso}): hay actividad pero no avanza.\n"
                           f"Último mensaje: «{ultimo}». Revisa ese PC.")

    def _avisar_fin(self, pc, snap, n, detenida, antes=None):
        p = f"🖥️ {pc.nombre}: "
        if not snap["total"]:                                  # el programa volvió «en blanco»: se cerró, falló o se reinició
            iba = f" Iba en {antes[0]} de {antes[1]} casos." if antes else ""
            self.notificar(p + ("🛑 corrida detenida." if detenida else
                                "⛔ corrida INTERRUMPIDA: el programa se reinició o se borró la corrida sin terminarla.") + iba + " Revisa ese PC.")
            return
        hechos = set(snap["completadas"]) | {e["caso"] for e in snap["errores"]}
        incompleta = n["procesados"] < n["total"] and (not snap["lista"] or any(c not in hechos for c in snap["lista"]))
        if detenida:
            titulo = "🛑 corrida detenida."
        elif incompleta:
            titulo = f"⛔ corrida INTERRUMPIDA antes de terminar (quedó en el caso {snap.get('caso_actual') or '?'}). Revisa ese PC."
        else:
            titulo = "🏁 corrida finalizada."
        partes = [p + titulo, self.f._linea_estado(snap, n)]
        if n["transcurrido"] is not None:
            partes.append(f"Duración: {_fmt_dur(n['transcurrido'])}.")
        if snap["errores"]:
            partes.append("Errores: " + ", ".join(e["caso"] for e in snap["errores"][:10]) + (" …" if len(snap["errores"]) > 10 else ""))
        self.notificar("\n".join(partes))
        if self.cfg.get("enviar_excel_al_final", True) and (snap["exitosos"] or snap["errores"]):
            self._encolar(pc.nombre, "excel", None)            # el PC lo recibe en su reporte y se manda a todos los chats
