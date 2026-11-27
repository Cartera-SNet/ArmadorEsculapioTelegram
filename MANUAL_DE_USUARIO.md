# Manual de usuario — Central de Armador de Casos (versión de noviembre de 2026: alertas automáticas)

## Qué es

Un servidor en la nube (Railway) que recibe el estado de cada PC con "Armador de Casos" y te avisa
por Telegram. **Los avisos llegan solos: no tienes que escribir comandos.** Los comandos y las
preguntas sirven solo si quieres consultar algo.

## Novedades de esta versión

- Avisa cuando una corrida se **interrumpe** (programa cerrado o reiniciado, o corte antes de terminar).
- Avisa de atascos aunque el registro siga escribiendo, y **repite la alerta** mientras dure.
- Avisa cuando la **central** arranca o se reinicia.
- Detecta corridas muy cortas y corridas que ya estaban en marcha al conectarse.
- Si Telegram falla un momento, reintenta durante unos 4 minutos antes de descartar el aviso.

## Primer uso

1. Instala la central en Railway siguiendo [LEEME_RAILWAY.txt](LEEME_RAILWAY.txt).
2. En Telegram, escribe una sola vez `/vincular CÓDIGO`.
3. **Importante:** el bot te responde con tu "chat id". Ponlo en la variable `CHATS_AUTORIZADOS`
   de Railway (o monta un Volume en `/data`). Sin esto, si la central se reinicia deja de
   avisarte hasta que vuelvas a vincular.
4. En cada PC: botón Telegram → URL de la central, clave y nombre del PC.
5. No silencies el chat del bot en tu celular.

## Qué avisos llegan

| Aviso | Cuándo |
|---|---|
| 🟢 La central arrancó | Cada vez que la central inicia o se reinicia |
| 🆕 PC nuevo | Un PC reporta por primera vez |
| ▶️ Corrida iniciada / en marcha | Empieza una corrida, o ya estaba corriendo al conectarse |
| 🔁 Se cortó y arrancó otra | Una corrida fue reemplazada por otra |
| ⛔ Corrida interrumpida | Se cortó antes de terminar, o el programa volvió en blanco |
| 🛑 Corrida detenida | Alguien pulsó Detener |
| 🏁 Corrida finalizada | Terminó (con el Excel) |
| ❌ Error / ⚠️ Advertencia | Un caso falla o requiere revisión |
| 🚨 Sin avance | 5 minutos sin actividad en el registro; se repite cada 5 |
| 🐢 Mismo caso | 10 minutos en un caso aunque haya actividad; se repite cada 10 |
| ✅ Retomó actividad | Salió del atasco |
| 🔌 Dejó de reportar | 3 minutos sin noticias de un PC |
| 🔌 Sigue sin reportar | Cada 15 minutos, si dejó una corrida sin terminar |
| ✅ Volvió a reportar | El PC reapareció |
| 📊 Avance | Cada 25 casos |
| 💓 Resumen | Cuando pasan 30 minutos sin ningún otro aviso y hay PC corriendo |

## Si quieres cambiar algo (opcional)

| Quieres | Haz esto |
|---|---|
| Avance cada 10 casos | Escribe «avísame cada 10 casos» |
| Cambiar los minutos de «sin avance» | Escribe «alerta sin avance 8 min» |
| Resumen cada 60 minutos | Escribe «resumen cada 60 min» |
| Silenciar o reactivar avisos | «silencia los avisos» / «activa los avisos» (silenciar apaga **todas** las alertas) |
| Cambiar los minutos de «mismo caso» | Variable `ALERTA_CASO_MIN` en Railway (0 lo apaga) |
| Cambiar el recordatorio de PC caído | Variable `RECORDATORIO_MIN` en Railway (0 lo apaga) |
| Consultar el estado | «cómo van todos», `/estado`, `/excel`, `/ayuda` |

## Dónde se guardan los ajustes

Los ajustes iniciales están en las variables de Railway. Con un Volume (`/data`), la central guarda
en `central.json` los chats, los PC conocidos y lo que cambies hablándole; **lo guardado tiene
prioridad sobre las variables**. Si ya tenías un Volume, «sin avance» seguirá en el valor anterior
(15 minutos) hasta que escribas «alerta sin avance 5 min».

## Problemas frecuentes

| Problema | Qué hacer |
|---|---|
| Dejaron de llegar avisos tras un reinicio | Falta `CHATS_AUTORIZADOS` o un Volume; vuelve a `/vincular` y configúralo |
| No llega nada y tampoco responde | Abre `https://TU-CENTRAL/salud`; si no carga, revisa Railway |
| Demasiadas alertas de atasco en casos pesados | Sube los minutos de «sin avance» o `ALERTA_CASO_MIN` |
| Un PC aparece "sin reportar" | Apagado, sin internet o programa cerrado |
| Un PC ya no existe | `/olvidar NOMBRE` |

## Límites

- **La central no puede avisar si ella misma está caída** (Railway fuera de servicio, sin saldo o
  token inválido). Para cubrirlo, usa un monitor externo que revise `/salud` y comprueba que la
  respuesta diga `"telegram": true`.
- La central solo sabe lo que cada PC le reporta; no ve la pantalla.
- Los avisos de esta versión se probaron con una simulación, **no** con Telegram, Railway ni un PC
  real.

## Seguridad y privacidad

Pasan números de caso, conteos y mensajes del registro; no nombres de pacientes. El token del bot
vive solo en Railway. Solo reciben avisos los chats vinculados.

## Para quien modifique el código

- `servidor.py`: rutas HTTP y variables de entorno.
- `central.py`: avisos (`_tick_pc`, `_vigilar_atasco`, `_vigilar_conexion`, `_avisar_fin`) y respuestas.
- `motor.py`: cliente de Telegram, intenciones y textos de ayuda.
- Prueba local: define las variables y ejecuta `python servidor.py` (requiere `requirements.txt`).
  Usa un bot de pruebas: dos programas con el mismo token se pelean.
