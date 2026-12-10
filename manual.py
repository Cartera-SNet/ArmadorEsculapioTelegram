# -*- coding: utf-8 -*-
"""Manual del bot dentro de Telegram (/manual). Escrito para quien NO es técnico: qué hace cada cosa, cuándo usarla y qué pasa al usarla.
Cada tema cabe en un mensaje de Telegram. Texto plano (sin formato especial)."""

# (clave, número, texto del botón, palabras con las que también se encuentra, contenido)
TEMAS = [
("que", "1", "🤖 Qué hace el bot", ("que hace", "para que sirve", "inicio", "basico"),
"""🤖 QUÉ HACE ESTE BOT

Vigila, desde la nube, todos los PC que están armando casos con el Armador de Casos y te cuenta por Telegram cómo van. Tú no tienes que estar mirando los PC.

Lo más importante:
• Los avisos llegan SOLOS. No necesitas escribir nada para recibirlos.
• Los comandos (lo que empieza con /) y las preguntas escritas sirven solo cuando quieras consultar algo o dar una orden.
• Cada PC con el Armador se conecta solo al bot. Si un PC no aparece, es que su Armador no está abierto, no tiene internet o todavía no tiene la conexión con Telegram configurada.
• El bot NO arma casos: los arma el robot de cada PC. El bot solo mira, avisa y, si se lo pides, le manda órdenes a un PC (detener, retomar, reiniciar, foto de pantalla).

Cómo moverte por el manual: usa los botones de /manual, o escribe /manual y el tema (por ejemplo /manual avisos, /manual 5).

Tip: el menú azul «Menú» de abajo a la izquierda en Telegram lista todos los comandos; basta tocarlos."""),

("avisos", "2", "📨 Mensajes que llegan solos", ("avisos", "mensajes", "significa", "emoji", "que significa"),
"""📨 MENSAJES QUE LLEGAN SOLOS Y QUÉ SIGNIFICA CADA UNO

▶️ «corrida iniciada: N casos» — un PC empezó a armar. 🔁 «la corrida anterior se cortó y arrancó otra» — el PC volvió a empezar.
📊 Avance — cada cierto número de casos (por defecto cada 25) te dice cuántos lleva, cuánto falta y la empresa (IPS) que está haciendo.
💓 Resumen — cada 30 minutos, si hay PC trabajando, un resumen corto de todos.
❌ «caso 123456 (CIB): motivo» — ese caso falló. Trae el botón «🔕 Silenciar este PC». Cada error se avisa UNA sola vez por hora; si un PC manda demasiados seguidos, el bot los junta en un solo mensaje (ver tema «Silenciar»).
⚠️ «caso N: …» — el caso se armó, pero con algo que revisar (por ejemplo un documento que no se encontró).
🚨 «sin avance hace X min» — el PC lleva varios minutos sin hacer nada nuevo (por defecto 5). 🐢 «lleva X en el mismo caso» — trabaja pero no avanza. Puede estar pegado: mira su /pantalla y, si hace falta, /reiniciar.
🔒 «la pantalla está bloqueada; el robot espera» — alguien bloqueó Windows en ese PC (o se bloqueó sola). El robot se queda quieto, sin tocar nada, y sigue solo con el mismo caso cuando desbloqueen. Se avisa UNA sola vez por bloqueo. Si pasan 30 minutos, el robot se detiene y el aviso de 🛑 trae el motivo.
✅ «retomó actividad» — el PC que estaba quieto volvió a avanzar.
🔌 «dejó de reportar» — el PC se apagó, perdió internet o cerraron el programa. Si dejó una corrida sin terminar, el bot insiste unas cuantas veces y luego manda un 🚨 ÚLTIMO AVISO.
✅ «volvió a reportar» — ese PC regresó.
🛑 «corrida detenida» — alguien detuvo el armado, o el robot se detuvo por una causa (el aviso trae una línea «Motivo:» con la razón real, por ejemplo «Esculapio se cerró o no aparece durante la descarga»).
⛔ «corrida INTERRUMPIDA» — el armado se cortó sin terminar y nadie lo detuvo. Revisa ese PC.
🎉 «PROCESO TERMINADO CON ÉXITO» — terminó todo sin errores. 🏁 «terminó con N errores, revisar» — terminó, pero con errores.
🆕 «se conectó un PC nuevo» — apareció un PC que no estaba en la lista.
🟢 «La central arrancó» — el bot se reinició (pasa al publicar una versión nueva); no hay que hacer nada.

Para apagar o prender los avisos: tema «Silenciar»."""),

("estado", "3", "📊 Ver cómo van los PC", ("estado", "como van", "ver", "pcs", "terminados"),
"""📊 VER CÓMO VAN LOS PC

/estado — todos los PC, ordenados por grupos:
🔄 En marcha · ✅ Terminados · 🏁 Completaron sin confirmar · ⚠️ Sin reportar (revisar) · ⏸️ Detenidos o interrumpidos · 💤 En reposo.
Cada PC muestra una barra de avance, cuántos casos lleva (✅ buenos, ❌ con error), la empresa que procesa y en cuánto termina aproximadamente. Debajo salen botones por PC: 🔎 detalle · 📎 Excel · 🛑 Detener (si está en marcha) o 🗑 Borrar (si no).
/estado SNET018 — el detalle de un solo PC (basta parte del nombre o el código). Ahí hay botones: 🔄 Reiniciar (si está en marcha) o ▶️ Reanudar, 🖼 Pantalla, 📋 Casos pendientes, ✏️ Renombrar, 📄 Registro y 🔕 Silenciar.
/pcs — solo la lista de PC conectados.
/terminados — los PC que ya terminaron, también los que se quitaron de /estado (se guardan 24 horas). Con botones para ver su Excel, mostrarlos otra vez o quitarlos.
Los ✅ terminados se quitan solos de /estado unas 2 horas después de terminar, para que la lista no se llene. Siguen en /terminados.
/caso 499330 — busca ese caso en los PC y te cuenta qué pasó con él.

También puedes escribir normal: «cómo van todos», «cómo va SNET018», «qué hace el 100»."""),

("silencio", "4", "🔕 Silenciar avisos", ("silenciar", "silencio", "apagar avisos", "noche", "avisos off"),
"""🔕 SILENCIAR AVISOS Y HORARIO DE NOCHE

/avisos — te muestra botones para: 🔕 silenciar TODOS los avisos, 🔔 activarlos otra vez, o silenciar/activar un PC concreto. Los PC silenciados salen con «🔕 sin avisos» en /estado.
/infopcregistrados — la lista de TODOS los PC registrados, estén o no con un proceso corriendo (también los que ya terminaron y no salen en /estado). De cada uno dice su estado, su versión del Armador y si tiene avisos 🔔 o está silenciado 🔕, y trae un botón por PC para silenciarlo o volver a avisar, y otro para volver a avisar de todos. Úsalo cuando silenciaste un PC y, al terminar su proceso, ya no lo encuentras en /avisos.
Qué pasa al silenciar: el bot NO te manda nada automático (ni errores, ni caídas, ni el resumen final) de lo silenciado, pero sigue respondiendo cuando TÚ le preguntas. Los demás PC siguen avisando normal.
Atajo: en cada aviso de error, el botón «🔕 Silenciar este PC». Para volver: «🔔 Volver a avisar de este PC».
Escrito: «silencia los avisos» / «activa los avisos».

Protección automática contra mensajes repetidos:
• Un mismo error del mismo caso no se vuelve a avisar antes de 1 hora.
• Si un PC manda más de 5 avisos de error o advertencia en 10 minutos, el bot manda UN mensaje diciendo que hay muchos avisos repetidos y deja de avisar de ese PC por 30 minutos. No pierdes nada: todo sigue en /errores y en /log.

/silencio — horario de silencio de la noche (por defecto de 10 p. m. a 6 a. m.): en ese horario solo llegan los avisos graves (PC caído con una corrida sin terminar, sin avance); lo demás se junta y te lo manda en un resumen cuando termina el silencio.
/silencio 22 6 — cambia el horario (hora en que empieza y hora en que termina).
/silencio off — lo apaga.

Ajustes escribiendo:
• «avísame cada 10 casos» — cada cuántos casos llega el avance.
• «resumen cada 60 min» — cada cuánto llega el resumen 💓.
• «avísame si pasa 8 min sin avance» — cuánto esperar antes del 🚨.
/avisos N — cuántos avisos de «sin reportar» se mandan por PC antes del último aviso (por defecto 15)."""),

("control", "5", "🎛 Controlar un PC", ("detener", "parar", "reanudar", "reiniciar", "pantalla", "controlar", "orden"),
"""🎛 CONTROLAR UN PC (órdenes)

Estas órdenes le llegan al PC en unos 5 a 10 segundos (cada PC consulta cada ~5 s). El PC tiene que estar encendido, con internet y con el Armador abierto. Si no dices cuál PC, el bot te muestra un botón por cada uno.

🛑 /detener (también el botón 🛑 Detener de /estado, o escribir «detén SNET018») — corta el armado de ese PC. Antes te pregunta «¿Seguro?» y debes responder SÍ (o tocar el botón) en 60 segundos; si no, se cancela. Qué pasa: el caso en curso se corta y TODO el avance queda guardado, para retomarlo después. No se pierde lo ya descargado.

▶️ /reanudar — retoma un PC donde quedó. Los casos ya terminados NO se tocan; solo se repite el que quedó a medias y se reintentan los que dieron error. Úsalo cuando un PC quedó detenido o se cerró a medias.

🔄 /reiniciar — corta con calma el caso que está haciendo y lo retoma enseguida. Úsalo cuando un PC se quedó pegado (mira antes su /pantalla).

⚠️ Importante en /reanudar y /reiniciar: el robot empieza unos 10 segundos después de recibir la orden y MOVERÁ el mouse y el teclado de ese PC. Que nadie lo esté usando y que Esculapio esté abierto con la sesión iniciada. Te pide confirmación (2 minutos para decidir).

🖼 /pantalla — te manda una foto de lo que ve ese PC ahora mismo. Sirve para saber si está pegado, si hay una ventana atravesada o si Esculapio se cerró. No toca nada del PC.
🖼 Además, con el Armador 3.17.3 o más nuevo, cuando el robot SE DETIENE (por un error o porque alguien lo paró) el PC manda solo la foto de su pantalla en ese instante, con el motivo. Si el proceso termina bien no se manda nada. En el horario de silencio solo pasan las paradas por error. La foto puede mostrar datos de pacientes: llega únicamente a los chats vinculados y la central no la guarda. Para apagarla: botón Telegram del Armador, casilla «Mandar a Telegram una foto de la pantalla cuando el robot se detenga».

Estas órdenes necesitan un Armador reciente en el PC (3.14 o más nuevo). Si el PC tiene uno más viejo, el bot te lo dice."""),

("errores", "6", "❌ Errores y pendientes", ("errores", "faltantes", "pendientes", "quedan", "advertencias", "fallo"),
"""❌ ERRORES, FALTANTES Y CASOS PENDIENTES

/errores — los casos que fallaron en cada PC, con el motivo en palabras simples.
/faltantes — los casos que se armaron pero no tienen alguno de los documentos (la Historia del servicio, HS, o la Orden que generó la atención, OGA). Esto no es un error del robot: a veces ese documento simplemente no existe en Esculapio.
/pendientes — te manda UN Excel por PC con los casos que NO se descargaron y los que quedaron pendientes, listo para volver a cargar en el Armador y repetirlos. Si no dices cuál PC, hay botones.
/quedan — lo mismo pero mostrando los números de caso aquí en el chat.
/caso 499330 — qué pasó con un caso concreto.

Cómo usarlo en la práctica: cuando un PC termine «con errores», pide /pendientes, abre el Excel que te manda y cárgalo en el Armador de ese PC para repetir solo esos casos.

Si ves el mismo error en muchos casos seguidos (por ejemplo «No se encontró la carpeta del caso…»), casi siempre es un problema de configuración (la ruta de descargas, la aseguradora o Esculapio cerrado). El robot ya se detiene solo si 3 casos seguidos fallan por lo mismo, y te avisa la causa."""),

("log", "7", "📄 Registro (log)", ("log", "registro", "bitacora", "historial"),
"""📄 REGISTRO (LOG)

El registro es el «diario» de lo que hizo cada PC: cada paso, cada aviso, cada error, con la hora. Sirve para entender POR QUÉ pasó algo (por ejemplo por qué se detuvo un PC a las 12:41 de la noche).

/log — te muestra un botón por cada PC. Tocas uno y eliges de qué días lo quieres: 🗂 Todo lo guardado · Hoy · Ayer · Semana · Mes · 🔬 Detalle técnico (las últimas líneas con todo el detalle). El bot te lo manda en un archivo.
Escrito: /log SNET018 (todo lo guardado de ese PC) · /log SNET018 ayer · /log SNET018 7/12 · /log hoy (todos los PC juntos) · /log SNET018 detalle.
También hay un botón «📄 Registro (log)» dentro de /estado SNET018.

Qué se guarda: solo las líneas que sirven (los errores ❌ siempre). Las líneas de rutina que se repiten en cada caso no se guardan, para que se lea fácil. El bot conserva los últimos 30 días.
Si un mensaje se repetía en bucle, el registro dice «el mensaje anterior se repitió N veces» en vez de llenarse de líneas iguales.
Si no hay registro de un PC, el bot te dice de qué días sí tiene, o por qué no hay (por ejemplo, ese PC tiene un Armador anterior al 3.14)."""),

("cantidad", "8", "📥 Descargas", ("cantidad", "descargas", "cuantas", "consulta", "usuarios"),
"""📥 DESCARGAS Y CANTIDADES

/cantidad — cuántas descargas de soportes hizo cada PC HOY.
/cantidad ayer · /cantidad semana · /cantidad mes · /cantidad total · /cantidad 2026-12-02 (un día) — otros periodos.
/cantidad ips — lo mismo pero por empresa (IPS): cuántas descargas se hicieron de cada una.
/cantidad SNET018 — solo un PC.
También sirve /consulta.

Cada descarga terminada cuenta, aunque después falle el armado de la carpeta. Los PC muestran además ❌ si tuvieron casos con error.
Para que la cantidad sea completa, cada PC debe tener el Armador 3.3 o más nuevo."""),

("excel", "9", "📗 Excel", ("excel", "reporte", "resultados"),
"""📗 EXCEL

El Armador de cada PC genera su Excel de resultados. Desde aquí puedes pedirlo sin ir al PC:

/excel SNET018 (o «pásame el Excel de SNET018», o el botón 📎 Excel de /estado) — te manda el Excel de ese PC.
/excel todos — UN solo Excel con los resultados de todos los PC juntos (cada fila dice de qué PC viene).
/pendientes — Excel con lo que falta repetir (ver tema «Errores»).

Cuando un PC termina o se detiene, el bot también te manda su reporte automáticamente."""),

("pcs", "10", "🗂 Lista de PC", ("borrar", "renombrar", "olvidar", "nombre", "quitar", "vincular", "chats"),
"""🗂 ADMINISTRAR LA LISTA DE PC

/borrar — quita de /estado los PC terminados y los que completaron sin confirmar. Un PC que está trabajando NUNCA se borra.
/borrar SNET018 — quita solo ese PC (también el botón 🗑 Borrar). Si un PC no reporta hace rato, antes te pide confirmación. Si el PC sigue encendido, vuelve a aparecer solo.
/renombrar — cambia el nombre con que se ve un PC (por ejemplo «SNET107 - Victor»). Es paso a paso, con botones. El código (SNET107) NO se puede cambiar: es la identidad del PC. No toca el programa del PC.
/infopcregistrados — todos los PC registrados (con o sin proceso), con su estado, su versión y sus avisos 🔔/🔕; desde ahí también se activan o silencian los avisos de cada PC.
/olvidar NOMBRE COMPLETO — saca un PC de la lista de verdad y te da el comando para borrarlo también de la base de datos (solo para casos raros).

Chats: /vinculados muestra quién recibe los avisos; /desvincular saca ESTE chat (dejas de recibirlos).
Si dos PC aparecen con el mismo código, el bot lo avisa una vez al día y dice cómo corregirlo."""),

("version", "11", "🆙 Versiones del Armador", ("version", "actualizar", "actualizacion", "versiones"),
"""🆙 VERSIONES DEL ARMADOR

/version — qué versión del Armador tiene cada PC y cuál es la última publicada. Marca los PC que faltan por actualizar. El bot avisa solo cuando sale una versión nueva.

Cómo se actualiza un PC: en el Armador, botón «Buscar actualizaciones» (se actualiza solo y se reabre). Si la red del PC no lo deja, el programa ofrece descargar el .exe desde el navegador y, cuando termines, tocas «ya descargué el .exe» para que lo instale.

Qué hace falta de versión para cada cosa:
• Control de descargas (/cantidad): Armador 3.3 o más nuevo.
• Cuánto falta preciso: 3.8 o más nuevo.
• Registro general (/log), /reanudar, /reiniciar, /pantalla y /pendientes: 3.14 o más nuevo.
• Motivo real de una parada y vigilancia de Esculapio: 3.15 o más nuevo.
• Recuperación de ventanas que quedan abiertas («Reportes», Soportes) y casos con «descarga incompleta» armados con advertencia: 3.16 o más nuevo.
• Listado oficial (un solo Excel con lo que de verdad hay en las carpetas, y el aviso con los totales al terminar): 3.17 o más nuevo.
• Foto de la pantalla que llega sola cuando el robot se detiene (por un error o porque alguien lo paró): Armador 3.17.3 o más nuevo y bot 2.17.1. Se puede apagar en el botón Telegram del Armador."""),

("texto", "12", "💬 Escribir con tus palabras", ("preguntar", "palabras", "texto", "ia", "natural"),
"""💬 ESCRIBIR CON TUS PALABRAS

No tienes que aprender comandos. Puedes escribirle al bot como a una persona:
• «cómo van todos» · «cómo va SNET018» · «cuánto falta»
• «errores de SNET018» · «faltantes de SNET018»
• «pásame el Excel de SNET018»
• «detén SNET018» (te pide confirmación antes)
• «499330» (solo el número de un caso: te dice qué pasó con él)
• «silencia los avisos» · «activa los avisos»

Si la central tiene una clave de inteligencia artificial, también contesta preguntas más abiertas (comando /ia). Si no entiende, te lo dice y te sugiere escribir «ayuda».
/ayuda — la lista corta de comandos. /manual — este manual."""),

("problemas", "13", "🛠 Problemas comunes", ("problemas", "no funciona", "no llega", "que hago", "ayuda", "falla"),
"""🛠 PROBLEMAS COMUNES Y QUÉ HACER

• «No me llegan avisos»: escribe /avisos y mira si están silenciados (🔕). Revisa también el horario de noche (/silencio). Escribe /estado: si responde, el bot está vivo.
• «Un PC no aparece»: su Armador debe estar abierto, con internet y con la conexión a Telegram configurada. Si es nuevo, aparece solo cuando reporta por primera vez.
• «Un PC sale 🔌 sin reportar»: se apagó, perdió internet o cerraron el programa. Revisa el PC; cuando regrese el bot avisa «volvió a reportar».
• «Un PC está 🚨 sin avance»: mira su /pantalla. Si Esculapio está bien pero el robot no se mueve, /reiniciar. Si Esculapio se cerró, ábrelo, inicia sesión y usa /reanudar.
• «🔒 La pantalla está bloqueada»: ve al PC y desbloquéalo (el robot no puede escribir la contraseña). Apenas se desbloquee, sigue solo. Para que no vuelva a pasar, en Windows pon «Requerir inicio de sesión: Nunca» y quita el protector de pantalla con contraseña (si la empresa lo exige, no se puede cambiar).
• «⚠️ Esculapio mostró un error de ODBC… lo cierro con Enter»: Esculapio mostró un cuadro de error de conexión con su base de datos y el robot lo cerró y siguió (Armador 3.15). Si sale muchas veces seguidas, el caso queda con error y el robot se detiene: revisa la red y la conexión de Esculapio en ese PC.
• «⚠️ DESCARGA INCOMPLETA» en un caso (Armador 3.16): Esculapio no avisó que terminó en 15 minutos; el robot armó lo que alcanzó a bajar y el caso quedó con advertencia. Abre ese caso (/caso o el número) y revisa que no falte ningún soporte. Si no bajó nada, queda con error y se descarga de nuevo al reanudar.
• «Se detuvo y no sé por qué»: el aviso 🛑 trae el motivo. Si hace falta más detalle, /log NOMBRE hoy.
• «Me llegó el mismo error muchas veces»: el bot limita las repeticiones; si pasa, avísale al soporte con una captura y el log del PC.
• «Una orden (detener, reanudar…) no llegó»: el PC debe estar encendido y reportando. Las órdenes tardan hasta ~10 segundos. Las confirmaciones vencen (60 s detener, 2 min reanudar/reiniciar): si venció, pídela otra vez.
• «El PC se durmió»: desde el Armador 3.15 el robot le pide a Windows no dormirse mientras trabaja. Con versiones anteriores, desactiva la suspensión en el PC.
• «El bot tarda en responder la primera vez»: puede estar despertando (modo ahorro). Telegram reintenta solo.

Para ver qué versión del bot corre: la dirección /salud de la central dice «version»."""),
]

