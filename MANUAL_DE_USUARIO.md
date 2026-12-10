# Manual de usuario — Central de Armador de Casos (versión 2.17.1)

## Qué es

Un servidor en la nube (Railway) que recibe el estado de cada PC con "Armador de Casos" y te avisa
por Telegram. **Los avisos llegan solos: no tienes que escribir comandos.** Los comandos y las
preguntas sirven solo si quieres consultar algo.

## ⚠️ IMPORTANTE: cómo publicar esta versión (2.17.1) en Railway

**Qué cambia en 2.17.1 (incluye todo lo de 2.17):**
1. **Foto de la pantalla al detenerse.** Con el **Armador 3.17.3**, cuando el robot se detiene (por un error o porque alguien lo paró), ese PC manda solo la foto de su pantalla en ese instante y **te llega a Telegram con el nombre del PC, la hora y el motivo**. Sirve para ver al instante qué ventana o error apareció (por ejemplo un aviso de la base de datos). Si el proceso termina bien no se manda nada.
2. Reglas: máximo una foto por minuto por PC; no llega si los avisos están apagados (`/avisos`) o si ese PC está silenciado; en el horario de silencio solo pasan las paradas por error. **La foto puede mostrar datos de pacientes:** va solo a los chats vinculados y la central **no la guarda** (la reenvía y la olvida).
3. En cada PC se puede apagar: botón Telegram del Armador → casilla «Mandar a Telegram una foto de la pantalla cuando el robot se detenga».
4. Un Armador anterior al 3.17.3 simplemente no la manda. El comando `/pantalla` sigue igual.
5. **Orden: primero el bot (`git push`), después el release del Armador 3.17.3.**

**Cómo publicar 2.17.1:** `git add -A`, `git commit -m "Central 2.17.1: foto de la pantalla cuando el robot se detiene"`, `git push`; comprobar que `/salud` diga `"version": "2.17.1"`.

## Publicación anterior (2.17)

**Qué cambia en 2.17 (incluye todo lo de 2.16):**
1. Con el **Armador 3.17**, al terminar o detener un proceso el Armador revisa las carpetas `empresa \ aseguradora \ caso`, deja **un solo Excel «listado_oficial_FECHA.xlsx»** afuera de las carpetas de las aseguradoras y mueve los Excel de resultados anteriores a la carpeta «Excel resultados parciales» (solo se crea si hay algo que mover). **El aviso final de Telegram suma una línea: «📋 Listado oficial: N casos en las carpetas · …por revisar».** Con un Armador anterior al 3.17 esa línea simplemente no sale.
2. El `/manual` (tema «Versiones») dice desde qué versión del Armador existe el listado.
3. **Orden: primero el bot (`git push`), después el release del Armador 3.17.**

**Cómo publicar 2.17:** `git add -A`, `git commit -m "Central 2.17: aviso del listado oficial al terminar"`, `git push`; comprobar que `/salud` diga `"version": "2.17"`.

## Publicación anterior (2.16)

**Qué cambia en 2.16 (incluye todo lo de 2.15) — solo el bot; no hace falta actualizar el Armador:**
1. **Nuevo comando `/infopcregistrados`** (también sirven `/pcregistrados`, `/registrados` e `/infopc`). Muestra **todos los PC registrados, tengan o no un proceso corriendo**, incluso los que ya terminaron y no salen en `/estado`. De cada uno dice el estado, la versión del Armador, cuándo se vio por última vez y si tiene avisos 🔔 o está silenciado 🔕. **Debajo hay un botón por PC para silenciarlo o «volver a avisar»**, y uno para «Volver a avisar de TODOS». Úsalo cuando silenciaste un PC y, al terminar su proceso, ya no lo encuentras para quitarle el silencio. Al tocar un botón, el bot confirma y muestra la lista actualizada. El silencio se guarda: no se pierde si el bot se reinicia.
2. **`/avisos` también muestra los PC silenciados que ya terminaron**, con su botón «🔔 Volver a avisar de …» (antes solo mostraba los que salen en `/estado`).
3. El `/manual` del bot (temas «Silenciar avisos» y «Lista de PC») explica el comando nuevo.
4. **Compatible con el Armador 3.16** (se publica aparte, con su release). El bot no necesita ningún cambio para sus avisos nuevos: un caso con «DESCARGA INCOMPLETA» o con «ERROR DE BASE DE DATOS» sale como cualquier caso con advertencia (⚠️) en `/advertencias`. El `/manual` (temas «Versiones» y «Problemas comunes») ya lo explica. **Orden: primero el bot (`git push`), después el release del Armador 3.16.**

**Cómo publicar 2.16:** `git add -A`, `git commit -m "Central 2.16: /infopcregistrados para activar o silenciar avisos de cualquier PC"`, `git push`; comprobar que `/salud` diga `"version": "2.16"`. En Telegram escribe `/infopcregistrados`: debe salir la lista de PC con botones.

## Publicación anterior (2.15)


**Qué cambia en 2.15 (incluye todo lo de 2.14.1) — solo el bot; el Armador 3.15 se publica aparte, con su propio release. Orden: primero el bot (`git push`), después el release del Armador:**
1. **Nuevo comando `/manual`: el manual completo dentro de Telegram.** Escribe `/manual` (o toca «Manual del bot» en el menú azul) y salen 13 temas como botones: qué hace el bot, qué significa cada mensaje, ver los PC, silenciar avisos, controlar un PC, errores y pendientes, registro, descargas, Excel, lista de PC, versiones, escribir con tus palabras y problemas comunes. Cada tema explica qué hace, cuándo usarlo y qué pasa al usarlo. También: `/manual 5`, `/manual control`, `/manual todo` (manda todos los temas seguidos) o escribir «manual». **Hay un archivo nuevo, `manual.py`: súbelo junto con los demás (el `git add -A` ya lo incluye).**
2. **Tope contra mensajes repetidos.** (a) El mismo error del mismo caso se avisa **una sola vez por hora**, aunque el PC reinicie la corrida o el texto cambie un poco (antes, si el Armador reiniciaba la corrida, el bot volvía a avisar lo mismo). (b) Si un PC manda **más de 5 avisos de error o advertencia en 10 minutos**, el bot manda **un solo mensaje** («🔇 Hay muchos avisos repetidos de este PC…») y calla esos avisos de ese PC por 30 minutos. No se pierde nada: todo sigue en `/errores` y `/log`. Los demás PC no se afectan.
3. **El aviso de «🛑 corrida detenida» / «⛔ interrumpida» trae «Motivo: …»** cuando el robot (Armador 3.15) se detuvo por una causa real (por ejemplo «Esculapio se cerró o no aparece durante la descarga»). Si lo detuvo una persona, no trae esa línea. Con un Armador anterior todo sigue igual.
4. **Aviso «🔒 la pantalla está bloqueada; el robot espera».** Si Windows se bloquea en un PC mientras el robot trabaja (Armador 3.15), el robot espera quieto y el bot te avisa **una sola vez** por bloqueo (y como máximo una vez cada 30 minutos por PC). Mientras esté bloqueado no manda además la alerta «sin avance». Si pasan 30 minutos sin desbloquear, el robot se detiene y el aviso de «🛑 corrida detenida» trae el motivo. Hay que ir al PC y desbloquearlo.
5. **Avisos de «Esculapio mostró un error de ODBC».** Con el Armador 3.15, si Esculapio muestra un cuadro de error (por ejemplo de ODBC), el robot lo cierra con Enter y sigue; el caso queda con una advertencia (⚠️) con el texto del cuadro. Si el mismo cuadro sale más de 3 veces en un caso, ese caso queda con error. No hace falta cambiar nada en el bot para esto: usa los avisos que ya existen.

**Cómo publicar 2.15:** `git add -A`, `git commit -m "Central 2.15: /manual en Telegram, tope de avisos repetidos y motivo real de la parada"`, `git push`; comprobar que `/salud` diga `"version": "2.15"`. En Telegram escribe `/manual`: deben salir los botones.

**Qué cambia en 2.14.1 (incluye todo lo de 2.14) — solo el bot; sirve con cualquier versión del Armador (el Armador 3.14.1 se publica aparte, con su propio release):**
1. **`/log SNET018` trae TODO lo guardado de ese PC**, sin importar el día (se guardan los últimos 30 días). Antes solo buscaba «hoy» y decía que no había nada. Si quieres un solo día: `/log SNET018 ayer` o `/log SNET018 7/12`.
2. **Botones para el registro.** Escribe `/log` solo y te salen los PC como botones; tocas uno y eliges: 🗂 Todo lo guardado · Hoy · Ayer · Semana · Mes · 🔬 Detalle técnico. También hay un botón **«📄 Registro (log)»** dentro de `/estado NOMBRE`.
3. **Registro más limpio.** Ya no se guardan ni se muestran las líneas que el robot repite en cada caso y no sirven (por ejemplo «Label 'No Factura' no encontrado» o «Popup 'No existe ruta' cerrado»). Los errores ❌ siempre se conservan.
4. Si no hay registro de un PC, el bot te dice **de qué días sí tiene** o por qué no hay (por ejemplo, ese PC tiene un Armador anterior a 3.14).

