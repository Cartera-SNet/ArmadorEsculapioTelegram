"""
Motor compartido de la CENTRAL de Armador de Casos: cliente de Telegram, conocimiento del proceso,
intenciones en lenguaje libre y formato de las respuestas a partir de la foto de estado de un PC.
"""
import json
import re
import secrets
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime

def _norm(t) -> str:
    """minúsculas, sin tildes ni signos (conserva '/')."""
    t = unicodedata.normalize("NFD", str(t or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^\w/ ]+", " ", t)).strip()

def _parse_tiempo(t):
    """'01:29' (mm:ss) o '1:02:03' (h:mm:ss) → segundos. None si no es un tiempo."""
    m = re.fullmatch(r"(\d+):(\d{2})(?::(\d{2}))?", str(t or "").strip())
    if not m:
        return None
    a, b, c = m.groups()
    return int(a) * 3600 + int(b) * 60 + int(c) if c is not None else int(a) * 60 + int(b)

def _fmt_dur(seg) -> str:
    if seg is None:
        return "—"
    seg = int(max(seg, 0))
    if seg < 60:
        return f"{seg} s"
    if seg < 3600:
        return f"{seg // 60} min {seg % 60:02d} s" if seg < 600 else f"{seg // 60} min"
    h, m = divmod(seg // 60, 60)
    return f"{h} h {m:02d} min"

def _limpiar_rutas(texto: str) -> str:
    """C:\\Users\\nombre\\… → C:\\Users\\…\\… (no mandar el usuario de Windows fuera del PC)."""
    return re.sub(r"(?i)([a-z]:\\users\\)[^\\\s]+", r"\1…", texto or "")

def etapa_desde_logs(logs) -> str:
    """Descripción amable de lo que está haciendo el bot, según los últimos mensajes del registro."""
    patrones = [
        (r"Foco perdido", "recuperando el foco de Esculapio"),
        (r"Armando carpeta|organizado|Carpeta del caso", "organizando la carpeta del caso"),
        (r"Cerrada ventana del Explorador|Saliendo de Soportes|Soportes sigue abierta|Ventana de Soportes", "saliendo de Soportes"),
        (r"Esperando descarga|Iniciando descarga|Popup|Descarga completada", "descargando los soportes"),
        (r"Confirmado 'Todos'|Ejecutando Tab", "confirmando 'Todos' y yendo a Descargar Soportes"),
        (r"Árbol de Soportes|Seleccionando Todos|Soportes disponibles|Lista de soportes|No encontrado", "leyendo la lista de Soportes"),
        (r"Navegando a Soportes|Seleccionando tipo|Label 'No Factura'|No Factura", "abriendo Soportes"),
        (r"Escribiendo numero de caso", "escribiendo el número de caso en Esculapio"),
        (r"Preparando siguiente caso|completado \(", "pasando al siguiente caso"),
    ]
    for entrada in reversed(list(logs)[-25:]):
        msg = entrada.get("msg", "")
        for pat, etapa in patrones:
            if re.search(pat, msg):
                return etapa
    return "trabajando"

class ErrorTelegram(Exception):
    def __init__(self, msg, codigo=None):
        super().__init__(msg)
        self.codigo = codigo

class API:
    """Cliente mínimo de la Bot API de Telegram (urllib). El token nunca aparece en los errores."""
    def __init__(self, token: str, base: str = "https://api.telegram.org"):
        self.token, self.base = token, base.rstrip("/")

    def _limpio(self, s) -> str:
        return str(s).replace(self.token, "***") if self.token else str(s)

    def _enviar(self, req, timeout):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                cuerpo = r.read()
        except urllib.error.HTTPError as e:
            try:
                j = json.loads(e.read())
                raise ErrorTelegram(j.get("description") or f"HTTP {e.code}", e.code)
            except ValueError:
                raise ErrorTelegram(f"HTTP {e.code}", e.code)
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            raise ErrorTelegram(self._limpio(e), None)
        j = json.loads(cuerpo)
        if not j.get("ok"):
            raise ErrorTelegram(j.get("description") or "error", j.get("error_code"))
        return j["result"]

    def llamar(self, metodo: str, datos=None, timeout: int = 30):
        req = urllib.request.Request(f"{self.base}/bot{self.token}/{metodo}",
                                     data=json.dumps(datos or {}).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        return self._enviar(req, timeout)

    def get_me(self):
        return self.llamar("getMe", timeout=15)

    def get_updates(self, offset, espera: int = 20):
        return self.llamar("getUpdates", {"offset": offset, "timeout": espera, "allowed_updates": ["message", "callback_query"]},
                           timeout=espera + 15)

    def send_message(self, chat_id, texto: str, botones=None):
        """botones: lista de {"text": ..., "callback_data": ...} (una fila de botones bajo el último trozo del mensaje)."""
        texto = texto or ""
        partes, actual = [], ""
        for linea in texto.split("\n"):
            if len(actual) + len(linea) + 1 > 3800:
                partes.append(actual)
                actual = ""
            actual += linea + "\n"
        if actual.strip() or not partes:
            partes.append(actual)
        for i, p in enumerate(partes):
            datos = {"chat_id": chat_id, "text": p.rstrip() or "…", "disable_web_page_preview": True}
            if botones and i == len(partes) - 1:
                filas = [list(f) for f in botones] if isinstance(botones[0], (list, tuple)) else [list(botones)]   # una fila o varias
                datos["reply_markup"] = {"inline_keyboard": filas}
            self.llamar("sendMessage", datos, timeout=20)

    def responder_boton(self, callback_id, texto: str = ""):
        """Quita el «cargando…» del botón que se pulsó (y muestra un aviso corto)."""
        return self.llamar("answerCallbackQuery", {"callback_query_id": callback_id, "text": (texto or "")[:190]}, timeout=15)

    def quitar_botones(self, chat_id, message_id):
        return self.llamar("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": message_id,
                                                      "reply_markup": {"inline_keyboard": []}}, timeout=15)

    def send_document(self, chat_id, nombre: str, datos: bytes, caption: str = ""):
        borde = "----armador" + secrets.token_hex(8)
        def campo(k, v):
            return (f'--{borde}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n').encode("utf-8")
        cuerpo = campo("chat_id", chat_id) + (campo("caption", caption[:1000]) if caption else b"")
        cuerpo += (f'--{borde}\r\nContent-Disposition: form-data; name="document"; filename="{nombre}"\r\n'
                   f'Content-Type: application/octet-stream\r\n\r\n').encode("utf-8") + datos + f"\r\n--{borde}--\r\n".encode()
        req = urllib.request.Request(f"{self.base}/bot{self.token}/sendDocument", data=cuerpo,
                                     headers={"Content-Type": f"multipart/form-data; boundary={borde}"}, method="POST")
        return self._enviar(req, 60)

    def send_photo(self, chat_id, nombre: str, datos: bytes, caption: str = ""):
        """Manda una imagen como foto (se ve directo en el chat, sin descargarla)."""
        borde = "----armador" + secrets.token_hex(8)
        def campo(k, v):
            return (f'--{borde}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n').encode("utf-8")
        cuerpo = campo("chat_id", chat_id) + (campo("caption", caption[:1000]) if caption else b"")
        cuerpo += (f'--{borde}\r\nContent-Disposition: form-data; name="photo"; filename="{nombre}"\r\n'
                   f'Content-Type: image/jpeg\r\n\r\n').encode("utf-8") + datos + f"\r\n--{borde}--\r\n".encode()
        req = urllib.request.Request(f"{self.base}/bot{self.token}/sendPhoto", data=cuerpo,
                                     headers={"Content-Type": f"multipart/form-data; boundary={borde}"}, method="POST")
        return self._enviar(req, 60)


# ─────────────────────────────────────────────────────────────
# CONOCIMIENTO DEL PROCESO (sirve para las respuestas por reglas y como contexto para la IA)
# Cada tema: (id, patrones que lo activan, texto)
# ─────────────────────────────────────────────────────────────
KB = [
 ("que_es", [r"que es (el |este |esto |un )?(armador|programa|bot|esto)\b", r"para que sirve", r"que hace el (programa|bot)", r"\barmador\b", r"de que (trata|va)", r"como funciona (esto|el programa|el bot|todo)", r"explica(me)? (el )?(programa|todo|esto)"],
  "Armador de Casos (de SIS – Servicios Integrales en Sistemas) maneja Esculapio (DBmedico) como lo haría una persona: "
  "para cada caso de la plantilla escribe el número, abre 'Soportes', elige 'Todos', descarga los soportes y deja la carpeta "
  "del caso organizada. Al final entrega un Excel con lo descargado, lo que falló y los casos con faltantes."),
 ("flujo", [r"\bpasos?\b", r"\bflujo\b", r"\bproceso\b", r"que hace con cada caso", r"\betapas?\b", r"paso a paso"],
  "Por cada caso: 1) escribe el número en Esculapio; 2) navega a Soportes y selecciona el tipo 'Todos'; 3) lee la lista de "
  "Soportes que muestra el panel izquierdo (para revisar si trae Historia del servicio y Orden que generó la atención); "
  "4) confirma 'Todos' y pulsa 'Descargar Soportes'; 5) espera la descarga y cierra los avisos de Esculapio; 6) sale de "
  "Soportes y cierra el Explorador si Esculapio lo abrió; 7) organiza la carpeta del caso; 8) pasa al siguiente. "
  "Cada caso tiene hasta 2 intentos de descarga."),
 ("carpetas", [r"carpeta", r"donde (quedan|guarda|estan|dejo)", r"estructura", r"subcarpeta", r"ruta", r"archivos? (finales|quedan)"],
  "Resultado por caso: <Ruta_Descargas>\\<IPS>\\<caso>\\ con los PDF SUELTOS (por separado, sin subcarpetas) y una única "
  "subcarpeta JSON con los .json. Ejemplo: CMVS\\499330\\HEV_900847382_499330-1.pdf y CMVS\\499330\\JSON\\4993301.json. "
  "La <IPS> (p. ej. CMVS) la crea Esculapio."),
 ("nombres", [r"nombre", r"renombr", r"repetid", r"duplicad", r"pdf\.pdf", r"extension", r"prefijo"],
  "Reglas de nombres: no se cambia ningún nombre salvo '.pdf.pdf' → '.pdf'. Lo que viene en subcarpetas (1, 2, Resultados1, "
  "Medicamentos…) sube a la carpeta del caso. Si dos archivos se llaman igual y su contenido es distinto, a cada uno se le "
  "antepone el nombre de su carpeta (ej. 1_FurIps_499330.pdf y 2_FurIps_499330.pdf) y el caso queda con una nota en el Excel; "
  "si son idénticos queda una sola copia. Si un caso se repite, lo recién descargado reemplaza a lo anterior."),
 ("json", [r"json", r"trazabilidad"],
  "Los archivos .json del caso (por ejemplo 4993301.json = caso + consecutivo) se juntan en la subcarpeta JSON del caso. "
  "Esculapio los usa para 'Enviar Trazabilidad'."),
 ("imagenes", [r"imagen", r"jpg", r"png", r"tif", r"foto"],
  "Cada imagen que baje Esculapio (jpg, png, tif, bmp) se convierte en su propio PDF; la imagen original se borra solo si "
  "el PDF quedó bien."),
 ("excel", [r"excel", r"reporte", r"hojas?", r"informe", r"xlsx", r"resultados"],
  "El Excel tiene 3 hojas: 'Descargados' (Numero_Caso, Observación; la observación está vacía si todo salió bien), "
  "'No descargados' (Numero_Caso, Motivo) y 'Faltantes' (Numero_Caso, Qué falta). Se guarda solo al terminar en "
  "downloads\\sesion_...\\reporte_resultados.xlsx y también con el botón 'Exportar Resultados Excel'."),
 ("faltantes", [r"faltante", r"historia del servicio", r"orden que genero", r"\bhs\b", r"\boga\b", r"lista de soportes", r"que falta"],
  "Hoja 'Faltantes': casos cuya lista de Soportes (panel izquierdo, al llegar a 'Todos') no trae 'Historia del servicio (HS)' "
  "y/o 'Orden que generó la atención (OGA)'. Solo se revisa que el ítem exista en la lista, no su contenido. Si no se pudo "
  "leer la lista, sale 'No se pudo leer la lista de Soportes'. No frena la descarga."),
 ("errores", [r"por que (fallo|falla|dio error)", r"tipos? de error", r"motivos?", r"causa", r"que hago (si|con)", r"no se descargo", r"reintent"],
  "Motivos típicos de error: 'No se encontró la carpeta del caso…' (Esculapio guardó en otra ruta o no descargó), "
  "'No se pudo organizar la carpeta del caso…', 'Falta Ruta_Descargas en la plantilla', 'No se pudo completar después de "
  "2 intentos' (falló la descarga dos veces). Si falla solo el paso de organizar, NO se vuelve a descargar: al reanudar se "
  "reintenta solo ese paso. Para repetir casos fallidos se carga una plantilla con ellos."),
 ("advertencias", [r"advertencia", r"danad", r"ilegible", r"no son pdf", r"observacion"],
  "Un caso 'Descargado con advertencia' sigue siendo válido; la advertencia explica algo a revisar: PDF dañado, archivos que "
  "no son PDF, o archivos renombrados por repetirse el nombre. Aparece en la columna Observación del Excel."),
 ("reanudar", [r"reanud", r"sesion", r"checkpoint", r"retomar", r"continuar", r"se (corto|cayo|interrumpio)", r"descargando|descargado"],
  "El programa guarda el progreso por caso. Si se detiene o se interrumpe, al cargar la misma plantilla ofrece 'Reanudar' y "
  "salta los casos ya completados. Un caso que quedó 'descargado' (descarga terminada) solo se organiza; uno que quedó "
  "'descargando' (interrumpido a mitad) se vuelve a descargar completo."),
 ("foco", [r"foco", r"pierde", r"explorador", r"abrir ubicacion", r"ventana"],
  "Si Esculapio tiene marcado 'Abrir ubicación al terminar', abre el Explorador al terminar cada descarga y esa ventana le "
  "quita el foco al bot. El bot lo avisa en el registro, cierra esas ventanas y, si Soportes sigue abierta, hace clic donde "
  "está el mouse + Space para salir antes de seguir. Lo recomendado es desmarcar ese casillero una vez. 'Foco perdido "
  "(intento n/3) — recuperando' normalmente se recupera solo."),
 ("popups", [r"popup", r"no existe ruta", r"directorio no existe", r"aviso de esculapio", r"cuadro"],
  "Durante la descarga Esculapio puede mostrar avisos ('No existe ruta', 'El directorio no existe', etc.); el bot los cierra "
  "con Enter. Al terminar, el aviso 'Descargue de soportes de atención' se responde 'No'."),
 ("plantilla", [r"plantilla", r"columnas?", r"numero_caso", r"cargar", r"archivo de casos"],
  "La plantilla tiene dos columnas: Numero_Caso y Ruta_Descargas (obligatoria). Se baja con el botón 'Plantilla'. Los casos "
  "repetidos se avisan al cargar y solo se procesan una vez."),
 ("botones", [r"boton", r"que hace el boton", r"progreso", r"reset", r"refrescar", r"widget", r"avisos"],
  "Botones: 'Iniciar Armado' (arranca), 'Exportar Resultados Excel', 'Progreso' (BORRA las sesiones guardadas), 'Refrescar', "
  "'Reset' (limpia todo), 'Mostrar widget' (ventanita flotante con Detener), 'Avisos' (sonido/notificación al terminar), "
  "'Abrir carpeta de casos' y 'Telegram' (conexión de este PC con la central)."),
 ("detener", [r"detener", r"parar", r"stop", r"se detiene", r"cancelar"],
  "Detener se puede hacer con el botón del programa, con el widget flotante o desde aquí con /detener (pide confirmación). "
  "El caso en curso se corta y el progreso queda guardado para reanudar."),
 ("tiempos", [r"cuanto (tarda|demora|toma)", r"tiempo por caso", r"lento", r"rapido", r"promedio"],
  "En las pruebas reales un caso tardó entre 1 y 3 minutos (p. ej. 01:29 a 02:14), según el número y tamaño de los soportes "
  "y los avisos que muestre Esculapio. El asistente calcula el promedio con los últimos casos de la corrida."),
 ("servicios", [r"servicio", r"\bce\b", r"\bcu\b", r"\bfis?\b", r"\bre\b", r"\brnm\b", r"\blb\b", r"\bur\b", r"\bqx\b", r"\bhc\b", r"\bcp\b", r"por servicio", r"receta"],
  "Servicios del listado: CE consulta externa (con variantes de medicamentos o Rx), CU curación, FI/FIS fisioterapias, RE/RNM "
  "resonancias, LB laboratorios, CP consulta prioritaria, UR urgencia, QX cirugía programada y HC historia clínica completa. "
  "IMPORTANTE: el armado por servicio (qué documentos van según el servicio) AÚN NO está implementado: hoy se descarga "
  "'Todos' y se organiza igual para todos los casos."),
 ("avisos", [r"sin avance", r"\balertas?\b", r"avisos? automaticos", r"que (me )?avisa", r"me avisas?\b|avisame si|te avisa|avisas si"],
  "Avisos automáticos (siempre con el nombre del PC): inicio, fin e interrupción de la corrida (con el Excel), cada N casos (por defecto 25), cada "
  "error o advertencia nueva, «sin avance» (si pasan ~5 min sin actividad en el registro de ese PC: puede estar trabado o con el foco "
  "perdido), «mismo caso» (~10 min sin cambiar de caso), «dejó de reportar» / «volvió a reportar», el arranque de la central y un resumen de los PC en marcha cada ~30 min. Se cambian hablándole: "
  "«avísame cada 10 casos», «silencia los avisos», «activa los avisos»."),
 ("cerrar", [r"cerrar (el )?programa", r"apagar (el )?(pc|computador|equipo)", r"(usar|trabajar en) (el )?(pc|computador|mouse|teclado)", r"puedo (usar|hacer|trabajar)", r"mover el mouse"],
  "Cerrar el programa (botón de apagado) detiene el bot y el asistente; el progreso queda guardado para reanudar. Durante la corrida "
  "conviene no usar el mouse ni el teclado de ese PC ni cerrar Esculapio: el bot usa ambos para manejarlo. Si el PC se bloquea o se apaga, "
  "no se pueden mandar avisos."),
 ("central", [r"central", r"servidor", r"railway", r"varios pcs?", r"cada pc", r"nombre del pc", r"clave", r"como (se )?conecta"],
  "Arquitectura: cada PC con Armador de Casos reporta su estado (números de caso, conteos y mensajes del registro) a la CENTRAL "
  "(servidor en la nube, Railway) con una clave. La central es la única que habla con Telegram: por eso se puede instalar en varios PC "
  "y ver todos desde el mismo chat. En cada PC se configura en el botón Telegram: URL de la central, clave y nombre del PC (ej. «Valle 1»). "
  "Pregunta por uno («¿cómo va Valle 1?») o por todos («¿cómo van todos?»)."),
 ("telegram", [r"telegram", r"este bot", r"que (puedes|sabes)", r"comandos?", r"ayuda", r"asistente"],
  "Este asistente vive en una CENTRAL en la nube a la que reportan todos los PC con Armador de Casos. Te avisa del inicio/fin de cada "
  "PC, cada N casos, errores, falta de avance y cuando un PC deja de reportar, y responde preguntas sobre uno o todos los PC: estado, "
  "caso actual, tiempos, errores, faltantes, un caso concreto, el Excel, y puede detener un PC con confirmación. No ve la pantalla, "
  "no inicia corridas y solo responde a los chats vinculados."),
 ("privacidad", [r"privacidad", r"datos", r"seguridad", r"paciente", r"quien (puede|ve)"],
  "Por la central pasan solo números de caso, conteos y mensajes del registro; nunca nombres de pacientes (las rutas de Windows se "
  "recortan antes de salir del PC). Cada PC se identifica con una clave; solo responde a los chats vinculados con el código de "
  "vinculación. El token de Telegram vive únicamente en la central, no en los PC."),
 ("apagado", [r"se apag", r"no (llegan|responde)", r"sigo vivo", r"latido", r"se bloque"],
  "Si un PC se apaga, se bloquea, cierra el programa o pierde internet, deja de reportar y la central lo avisa («dejó de reportar hace N min») "
  "y avisa cuando vuelve. Ver con «¿qué PC están en línea?»."),
 ("limitaciones", [r"no puede", r"limitaci", r"inicia(r)? (la )?corrida", r"arrancar desde"],
  "Limitaciones: no inicia corridas (depende de que Esculapio esté listo en pantalla), no ve la pantalla, los datos llegan con unos "
  "segundos de retraso (cada PC reporta cada ~5 s en marcha y ~15 s en reposo), y la lectura de la lista de Soportes depende de que "
  "Esculapio la muestre como un control estándar de Windows."),
]

SISTEMA_IA = """Eres el asistente de Telegram del programa "Armador de Casos" (SIS – Servicios Integrales en Sistemas).
Respondes en español, de forma breve, clara y amable, a quien supervisa las corridas del programa en uno o varios PC.
REGLAS:
- Usa SOLO el CONOCIMIENTO DEL PROCESO y el CONTEXTO EN VIVO que recibes. Si algo no está ahí, dilo; no inventes cifras ni casos.
- Para cifras, casos, tiempos y errores cita exactamente los datos del contexto en vivo.
- No tienes datos de pacientes ni los pidas. Nunca menciones ni pidas tokens o claves.
- No puedes ejecutar acciones. Si piden detener el bot, indica que escriban /detener; para el Excel, /excel.
- Sé concreto: máximo ~8 líneas salvo que pidan detalle. Puedes usar algún emoji.
"""


INTENCIONES = {
    "ayuda":       [(r"\bayuda\b|\bmenu\b|\bcomandos?\b", 3), (r"que (puedes|sabes|haces|puedo preguntar)", 4)],
    "saludo":      [(r"^(hola|buenas|buenos dias|buen dia|buenas tardes|buenas noches|hey|holi)\b", 4)],
    "gracias":     [(r"\bgracias\b|\bmil gracias\b|\bperfecto\b|^ok\b|\blisto gracias\b", 4)],
    "estado":      [(r"como (va|vamos|esta|anda|sigue)", 4), (r"\bavance\b|\bprogreso\b|\bestado\b|\bstatus\b|\bresumen\b", 3),
                    (r"cuantos (van|llevan|llevamos|se han (hecho|descargado|procesado)|ha (hecho|procesado)|lleva)\b", 4), (r"(que|q) tal (va|vamos|todo|esta|andamos|anda)", 4), (r"ya (termino|acabo|finalizo|paso|termina|acaba)\b", 4), (r"cuantos casos (hay|son|tiene|trae)|total de casos|de cuantos casos", 4), (r"en que (va|vamos)\b", 3), (r"\bporcentaje\b", 3),
                    (r"todo bien|sigue vivo|esta funcionando|esta corriendo|sigue corriendo", 4)],
    "actual":      [(r"(que|cual) caso", 4), (r"caso actual|en que caso", 4), (r"que (esta|estas) haciendo|que hace ahora|en que (paso|etapa)|que etapa|donde (va|vamos|se quedo)", 4), (r"se (trabo|pego|cayo|colgo|congelo|detuvo|paro|quedo)\b", 4),
                    (r"\bahora\b|\bactual(mente)?\b", 1), (r"trabado|pegado|congelado|atascado", 3)],
    "eta":         [(r"cuanto (falta|queda|demora|tarda|tardara|tiempo falta)", 5), (r"a que hora (termina|acaba|va a terminar|estara|acabara)", 5),
                    (r"cuando (termina|acaba|va a terminar|acabara)", 5), (r"\beta\b|tiempo restante|falta(n)? para terminar", 4),
                    (r"velocidad|ritmo|promedio|por caso|cuanto se demora", 3)],
    "transcurrido":[(r"cuanto (lleva|llevamos|tiempo lleva|tiempo llevamos|ha tardado|lleva corriendo)", 5), (r"desde (cuando|que hora)|hace cuanto (inicio|empezo|arranco|comenzo)", 5),
                    (r"tiempo (transcurrido|total|corrido)", 4)],
    "errores":     [(r"\berror(es)?\b", 3), (r"fall(o|a|aron|ido|idos|ados?)\b", 3), (r"no se (descargo|descargaron|pudo|pudieron)", 4),
                    (r"\bproblemas?\b|\bmalos\b|\bfallidos\b", 3), (r"cuales (fallaron|dieron error|no)", 4)],
    "exitosos":    [(r"exitos(o|os|as?)\b|\bdescargados\b|\bcompletados\b|\bterminados\b|\bhechos\b|\bbuenos\b|\blistos\b", 3),
                    (r"cuantos (van )?(bien|descargados|hechos|listos|terminados|completados)", 4), (r"ultimos (casos|descargados|hechos)", 4), (r"(cual|que) (fue|es) el ultimo|ultimo (caso|que|descargado)", 4)],
    "faltantes":   [(r"faltante(s)?\b", 3), (r"historia del servicio|orden que genero|\bhs\b|\boga\b", 3), (r"sin (orden|historia)|no (trae|tiene|traen|tienen) (orden|historia)", 4),
                    (r"que (casos )?(les )?falta\w* (la |el )?(orden|historia|hs|oga)", 4), (r"cuales (no )?(traen|tienen) ", 3)],
    "advertencias":[(r"advertencia(s)?\b|observacion(es)?\b", 4), (r"danad|ilegible|renombrad", 3)],
    "pendientes":  [(r"pendientes?\b|por procesar|sin procesar|que (casos )?faltan por|cuales faltan|cuantos faltan", 4), (r"cola|siguientes casos|proximos", 3), (r"^que falta\b|que falta por|que queda\b", 5)],
    "excel":       [(r"(dame|manda|mandame|envia|enviame|pasame|quiero|necesito|descarg\w+|genera|sacame|mandalo|envialo).*(excel|reporte|resultados|informe|xlsx|planilla)", 6),
                    (r"\b(excel|xlsx|planilla)\b", 3), (r"\breporte\b|\binforme\b", 2)],
    "detener":     [(r"\b(detener|detenga|deten|detenlo|parar|pare|paralo|stop|cancela|cancelar|frena|frenar|apaga|apagar)\b.*\b(bot|programa|corrida|proceso|todo)\b", 6), (r"^para (el |la |los |las )?(bot|programa|corrida|proceso|todo)\b", 6),
                    (r"^(deten|detener|parar|para|stop|cancela|frena)( el)?( bot)?$", 6), (r"\bpausa\b|\bpausar\b", 3)],
    "log":         [(r"\blog\b|\bregistro\b|ultimos (mensajes|eventos|logs|lineas)|que (paso|ha pasado|sucedio)|ultimas lineas", 4), (r"mensajes del (bot|programa)", 3)],
    "pcs":         [(r"(cuantos|cuales|que) (pcs?|computadores?|equipos?|maquinas?|compus?)", 5), (r"\bpcs\b", 3), (r"(estan|esta|hay) (en linea|conectad\w*|reportando|activ\w*|prendid\w*)", 5), (r"quien (esta|va) (corriendo|trabajando)|que (pcs?|equipos?) (estan|hay)", 4)],
    "ruta":        [(r"\bruta\b|donde (guarda|quedan|se guardan|estan los archivos|deja)|en que carpeta|carpeta de (descargas|casos)", 4)],
}



def numeros_caso(texto):
    vistos = []
    for n in re.findall(r"(?<!\d)\d{5,7}(?!\d)", texto or ""):
        if n not in vistos:
            vistos.append(n)
    return vistos

def puntuar(n):
    out = {}
    for nombre, pats in INTENCIONES.items():
        s = sum(p for rx, p in pats if re.search(rx, n))
        if s:
            out[nombre] = s
    return out

BONUS_EXPLICA = (r"\b(que es|que significa|como funciona|para que|que hace|explic\w*|por que|que son|que quiere decir|cual es la diferencia|"
                 r"como se|que hago|que debo hacer|que puedo hacer|donde (esta|queda|se guarda|guarda|lo guarda|encuentro))\b")

def mejor_faq(n):
    bonus = 2 if re.search(BONUS_EXPLICA, n) else 0
    mejor = (None, 0, "")
    for kid, pats, texto in KB:
        coincide = sum(1 for p in pats if re.search(p, n))
        if coincide:
            s = 2 * coincide + bonus
            if s > mejor[1]:
                mejor = (kid, s, texto)
    return mejor


class Formateador:
    """Respuestas de texto a partir de la foto de estado de UN PC (sin acciones ni red)."""
    def __init__(self, ahora=time.time):
        self.ahora = ahora

    def _num(self, snap):
        total, ok, err = snap.get("total", 0), snap.get("ok", 0), snap.get("err", 0)
        lista = snap.get("lista") or []
        hechos = set(snap.get("completadas") or []) | {e["caso"] for e in snap.get("errores", [])}
        if lista:
            pend = [c for c in dict.fromkeys(lista) if c not in hechos and c != snap.get("caso_actual")]      # un número repetido en el archivo cuenta una vez
        else:
            pend = []
        restantes = len(pend) + (1 if snap.get("running") and snap.get("caso_actual") else 0) if lista else max(total - ok - err, 0)
        tiempos = [t for t in (_parse_tiempo(e.get("tiempo")) for e in snap.get("exitosos", [])) if t][-20:]
        prom = sum(tiempos) / len(tiempos) if tiempos else None
        eta = prom * restantes if prom and snap.get("running") else None
        eta_arm = snap.get("eta_seg")
        if snap.get("running") and isinstance(eta_arm, (int, float)) and eta_arm >= 0:
            eta = eta_arm            # Armador 3.8 en adelante: el PC calcula lo que falta con su ritmo real (sin los casos ya terminados ni las pausas)
        procesados = ok + err
        pct = int(round(100 * (procesados / total))) if total else 0
        inicio = snap.get("inicio_ts")
        fin = snap.get("fin_ts") or (self.ahora() if snap.get("running") else None)
        return dict(total=total, ok=ok, err=err, procesados=procesados, pct=pct, pend=pend, restantes=restantes,
                    prom=prom, eta=eta, n_tiempos=len(tiempos), transcurrido=(fin - inicio) if inicio and fin else None)

    def _linea_estado(self, snap, n, corta=False):
        a = f"✅ {n['ok']}  ❌ {n['err']}"
        if snap.get("faltantes"):
            a += f"  📌 {len(snap['faltantes'])} con faltantes"
        if snap.get("advertencias"):
            a += f"  ⚠️ {len(snap['advertencias'])} con advertencia"
        base = f"Avance: {n['procesados']} de {n['total']} ({n['pct']}%) · {a}"
        if corta:
            return base
        extra = []
        if n["transcurrido"] is not None:
            extra.append(f"lleva {_fmt_dur(n['transcurrido'])}")
        if n["prom"]:
            extra.append(f"promedio {_fmt_dur(n['prom'])}/caso")
        if n["eta"] is not None:
            fin = datetime.fromtimestamp(self.ahora() + n["eta"]).strftime("%H:%M")
            extra.append(f"quedan ~{n['restantes']} casos ≈ {_fmt_dur(n['eta'])} (termina ~{fin})")
        return base + ("\n" + " · ".join(extra) if extra else "")

    def _r_saludo(self, snap):
        if snap.get("total"):
            return "¡Hola! 👋 " + self._r_estado(snap)
        return "¡Hola! 👋 Todavía no hay una corrida en esta sesión del programa. Cuando arranque te aviso, y mientras tanto puedes preguntarme cómo funciona el proceso."

    def _titulo(self, snap):
        if snap.get("running"):
            return "🔄 Corrida en marcha" + (" (deteniendo…)" if snap.get("stopping") else "")
        if snap.get("total"):
            return "🏁 Última corrida terminada" if snap.get("finished") else "⏸️ Corrida detenida"
        return "💤 Sin corrida"

    def _r_estado(self, snap):
        if not snap.get("total"):
            return "💤 Todavía no hay una corrida en esta sesión del programa."
        n = self._num(snap)
        l = [self._titulo(snap)]
        if snap.get("running") and snap.get("caso_actual"):
            l.append(f"Caso actual: {snap['caso_actual']} ({snap.get('indice_actual', '?')} de {n['total']}) — {etapa_desde_logs(snap.get('logs', []))}")
        l.append(self._linea_estado(snap, n))
        return "\n".join(l)

    def _r_actual(self, snap):
        if not snap.get("running"):
            return self._titulo(snap) + ". No hay un caso en proceso ahora."
        logs = snap.get("logs", [])
        ult = _limpiar_rutas(logs[-1]["msg"]) if logs else "—"
        return (f"▶️ Caso {snap.get('caso_actual', '?')} ({snap.get('indice_actual', '?')} de {snap.get('total')}) — "
                f"{etapa_desde_logs(logs)}.\nÚltimo mensaje: «{ult[:140]}» ({logs[-1]['ts'] if logs else ''})")

    def _r_eta(self, snap):
        if not snap.get("running"):
            return self._titulo(snap) + ". No hay una corrida en marcha para estimar."
        n = self._num(snap)
        if not n["prom"]:
            return f"Aún no tengo tiempos suficientes (se calculan con los casos terminados). Van {n['procesados']} de {n['total']}."
        fin = datetime.fromtimestamp(self.ahora() + n["eta"]).strftime("%H:%M")
        dia = "" if datetime.fromtimestamp(self.ahora() + n["eta"]).date() == datetime.fromtimestamp(self.ahora()).date() else " (mañana o después)"
        return (f"⏱️ Promedio: {_fmt_dur(n['prom'])} por caso (últimos {n['n_tiempos']}).\n"
                f"Quedan ~{n['restantes']} casos ≈ {_fmt_dur(n['eta'])}. Terminaría hacia las {fin}{dia}.\n"
                f"(Es una estimación: cambia si los casos pesan más o salen avisos de Esculapio.)")

    def _r_transcurrido(self, snap):
        n = self._num(snap)
        if n["transcurrido"] is None:
            return "No tengo registro de cuándo empezó la corrida."
        ini = datetime.fromtimestamp(snap["inicio_ts"]).strftime("%H:%M")
        return f"🕒 {'Lleva' if snap.get('running') else 'Duró'} {_fmt_dur(n['transcurrido'])} (empezó a las {ini})."

    def _r_errores(self, snap, maximo=15):
        errs = snap.get("errores", [])
        if not errs:
            return "🎉 Sin errores hasta ahora."
        l = [f"❌ {len(errs)} caso(s) con error:"]
        for e in errs[-maximo:]:
            l.append(f"• {e['caso']} — {_limpiar_rutas(e['motivo'])[:160]}")
        if len(errs) > maximo:
            l.append(f"…y {len(errs) - maximo} más antes (ver hoja «No descargados» del Excel).")
        return "\n".join(l)

    def _r_exitosos(self, snap):
        ex = snap.get("exitosos", [])
        if not ex:
            return "Todavía no hay casos descargados."
        l = [f"✅ {len(ex)} caso(s) descargado(s). Últimos:"]
        for e in ex[-8:]:
            l.append(f"• {e['caso']} — {e.get('tiempo') or '—'}")
        return "\n".join(l)

    def _r_faltantes(self, snap):
        fal = snap.get("faltantes", [])
        if not fal:
            return "📌 Ningún caso con faltantes (todos traen Historia del servicio y Orden que generó la atención)."
        grupos = {}
        for f in fal:
            grupos.setdefault(f["falta"], []).append(f["caso"])
        l = [f"📌 {len(fal)} caso(s) con faltantes en la lista de Soportes:"]
        for falta, casos in sorted(grupos.items(), key=lambda x: -len(x[1])):
            l.append(f"\n{falta} — {len(casos)}:")
            l.append(", ".join(casos[:20]) + (f" …y {len(casos) - 20} más" if len(casos) > 20 else ""))
        return "\n".join(l)

    def _r_advertencias(self, snap):
        adv = snap.get("advertencias", [])
        if not adv:
            return "Sin advertencias."
        l = [f"⚠️ {len(adv)} caso(s) con advertencia. Últimos:"]
        for a in adv[-10:]:
            l.append(f"• {a['caso']} — {_limpiar_rutas(a['detalle'])[:180]}")
        return "\n".join(l)

    def _r_pendientes(self, snap):
        if not snap.get("lista"):
            return "No tengo la lista de casos de la corrida (todavía no se inició)."
        n = self._num(snap)
        if not n["pend"]:
            return "✅ No quedan casos pendientes en la lista."
        sig = ", ".join(n["pend"][:12])
        return f"⏳ Pendientes: {len(n['pend'])}. Siguientes: {sig}" + (f" …y {len(n['pend']) - 12} más." if len(n["pend"]) > 12 else ".")

    def _r_log(self, snap):
        logs = snap.get("logs", [])[-12:]
        if not logs:
            return "El registro está vacío."
        return "🧾 Últimos mensajes:\n" + "\n".join(f"[{e['ts']}] {_limpiar_rutas(e['msg'])[:130]}" for e in logs)

    def _r_ruta(self, snap):
        r = snap.get("ruta_descargas")
        base = "Los casos quedan en <Ruta_Descargas>\\<IPS>\\<caso>\\ (PDF sueltos) y …\\<caso>\\JSON\\ (los .json)."
        return (f"📁 Ruta de descargas: {_limpiar_rutas(r)}\n{base}") if r else base

    def _r_caso(self, snap, caso):
        ex = next((e for e in snap.get("exitosos", []) if e["caso"] == caso), None)
        er = next((e for e in snap.get("errores", []) if e["caso"] == caso), None)
        adv = [a for a in snap.get("advertencias", []) if a["caso"] == caso]
        fal = [f for f in snap.get("faltantes", []) if f["caso"] == caso]
        lista = snap.get("lista") or []
        L = []
        if snap.get("running") and snap.get("caso_actual") == caso:
            L.append(f"▶️ Caso {caso}: se está procesando ahora — {etapa_desde_logs(snap.get('logs', []))}.")
        elif er:
            L.append(f"❌ Caso {caso} falló: {_limpiar_rutas(er['motivo'])[:200]}")
        elif ex:
            L.append(f"✅ Caso {caso}: descargado y organizado" + (f" en {ex['tiempo']}." if ex.get("tiempo") and ex["tiempo"] != "--:--" else "."))
            if ex.get("detalle"):
                L.append(f"Detalle: {ex['detalle']}")
        elif caso in set(snap.get("completadas") or []):
            L.append(f"✅ Caso {caso}: ya estaba completado desde una sesión anterior.")
        elif caso in lista:
            L.append(f"⏳ Caso {caso}: pendiente (posición {lista.index(caso) + 1} de {len(lista)}).")
        else:
            L.append(f"🤷 No veo el caso {caso} en la corrida actual.")
        for a in adv:
            L.append(f"⚠️ Advertencia: {_limpiar_rutas(a['detalle'])[:200]}")
        for f in fal:
            L.append(f"📌 {f['falta']}")
        return "\n".join(L)