INDICE = ("📖 MANUAL DEL BOT\n\n"
          "Elige un tema con los botones. Cada tema dice qué hace, cuándo usarlo y qué pasa al usarlo.\n"
          "También puedes escribir: /manual avisos · /manual 5 · /manual control.\n\n"
          + "\n".join(f"{n}. {titulo}" for _k, n, titulo, _p, _t in TEMAS)
          + "\n\n📚 «Todo el manual» te manda todos los temas, uno tras otro.")

def buscar(arg: str):
    """Devuelve el tema que corresponde a lo que escribió la persona (número, clave o una palabra relacionada), o None."""
    a = (arg or "").strip().lower()
    if not a:
        return None
    for k, n, titulo, palabras, _t in TEMAS:
        if a == n or a == k:
            return k
    for k, n, titulo, palabras, _t in TEMAS:
        if any(a == p or (len(a) >= 4 and (a in p or p in a)) for p in palabras):
            return k
    return None

def texto_de(clave: str) -> str:
    for k, _n, _t, _p, txt in TEMAS:
        if k == clave:
            return txt
    return ""

def botones():
    """Botones del índice: dos por fila, más «Todo el manual»."""
    filas, fila = [], []
    for k, _n, titulo, _p, _t in TEMAS:
        fila.append({"text": titulo, "callback_data": f"mn:{k}"})
        if len(fila) == 2:
            filas.append(fila); fila = []
    if fila:
        filas.append(fila)
    filas.append([{"text": "📚 Todo el manual", "callback_data": "mn:todo"}])
    return filas

def botones_tema():
    return [[{"text": "📖 Índice del manual", "callback_data": "mn:indice"}]]