**Cómo publicar 2.14.1:** `git add -A`, `git commit -m "Central 2.14.1: /log por PC con todo lo guardado, botones y registro mas limpio"`, `git push`; comprobar que `/salud` diga `"version": "2.14.1"`.

**Qué cambió en 2.13:** (se mantiene)

**Qué cambia en 2.13 (solo el bot; los PC no cambian, no hay release nuevo del Armador y sirve con cualquier versión del Armador, también la 3.11):**
1. **El mismo error ya no se repite.** Antes, si la lista de errores de un PC «parpadeaba», el bot avisaba una y otra vez el mismo error (por ejemplo «caso 133588: No se pudo organizar la carpeta…»). Ahora cada error se avisa **una sola vez por corrida**.
2. **Silenciar un solo PC.** Cada aviso de error (y los de «sin avance» o «mismo caso») trae el botón **«🔕 Silenciar este PC»**. Al tocarlo, ese PC no manda más avisos (ni errores, ni caídas, ni el resumen final) y **los demás PC siguen avisando normal**. Para volver: **«🔔 Volver a avisar de este PC»**.
3. **`/avisos` con botones.** Escribe `/avisos` (o tócalo en el menú del bot) y elige: 🔕 silenciar todos, 🔔 activarlos de nuevo, o silenciar/activar un PC concreto. Los PC silenciados salen con «🔕 sin avisos» en `/estado`.
Ver «Novedades de la versión 2.13».

**Qué cambia en 2.12 (solo el bot; el Armador no cambia, no hay release nuevo):** ya **no tienes que escribir el PC**. Si pides `/pantalla`, `/reanudar`, `/reiniciar`, `/pendientes` o `/renombrar` sin decir cuál, el bot te muestra **un botón por cada PC** (con su estado y su nombre completo) y tocas el que quieras. **Renombrar** ahora es paso a paso. El aviso «un PC se conectó con otro nombre» sale una vez al día y dice cómo corregirlo. Ver «Novedades de la versión 2.12».


**Qué cambia en 2.11:** nuevo comando **`/log`**: te manda en un archivo el **registro (log) de todos los PC** juntos, con la hora y el nombre de cada PC, para no pedírselo a cada uno. La central guarda las líneas importantes en una tabla nueva de Neon (`log_pc`; se crea sola, no hay que correr SQL) y borra sola lo de más de 30 días. **Para que un PC aparezca hay que publicar también el Armador 3.14** (los PC con Armador anterior siguen funcionando igual, pero no entran al log general). **También en 2.11:** `/terminados`, `/pendientes` (Excel para volver a cargar), `/reanudar`, `/reiniciar` y `/pantalla` (ver «Novedades de la versión 2.11 (parte 2)»). **Orden: primero el bot (git push), después el release del Armador 3.14.** Ver «Novedades de la versión 2.11».
**Qué cambió en 2.10 (cambio chico):** el «⏳ Termina en ~…» de `/estado` y de los avisos ahora usa el **tiempo restante preciso del Armador 3.8** (con su ritmo real, sin contar los casos que ya venían terminados ni las pausas). Un número de caso **repetido** en el archivo ya no se cuenta dos veces en «quedan ~N casos». Con un Armador anterior a 3.8 todo sigue como antes. Ver «Novedades de la versión 2.10».
**Orden: primero el bot (git push), después el release del Armador 3.8.**

**Qué trajo la 2.9:**
- 📥 **Control de descargas:** la central anota **cada descarga** de cada PC en una tabla nueva de Neon (`descargas`; se crea sola, no hay que correr SQL) y el comando **`/cantidad`** (alias `/consulta`) muestra cuántas hizo cada PC/usuario.
- 🏥 **IPS en Telegram:** `/estado`, `/pcs` y los avisos de avance muestran la empresa (código + nombre) que se está procesando.
- 🔒 **El ID del PC (SNET001…) no se puede cambiar:** solo el nombre que va después. Ver «Novedades de la versión 2.9».
- Para el conteo completo y la IPS hay que publicar también el **Armador 3.3**. **Orden: primero el bot (git push), después el release del Armador.**

**Qué cambió en 2.8:** nuevo comando **`/renombrar`** (cambia el nombre con que se ve un PC, sin tocar el ejecutable ni la base). Ver «Novedades de la versión 2.8».
**Qué trae la 2.7 (léelo antes de publicar):**
- 🧹 **Al arrancar por primera vez, la 2.7 BORRA todos los PC registrados** (tabla `pcs_registrados`) **y su historial de versiones** (`versiones_pc`). Es **una sola vez**: empezamos de cero con los PC. No hace falta correr SQL.
  Solo se salvan los PC que estén corriendo en ese momento. Cada PC se vuelve a registrar solo al reportar y **desde ahí queda fijo para siempre**.
- Desde el Armador **3.1** el ID de un PC es **único**; si es el mismo equipo con otro nombre, la central **conserva el nombre ya guardado** (ver «Novedades de la versión 2.7»).
- Para que todo funcione hay que **publicar también el Armador 3.1** en los PC.
**Qué traía la 2.5 (solo del bot):** `/eliminar` (igual que `/borrar`), botón «🗑 Borrar» en `/estado`,
`/borrar` visible en el menú de Telegram, aviso de **ID repetido** y `/olvidar` más seguro (ver «Novedades de la versión 2.5»).
**Si en `/salud` todavía ves `"version": "2.1"`, el bot en Railway NO está actualizado**: por eso no aparecía el «¿eres tú?» ni las funciones nuevas. Hay que hacer el `git push` de abajo.

**Qué traía la 2.4:** además del «¿eres tú?» por ID de PC (ver «Novedades de la versión 2.4»), esta versión incluye el **modo ahorro de la 2.3**: Railway puede **dormir** la central cuando ningún PC está corriendo y despertarla sola cuando haga falta (más abajo, «Novedades de la versión 2.3»).
Para que funcione hay que hacer **3 cosas**: publicar este zip, tener «Serverless» activado en Railway y actualizar el Armador a la **3.3** en los PC.

A. **Publica el zip** (pasos 1 a 4 de abajo). El archivo nuevo `railway.json` ya trae `sleepApplication: true`, o sea que le dice a Railway que duerma el servicio.
B. **Revisa el interruptor en Railway:** tu servicio del bot → **Settings** → **Serverless** → debe estar **activado**. (Es el interruptor que dijiste que ya activaste.)
   Railway solo aplica ese cambio cuando el servicio se vuelve a publicar: el `git push` del paso 2 ya lo hace.
C. **Actualiza el Armador a la 3.3 en cada PC** (se actualiza solo cuando publicas el release; ver LEEME del Armador). **Sin la 2.7 o más, los PC en reposo
   siguen reportando cada 15 segundos y la central nunca duerme.** Con una central 2.3 y PC viejos, todo funciona igual que antes, solo que sin dormir.
D. **Comprueba:** `https://TU-CENTRAL/salud` debe decir `"version": "2.11"`, `"modo_ahorro": true` y `"webhook": true`. Si `webhook` dice `false`, mira el mensaje
   «🟢 La central arrancó» en Telegram: te dice por qué (por ejemplo, que no encontró la dirección pública). Para apagar todo el modo ahorro: variable `AHORRO=0` en Railway.
E. **Prueba rápida:** escribe `/estado` en Telegram. Si la central estaba dormida, la primera respuesta puede tardar unos segundos (se está despertando); Telegram reintenta solo.

0. **ANTES del push (una sola vez): conecta la base de datos Neon.** En Railway → tu servicio del bot → **Variables** → **New Variable**:
   nombre `DATABASE_URL`, valor = la dirección de conexión de Neon (la que empieza con `postgresql://…`; en Neon: *Connect* → copiar). Guarda.
   **Esa clave va SOLO en Railway.** No la pegues en el código, ni en el zip, ni en GitHub.
1. Descomprime el zip y reemplaza los archivos de tu carpeta del proyecto (la carpeta que ya tiene `.git`).
2. Abre una terminal en esa carpeta y ejecuta:
   ```
   git add -A
   git commit -m "Central 2.15: /manual en Telegram, tope de avisos repetidos y motivo real de la parada"
   git push
   ```
3. Railway publica solo. Espera 1 o 2 minutos.
4. **Comprueba que quedó publicada:** abre `https://TU-CENTRAL/salud`. Debe decir `"version": "2.15"`, `"guarda_en": "neon"`, `"base_de_datos": "ok"` y
   `"telegram": true`. Si dice otra versión (o no trae `version`), Railway todavía no terminó o el `git push` falló.
5. Si dice `"guarda_en": "no"`, falta la variable `DATABASE_URL` (o el Volume): sin ellos, cada push borra el estado. Si `base_de_datos` dice `error: …`, la dirección está mal escrita o Neon no responde.
5a. Esta versión usa dos componentes nuevos (`openpyxl` para el Excel unido y `tzdata` para la hora de Colombia): Railway los instala solo
   al publicar porque están en `requirements.txt`. No tienes que hacer nada.
