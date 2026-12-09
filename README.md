# IMU Marcha

Herramientas para la Etapa 2 del Proyecto 1 (Análisis de marcha y riesgo de caída, UNAB): comparar la
frecuencia dominante de la marcha medida con cámara contra una IMU lumbar.

El proyecto principal (Etapa 1, informes, notebooks y plan de la Etapa 2) está en
[proyecto-marcha-practicaI](https://github.com/diegobustos-code/proyecto-marcha-practicaI). Este repositorio
contiene solo el software de captura y procesamiento; no contiene datos de personas.

**Descargas listas para usar:** [última versión](https://github.com/diegobustos-code/imu-marcha-app/releases/latest)
(app de Windows, APK de Android y firmware). Lo que cambió en cada una está en [Versiones publicadas](#versiones-publicadas).

**¿Primera vez?** El [manual de uso](docs/MANUAL.md) explica paso a paso, con imágenes, cómo instalar y usar la app de
Windows, la app de Android y el firmware, qué hacer cuando algo falla y cómo modificar el sistema. También está en
[PDF](docs/Manual_IMU_Marcha.pdf).

| Carpeta | Qué es |
|---|---|
| `firmware/imu_marcha` | Firmware único (versión 2.5) para **M5StickS3**, **M5StickC Plus2** o **ESP32 + MPU-6050**: muestreo a 100 Hz, envío UDP (puerto 5005, paquetes de 164 bytes como `imu_esp32_udp.ino`), control HTTP (puerto 8080) y respaldo en la memoria interna. |
| `android` | App Android: prueba de compatibilidad del teléfono, emisor (el celular hace de IMU, con control remoto y respaldo), receptor (como `ver_imu.py`, con largo del recorrido y posición al partir) y **cámara** (el celular filma la sesión y el PC lo enciende y descarga el video). |
| `windows` | App de Windows: registro con varios equipos a la vez, inicio y término a distancia (también con el botón de la IMU, con pitidos), largo del recorrido y posición al partir, descarga del respaldo, procesamiento del video con MediaPipe, sincronización por saltos y concordancia (Bland-Altman e ICC con los criterios del plan). |
| `docs` | Manual de uso con imágenes, en Markdown y PDF. |
| `herramientas` | `ver_imu.py` y `simulador_esp32.py` (versión corregida de los programas del informe de la IMU). |

Las tres partes hablan el mismo protocolo, así que cualquier combinación funciona: el PC recibe del celular y de
cualquiera de las IMU al mismo tiempo, y los distingue por su dirección IP.

## Celular como cámara

En la pestaña **4. Cámara** de la app Android, el celular queda como cámara de la sesión mientras la pantalla
esté abierta. Aparece en la tabla de la app de Windows como «Cámara frontal» o «Cámara lateral» y:

1. Al **iniciar el registro**, el PC mide la diferencia entre el reloj del celular y el suyo y ordena grabar.
   El video se llama igual que la sesión (`P01_normal_1.mp4`), así que no hay que etiquetar nada a mano.
2. Al **detener**, el PC detiene la cámara junto con la IMU y descarga el video a la carpeta de la sesión como
   `<sesión>_video_<cámara>.mp4`, con su `.json` (cuadros por segundo reales, cuadros, duración, resolución,
   cámara usada y hora del celular al inicio). Si los cuadros reales quedan bajo el 90 % de lo pedido, lo avisa.
   Cuando comprueba que la copia tiene el mismo tamaño que el original, borra el video del celular.
3. En **Procesar**, al abrir la sesión el video se carga solo, con sus cuadros por segundo reales.

Si el video no se puede descargar al detener (el celular se fue de la red), queda pendiente y se baja solo
cuando la pantalla Cámara vuelve a estar abierta en la red. **Descartar** también borra el video del celular.

Opciones en la pantalla, cada una con su nombre: posición (frontal, lateral u otra), cámara (trasera o
delantera), orientación (vertical u horizontal), cuadros por segundo (60 o 30) y calidad (1080p o 720p). El botón
**⟲ Usar la delantera / Usar la trasera**, junto a «Grabar a mano», cambia de cámara con un toque. También se
cambia desde el PC: en la app de Windows, **clic derecho sobre la fila de la cámara** (cámara, cuadros por segundo
y calidad; no mientras graba). La cámara delantera de muchos celulares no admite 60 cuadros por segundo: en ese
caso graba a 30, lo avisa en la pantalla y en la tabla del PC, y el `.json` del video lo registra.

**Tamaño del video.** «Normal» deja la tasa que elige el celular (del orden de 100 MB por minuto a 1080p).
«Liviano» la fija en 4 Mbit/s (unos 30 MB por minuto) y «mínimo» en 2 Mbit/s (unos 15 MB por minuto). Para
MediaPipe basta con liviano o mínimo, porque la persona ocupa buena parte del cuadro; la cadencia (unos 2 Hz) se
mide igual a 30 cuadros por segundo. Lo más liviano que sigue siendo cómodo: 720p, 30 cuadros por segundo y
«mínimo». Se elige en la pantalla Cámara o con clic derecho en la tabla del PC. La sincronización fina sigue haciéndose con los saltos: la hora del inicio sirve para ubicar
el video, pero el reloj del celular y el de la IMU no coinciden al milisegundo.

**Red:** un video de 1 minuto a 1080p pesa del orden de 100 MB. La red que crea la propia IMU (IMU-Marcha) es
lenta para eso, así que con cámaras conviene un router y que la IMU se una a esa red (ver la sección siguiente).
Un mismo celular no puede ser IMU y cámara a la vez.

## Red de la IMU y batería (firmware 2.0)

**Dos modos de red, sin recompilar.** En la app de Windows, **Red de la IMU…** cambia el modo. Desde el firmware
2.5 también se puede desde cualquier navegador: al conectarse a la red IMU-Marcha se abre sola una página
(`http://192.168.4.1`, o la IP de la pantalla si la IMU está en un router) que muestra el estado, busca las redes
cercanas y guarda la elegida. Mientras graba, la página no deja buscar redes ni cambiar la red.

| Modo | Cómo se conecta | Cuándo usarlo |
|---|---|---|
| Router | La IMU, el PC y los celulares se unen al mismo router de 2.4 GHz. | Caminatas y sesiones con cámaras. Poner el router al medio del recorrido: así nadie queda a más de 8 m. |
| Directo | La IMU crea la red IMU-Marcha (clave `marcha2026`) y el PC se conecta a ella. | Pruebas rápidas sin router, con el PC cerca. |

La IMU guarda el router en su memoria. Si al encender no lo encuentra en 10 s, vuelve sola al modo directo, y
mantener apretado el botón grande al encenderla también la deja en directo. El router no debe tener
"aislamiento de clientes" (las redes de invitados suelen tenerlo), porque los equipos tienen que verse entre sí.

**Envío directo al PC.** Antes la IMU difundía los datos a toda la red. En WiFi, un paquete difundido se manda
una sola vez y nadie confirma que llegó, por eso en la prueba del 01-12-2026 se perdió entre el 20 y el 55 % en
vivo. Ahora la app de Windows se "suscribe" a la IMU (`/suscribir`, renovado cada 5 s) y la IMU le envía los
datos directo: el WiFi confirma cada paquete y lo reenvía si falla. El respaldo en la memoria sigue igual, así
que lo que se pierda igual se recupera al detener. Si nadie está suscrito, la IMU vuelve a difundir, y
`ver_imu.py` sigue funcionando. La pestaña Receptor de la app Android también se suscribe sola.

**Batería.** La pantalla queda atenuada y se apaga sola a los 20 s. Con la pantalla apagada, el primer toque
del botón solo la enciende y no inicia ni detiene una grabación (así no se corta una sesión por un roce). Se
enciende un momento al iniciar o detener, si se llena la memoria y, con batería bajo 15 %, cada minuto. El
procesador trabaja a 80 MHz en vez de 240, y en modo router el WiFi descansa entre paquetes mientras no graba
(durante la grabación queda siempre despierto, para no perder datos). Los valores se cambian al inicio del
firmware (`BRILLO`, `PANTALLA_MS`, `CPU_MHZ`).

**Calor.** Lo que más calienta al Stick es la radio WiFi transmitiendo y la carga de la batería, no la pantalla.
Por eso conviene no grabar con el equipo enchufado. El firmware 2.1 muestra la temperatura del chip en la
pantalla y la app de Windows la indica en la tabla si pasa de 50 °C.

## Pantalla de la IMU (firmware 2.1 y 2.2)

Barra de color arriba (verde LISTO, rojo GRABANDO, naranja memoria llena) con la batería y un `+` si está
cargando. Mientras graba: nombre de la sesión, tiempo en grande y kB guardados. Siempre: si hay un PC
conectado, la red y su señal, la IP, cuántos respaldos hay en la memoria (en amarillo si quedaron sin bajar)
y los minutos libres, y la temperatura. Al terminar una sesión, el PC deja un aviso abajo: verde
`OK P01_tug_1 (borrado)` si todo quedó completo en el PC y el respaldo se borró, o naranja `REVISAR …` si hay que
mirar la app.

## Iniciar y detener con el botón de la IMU (firmware 2.2; pitidos desde el 2.4)

Un toque al botón grande solo enciende la pantalla. **Mantenerlo apretado 1 s** inicia o detiene:

- **Con la app de Windows conectada** (la pantalla dice «PC conectado»), le pide al PC que inicie o detenga el
  registro completo: la IMU, las cámaras de los celulares y el guardado, con el participante, el tipo de registro,
  la condición y la repetición que estén en la pantalla del PC. Es lo mismo que apretar «Iniciar registro» en el PC.
  La IMU muestra «Pidiendo al PC…» y luego GRABANDO. Desde el firmware 2.4 da un pitido largo cuando todo
  quedó grabando (señal para partir). Al terminar de caminar, otra vez 1 s apretado detiene todo: la IMU, el video
  de las cámaras y la sesión en el PC, que baja y verifica el respaldo y los videos. Al final, el aviso verde o
  naranja de siempre, con dos pitidos cortos (todo OK) o tres graves (revisar el PC). Ese último pitido tarda unos
  segundos, lo que demora la descarga: conviene esperarlo antes de la pasada siguiente.
- **Sin PC**, graba o detiene un respaldo solo en la memoria de la IMU (`boton_<segundos>.bin`), como antes; desde el
  2.4 con un pitido al iniciar y dos al detener. Con solo el celular como receptor, el botón no controla el CSV del
  celular: ahí se usa «Segundos» en la pestaña Receptor para que se detenga solo.

Como nadie está frente al PC, la app no abre ventanas: si un equipo no está listo no inicia y la IMU muestra en
naranja «PC: equipos no listos»; si la sesión ya existe, sube la repetición hasta una libre. Dos pedidos con menos
de 3 s de diferencia cuentan como uno. Se desactiva con la casilla «Iniciar y detener con el botón de la IMU».

## Pruebas sin ayudante: pitidos, largo del recorrido y posición al partir (firmware 2.4)

Pensado para hacer las pruebas solo, con la IMU ya puesta en la espalda:

- **Pitidos** (M5StickS3 y Plus2, casilla «Pitar en la IMU al iniciar…»). Mantienes apretado 1 s el botón de la IMU;
  cuando la IMU, el PC y las cámaras ya están grabando, la IMU da **un pitido largo**: es la señal para partir. Si
  algo no partió (por ejemplo, una cámara), da **tres pitidos graves** y muestra qué revisar. Al detener, **dos
  pitidos cortos** si quedó todo OK o tres graves si hay que mirar el PC. Sin PC, el botón también pita al iniciar y
  al detener el respaldo local.
- **Largo del recorrido.** En la app de Windows (y en la pestaña Receptor de la app Android, cuando no hay PC) se
  indica el largo del pasillo que tengas; en casa, 5 a 8 m. El TUG usa 3 m y la marcha del SPPB 4 m, que se ponen
  solos al elegir esa condición. Queda en `sesion.json` (`largo_m`) o, en Android, en un `.json` junto al CSV. La
  app avisa en rojo si con ese largo cada tramo recto dura menos de los 6 s que pide el análisis.
- **Posición al partir.** Las caminatas parten de pie; el TUG y el 5xSTS, sentado en una silla con apoyabrazos
  (al pitido largo se para, camina hasta el cono, gira, vuelve y se sienta). Se elige solo con la condición y se
  puede cambiar. Si parte sentado, la marca de sincronización (salto) se hace de pie, antes de sentarse.

## Pasillos cortos: giros y tramos rectos

Si el pasillo es corto, se puede caminar ida y vuelta. Al procesar, la app detecta cada giro con el giroscopio de la
IMU (al dar la vuelta, el giro sobre el eje vertical sube a 100-200 °/s durante cerca de un segundo) y lo saca, con
medio segundo de margen, de la IMU y del video; también saca los ratos de pie quieto al inicio y al final. La
frecuencia se calcula promediando los espectros de los tramos rectos que quedan, cada uno filtrado por separado, y la
pasada es válida si suman al menos 6 s. En «Procesar sesión» los giros se ven en rojo y los ratos quietos en gris; se
puede desactivar con la casilla «Sacar los giros…». `resultado.json` guarda `n_giros`, `duracion_recta_s` y
`tramos_rectos_video_s`.

## Memoria de los equipos y aviso de «todo OK»

El respaldo ocupa unos 98 kB por minuto. Con el firmware 2.5, los Stick usan `partitions.csv` (junto al `.ino`),
que deja unos 4,8 MB para respaldos, unos 49 minutos; antes eran 1,5 MB, unos 14 minutos. El ESP32 DevKit de
4 MB sigue con la tabla de siempre. La primera vez que se sube el 2.5 a un Stick se borran los respaldos que
tuviera (la red guardada se mantiene), así que antes conviene **Recuperar respaldos…**.

Al detener, el PC baja el respaldo de cada IMU y el video de cada celular y comprueba que la copia tenga el
mismo tamaño que el original, archivo por archivo. Recién ahí los borra del equipo (casilla «Borrar del equipo
el respaldo y el video ya verificados en el PC», activada por defecto). Si algo falla, no se borra nada y queda
pendiente. La app muestra una franja verde **Todo OK** (sesión completa, sin paquetes faltantes, videos bajados
y memoria liberada) o una ámbar con lo que hay que revisar, y lo mismo queda en `sesion.json` (`todo_ok`,
`problemas`). La copia `respaldo_<equipo>.bin` se conserva siempre en la carpeta de la sesión.

Si una IMU se reinició durante el registro, la franja queda ámbar aunque no falten paquetes: los tramos se
unen seguidos y los segundos que tardó en volver a encender no quedan medidos, así que esa pasada se repite
(como dice el plan de la Etapa 2). Desde el firmware 2.3, el archivo que la IMU está escribiendo, también el de
continuación `<sesión>_contN.bin`, no se puede bajar ni borrar mientras graba. El resumen de cada equipo indica
además cuántas muestras quedaron en el tope del formato (±4 g o ±500 °/s), para revisar en la prueba de banco
si el sensor se satura, por ejemplo al sentarse en el 5xSTS.

**Recuperar respaldos…** muestra lo que quedó en la memoria de las IMU. Lo que no tiene sesión (por ejemplo,
grabaciones hechas con el botón del equipo o pruebas de calibración) se baja a `_sin_sesion\<equipo>\` como
`.bin` y `.csv`. **Liberar lo ya guardado en el PC** borra del equipo solo lo que ya tiene una copia completa.

## Estudio o prueba

En **Tipo de registro** se elige:

| Tipo | Dónde se guarda | Resultados |
|---|---|---|
| Estudio: agregar datos al estudio | `<carpeta>\<participante>\<sesión>\` | Se suman a `resultados_etapa2.csv` y a la concordancia. |
| Prueba de caminata (no entra al estudio) | `<carpeta>\_pruebas\<participante>\<sesión>\` | Van a `_pruebas\resultados_pruebas.csv`. |

Las pruebas graban igual (IMU, cámaras, respaldo y verificación), así que sirven para ensayar la sesión,
mostrar el equipo o revisar la cámara sin mezclar nada con los datos del estudio.

## Revisar el sensor

**Revisar sensor…** usa los últimos 10 s de la IMU seleccionada, quieta sobre la mesa: comprueba que el
acelerómetro mida cerca de 1 g y que el giroscopio no tenga un desvío de más de 5 °/s. No corrige ni guarda
nada. Para el estudio no hace falta calibrar: la frecuencia dominante es la posición del pico del espectro y no
cambia con estos desvíos pequeños.

## Protección de los datos

| Falla | Qué hace el sistema |
|---|---|
| Se pierden paquetes por WiFi | La IMU guarda todo en su memoria; al detener, el PC baja el respaldo y rellena. |
| El PC se cierra o se cuelga | Cada paquete se escribe al disco apenas llega (`vivo_<equipo>.dat`) y la sesión queda marcada con `en_curso.json`. Al abrir la app, ofrece recuperarla: cierra el registro en los equipos y baja sus respaldos. |
| Corte total del WiFi al detener | Las órdenes se reintentan; si no hay caso, el respaldo queda en `pendientes.json` y se baja solo cuando el equipo vuelve a la red. |
| La IMU se reinicia mientras graba | El respaldo se asienta cada segundo; al encender, la IMU sigue grabando en `<sesion>_contN.bin` y el PC une los tramos. |
| La memoria de la IMU se llena | Cierra el archivo sin corromperlo y lo informa (`memoria_llena`). |
| El celular apaga la pantalla | El emisor corre como servicio en primer plano y el respaldo se asienta cada segundo. |
| Se empezó mal una pasada | El botón **Descartar** detiene el registro en curso (o toma la última sesión), borra los respaldos en los equipos y mueve la carpeta a `descartadas\`, sin borrarla del todo. |
| Durante el registro | Alertas visibles y sonoras si un equipo deja de enviar más de 3 s, baja del 15 % de batería, se queda sin memoria, deja de grabar o se reinicia. |

## Protocolo de control (HTTP, puerto 8080)

| Ruta | Respuesta |
|---|---|
| `/estado` | JSON con equipo, batería, si está grabando, sesión, memoria libre y, desde el firmware 2.0, red (`modo_red`, `red`, `rssi`) y suscriptores; desde el 2.1, `archivos`, `cargando` y `temp_c`; desde el 2.2, `boton` (veces que se pidió iniciar o detener con el botón) |
| `/suscribir`, `/desuscribir` | Firmware 2.0: los datos van directo a quien lo pide (vence a los 15 s si no se renueva) |
| `/red?ssid=X&clave=Y`, `/red?ssid=` | Firmware 2.0: guarda el router y reinicia en modo router, o lo olvida y reinicia en modo directo |
| `/inicio?sesion=P01_normal_1` | Empieza a guardar el respaldo `P01_normal_1.bin` |
| `/fin` | Termina el respaldo |
| `/archivos` | Lista de respaldos |
| `/archivo?n=P01_normal_1.bin` | Descarga un respaldo (mismos paquetes de 164 bytes, uno tras otro) |
| `/borrar?n=...` | Borra un respaldo |
| `/aviso?txt=X&ok=1&pitido=inicio` | Firmware 2.1: muestra un aviso del PC en la pantalla (verde con `ok=1`, naranja con `ok=0`). Desde el 2.4, `pitido=inicio` (largo), `ok` (dos cortos) o `revisar` (tres graves); sin `pitido`, no suena |
| Puerto 80: `/`, `/escanear`, `/guardar` | Firmware 2.5: página de configuración para el navegador (estado, búsqueda de redes y cambio de red). No la usan las apps. |
| `/emisor/iniciar`, `/emisor/detener` | Solo el celular: enciende o apaga el envío de datos desde el PC |
| `/camara/estado`, `/camara/hora` | Solo la pantalla Cámara: estado (lista, grabando, cerrando, memoria, batería) y hora del celular en ms |
| `/camara/inicio?sesion=X`, `/camara/fin` | Empieza y termina el video `X.mp4` |
| `/camara/config?lente=delantera&fps=30&calidad=720p&peso=liviano` | Cambia la cámara, los cuadros por segundo, la calidad o el tamaño del video (no mientras graba) |
| `/camara/archivos`, `/camara/archivo?n=X.mp4`, `/camara/borrar?n=X.mp4` | Lista, descarga y borra los videos y sus `.json` |

### Celular en modo remoto

En la pestaña Emisor, **Modo remoto** deja el celular esperando: avisa a la red cada segundo (paquete
`IMUM` en el puerto 5005) y la app de Windows lo enciende sola al iniciar el registro. Así el celular
puede ir sujeto en la zona lumbar sin tocarlo durante la sesión.

### Error de socket en Windows (WinError 10013)

Significa que otro programa ocupa el puerto 5005. La app lo diagnostica y muestra qué programa es. Si es
el servicio de uso compartido de Windows Media Player (`wmpnetwk.exe`), se detiene desde PowerShell como
administrador:

```
sc.exe stop WMPNetworkSvc
sc.exe config WMPNetworkSvc start= disabled
```

## Datos en el PC

La carpeta de datos se elige en la app (por defecto `F:\Practica_I\Etapa2_datos`). Cada sesión queda en
`<carpeta>\<participante>\<sesión>\`, donde la sesión es `<participante>_<condición>_<repetición>`, y todos sus
archivos empiezan con el nombre de la sesión, para que el video y los datos se emparejen solos:
`<sesión>_imu_<equipo>.csv` (columnas `t_s, ax_g, ay_g, az_g, gx_dps, gy_dps, gz_dps`) y
`<sesión>_video_<cámara>.mp4` con su `.json` si hubo cámaras (por ejemplo `P01_tug_1_imu_M5StickS3.csv` y
`P01_tug_1_video_Cámara_frontal.mp4`). Las sesiones grabadas antes de este cambio conservan los nombres
`imu_<equipo>.csv` y `video_<cámara>.mp4`, y la pestaña Procesar abre los dos. Además: `respaldo_<equipo>.bin`, `paquetes_<equipo>.csv`
(hora de llegada de cada paquete), `sesion.json` (con el largo del recorrido, `largo_m`, y la posición al partir,
`inicio_posicion`), y después del procesamiento `puntos_video.csv` y `resultado.json`.
Todas las sesiones procesadas se reúnen en `resultados_etapa2.csv`.

## Versiones publicadas

Cada cambio que llega a `main` compila y publica sola una versión nueva en
[Releases](https://github.com/diegobustos-code/imu-marcha-app/releases), con la app de Windows, la APK y el firmware.
Algunos números no existen porque esa compilación no se publicó, y dos versiones seguidas pueden traer lo mismo
cuando solo cambió el README. La columna «Actualizar» dice qué hay que reinstalar respecto de la versión anterior.

| Versión | Fecha | Qué cambió | Actualizar |
|---|---|---|---|
| v52 | 09-12-2026 | Cámaras USB: **vista en vivo** para ubicar la cámara («Ver lo que ve la cámara» o clic derecho en la tabla), con MediaPipe dibujando el esqueleto y avisando si se ve el cuerpo completo, si falta cabeza o pies, si se ve chica o si la imagen está girada. Se pausa mientras graba. | Windows |
| v51 | 09-12-2026 | **Cámaras USB del PC** (webcam o la del notebook): botón «Cámaras USB…» en Registro. Se presentan a la app igual que un celular cámara (127.0.0.20+índice, mismas rutas /camara/…), graban en un proceso aparte con la hora del PC en cada cuadro y el video queda junto al de la IMU sin bajarlo por WiFi. La app recuerda las cámaras elegidas. | Windows |
| v50 | 09-12-2026 | **Firmware 2.5**: página de configuración en el navegador (se abre sola al conectarse a IMU-Marcha, o en 192.168.4.1): estado, búsqueda de redes y cambio de red, bloqueada mientras graba. En los Stick, partitions.csv deja ~4,8 MB de respaldo (~50 min en vez de 14). El firmware se publica en dos zips (Stick y ESP32+MPU-6050). Probado el 08-12-2026: 8 pasadas sin paquetes perdidos y «libre ~51 min» en pantalla. Manual actualizado. | Firmware (antes, **Recuperar respaldos…**: la primera subida borra los respaldos de la IMU) |
| v49 | 09-12-2026 | Manual de uso revisado: figuras nuevas (arquitectura, secuencia con el botón, pasillo corto, pasada que parte sentada, cómo poner el celular) y capturas de Procesar todas, pasada sentada y Concordancia con tendencia. Sin cambios en las apps. | Nada |
| v47 | 09-12-2026 | Concordancia: recta de tendencia del Bland-Altman (pendiente, r, p) y desviación estándar de cada instrumento, con una lectura en palabras: si la cámara varía más que la IMU, la inclinación se explica por su ruido y no por un sesgo que crezca con la velocidad. | Windows (opcional) |
| v46 | 09-12-2026 | Concordancia: las pasadas grabadas antes de guardar la posición al partir salen como cuadrados («sin dato»), para no confundirlas con las de pie. | Windows (opcional) |
| v44 | 09-12-2026 | **Procesar todas las pasadas** de una vez (extrae MediaPipe si falta, desfase del reloj, pasada completa) con tabla de válidas, no válidas y errores. Si la pasada partió sentada se saca el momento de pararse y de volver a sentarse (giroscopio fuera del eje vertical sobre 60 °/s, en morado en el gráfico). Los resultados guardan `inicio_posicion`, `largo_m`, `levantarse_video_s` y `version_analisis`; Concordancia separa de pie y sentado. | Windows (reprocesar con «Procesar todas», marcando «Recalcular») |
| v43 | 08-12-2026 | Procesar: un giro que en el video parecía salto ya no mueve la sincronización ni el tramo (corría el desfase unos 0,35 a 0,4 s y dejaba el «Desde» después del «Hasta»). Se ignoran los saltos del video que caen en un giro de la IMU, y solo se aceptan si calzan con el reloj a menos de 0,2 s. El gráfico de sincronización usa una escala que no aplana la marcha. | Windows (volver a abrir y calcular las pasadas con giros) |
| v42 | 08-12-2026 | Concordancia: el eje de la diferencia se lee directo en Hz (antes pyqtgraph lo escalaba y mostraba «x0.001»). | Windows (opcional) |
| v41 | 08-12-2026 | Procesar: si el celular quedó de lado y la persona sale girada en el video, la cadera se mide sobre el eje del tronco (antes la cámara daba la mitad de la frecuencia, porque medía el balanceo lateral). Lo avisa al calcular y guarda `angulo_video_grados` en los resultados. | Windows (recalcular las pasadas con el video girado) |
| v36 | 08-12-2026 | Manual de uso con imágenes (`docs/MANUAL.md` y PDF). Registro: con un pasillo corto, la app ya no lo marca en rojo; dice cuántos tramos de ida y vuelta caminar, porque al procesar se sacan los giros. | Windows (opcional) |
| v35 | 08-12-2026 | Procesar: detecta los giros con el giroscopio de la IMU (y los ratos de pie quieto) y los saca de la IMU y del video; la frecuencia sale de los tramos rectos que quedan, y la pasada es válida si suman 6 s o más. Los giros se ven en rojo en el gráfico. Sirve para pasillos cortos, ida y vuelta. | Windows (y volver a calcular las sesiones) |
| v34 | 08-12-2026 | README con esta bitácora. Los programas son los de la v33. | — |
| v33 | 08-12-2026 | Al detener (botón o PC), la IMU y las cámaras paran a la vez, antes de las descargas; antes la IMU seguía grabando mientras se bajaba el video. | Windows |
| v32 | 08-12-2026 | Procesar: el desfase IMU–video sale de los relojes guardados en `sesion.json`; los saltos solo lo afinan. Antes los pasos fuertes se tomaban como saltos y el desfase quedaba corrido 4 a 7 s. Avisa si un resultado antiguo tenía el desfase corrido. | Windows (y volver a calcular las sesiones) |
| v30 y v31 | 08-12-2026 | Concordancia: selector entre resultados del estudio y de las pruebas. Registro: panel con desplazamiento para pantallas de 1080 px. | Windows |
| v29 | 08-12-2026 | README (botón con pitidos, `/aviso` con pitido, largo y posición en `sesion.json`). Los programas son los de la v28. | — |
| v28 | 08-12-2026 | Firmware 2.4: pitido largo cuando todo graba (señal para partir), dos cortos al terminar bien y tres graves si hay que revisar. Largo del recorrido y posición al partir (de pie o sentado, para TUG y 5xSTS) en Windows y en la pestaña Receptor de Android. | Firmware, Windows y APK |
| v25 | 08-12-2026 | Firmware 2.3: el archivo de continuación tras un reinicio (`_contN`) no se puede bajar ni borrar mientras graba. La sesión con reinicio queda para repetir, y el resumen cuenta las muestras en el tope del sensor. | Firmware y Windows |
| v24 | 04-12-2026 | Firmware 2.2: iniciar y detener el registro completo (IMU, cámaras y PC) manteniendo apretado 1 s el botón de la IMU. | Firmware y Windows |
| v22 y v23 | 04-12-2026 | Cámara: elegir la delantera o la trasera (desde el celular o el PC), tamaño del video (normal, liviano o mínimo) y sin falsa alerta al detener. | APK y Windows |
| v21 | 03-12-2026 | Firmware 2.1: video y datos con el nombre de la sesión, memoria liberada solo después de verificar la copia, registros de estudio o de prueba. | Firmware y Windows |
| v20 | 03-12-2026 | Condiciones de las pruebas del protocolo (TUG, SPPB, TAU, 5xSTS). | Windows |
| v19 | 01-12-2026 | Firmware 2.0: envío directo al PC, red por router o directa sin recompilar, ahorro de batería. | Firmware y Windows |
| v18 | 01-12-2026 | Celular como cámara: graba con el nombre de la sesión y el PC baja el video. | APK y Windows |
| v14 a v16 | 15-11-2026 | Android: modo remoto y corrección de textos. Windows: enciende solos los celulares, botón Descartar. README con la declaración de uso de IA. | APK y Windows |
| v10 y v11 | 15-11-2026 | Interfaz de Windows con iconos y tema claro u oscuro; diagnóstico del error 10013 del puerto 5005. | Windows |
| v8 y v9 | 15-11-2026 | Manejo de fallas: diario en el PC, recuperación de sesiones, respaldos pendientes con reintentos, reanudación tras un reinicio y servicio en primer plano en Android. | Todo |
| v4 a v7 | 15-11-2026 | Primera versión completa: firmware único con control remoto y respaldo, app de Windows (registro, procesamiento de video y concordancia), estado de sincronía y marca de sincronización. | Todo |
| apk-2 y apk-3 | 15-11-2026 | Primeras APK publicadas (compatibilidad, emisor y receptor). | APK |

## Compilación

Cada push compila la APK, el firmware (tres placas) y el ejecutable de Windows con GitHub Actions, corre las
pruebas y publica todo en *Releases*.

## Uso de inteligencia artificial

El firmware, las aplicaciones y parte de esta documentación se desarrollaron con asistencia de Claude
(Anthropic); por eso aparece como colaborador en los commits. El diseño del estudio, las decisiones
metodológicas, la revisión y las pruebas son del autor, que es responsable del contenido.
