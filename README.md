# IMU Marcha

Herramientas para la Etapa 2 del Proyecto 1 (Análisis de marcha y riesgo de caída, UNAB): comparar la
frecuencia dominante de la marcha medida con cámara contra una IMU lumbar.

El proyecto principal (Etapa 1, informes, notebooks y plan de la Etapa 2) está en
[proyecto-marcha-practicaI](https://github.com/diegobustos-code/proyecto-marcha-practicaI). Este repositorio
contiene solo el software de captura y procesamiento; no contiene datos de personas.

**Descargas listas para usar:** [última versión](https://github.com/diegobustos-code/imu-marcha-app/releases/latest)
(app de Windows, APK de Android y firmware).

| Carpeta | Qué es |
|---|---|
| `firmware/imu_marcha` | Firmware único para **M5StickS3**, **M5StickC Plus2** o **ESP32 + MPU-6050**: muestreo a 100 Hz, envío UDP (puerto 5005, paquetes de 164 bytes como `imu_esp32_udp.ino`), control HTTP (puerto 8080) y respaldo en la memoria interna. |
| `android` | App Android: prueba de compatibilidad del teléfono, emisor (el celular hace de IMU, con control remoto y respaldo), receptor (como `ver_imu.py`) y **cámara** (el celular filma la sesión y el PC lo enciende y descarga el video). |
| `windows` | App de Windows: registro con varios equipos a la vez, inicio y término a distancia, descarga del respaldo, procesamiento del video con MediaPipe, sincronización por saltos y concordancia (Bland-Altman e ICC con los criterios del plan). |
| `herramientas` | `ver_imu.py` y `simulador_esp32.py` (versión corregida de los programas del informe de la IMU). |

Las tres partes hablan el mismo protocolo, así que cualquier combinación funciona: el PC recibe del celular y de
cualquiera de las IMU al mismo tiempo, y los distingue por su dirección IP.

## Celular como cámara

En la pestaña **4. Cámara** de la app Android, el celular queda como cámara de la sesión mientras la pantalla
esté abierta. Aparece en la tabla de la app de Windows como «Cámara frontal» o «Cámara lateral» y:

1. Al **iniciar el registro**, el PC mide la diferencia entre el reloj del celular y el suyo y ordena grabar.
   El video se llama igual que la sesión (`P01_normal_1.mp4`), así que no hay que etiquetar nada a mano.
2. Al **detener**, el PC detiene la cámara junto con la IMU y descarga el video a la carpeta de la sesión como
   `video_<cámara>.mp4`, con `video_<cámara>.json` (cuadros por segundo reales, cuadros, duración, resolución,
   cámara usada y hora del celular al inicio). Si los cuadros reales quedan bajo el 90 % de lo pedido, lo avisa.
3. En **Procesar**, al abrir la sesión el video se carga solo, con sus cuadros por segundo reales.

Si el video no se puede descargar al detener (el celular se fue de la red), queda pendiente y se baja solo
cuando la pantalla Cámara vuelve a estar abierta en la red. **Descartar** también borra el video del celular.

Opciones en la pantalla: posición (frontal, lateral u otra), 60 o 30 cuadros por segundo, 1080p o 720p,
cámara trasera o delantera, y orientación vertical u horizontal. Avisa si la cámara no informa los cuadros por
segundo pedidos. La sincronización fina sigue haciéndose con los saltos: la hora del inicio sirve para ubicar
el video, pero el reloj del celular y el de la IMU no coinciden al milisegundo.

**Red:** un video de 1 minuto a 1080p pesa del orden de 100 MB. La red que crea la propia IMU (IMU-Marcha) es
lenta para eso, así que con cámaras conviene un router y que la IMU se una a esa red (ver la sección siguiente).
Un mismo celular no puede ser IMU y cámara a la vez.

## Red de la IMU y batería (firmware 2.0)

**Dos modos de red, sin recompilar.** En la app de Windows, **Red de la IMU…** cambia el modo:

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
| `/estado` | JSON con equipo, batería, si está grabando, sesión, memoria libre y, desde el firmware 2.0, red (`modo_red`, `red`, `rssi`) y suscriptores |
| `/suscribir`, `/desuscribir` | Firmware 2.0: los datos van directo a quien lo pide (vence a los 15 s si no se renueva) |
| `/red?ssid=X&clave=Y`, `/red?ssid=` | Firmware 2.0: guarda el router y reinicia en modo router, o lo olvida y reinicia en modo directo |
| `/inicio?sesion=P01_normal_1` | Empieza a guardar el respaldo `P01_normal_1.bin` |
| `/fin` | Termina el respaldo |
| `/archivos` | Lista de respaldos |
| `/archivo?n=P01_normal_1.bin` | Descarga un respaldo (mismos paquetes de 164 bytes, uno tras otro) |
| `/borrar?n=...` | Borra un respaldo |
| `/emisor/iniciar`, `/emisor/detener` | Solo el celular: enciende o apaga el envío de datos desde el PC |
| `/camara/estado`, `/camara/hora` | Solo la pantalla Cámara: estado (lista, grabando, cerrando, memoria, batería) y hora del celular en ms |
| `/camara/inicio?sesion=X`, `/camara/fin` | Empieza y termina el video `X.mp4` |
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

`F:\Practica_I\Etapa2_datos\<participante>\<participante>_<condición>_<repetición>\` con `imu_<equipo>.csv`
(columnas `t_s, ax_g, ay_g, az_g, gx_dps, gy_dps, gz_dps`), `video_<cámara>.mp4` y `video_<cámara>.json` si hubo
cámaras, `respaldo_<equipo>.bin`, `paquetes_<equipo>.csv`
(hora de llegada de cada paquete), `sesion.json`, y después del procesamiento `puntos_video.csv` y `resultado.json`.
Todas las sesiones procesadas se reúnen en `resultados_etapa2.csv`.

## Compilación

Cada push compila la APK, el firmware (tres placas) y el ejecutable de Windows con GitHub Actions, corre las
pruebas y publica todo en *Releases*.

## Uso de inteligencia artificial

El firmware, las aplicaciones y parte de esta documentación se desarrollaron con asistencia de Claude
(Anthropic); por eso aparece como colaborador en los commits. El diseño del estudio, las decisiones
metodológicas, la revisión y las pruebas son del autor, que es responsable del contenido.