5b. En Telegram escribe `/ayuda`: deben aparecer `/excel todos` y `/silencio`. Escribe `/silencio` para ver el horario de noche. Escribe `/estado` y deben salir los botones debajo.
5c. En Telegram escribe `/version`: debe decirte la última versión publicada del Armador y cuáles PC faltan por actualizar. Escribe `/version` y debe decirte la última versión publicada del Armador y cuáles PC faltan por actualizar.
6. (Opcional) Variable `MAX_AVISOS` en Railway si quieres otro valor que 15, y `OCULTAR_TERMINADOS_MIN` si quieres otro tiempo que 120 (2 horas).

No necesitas `npm`, `wrangler` ni crear nada nuevo: es el mismo servicio de Railway.

Para que los PC manden el aviso final al terminar, actualiza también el **Armador de Casos a la versión 3.3**
(ver más abajo «Por qué a veces no llega el aviso final»).

## ⚠️ IMPORTANTE: base de datos Neon (para que un push no borre nada)

Desde la 2.1 el bot guarda todo en tu base de datos **Neon** (variable `DATABASE_URL`, ver el paso 0 arriba): la lista de PC con su último
estado, los chats vinculados, lo que borraste, los ajustes (`/avisos`, `/silencio`) y los avisos guardados de la noche. Un `git push` o
un reinicio ya no borra nada, y **no hay que volver a hacer `/vincular`** (tampoco hace falta `CHATS_AUTORIZADOS`).

- Al arrancar, el bot lo dice en Telegram: «💾 Recuperé de la base de datos (Neon) el estado de N PC…».
- Si Neon no responde al arrancar, el bot **no guarda nada** hasta poder leerla (así no pisa lo guardado con una lista vacía) y te avisa.
- **Historial de versiones:** la tabla `versiones_pc` anota qué versión del Armador ha tenido cada PC (PC, versión, primera vez y última vez
  que se vio). En Neon → *SQL Editor*: `SELECT * FROM versiones_pc ORDER BY pc, primera_vez;`
- Si ya tenías un Volume, el bot toma de ahí lo que tenga la primera vez y desde entonces usa Neon.
- Cada PC **no** lleva la clave de la base: todos le reportan al bot y el bot es el único que escribe en Neon (más seguro: una clave dentro
  de un .exe se puede sacar). Las versiones de cada PC llegan en el reporte, por eso quedan todas registradas.

### Alternativa: Volume en Railway (ya no hace falta si usas Neon)

El bot guarda su estado en el disco, pero **Railway borra el disco normal en cada publicación**. Para que se conserve hay que
tener un **Volume** (disco permanente) montado en `/data`:

1. En Railway abre el servicio del bot → pestaña **Settings** (o clic derecho en el servicio) → **Volumes** → **Add Volume**.
2. Ruta de montaje (**Mount path**): `/data`. Guarda; Railway vuelve a publicar.
3. Haz un `/estado`, espera unos segundos y abre `https://TU-CENTRAL/salud`: debe decir `"guarda_en_disco": true` y, un poco
   después, `"guardado_hace_seg"` con un número bajo. Esto se hace **una sola vez**: los siguientes push ya no lo tocan.
4. Cada vez que el bot arranca manda a Telegram una línea que lo confirma:
   «💾 Recuperé el estado de N PC…» (con Volume) o «⚠️ No tengo disco permanente…» (sin Volume).

## Novedades de la versión 2.11 — registro general (`/log`)

**Para qué sirve:** ver lo que pasó en todos los PC sin pedirle el log a cada uno. Cada línea trae la **hora** y el **nombre del PC**.

| Escribes | Te manda |
|---|---|
| `/log hoy` | un archivo `.txt` con el registro de **hoy** de todos los PC, ordenado por hora |
| `/log ayer` · `semana` · `mes` | el de ayer · los últimos 7 días · el mes en curso |
| `/log 2026-12-02` o `/log 2/12` | un día concreto |
| `/log SNET018` | **todo lo guardado de ese PC** (últimos 30 días), sin importar el día |
| `/log SNET018 ayer` (o `hoy`, `semana`, `mes`, una fecha) | solo ese PC en ese periodo |
| `/log` (solo) | botones: eliges el PC y luego los días (todo lo guardado, hoy, ayer, semana, mes, detalle técnico) |
| `/log SNET018 detalle` | las **últimas líneas con todo el detalle técnico** que ese PC reportó (sirve cuando algo falló y quieres ver qué hizo el robot paso a paso) |

**Qué se guarda:** las líneas importantes — cuándo inició y terminó cada sesión, cada caso que empezó (`[3/50] Procesando …`), los **avisos ⚠️, errores ❌ y éxitos ✅**, los resultados finales y la parada por Telegram. Los pasos mecánicos del robot (clics, esperas, «Navegando a Soportes»…) **no** se guardan, para que el registro sea corto y fácil de leer; para verlos usa `/log SNET018 detalle`.
**Cuánto tiempo:** 30 días; lo más viejo se borra solo. El archivo trae al inicio un resumen por PC (cuántas líneas, avisos y errores).

**Cómo llega al bot:** el Armador 3.14 numera cada línea de su registro y se la manda a la central junto con su reporte de siempre. Si el PC pierde internet, **guarda las líneas y las manda cuando vuelve** (nada se pierde), y la central ignora las repetidas. La central las guarda en Neon (tabla `log_pc`); si Neon no responde las deja en cola y las reintenta. Sin Neon se guardan en el archivo de la central.
- Los datos personales de la ruta (el usuario de Windows en `C:\Users\…`) se quitan antes de guardar.
- Si renombras un PC (`/renombrar` o «Guardar» en el Armador), **su registro pasa al nombre nuevo**.
- `/borrar`, `/olvidar` y el registro desde cero **no borran** el log.
- Un PC con Armador anterior a 3.14 no entra al log general; `/log` avisa si no hay nada guardado en ese periodo.

## Novedades de la versión 2.13 — avisos sin repetir y silenciar un PC

**1. Un error se avisa una sola vez.** Si un PC reporta el mismo error muchas veces (mismo caso y mismo motivo), el bot lo avisa **una vez por corrida** y no lo repite. Si aparece un error distinto, ese sí se avisa. Si el PC empieza una corrida nueva, vuelve a avisar sus errores.

**2. Silenciar un solo PC.**
- En el aviso de un error (o de «sin avance» / «mismo caso») toca **«🔕 Silenciar este PC»**. También lo ves en `/estado NOMBRE`.
- Mientras esté silenciado, de ese PC no llega **nada automático**: ni errores, ni «dejó de reportar», ni «sin avance», ni el aviso ni el Excel del final. El PC **sigue trabajando igual** y lo puedes consultar cuando quieras (`/estado`, `/errores`, `/pantalla`…).
- Los demás PC **siguen avisando normal**.
- Para volver a recibir sus avisos: toca **«🔔 Volver a avisar de este PC»** o usa `/avisos`.
- El silencio **se guarda**: no se pierde cuando el bot se actualiza o se reinicia. **No se quita solo**: acuérdate de reactivarlo cuando termines de revisar ese PC. `/estado` te lo recuerda con «🔕 sin avisos».

**3. `/avisos` con botones.** Escribe `/avisos` (también está en el menú del bot). Te dice cómo están los avisos y te da botones: **🔕 Silenciar los de TODOS los PC** / **🔔 Volver a activar los avisos**, y uno por cada PC para silenciarlo o reactivarlo. `/avisos off` y `/avisos on` escritos siguen funcionando.

> `/avisos off` silencia los avisos de **todos** los PC y de **todos** los chats vinculados hasta que alguien escriba `/avisos on`. Si solo te molesta un PC, usa «🔕 Silenciar este PC».

## Novedades de la versión 2.12 — elegir el PC con un botón y renombrar paso a paso

**Elegir el PC tocando un botón.** Escribe solo el comando, sin el PC:

| Escribes | Qué ves |
|---|---|
| `/pantalla` · `/reanudar` · `/reiniciar` · `/pendientes` · `/renombrar` | Un botón por cada PC, con su estado y su nombre completo (por ejemplo «🔄 SNET100 · PC ANDRES», «✅ SNET018 · VICTOR»). Tocas uno y el bot hace la acción. `/reanudar` y `/reiniciar` siguen pidiendo confirmación antes de mandar la orden. En `/pendientes` hay además un botón **«👥 Todos los PC»**. |

Si hay un solo PC en la lista, el bot lo hace directo. Escribir el PC (`/pantalla SNET100`) sigue funcionando igual que antes. `/excel` no cambia: ya tiene sus botones en `/estado`.

**Renombrar sin escribir el código.**
1. Escribe `/renombrar` y toca el PC (también está el botón «✏️ Renombrar» dentro de `/estado NOMBRE`).
2. El bot pide solo la parte que va **después del código**. Ejemplo: escribes `Oficina 2` y queda «SNET100 · Oficina 2». (Si prefieres, puedes escribir el nombre completo con el código.)
3. El bot pregunta «¿Cambiar «A» a «B»?» con los botones **Sí, cambiar** / **Cancelar** (también sirve escribir SÍ o NO).
- Tienes 5 minutos para escribir el nombre. «Cancelar» o cualquier otro comando lo deja como estaba.
- El código del PC (SNET100) no se puede cambiar: es su identificación.
- La forma anterior (`/renombrar SNET107 SNET107 - Victor`) sigue funcionando.

**Aviso de «el mismo equipo con otro nombre».** Cuando un PC se conecta con un nombre distinto al registrado (por ejemplo «SNET018» en vez de «SNET018 - VICTOR»), el bot sigue mostrando el nombre guardado y avisa **una vez al día**, con la solución: en ese PC abrir el Armador → Telegram, escribir el nombre registrado y pulsar Conectar.

## Novedades de la versión 2.11 (parte 2) — terminados, pendientes, reanudar, reiniciar y pantalla

Todo esto se maneja desde Telegram, sin ir al PC. **Necesita el Armador 3.14 en ese PC.**

| Escribes | Qué pasa |
|---|---|
| `/terminados` | La lista de PC que ya terminaron, **también los que ya quitaste de `/estado`** (se guardan 24 horas). Cada uno trae botones: 📎 Excel (su reporte), 📋 Pendientes, 👁 Mostrar (vuelve a salir en `/estado`) y 🗑 Quitar. |
| `/borrar` | Quita **al instante** los terminados (no hace falta esperar las 2 horas). Siguen disponibles en `/terminados` 24 horas. |
| `/pendientes` (o `/pendientes SNET018`) | Te manda un **Excel listo para volver a cargar en el Armador** con los casos que **no se descargaron** (error) y los que **quedaron pendientes** (nunca se procesaron). La primera hoja, «Plantilla», es la que se carga con «Elegir Excel»; las otras hojas explican: «No descargados» (con el motivo), «Pendientes» y «Con faltantes» (casos que sí se descargaron pero les faltan soportes; esos no van en la plantilla). Si el PC está encendido, lo arma el propio PC y conserva la **aseguradora y la ruta**; si está apagado o tiene un Armador viejo, la central lo arma con lo último que reportó (**solo números de caso**). |
| `/quedan` | Lo que hacía antes `/pendientes`: la lista de números de caso pendientes en el chat. |
| `/reanudar SNET018` | Retoma ese PC donde quedó. **No toca lo ya hecho:** los casos terminados se saltan, se repite solo el que quedó a medias y se reintentan los que dieron error. Antes te pide confirmación con botones. |
| `/reiniciar SNET018` | Para un PC que se **quedó pegado**: corta con calma el caso en curso (lo ya terminado queda guardado) y lo retoma enseguida. También pide confirmación. |
| `/pantalla SNET018` | Te manda una **foto de la pantalla** de ese PC en este momento (para ver el error). **Solo se toma cuando tú la pides**, nunca sola. |

**Botones:** en `/estado NOMBRE` aparecen ▶️ Reanudar (o 🔄 Reiniciar si está en marcha), 🖼 Pantalla y 📋 Casos pendientes. Los avisos de «sin avance» también los traen.

**Cosas que debes saber**
- El PC tiene que estar **encendido, con Windows desbloqueado, con el Armador abierto y Esculapio con la sesión iniciada.**
- Al recibir la orden, el PC espera unos **10 segundos** y avisa en su registro antes de que el robot tome el mouse y el teclado: que nadie lo esté usando.
- Si el PC estaba en **reposo** (modo ahorro) puede tardar en enterarse, hasta unos 30 minutos. Si en 5 minutos no responde, el bot te avisa que la orden **venció y no se hizo nada**; pídela otra vez.
- No existe «empezar de cero» desde Telegram (para no perder trabajo por error); eso se hace en el PC.
- La foto de pantalla puede mostrar **datos de pacientes**: no la reenvíes.
- Si el PC tiene un Armador anterior a 3.14 el bot te lo dice y no hace nada.

## Novedades de la versión 2.10 — tiempo restante preciso

- El Armador **3.8** calcula cuánto falta con el ritmo real de la corrida (el tiempo entre un caso terminado y el siguiente), sin contar los casos que ya venían terminados al retomar ni las esperas por pantalla bloqueada. Usa los últimos 10 casos y espera a tener 3 antes de dar un número.
- La central **usa ese número** en `/estado`, `/estado NOMBRE`, `/eta` y los avisos de avance («⏳ Termina en ~…» / «quedan ~N casos ≈ … (termina ~HH:MM)»). Mientras el Armador todavía está «calculando» (menos de 3 casos), la central usa su cálculo de siempre.
- Con un Armador anterior a 3.8 no cambia nada.
- Si el archivo trae números de caso **repetidos**, «quedan ~N casos» ya no los cuenta dos veces.

## Novedades de la versión 2.9 — control de descargas, `/cantidad`, IPS e ID fijo

**1) Cada descarga queda anotada.** El Armador 3.3 avisa a la central **cada vez que termina de descargar los soportes de un caso** (aunque después falle el armado o el PC se apague).
La central lo guarda en la tabla `descargas` de Neon (PC, caso, código y nombre de la empresa, hora, y si fue «ok» o «error»). Un reporte repetido **no** cuenta dos veces.
- «Usuario» = el **nombre del PC** (ej. «SNET001 · Victor»). El conteo sigue al nombre: si renombras un PC (con `/renombrar` o con «Guardar» en el Armador), **todas sus descargas pasan al nombre nuevo**.
- ❌ en la lista = casos de ese PC que terminaron con **error** (se cuentan aparte; una descarga que luego falló al armar cuenta como descarga y además como ❌).
- **No hay histórico anterior:** se cuenta desde que se publica la 2.9. Un Armador **anterior a 3.3** no manda cada descarga: de ese PC se cuentan los casos terminados bien (una vez por corrida) y su empresa sale como «sin dato».
- Las descargas **no se borran** con `/olvidar`, `/borrar` ni con el «registro desde cero». Si la base no responde, quedan en cola y se guardan cuando vuelve. Sin Neon se guardan en el archivo de la central (hasta 20 000).

**2) `/cantidad`** (también `/consulta`, `/descargas`, `/porusuario`):
| Escribes | Muestra |
|---|---|
| `/cantidad` | descargas de **hoy** de cada PC (hora de Colombia), de mayor a menor, con ❌ y la hora de la última; los PC sin descargas salen con 0 |
| `/cantidad ayer` · `semana` · `mes` · `total` | ayer · últimos 7 días · el mes en curso · todo lo acumulado |
| `/cantidad 2026-12-02` o `/cantidad 2/12` | un día concreto |
| `/cantidad ips` (también `hoy ips`, `mes ips`…) | lo mismo pero **por empresa (IPS)**, con cuántos PC la trabajaron |
| `/cantidad SNET001` (también `mes SNET001`) | solo ese PC, con el desglose por empresa |
Está en el menú de Telegram y en `/ayuda`.

**3) La IPS que se está procesando** (código + nombre de la empresa, tomados del caso de la plantilla) sale en `/estado`, `/estado NOMBRE`, `/pcs` y en el aviso de avance cada N casos; los avisos de ❌ error traen el código de la empresa.

**4) El ID del PC no se cambia.** El ID (SNET001) es lo que identifica al PC y no se repite; **solo se puede cambiar lo que va después** («SNET001 - Victor» → «SNET001 - VYepes»).
- Armador 3.3: el botón «Guardar» **rechaza** un ID distinto al que ese equipo ya tiene registrado y rechaza nombres que no empiecen por un ID (letras + número).
- La central (2.9) también lo comprueba: si un equipo con Armador 3.3 ya está registrado con un ID y reporta con otro, responde 409 y te avisa «⛔ Rechacé a …». El ID se une al equipo con una huella más fina (código de Windows + nombre de Windows + tarjeta de red); dos PC clonados de una misma imagen no se confunden.
- Cambiar el ID de verdad lo hace solo el administrador: `/olvidar NOMBRE COMPLETO`, borrar la fila en Neon con el comando que te da, y escribir el ID nuevo en ese PC.
- `/renombrar` ya exigía el mismo ID.

## Novedades de la versión 2.8 — /renombrar

**Para qué sirve:** cuando un PC quedó registrado con un nombre corto (ej. «SNET107») y quieres que se vea completo («SNET107 - Victor»).
Desde el diálogo del Armador no se puede: con el ID repetido el Armador te hace «Sí, soy yo» y conserva el nombre ya registrado. Esto lo resuelve desde Telegram.

- **Uso:** `/renombrar CODIGO NOMBRE NUEVO` — ej. `/renombrar SNET107 SNET107 - Victor`. Primero el código (o nombre actual) y después el nombre nuevo completo.
- El **ID tiene que ser el mismo** (SNET107). Para cambiar de ID: `/olvidar` + borrar en la base.
- Qué hace: cambia el nombre en la lista, en el registro fijo y en Neon (`pcs_registrados` y `versiones_pc`), y guarda un **alias** («SNET107» → «SNET107 - Victor»).
- **El PC no necesita cambiar nada:** puede seguir mandando «SNET107» (cualquier versión del Armador) y el bot lo muestra siempre como «SNET107 · Victor». Con el Armador 3.1 además adopta el nombre nuevo solo.
- Si lo renombras otra vez, los alias viejos apuntan al nombre nuevo.
- **Desde el Armador 3.2** el propio PC puede cambiar su nombre: al pulsar **«Guardar»** con un nombre nuevo para un ID ya registrado, el Armador le pide a la central (`/api/renombrar`)
  que cambie el nombre registrado por el que escribió el usuario; te llega «✏️ … ahora se llama …». Si la central no puede comprobar que es el mismo equipo, el Armador pregunta antes
  y el aviso trae un ⚠️. En ese caso no se crea alias: el PC ya manda el nombre nuevo.
- `/olvidar NOMBRE` también borra los alias de ese PC. El alias se guarda en la base (Neon) y sobrevive a los `git push`.
- Está en el menú de Telegram y en `/ayuda`.

## Novedades de la versión 2.7 — registro desde cero e ID único (Armador 3.1)

- **Empezar de cero (una sola vez):** el primer arranque de la 2.7 borra todos los PC registrados y su historial de versiones, y anota en la base una marca
  (`estado_central`, clave `base_registro` = `3.1`). Los arranques siguientes **no** vuelven a borrar. Si la base no responde, no borra nada y lo intenta en el próximo arranque.
  En Telegram llega «🧹 Registro de PC reiniciado a cero».
- **La regla (Armador 3.1 o más):** cada PC manda una **huella de su equipo** (un código mezclado, no su información). Si llega un nombre cuyo ID (SNET018) ya está registrado con otro nombre:
  - **Es el mismo equipo** (misma huella) → la central **conserva el nombre ya guardado**; el Armador lo adopta solo y lo anota en su registro. Te llega un aviso ⚠️.
  - **Es otro equipo, o no puede probar que es el mismo** → la central **lo rechaza** (error 409): no se registra ni aparece en `/estado`, y te llega un aviso ⛔ (una vez por hora).
    En el Armador sale «Ese ID de PC ya está registrado en la central con otro nombre…»; hay que abrir el botón Telegram y elegir **«Sí, soy yo»**.
  - Los Armador **anteriores a 3.1** no se bloquean (para no dejarlos mudos): solo generan el aviso «⚠️ mismo ID».
- **Si un nombre pasa a otro equipo** (reinstalaron Windows o cambiaron el PC): la central avisa «⚠️ ahora reporta desde OTRO equipo» y actualiza la huella.
- **Para cambiar el nombre de un PC a propósito:** usa `/renombrar CODIGO NOMBRE NUEVO` (versión 2.8).
- **Para volver a empezar de cero en el futuro:** en Neon → SQL Editor: `DELETE FROM public.pcs_registrados; DELETE FROM public.versiones_pc;` y luego `/olvidar` de los que queden en `/estado`.

## Novedades de la versión 2.5 — borrar con facilidad y ID repetido

- **`/eliminar`** funciona igual que `/borrar` (también `/quitar`). Sirve para un PC con error, detenido, terminado, sin reportar o apagado: lo quitas
  **antes** de que pasen las 2 horas. Un PC **en marcha** nunca se borra.
- **Botón «🗑 Borrar»** en cada PC de `/estado` que no está corriendo (si está sin reportar, pide confirmación). Y debajo de cada PC parado sale la línea `🗑 /borrar CODIGO`.
- **`/borrar` ya sale en el menú** de comandos de Telegram (el botón «/» junto al teclado).
- **Aviso de ID repetido:** si hay dos PC con el mismo ID (ej. «SNET018 - PC VICTOR» y «SNET018 PC VICTOR»), `/estado` y `/pcs` muestran
  «⚠️ Mismo ID repetido» con los dos nombres. Casi siempre es el mismo PC con el nombre escrito distinto.
- **`/olvidar` ahora no adivina:** si el texto coincide con varios PC te los lista y te pide el **nombre completo**
  (`/olvidar SNET018 PC VICTOR`). Cuando quita uno, te escribe el comando SQL exacto para borrarlo de la base.

**Cómo arreglar un PC repetido (ej. SNET018):**
1. En el PC, abre el Armador → botón Telegram → deja el nombre **correcto** y guarda (así deja de reportar con el nombre malo).
2. En Telegram: `/olvidar NOMBRE COMPLETO DEL QUE SOBRA` (el bot te devuelve el comando SQL).
3. En Neon → *SQL Editor* ejecuta ese comando, por ejemplo: `DELETE FROM public.pcs_registrados WHERE pc = 'SNET018 PC VICTOR';`
   (Para ver todos: `SELECT * FROM public.pcs_registrados ORDER BY pc;`)
4. Si no haces el paso 1, el PC se vuelve a registrar solo con el nombre malo.

**Por qué no salió «ya estaba registrado» al registrarlo:** esa pregunta solo existe en el bot 2.4+ **y** en el Armador 2.8+. Con el bot todavía en 2.1,
la central no podía avisar. Además solo aparece cuando **tú cambias el nombre** en el diálogo del Armador y ese ID ya existe con otro nombre.

## Novedades de la versión 2.4 — el ID del PC y la pregunta «¿eres tú?»

El **ID** de un PC es lo que va **antes del nombre**: en «SNET018 - PC VICTOR» el ID es `SNET018` (da igual si escriben `snet018`, `SNET 018` o `SNET18`). Cada ID es un solo PC.

- **Al guardar el nombre en el Armador (2.8)**, la central revisa si ese ID ya está registrado con otro nombre. Si es así, el Armador pregunta:
  «Ese ID ya está registrado en la central como «SNET018 - PC VICTOR». ¿Eres tú?»
  - **Sí, soy yo:** el Armador usa exactamente el nombre ya registrado (no se crean duplicados por un guion o un espacio).
  - **No, es otro PC:** no se guarda el nombre y el Armador explica que ese ID ya está en uso. Si el PC de verdad cambió, borra el registro viejo con el script SQL de abajo (ver 2.2).
- **Si un PC se conecta de todos modos con el mismo ID y otro nombre** (por ejemplo, con un Armador viejo), no se bloquea, pero la central te avisa por Telegram:
  «⚠️ «SNET018 PC VICTOR» se conectó con el mismo ID (SNET018) que «SNET018 - PC VICTOR», que ya estaba registrado…». En ese caso no sale «🆕 PC nuevo».
- **Si el ID es nuevo**, todo sigue igual: se registra y sale «🆕 Se conectó un PC nuevo».
- La pregunta solo sale cuando alguien **cambia el nombre** del PC en el Armador; guardar solo la URL o la clave no pregunta nada.
- Nombres que no empiezan con letras y número (por ejemplo «Auditoria»): el ID es el nombre completo.
- Si la central es una versión vieja o no hay conexión, el Armador guarda el nombre como siempre (no se bloquea a nadie).

## Novedades de la versión 2.3 — modo ahorro (Railway Serverless)

**La idea:** Railway cobra por el tiempo que el servicio está despierto. Con «Serverless» activado, Railway **duerme** el servicio si pasan unos 5 minutos
sin que salga ningún tráfico de él hacia afuera (a internet, a Neon, a Telegram…). Antes la central preguntaba a Telegram sin parar, hablaba con Neon
cada minuto y cada PC reportaba cada 15 s: **nunca iba a dormir**. Ahora:

- **Telegram avisa a la central (webhook)** en vez de que ella le pregunte todo el tiempo. Cuando escribes algo, Telegram llama a la central y ella despierta.
- **Los PC en reposo reportan cada 30 minutos** (antes cada 15 s). En cuanto un PC inicia una corrida, el Armador 2.7 lo avisa en 5 s y vuelve a reportar cada 5 s;
  mientras haya un PC corriendo, todos reportan cada 15 s y la central no duerme.
- **Un PC que termina una corrida sigue reportando cada 15 s durante 20 minutos más** (por si pides su Excel); después vuelve al reposo largo.
- **La central no duerme mientras tenga algo que vigilar:** un PC corriendo, un PC que se cayó con una corrida a medias (se queda despierta hasta mandar el
  «ÚLTIMO AVISO»), o un «Resumen del horario de silencio» por mandar. Para eso hace una llamada muy barata a Telegram cada 2 minutos.
- **No toca la base de datos cuando no hay nada que hacer** (la revisión de PC borrados con el script se hace solo mientras hay trabajo o al despertar).
- **El aviso «🟢 La central arrancó» ya no sale cada vez que despierta**: solo cuando publicas una versión nueva (push). Si no lo quieres ni así: variable `AVISAR_ARRANQUE=0`.

**Lo que cambia para ti (son los costos del ahorro):**
- La primera respuesta después de un rato dormida puede tardar unos segundos; si falla, Telegram y los PC reintentan solos.
- Si pides el **Excel de un PC que lleva más de 20 min en reposo**, la orden le llega en su próximo reporte (hasta 30 min). Si lo necesitas ya, entra a ese PC y pulsa Descargar Excel,
  o espera. Mientras haya una corrida en otro PC, todos reportan cada 15 s y la orden llega rápido.
- Un PC en reposo que se apaga ya no se marca «sin reportar» a los 3 min sino después de más de 1 hora (lo normal en reposo largo). Los PC **con corrida en marcha** siguen avisándose a los 3 min, igual que antes.
- Borrar un PC con el script SQL se nota apenas la central despierte (o en 1 minuto si hay trabajo).

**Variables (opcionales, en Railway):** `AHORRO=0` apaga el modo ahorro y vuelve a como era (Telegram por consulta, sin dormir) · `REPOSO_MIN=30` cada cuántos minutos reporta un PC en reposo ·
`REPOSO_TRAS_MIN=20` minutos «despierto» después de terminar una corrida · `AVISAR_ARRANQUE=0` · `URL_PUBLICA` (solo si la central no toma sola su dirección de Railway).

**Cómo saber si está durmiendo:** en Railway, tu servicio deja de mostrar logs nuevos mientras nada corre y el panel lo marca como dormido/inactivo; en `/salud` verás `"hay_trabajo": false`.
Si nunca duerme, casi siempre es porque queda algún PC con el Armador viejo (anterior a la 2.7), o porque hay una corrida o un resumen de silencio pendiente.

## Novedades de la versión 2.2

- **PC registrados de forma permanente.** Cada PC que reporta por primera vez queda anotado en la tabla `pcs_registrados` de Neon (nombre,
  primera vez, última vez, versión del Armador). **Ya no se borra con nada del bot**: ni con un push, ni con `/olvidar`, ni con `/borrar`,
  ni porque pasen las 2 h de un PC terminado. Esos comandos solo lo quitan de la lista de `/estado`; sigue registrado.
- **El aviso «🆕 Se conectó un PC nuevo» sale una sola vez por PC**, la primera vez que se registra. Si lo quitas de la lista y vuelve a
  reportar, aparece otra vez sin ese aviso.
- **`/pcs`** ahora también lista al final los PC registrados que no están en la lista en ese momento.
- **Para borrar un PC del todo** hay que hacerlo en la base (Neon → *SQL Editor*):
  ```sql
  DELETE FROM pcs_registrados WHERE pc = 'SNET018 - PC VICTOR';
  ```
  El bot lo nota en un minuto y lo saca de su lista. Si ese PC **sigue reportando** (el Armador abierto), el bot lo vuelve a registrar solo;
  para borrarlo de verdad, cierra antes el Armador en ese PC. Para ver los registrados: `SELECT * FROM pcs_registrados ORDER BY pc;`
  El historial de versiones (`versiones_pc`) no se toca; si también quieres borrarlo: `DELETE FROM versiones_pc WHERE pc = '…';`
- **Si vienes de la 2.1**, al arrancar la 2.2 todos los PC que ya estaban quedan registrados automáticamente.
- **El nombre de cada PC** se sigue escribiendo una vez en el Armador de ese PC (se guarda junto al `.exe`); eso no depende del bot.

## Novedades de la versión 2.1

- **Todo se guarda en la base de datos Neon** (variable `DATABASE_URL` en Railway). Un push ya no borra PC, vinculaciones ni ajustes.
- **Historial de versiones por PC** en la tabla `versiones_pc`.
- Donde este manual dice «con Volume», desde la 2.1 también vale «con Neon».
- `/salud` ahora dice `"guarda_en": "neon"` y `"base_de_datos": "ok"`.
- Si Neon falla, el bot no pisa lo guardado y te avisa.
- Sin `DATABASE_URL` funciona como antes (Volume o solo memoria).

## Novedades de la versión 2.0

- **Botones en `/estado`:** debajo del estado sale una fila por PC con 🔎 *Detalle*, 📎 *Excel* (si ya tiene resultados) y 🛑 *Detener*
  (solo si está en marcha). Detener **siempre pide confirmación** («✅ Sí, detener» / «❌ Cancelar», vence en 60 s). Al final hay un botón
  «📎 Excel de TODOS en uno». No tienes que escribir nada.
- **Horario de silencio (por defecto 10 p. m. a 6 a. m., hora de Colombia):** de noche solo llegan los avisos **graves**
  (PC caído con una corrida en marcha, «sin avance» y los «ÚLTIMO AVISO»). Todo lo demás (avances, PC terminados, PC nuevo, versión nueva…)
  se junta y a las 6 a. m. llega **un solo mensaje** «🌅 Resumen del horario de silencio» con la hora de cada aviso, más los Excel que
  se hayan generado de noche. Cambiar: `/silencio 23 5` · ver: `/silencio` · apagar: `/silencio off` · volver al normal: `/silencio on`.
  Si el bot se reinicia sin Volume, lo que estaba guardado esperando se pierde (con Volume se conserva).
- **«🆓 PC libre»:** cuando un PC termina, el aviso trae al final «SNET018 quedó libre. A los otros les faltan N casos: SNET019 (7), SNET020 (2)»
  para que sepas a quién quitarle trabajo. Si algún otro PC está sin reportar, lo marca con ⚠️.
- **`/excel todos`:** un solo Excel con los resultados de todos los PC, con una columna «PC». Hojas: *Resumen por PC*, *Descargados*,
  *No descargados* y *Faltantes*. Se arma con lo último que cada PC le reportó a la central (no le pregunta a los PC), así que si alguno
  sigue corriendo el resultado es parcial (el mensaje lo avisa). Para el Excel completo y con todos los detalles de un PC usa `/excel NOMBRE`.
  Los textos largos pueden venir recortados por la central.
- **El Armador no cambia:** sigue la 2.5.

## Novedades de la versión 1.9

- **Comando `/vinculados`:** muestra qué chats reciben los avisos y cuáles **se conservan** al actualizar:
  🔒 fijo (variable `CHATS_AUTORIZADOS`), 💾 guardado en el Volume, o ⚠️ temporal (se pierde en el próximo push).
  Si hay chats temporales, te da la línea exacta para pegar en Railway → Variables → `CHATS_AUTORIZADOS` y dejarlos fijos.
- **Cómo no perder la vinculación en cada actualización** (basta UNA de las dos, se hace una sola vez):
  1. **Volume en `/data`** (recomendado; también conserva el estado de los PC). Con él, `/vincular` se guarda en disco.
  2. **Variable `CHATS_AUTORIZADOS`** con los ids de chat separados por coma (`/vinculados` te los da ya armados).
  Sin ninguna de las dos, Railway borra la vinculación en cada push y hay que repetir `/vincular CÓDIGO`.

## Novedades de la versión 1.8

- **El bot ya no avisa de un PC que se apaga o cierra el Armador si no tenía nada pendiente ni corriendo.** Un PC en reposo
  (sin corrida) o con todo terminado puede apagarse o cerrarse sin generar «🔌 dejó de reportar» ni «volvió a reportar».
- **Sí sigue avisando** cuando el PC que se calla tenía una corrida en marcha o casos pendientes (corrida detenida a medias):
  «dejó de reportar», recordatorios y el último aviso, como antes.
- Un PC en reposo que está apagado se ve en `/estado` dentro de **💤 EN REPOSO** («apagado o cerrado, último reporte hace…»),
  ya no en ⚠️ SIN REPORTAR. Ese grupo queda solo para PC con trabajo sin terminar.
- Aviso: el Armador reporta **siempre que el programa esté abierto**, aunque no haya casos corriendo (cada ~15 s en reposo).
  Por eso un PC en reposo aparece en `/pcs` con «reporta hace N s».

## Novedades de la versión 1.7

- **Un push (o un reinicio) ya no borra nada.** El bot guarda en disco la foto completa de cada PC (avance, ✅/❌, resultados),
  los PC que quitaste con `/borrar`, el contador de las 2 horas de los ✅ terminados y los contadores de avisos
  («sin reportar», «sin avance», «último aviso»). Al volver a arrancar recupera todo y sigue desde ahí.
- **Un proceso solo desaparece de la lista de tres maneras:** con `/borrar`, con la orden `/olvidar NOMBRE`, o solo, 2 horas
  después de terminar. Un push nunca lo borra ni lo hace reaparecer.
- Al reiniciarse **no repite avisos viejos** ni da por atascado a un PC por el tiempo que estuvo apagada la central.
  Si un PC terminó mientras la central estaba apagada, el aviso de «terminó» llega igual cuando vuelve.
- `/salud` ahora dice `guarda_en_disco`, `pcs_recuperados` y `guardado_hace_seg`, para comprobar que el disco funciona.
- Todo esto **necesita el Volume** (ver arriba). Sin Volume la central funciona como antes: pierde el estado en cada push.

## Novedades de la versión 1.6

- **El bot avisa cuando sale una versión nueva del Armador.** Cada 6 horas consulta las «Releases» de GitHub
  (`Cartera-SNet/ArmadorEsculapioTelegram`). Cuando aparece una versión más nueva que la de algún PC, manda **un aviso**
  con las novedades y la lista de PC que faltan por actualizar. Si siguen sin actualizar, manda **un recordatorio por día,
  máximo 3** (el tercero dice «último recordatorio»). Cuando todos los PC están al día, no manda nada.
- **Comando `/version`:** muestra la última versión publicada, los PC al día y los que faltan (con su versión actual).
- **`/estado`** muestra, al final, una línea «🆕 Armador X disponible · falta en N PC» mientras haya PC sin actualizar.
- El bot **solo avisa**: no actualiza nada. Hay que abrir el Armador en cada PC → Actualizaciones → Buscar actualizaciones
  (no se puede con una corrida en marcha).
- Solo cuenta si la release trae el `.exe` del Armador. Los PC que llevan más de 7 días sin reportar no cuentan como pendientes.
- Tras reiniciarse, el bot espera 3 minutos antes de la primera consulta (para que los PC alcancen a reportar su versión).
  Con el Volume (ver arriba) recuerda que ya avisó aunque se reinicie; sin él, puede repetir el aviso una vez.
- Variables opcionales en Railway: `REVISAR_VERSION_HORAS` (por defecto 6; `0` = no revisar ni avisar) y `REPO_ARMADOR`
  (por defecto `Cartera-SNet/ArmadorEsculapioTelegram`).
- Cada PC ya reporta su versión desde el Armador 2.4 en adelante: no hace falta actualizar nada más para que esto funcione.
  (Un PC con un Armador muy viejo que no manda su versión sale como «sin dato de versión».)

## Novedades de la versión 1.5

- **Tope de avisos también para PC trabados que siguen conectados.** Antes solo el PC que dejaba de reportar tenía
  tope; un PC conectado pero trabado repetía «🚨 sin avance» (cada 5 min) o «🐢 mismo caso» (cada 10 min) sin límite.
  Ahora, igual que con «sin reportar», se mandan hasta 15 avisos y un **«🚨 ÚLTIMO AVISO: revisar este proceso»**;
  después, silencio mientras siga igual. Si el PC avanza (o cambia de caso), el contador empieza de cero.
- El número 15 se cambia con `/avisos N` y vale para los tres avisos: sin reportar, sin avance y mismo caso.

## Novedades de la versión 1.4

- **Los ✅ terminados se quitan solos de `/estado` 2 horas después de terminar.** Ya no hace falta `/borrar` para
  limpiar la lista. Quedan ocultos, no borrados: si ese PC arranca una corrida nueva, vuelve a aparecer solo.
  Solo aplica a los ✅ terminados; los 🏁, ⚠️, ⏸️ y 💤 siguen hasta que los quites con `/borrar`.
- El tiempo se cambia con la variable `OCULTAR_TERMINADOS_MIN` en Railway (en minutos; `0` = no se quitan solos).
- `/estado` y `/ayuda` avisan de esto.

## Novedades de la versión 1.3

- **`/estado` ordenado por grupos:** 🔄 en marcha, ✅ terminados, 🏁 completaron sin confirmar, ⚠️ sin reportar.
- **`/estado NOMBRE`:** detalle de un solo PC (basta una parte del nombre o el código).
- **`/borrar`:** quita de la lista los PC terminados y los que completaron sin confirmar.
- **Estado «🏁 completó sin confirmar»:** un PC que ya hizo todos sus casos pero nunca mandó el aviso final deja de
  verse como caído y deja de generar alertas.
- **Tope de avisos:** de un PC sin reportar, sin avance o en el mismo caso se mandan hasta 15 avisos y un ÚLTIMO AVISO; después, silencio.
- **Mensaje de éxito** destacado cuando un PC termina sin errores (y uno distinto si terminó con errores).
- `/ayuda` con la lista simple de comandos.

Antes (versión anterior):
- Avisa cuando una corrida se **interrumpe** (programa cerrado o reiniciado, o corte antes de terminar).
- Avisa de atascos aunque el registro siga escribiendo, y **repite la alerta** mientras dure.
- Avisa cuando la **central** arranca o se reinicia.
- Detecta corridas muy cortas y corridas que ya estaban en marcha al conectarse.
- Si Telegram falla un momento, reintenta durante unos 4 minutos antes de descartar el aviso.

## Comandos

| Comando | Qué hace |
|---|---|
| `/estado` | Cómo van **todos** los PC, ordenados por grupos, con una línea de resumen arriba. Si es muy largo, llega en 2 o más mensajes (por grupos). |
| `/estado NOMBRE` | El detalle de **un** PC: avance, ✅/❌, hora de inicio, último reporte y avisos enviados. Ej.: `/estado andres`, `/estado SNET100`. Si el nombre coincide con varios, te muestra las opciones; si con ninguno, te lo dice. |
| `/borrar` | Quita de la lista **todos** los PC terminados (✅) y los que completaron sin confirmar (🏁). Responde cuántos borró y cuáles. **Nunca** borra un PC en marcha. |
| `/eliminar NOMBRE` | Lo mismo que `/borrar NOMBRE`. También hay botón «🗑 Borrar» en `/estado`. |
| `/terminados` · `/pendientes` · `/reanudar` · `/reiniciar` · `/pantalla` | Ver terminados (también los quitados), Excel de casos por volver a cargar, retomar o reiniciar un PC y foto de su pantalla. Ver «Novedades de la versión 2.11 (parte 2)». |
| `/log` | El registro (log) de todos los PC en un archivo, con hora y nombre de cada PC: hoy por defecto; `ayer`, `semana`, `mes`, una fecha, un PC o `SNET018 detalle`. Ver «Novedades de la versión 2.11». |
| `/cantidad` (o `/consulta`) | Descargas de cada PC/usuario: hoy por defecto; `ayer`, `semana`, `mes`, `total`, una fecha, `ips` (por empresa) o un PC. Ver «Novedades de la versión 2.9». |
| `/olvidar NOMBRE COMPLETO` | Saca un PC de la lista y te da el comando SQL para borrarlo de la base. Si hay varios parecidos, te los lista. |
| `/borrar NOMBRE` | Quita solo ese PC. Si está **sin reportar (⚠️)**, antes te pide confirmación con los botones «Sí, borrar» / «Cancelar» (también sirve responder SÍ o NO). |
| `/avisos N` | Cuántos avisos manda la central por PC con problema (sin reportar, sin avance o mismo caso) antes del último (por defecto 15, mínimo 2). Ej.: `/avisos 20`. |
| `/excel todos` | Un solo Excel con los resultados de todos los PC (columna «PC»). También sale con el botón de `/estado`. |
| `/silencio` | Muestra el horario de silencio de noche. `/silencio 22 6` lo cambia, `/silencio off` lo apaga, `/silencio on` lo deja como venía. |
| `/vinculados` | Qué chats están vinculados y si se conservan al actualizar; da la línea para dejarlos fijos. |
| `/version` | Qué versión del Armador tiene cada PC y si hay una nueva publicada. El bot avisa solo cuando sale una (1 aviso + hasta 3 recordatorios diarios). |
| `/avisos` | Muestra si los avisos están activos y te da **botones**: silenciar todos, activarlos, o silenciar/activar **un solo PC**. |
| `/avisos on` · `/avisos off` | Activa o silencia todos los avisos automáticos (los de todos los PC y de todos los chats vinculados). |
| `/manual` | El manual del bot dentro de Telegram, por temas con botones (`/manual 5`, `/manual control`, `/manual todo`). |
| `/ayuda` | La lista de comandos. |

Otros comandos que ya existían: `/pcs`, `/errores`, `/faltantes`, `/quedan` (antes `/pendientes`), `/caso N`, `/excel`, `/log`, `/detener`.
También puedes escribir con tus palabras («cómo van todos» muestra lo mismo que `/estado`).

## Los estados de un PC (los que ves en `/estado`)

| Grupo | Qué significa | Se puede borrar |
|---|---|---|
| 🔄 EN MARCHA | Está corriendo (muestra el avance, hace cuánto reportó y en cuánto termina) | **No** |
| ✅ TERMINADOS | Terminó y el programa mandó el aviso final (muestra cuánto duró). **Se quita solo de la lista a las 2 horas de terminar** | Sí (o se quita solo) |
| 🏁 COMPLETARON SIN CONFIRMAR | Hizo todos los casos (ej. 380/380), pero el programa nunca mandó el aviso final y lleva **más de 10 minutos** en silencio. **No genera alertas.** Si llega el aviso final real, pasa a ✅ | Sí |
| ⚠️ SIN REPORTAR (revisar) | Dejó de reportar con una corrida sin terminar. Muestra hace cuánto y cuántos avisos se mandaron («avisos: 15 de 15») | Sí, con confirmación |
| ⏸️ DETENIDOS O INTERRUMPIDOS | La corrida se detuvo o se cortó antes de terminar y el PC sigue reportando | Sí |
| 💤 EN REPOSO | El programa está abierto pero sin ninguna corrida | Sí |

Los dos últimos grupos solo aparecen si hay PC en ese estado (para que ninguno desaparezca de la lista).
Un PC que borras y sigue abierto **no reaparece solo**; vuelve a la lista cuando arranca una corrida nueva.

## Avisos de «sin reportar» (con límite)

Cuando un PC con una corrida sin terminar deja de reportar:
1. A los 3 minutos: «🔌 dejó de reportar» (es el aviso 1).
2. Luego, cada 15 minutos: «🔌 sigue sin reportar» (avisos 2 al 14).
3. En el aviso 15: «🚨 ÚLTIMO AVISO: … Por favor revisar este proceso.» y **no se manda nada más** de ese PC.
4. El PC sigue apareciendo en `/estado` como ⚠️ hasta que lo borres o vuelva.
5. Si vuelve a reportar: «✅ … volvió a reportar (avance X/Y)» y el contador empieza de cero.

Un PC que **ya hizo todos sus casos** no entra en este ciclo (aparece como 🏁 y no hay alertas).
El 15 se cambia con `/avisos 20`. **Sin Volume en Railway**, ese valor se pierde si la central se reinicia y vuelve a
15 (o al valor de la variable `MAX_AVISOS`); para dejarlo fijo, cambia `MAX_AVISOS` en Railway.

## Por qué a veces no llega el aviso final (PC KATHE, AUDITORIA 1)

El aviso «terminó» se manda cuando la central ve que el PC pasó de «corriendo» a «parado». El programa del PC
reporta cada 5 segundos mientras corre. Si cierran el programa (o apagan el PC) **justo al terminar**, antes del
siguiente reporte, la central se queda con el último dato «corriendo, 380/380» y nunca ve el cambio.
- **En la central (esta versión):** ese PC aparece como 🏁 «completó sin confirmar» y no hay falsas alertas.
- **En el programa del PC (Armador de Casos 2.2):** ahora manda un reporte final al instante, al terminar y al cerrar.
  Hay que actualizar el Armador en cada PC (con el botón «Actualizaciones» del programa).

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
| 🎉 Proceso terminado con éxito | Un PC terminó **sin errores** (mensaje destacado, con el Excel) |
| 🏁 Terminó con N errores | Un PC terminó pero con errores: revisar |
| ❌ Error / ⚠️ Advertencia | Un caso falla o requiere revisión |
| 🚨 Sin avance | 5 minutos sin actividad en el registro; se repite cada 5 |
| 🐢 Mismo caso | 10 minutos en un caso aunque haya actividad; se repite cada 10 |
| ✅ Retomó actividad | Salió del atasco |
| 🔌 Dejó de reportar | 3 minutos sin noticias de un PC **que tenía una corrida en marcha o casos pendientes** (un PC en reposo o ya terminado no avisa) |
| 🔌 Sigue sin reportar | Cada 15 minutos, si dejó una corrida sin terminar (hasta el aviso 14) |
| 🚨 Último aviso | El aviso 15 de un PC sin reportar; después no se manda más |
| ✅ Volvió a reportar | El PC reapareció (dice el avance) y el contador de avisos se reinicia |
| 📊 Avance | Cada 25 casos |
| 💓 Resumen | Cuando pasan 30 minutos sin ningún otro aviso y hay PC corriendo |
| 🆓 PC libre | Al final del aviso de terminado: qué PC quedaron con casos pendientes y cuántos |
| 🌅 Resumen del horario de silencio | A las 6 a. m. (o cuando termine tu horario): todo lo que se guardó de noche, en un solo mensaje |
| 🆕 Versión nueva del Armador | Sale una release más nueva que la de algún PC (1 aviso; luego 1 recordatorio por día, máximo 3) |

**Avisos graves (llegan aunque sea de noche):** 🔌 dejó de reportar / sigue sin reportar, 🚨 sin avance, 🚨 último aviso, y ⛔ corrida interrumpida.
**Se guardan para la mañana:** todo lo demás (🎉 terminados, 📊 avance, 🐢 mismo caso, 💓 resumen, 🆕 PC nuevo, 🆕 versión nueva, 📎 Excel automático).

## Si quieres cambiar algo (opcional)

| Quieres | Haz esto |
|---|---|
| Avance cada 10 casos | Escribe «avísame cada 10 casos» |
| Cambiar los minutos de «sin avance» | Escribe «alerta sin avance 8 min» |
| Resumen cada 60 minutos | Escribe «resumen cada 60 min» |
| Silenciar o reactivar avisos | «silencia los avisos» / «activa los avisos» (silenciar apaga **todas** las alertas) |
| Cambiar los minutos de «mismo caso» | Variable `ALERTA_CASO_MIN` en Railway (0 lo apaga) |
| Cambiar el recordatorio de PC caído | Variable `RECORDATORIO_MIN` en Railway (0 lo apaga) |
| Cambiar cuántos avisos se mandan por PC con problema (sin reportar, sin avance, mismo caso) | `/avisos 20` (o variable `MAX_AVISOS` en Railway para dejarlo fijo) |
| Cambiar cada cuánto se revisa si hay versión nueva del Armador (o apagarlo) | Variable `REVISAR_VERSION_HORAS` en Railway (6 por defecto; `0` = no avisar de versiones) |
| Cambiar cuánto tardan en quitarse solos los ✅ terminados | Variable `OCULTAR_TERMINADOS_MIN` en Railway, en minutos (120 = 2 h; `0` = no se quitan solos) |
| Cambiar el horario de silencio de noche | `/silencio 23 5` en Telegram (o variables `SILENCIO_DESDE` / `SILENCIO_HASTA` en Railway; si son iguales, no hay silencio) |
| Apagar o ajustar el modo ahorro (dormir) | Variables `AHORRO`, `REPOSO_MIN`, `REPOSO_TRAS_MIN` en Railway (ver «Novedades de la versión 2.3») |
| Cambiar la zona horaria de las horas | Variable `ZONA_HORARIA` en Railway (por defecto `America/Bogota`) |
| Consultar el estado | «cómo van todos», `/estado`, `/excel`, `/ayuda` |

## Dónde se guardan los ajustes

Los ajustes iniciales están en las variables de Railway. Con un Volume (`/data`), la central guarda
en `central.json` los chats, el estado completo de cada PC (también lo que ocultaste) y lo que cambies hablándole; **lo guardado tiene
prioridad sobre las variables**. Si ya tenías un Volume, «sin avance» seguirá en el valor anterior
(15 minutos) hasta que escribas «alerta sin avance 5 min».

## Problemas frecuentes

| Problema | Qué hacer |
|---|---|
| Dejaron de llegar avisos tras un reinicio | Falta `CHATS_AUTORIZADOS` o un Volume; vuelve a `/vincular` y configúralo |
| No llega nada y tampoco responde | Abre `https://TU-CENTRAL/salud`; si no carga, revisa Railway |
| Demasiadas alertas de atasco en casos pesados | Sube los minutos de «sin avance» o `ALERTA_CASO_MIN` |
| Un PC aparece "sin reportar" | Apagado, sin internet o programa cerrado |
| Un PC ya no existe o ya no quieres verlo | `/borrar NOMBRE` (o `/olvidar NOMBRE`) |
| Un PC dice "completó sin confirmar" | Ya hizo todos los casos; el programa no mandó el aviso final. Revisa su Excel y bórralo con `/borrar` |

## Límites

- **La central no puede avisar si ella misma está caída** (Railway fuera de servicio, sin saldo o
  token inválido). Para cubrirlo, usa un monitor externo que revise `/salud` y comprueba que la
  respuesta diga `"telegram": true`.
- La central solo sabe lo que cada PC le reporta; no ve la pantalla.
- Los avisos de esta versión se probaron con una simulación (PC en marcha, terminado, completó sin
  confirmar, sin reportar y abandonado), **no** con Telegram, Railway ni un PC real. Los botones
  «Sí, borrar / Cancelar» son lo más importante de probar con Telegram real: si algo falla, también sirve
  responder SÍ o NO.

## Seguridad y privacidad

Pasan números de caso, conteos y mensajes del registro; no nombres de pacientes. El token del bot
vive solo en Railway. Solo reciben avisos los chats vinculados.

## Para quien modifique el código

- `servidor.py`: rutas HTTP y variables de entorno.
- `central.py`: avisos (`_tick_pc`, `_vigilar_atasco`, `_vigilar_conexion`, `_avisar_fin`), los estados de un PC
  (`_estado_pc`, `_completo`), `/estado` (`_estado_todos`, `_estado_uno`), `/borrar` y los botones (`_cmd_borrar`,
  `_procesar_boton`) y respuestas.
- 2.8: `_cmd_renombrar`, `alias` (en `resolver_pc` y en el estado guardado) y `AlmacenPg.renombrar_pc`.
- 2.7: `_reiniciar_registro` (y `AlmacenPg.reiniciar_registro`), `resolver_pc`, `mismo_equipo`, `huellas` y `BASE_REGISTRO` en `central.py`; `/api/reportar` (409 / `nombre_oficial`) y `/api/nombre` (`mismo_pc`) en `servidor.py`.
- 2.5: `_cmd_olvidar`, `_ids_repetidos`, `_aviso_ids_repetidos`, botón `pc:b:ID` en `_boton_pc`.
- ID de PC (2.4): `id_de_pc`, `id_texto`, `nombre_con_mismo_id` en `central.py`; ruta `/api/nombre` en `servidor.py`.
- Modo ahorro (2.3): `_hay_trabajo`, `_intervalo_para`, `_umbral_silencio`, `_latido_red`, `_activar_webhook`, `recibir_update` en `central.py`; ruta `/telegram/<secreto>` en `servidor.py`.
- `motor.py`: cliente de Telegram, intenciones y textos de ayuda.
- `manual.py`: los temas de `/manual` (texto para usuarios no técnicos; si cambias un comando, actualiza aquí también).
- Prueba local: define las variables y ejecuta `python servidor.py` (requiere `requirements.txt`).
  Usa un bot de pruebas: dos programas con el mismo token se pelean.
  Con el modo ahorro la central le cambia el webhook al bot; si pruebas en tu PC con el token real, **le quitas el webhook a la central de Railway** y deja de recibir mensajes.
  Por eso usa un bot de pruebas, o pon `AHORRO=0` y, al terminar, reinicia el servicio en Railway para que vuelva a registrar su webhook.
