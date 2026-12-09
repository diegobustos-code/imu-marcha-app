# Manual de IMU Marcha

Guía técnica y operativa para el uso del sistema de medición sincronizada de marcha (sensor inercial lumbar,
aplicación de escritorio Windows y aplicación móvil Android).

*Firmware 2.5 y aplicaciones publicadas desde diciembre de 2026 (v52 o posterior) · Etapa 2: Registro y validación*

Este manual explica cómo operar el sistema de medición del Proyecto 1: la unidad inercial (IMU) ubicada en la
zona lumbar, la aplicación de Windows y la aplicación de Android. Está redactado para que cualquier profesional
clínico, kinesiólogo o estudiante pueda retomar el trabajo sin haber participado en etapas previas y sin
necesidad de saber programar. La sección final está orientada a quienes requieran modificar el código o ajustar
parámetros técnicos.

> **Nota de versiones:** si algún elemento de este manual difiere de lo que aparece en pantalla, prevalece la
> versión instalada. El detalle de los cambios por versión está en la
> [bitácora del README](../README.md#versiones-publicadas).

**Contenido**

1. [Qué hace el sistema](#1-qué-hace-el-sistema)
2. [Qué necesitas](#2-qué-necesitas)
3. [Instalar](#3-instalar)
4. [Primera prueba sin equipos (simulador)](#4-primera-prueba-sin-equipos-simulador)
5. [Grabar una sesión](#5-grabar-una-sesión)
6. [Procesar la sesión](#6-procesar-la-sesión)
7. [Concordancia cámara–IMU](#7-concordancia-cámaraimu)
8. [La app de Android](#8-la-app-de-android)
9. [Problemas comunes](#9-problemas-comunes)
10. [Para quien quiera modificar el sistema](#10-para-quien-quiera-modificar-el-sistema)

---

## 1. Qué hace el sistema

El sistema mide la frecuencia de paso de la marcha (pasos por segundo, en Hz; multiplicada por 60 es la
cadencia en pasos por minuto) mediante dos instrumentos que funcionan en paralelo: una cámara de video
analizada con MediaPipe y una IMU colocada en la zona lumbar. Después compara ambas mediciones para evaluar su
concordancia, que es el objetivo central de la Etapa 2.

![Arquitectura del sistema](img/fig_arquitectura.jpg)

*Figura 1. Arquitectura del sistema. Comunicación inalámbrica (WiFi 2.4 GHz) entre la unidad IMU lumbar (100 Hz
por UDP 5005), el celular cámara (controlado por HTTP 8080) y el PC de registro y procesamiento. En la práctica la
IMU va al centro de la zona lumbar, sobre la columna; la figura la muestra de costado para que se vea.*

El sistema se compone de tres elementos principales comunicados por WiFi:

- **Unidad IMU lumbar (M5StickS3, M5StickC Plus2 o ESP32 + MPU-6050):** registra aceleración lineal y
  velocidad angular a 100 Hz. Envía los datos en tiempo real al PC y guarda al mismo tiempo un respaldo en su
  memoria interna, para no perder datos si la red falla.
- **Celular cámara (app Android, pestaña 4):** graba el desplazamiento del participante. El PC controla a
  distancia el inicio y el término de la grabación y descarga el video automáticamente. En su lugar, o además,
  se puede usar una cámara conectada al PC por USB (sección 5.8).
- **PC con la app de Windows:** centraliza la operación. Inicia y detiene los dispositivos, almacena los
  registros, procesa el video con MediaPipe y calcula las métricas de concordancia.

No se requiere conexión a internet; basta con un router WiFi local de 2.4 GHz o con la red directa que genera
la propia IMU (`IMU-Marcha`, clave `marcha2026`).

## 2. Qué necesitas

| Equipo / elemento | Función | Especificaciones y observaciones |
|---|---|---|
| IMU (M5StickS3 recomendado) | Medir la marcha | Batería cargada. Usar con su clip o un cinturón elástico ajustado a la zona lumbar. |
| PC con Windows 10 u 11 | Registrar y procesar | Con adaptador WiFi. No requiere instalar Python ni otras dependencias. |
| Celular Android | Cámara | Android 10 o superior, montado en trípode. Un segundo celular puede operar como cámara lateral. |
| Router WiFi 2.4 GHz | Red común | Opcional para pruebas rápidas; muy recomendado al usar cámaras, por el peso de los videos. |
| Cable USB-C | Carga y firmware | Debe transmitir datos (algunos cables solo cargan). |
| Silla con apoyabrazos y cono | Pruebas TUG y 5xSTS | Solo para los protocolos que parten sentado o incluyen giros. |

## 3. Instalar

Todos los instaladores y el firmware se descargan desde la sección de versiones del repositorio:
**<https://github.com/diegobustos-code/imu-marcha-app/releases/latest>**.

| Archivo | Descripción |
|---|---|
| `IMU_Marcha_Windows.zip` | Aplicación de escritorio para Windows (registro, procesamiento y concordancia). |
| `IMU_Marcha.apk` | Aplicación móvil para Android (cámara remota, prueba de sensores, emisor y receptor). |
| `firmware_M5Stick.zip` | Firmware para el M5StickS3 y el M5StickC Plus2 (carpeta `imu_marcha` con `imu_marcha.ino` y `partitions.csv`). |
| `firmware_ESP32_MPU6050.zip` | Firmware para el ESP32 con sensor MPU-6050, ya ajustado para ese equipo. |

### 3.1 App de Windows

1. Descarga `IMU_Marcha_Windows.zip`.
2. Haz clic derecho sobre el archivo → **Extraer todo…** y guárdalo en una ruta accesible (por ejemplo,
   `Documentos\IMU_Marcha`). No ejecutes el programa directamente desde el archivo comprimido.
3. Abre la carpeta extraída y ejecuta `IMU_Marcha.exe`.
4. Si Windows muestra el aviso «Windows protegió su PC», selecciona **Más información** y luego **Ejecutar de
   todas formas**. Aparece porque el ejecutable no tiene firma comercial.
5. Cuando aparezca la alerta del Firewall de Windows, marca **Redes privadas** y acepta. Sin este permiso, el PC
   no recibe los paquetes de la IMU.

Para actualizar a una versión posterior, elimina la carpeta anterior y repite el procedimiento. Los registros no
se pierden, porque se guardan en la carpeta de datos configurada, fuera de la carpeta del programa.

### 3.2 App de Android

1. Desde el celular, abre la página de versiones y descarga `IMU_Marcha.apk`.
2. Abre el archivo desde Descargas. Otorga el permiso para instalar aplicaciones de origen desconocido si el
   sistema lo pide, y regresa.
3. Pulsa **Instalar**. Si Google Play Protect muestra una advertencia, selecciona **Instalar de todas formas**.
4. Abre IMU Marcha y concede los permisos de cámara, dispositivos cercanos o notificaciones, según corresponda.

### 3.3 Firmware de la IMU

Se hace una sola vez, o cuando se publica un firmware nuevo (lo indica la columna «Actualizar» de la bitácora
del README). Se usa el **Arduino IDE** (versión 2), gratuito en arduino.cc.

**Configuración inicial del Arduino IDE (una sola vez):**

1. Ve a **Archivo → Preferencias**. En «URLs adicionales de gestor de placas» pega:
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
2. Ve a **Herramientas → Placa → Gestor de placas**, busca **esp32** (de Espressif Systems) e instálalo.
3. Ve a **Herramientas → Gestionar bibliotecas**, busca **M5Unified** e instálala junto con todas sus
   dependencias.

**Carga del firmware en el dispositivo:**

1. Descarga el zip de tu equipo y extráelo. Queda una carpeta `imu_marcha` con `imu_marcha.ino` y, en el de los
   Stick, `partitions.csv`. No separes esos archivos ni cambies el nombre de la carpeta: el Arduino IDE necesita que
   la carpeta se llame igual que el `.ino`, y usa `partitions.csv` solo si está al lado.
2. Abre `imu_marcha.ino` en el Arduino IDE, conecta la IMU por USB y configura el menú **Herramientas** según esta
   tabla:

| Herramientas → … | M5StickS3 | M5StickC Plus2 | ESP32 + MPU-6050 |
|---|---|---|---|
| Qué descargar | **firmware_M5Stick.zip** | **firmware_M5Stick.zip** | **firmware_ESP32_MPU6050.zip** |
| Placa | **ESP32S3 Dev Module** | M5StickCPlus2 | ESP32 Dev Module |
| Flash Size | **8MB (64Mb)** | 8MB (por defecto) | 4MB (por defecto) |
| Partition Scheme | **8M with spiffs (3MB APP/1.5MB SPIFFS)** | 8M with spiffs (por defecto) | Default 4MB with spiffs |
| PSRAM | **OPI PSRAM** | — | — |
| USB CDC On Boot | **Enabled** | — | — |
| Erase All Flash Before Upload | Disabled | Disabled | Disabled |
| Puerto | El puerto COM asignado al conectar por USB (por ejemplo, COM7). | | |
| Si no conecta | **Mantener el botón de reinicio 2 s** hasta que la luz parpadee (modo descarga) y reintentar. | — | Mantener presionado BOOT al iniciar la carga. |

*En negrita, los parámetros que más se olvidan. Mantener «Erase All Flash» en Disabled evita borrar la red WiFi
guardada y los respaldos. En los Stick, `partitions.csv` reemplaza al Partition Scheme y deja unos 50 minutos de
respaldo en vez de 14.*

> **Si vienes del firmware 2.4 o anterior:** la primera vez que subas el 2.5 a un Stick se borran los respaldos que
> tenga guardados, porque cambia el reparto de la memoria. Antes de subirlo, abre la app de Windows y toca
> **Recuperar respaldos…**. La red WiFi guardada se mantiene.

3. Presiona el botón **Subir** (→). Tarda entre 1 y 2 minutos y termina bien cuando muestra
   `Hard resetting via RTS pin...` sin errores en rojo.
4. La IMU se reinicia sola y muestra **LISTO** en verde.

Si aparece este error en la consola, elegiste la placa equivocada (el M5StickS3 es ESP32-S3, no ESP32). Revisa
el paso 2:

```
esptool v5.3.1
Serial port COM7:
Connecting...
A fatal error occurred: This chip is ESP32-S3, not ESP32. Wrong chip argument?
Error al cargar: uploading error: exit status 2
```

## 4. Primera prueba sin equipos (simulador)

Antes de evaluar a un participante, conviene verificar la instalación con el simulador de la app de Windows,
que genera una señal de marcha a 1,9 Hz.

1. Abre la app de Windows.
2. En la pestaña **Registro**, pulsa **Iniciar simulador (prueba sin equipo)**. En la tabla aparece
   «Simulador» con estado «✓ listo».
3. En el panel derecho se ve la aceleración vertical y, en el gráfico inferior, el espectro con un pico cerca de
   1,9 Hz.
4. Ingresa un código de prueba (por ejemplo `P01`), selecciona **Prueba de caminata (no entra al estudio)** y pulsa
   **Iniciar registro**. Espera unos 10 segundos y pulsa **Detener registro**.
5. Si aparece la franja verde **Todo OK**, el sistema está operativo. Pulsa **Detener simulador**.

![Pestaña Registro con el simulador listo](img/win_registro.png)

*Figura 2. Pestaña Registro con un equipo listo. A la izquierda, los datos de la sesión; a la derecha, la señal y
el espectro en vivo.*

## 5. Grabar una sesión

### 5.1 Preparación antes de que llegue el participante

1. **Verificar carga:** la IMU, los celulares y el PC con batería suficiente.
2. **Configurar la red:** conecta el PC, la IMU y los celulares al mismo router de 2.4 GHz. Para unir la IMU al
   router, usa la página de configuración de la IMU desde el celular o el botón **Red de la IMU…** de la app de
   Windows (sección 5.7). Sin router, conecta el PC a `IMU-Marcha` (clave `marcha2026`), aunque la descarga de
   videos será más lenta.
3. **Ubicar la cámara:** en el celular, abre **4. Cámara → Abrir la cámara**, fíjalo **derecho** en el trípode y
   deja esa pantalla abierta toda la sesión (ver Figura 3). Si usas una cámara USB del PC, actívala en
   **Cámaras USB…** (sección 5.8).
4. **Verificar conexión:** en la tabla de Registro de la app de Windows deben aparecer la IMU y la cámara con
   estado «✓ listo».

![Cómo poner el celular en el trípode](img/fig_celular.png)

*Figura 3. El celular va derecho, igual que la opción «Orientación: vertical» de la pantalla Cámara. Si queda de
lado, la persona sale girada en el video: la app lo corrige al procesar y lo avisa, pero se pierde detalle.*

### 5.2 Datos de la sesión

| Campo | Cómo llenarlo |
|---|---|
| Carpeta de datos | Carpeta donde se guardan las sesiones. La aplicación recuerda la ruta elegida. |
| Participante | Código anonimizado (por ejemplo `P01`). **Nunca el nombre real de la persona.** |
| Tipo de registro | **Estudio** para las pasadas oficiales; **Prueba de caminata** para ensayos (se guarda en una carpeta aparte y no se mezcla). |
| Condición | Protocolo a evaluar: normal, TUG, 5xSTS, marcha del SPPB, etc. |
| Largo del recorrido | Longitud del pasillo en metros. En el TUG (3 m) y la marcha del SPPB (4 m) se pone sola. |
| Posición al partir | De pie para las caminatas; sentado para el TUG y el 5xSTS (se ajusta sola según la condición). Si en una caminata la persona parte desde una silla, elige **sentado**: al procesar se saca el momento de pararse (sección 6.3). |
| Repetición / Notas | La repetición sube sola. En Notas, las observaciones clínicas relevantes. |

Debajo del largo, la aplicación estima cuánto dura cada tramo recto. Si el aviso sale en naranjo (pasillo corto),
haz recorridos de ida y vuelta, al menos los tramos que indica: al procesar, la app saca los giros y suma los
tramos rectos.

### 5.3 Ejecución del registro

Hay dos formas equivalentes:

- **Desde el PC:** pulsa **Iniciar registro** para activar al mismo tiempo la IMU y la cámara, y **Detener
  registro** al terminar la prueba.
- **Desde el botón de la IMU (sin ayudante):** deja marcadas las casillas «Iniciar y detener con el botón de la
  IMU» y «Pitar en la IMU…».

![Secuencia temporal de registro con botón IMU](img/fig_secuencia_boton.jpg)

*Figura 4. Protocolo temporal con el botón de la IMU. Los tramos rectos (azul) entran al cálculo; los giros (rojo)
y los ratos de reposo (gris) se excluyen automáticamente. La pasada es válida si los tramos rectos suman al menos
6 segundos.*

1. Coloca la IMU en la zona lumbar y ubica al participante en el punto de partida.
2. Mantén presionado el botón principal de la IMU durante **1 segundo** (un toque breve solo enciende la pantalla).
3. Espera el **pitido largo**, que confirma que la IMU, la cámara y el PC están grabando, y recién ahí inicia la
   marcha.
4. Al terminar, vuelve a mantener presionado el botón 1 segundo.
5. Escucha la confirmación antes de la siguiente pasada: **dos pitidos cortos** indican que todo quedó guardado;
   **tres pitidos graves**, que hay que revisar el PC. Mientras tanto el PC está descargando el respaldo y el video.

Si nadie está frente al PC y algún equipo no está listo, la IMU muestra en naranjo «PC: equipos no listos» y no
inicia la grabación.

![Registro en curso](img/win_grabando.png)

*Figura 5. Registro en curso: la tabla muestra el estado de cada equipo y el gráfico, la señal en vivo.*

### 5.4 Verificación al detener

Al detener, el PC detiene ambos equipos al mismo tiempo, descarga el respaldo de la IMU y el video, verifica que
las copias estén completas y recién entonces libera la memoria de los dispositivos:

- **Franja verde (Todo OK):** registro completo; puedes seguir con la siguiente pasada.
- **Franja ámbar:** indica qué revisar. Lo más frecuente es un reinicio de la IMU durante la prueba, y en ese caso
  hay que repetirla.
- **Botón Descartar:** si la pasada partió mal (error de ejecución, alguien pasó por delante), pulsa
  **Descartar** para mover la pasada a la carpeta de descartadas sin borrarla definitivamente.

![Pasada terminada con Todo OK](img/win_terminado.png)

*Figura 6. Pasada terminada. La franja verde confirma que no faltó nada.*

### 5.5 Estados de la pantalla de la IMU

La pantalla se apaga sola a los 20 segundos para ahorrar energía; un toque breve la vuelve a encender sin
interrumpir el registro.

![Pantalla de la IMU: lista, grabando y terminado](img/d_pantalla.png)

*Figura 7. Estados de la pantalla (los valores son de ejemplo). Con el firmware 2.5, el M5StickS3 tiene espacio
para unos 50 minutos de respaldo, y el PC lo libera después de cada pasada.*

### 5.6 Estructura de almacenamiento de datos

Cada pasada se guarda en su propia carpeta, y todos sus archivos empiezan con el nombre de la sesión:

```
Etapa2_datos\
  P01\
    P01_normal_1\
      P01_normal_1_imu_M5StickS3.csv          datos IMU (t_s, ax_g, ay_g, az_g, gx_dps, gy_dps, gz_dps)
      P01_normal_1_video_Cámara_frontal.mp4   video registrado
      P01_normal_1_video_Cámara_frontal.json  fps reales y hora de inicio del video
      sesion.json                             metadatos, relojes, largo, posición al partir y estado OK
      respaldo_M5StickS3.bin                  copia íntegra de la memoria de la IMU
      puntos_video.csv, resultado.json        se crean al procesar
  _pruebas\                                   misma estructura para las pruebas de caminata
  resultados_etapa2.csv                       una fila por pasada procesada del estudio
```

### 5.7 Cambiar la red de la IMU

La IMU recuerda la última red que le diste. Se puede cambiar de dos formas, y las dos hacen lo mismo.

**Desde el celular o cualquier navegador (firmware 2.5):**

1. Con la IMU en su red propia, conéctate a **IMU-Marcha** (clave `marcha2026`) desde el celular o el PC.
2. Se abre sola la página de configuración. Si no se abre, escribe `192.168.4.1` en el navegador. Si la IMU ya está
   en un router, escribe la IP que muestra su pantalla.
3. Toca **Buscar redes**, elige la tuya de la lista, escribe la clave y toca **Conectar a esta red**.
4. La IMU se reinicia y se une a esa red. Vuelve a conectar el celular o el PC a tu WiFi de siempre.

Para volver a la red propia, en la misma página toca **Usar la red propia**.

![Página de configuración de la IMU](img/fw_portal.png)

*Figura 8. Página de configuración de la IMU en el celular: estado, redes cercanas y cambio de red.*

**Desde la app de Windows:** pulsa **Red de la IMU…** en la pestaña Registro, elige **Router**, escribe el nombre y
la clave, y pulsa **Aplicar y reiniciar la IMU**.

Mientras la IMU graba no se pueden buscar redes ni cambiar la red. Si la IMU no encuentra la red en 10 segundos,
vuelve sola a IMU-Marcha. Encenderla con el botón principal apretado también la deja en IMU-Marcha.

### 5.8 Cámara USB del PC

Una cámara conectada al PC (una webcam USB o la integrada del notebook) se usa igual que un celular cámara:
aparece en la tabla de Registro, graba al iniciar el registro (también con el botón de la IMU) y el video queda
en la carpeta de la pasada, con el mismo nombre que el de un celular. Procesar, Procesar todas y Concordancia lo
usan sin cambios.

1. Conecta la cámara y cierra los programas que puedan estar usándola (Teams, Zoom, la app Cámara de Windows).
2. En la pestaña Registro, pulsa **Cámaras USB…** y luego **Buscar cámaras**.
3. Marca la cámara, elige su **posición** (frontal, lateral u otra) y la **calidad**, y pulsa **Aplicar**.
4. La cámara aparece en la tabla con «✓ listo». La app recuerda la elección y la vuelve a abrir la próxima vez.
5. Para ubicarla, toca **Ver lo que ve la cámara** (o clic derecho sobre la cámara en la tabla). Muestra la imagen
   en vivo y, con MediaPipe, dibuja el esqueleto y avisa si se ve el cuerpo completo, si falta la cabeza o los pies,
   si la persona sale muy chica o si la imagen está girada. Párate donde empieza y donde termina el tramo que se va
   a analizar: en los dos puntos debería decir «Cuerpo completo». Mientras se graba, la vista se pausa.

![Cámaras USB del PC](img/win_camaras_usb.png)

*Figura 9. Ventana «Cámaras USB…»: cámaras encontradas, posición y calidad de cada una.*

![Vista en vivo de la cámara USB](img/win_vista_usb.png)

*Figura 10. Vista en vivo para ubicar la cámara (imagen difuminada en el manual). En este ejemplo la imagen sale
girada y la app pide enderezar la cámara; con la cámara bien puesta el aviso dice «Cuerpo completo» en verde.*

Ventajas: graba con el mismo reloj del PC que recibe la IMU y el video no se descarga por WiFi al terminar. Hay
que considerar tres cosas:

- **El cable:** un cable USB común llega a unos 5 m. Para poner la cámara al lado del pasillo hace falta un
  alargador USB activo o tener el notebook cerca.
- **La calidad:** se recomienda 720p a 30 cps. Con poca luz muchas webcams bajan a 15 cps; la app guarda la hora
  de cada cuadro y avisa si los cuadros por segundo reales quedaron bajo lo pedido.
- **El PC:** la grabación corre en un proceso aparte para no afectar la recepción de la IMU, pero 1080p o 60 cps
  exigen más al PC. Si se pone lento, baja a 720p a 30 cps.

## 6. Procesar la sesión

El procesamiento se hace después, sin necesidad de que el participante esté presente. Se puede hacer pasada por
pasada (6.1) o todas de una vez (6.4).

![Pestaña Procesar sesión](img/win_procesar_sentado.png)

*Figura 11. Procesar sesión con una pasada que partió sentada: en morado el pararse y el volver a sentarse, en rojo
los giros, en gris el reposo. Abajo, los espectros de la IMU y de la cámara con los mismos tramos rectos.*

### 6.1 Paso a paso

1. Abre la pestaña **Procesar sesión** y pulsa **Elegir…** junto a «Carpeta de la sesión». El archivo de la IMU y
   el video se cargan solos.
2. Pulsa **Extraer puntos con MediaPipe** y espera al 100 % (tarda más o menos lo que dura el video). El resultado
   queda en `puntos_video.csv` y no hay que repetirlo.
3. **Sincronización:** el desfase se calcula con los relojes guardados al grabar. Pulsa **Detectar la marca de
   sincronización** solo si hiciste un salto al inicio; si no, deja el valor que viene.
4. Revisa el gráfico superior: las curvas de la IMU (azul) y de la cadera en el video (naranja) deben moverse
   juntas.
5. Deja marcada **Sacar los giros, los ratos quietos y el pararse (con la IMU)** y pulsa **Calcular y guardar**.

Abajo aparecen la frecuencia dominante de la cámara y de la IMU, su diferencia y si la pasada es **válida**. El
resultado se suma solo a `resultados_etapa2.csv` (estudio) o a `_pruebas\resultados_pruebas.csv` (pruebas).

Si el celular quedó de lado y la persona sale girada en el video, la app lo detecta por el ángulo del tronco, mide
la cadera sobre ese eje y lo avisa con un ⚠ bajo el resultado. Antes de la v41, en ese caso la cámara daba la
mitad de la frecuencia real.

### 6.2 Pasillos cortos y giros

En domicilios o centros con pasillos de 5 a 8 metros no caben 6 segundos de marcha en una sola dirección, por lo
que se camina de ida y vuelta.

![Disposición del pasillo corto](img/fig_pasillo.jpg)

*Figura 12. Disposición en pasillo corto (5 a 8 m). El giroscopio detecta la rotación sobre el eje vertical durante
el giro de 180° y lo excluye (con 0,5 s de margen a cada lado), junto con los ratos de reposo inicial y final.*

En el gráfico de procesamiento, los giros excluidos se ven en rojo y los ratos de reposo en gris. La frecuencia
dominante se calcula solo con los tramos rectos que quedan, y la pasada es válida si suman al menos 6 segundos.
Con pasillos cortos cada tramo dura 4 a 5 s, y la cámara mide con más ruido; un recorrido recto más largo da
resultados más estables.

### 6.3 Pasadas que parten sentado

Cuando en Registro se eligió **Posición al partir: sentado**, la app saca además el momento en que la persona se
para de la silla y, si al final vuelve a sentarse, también ese momento. Lo reconoce con el giroscopio: al
pararse, el tronco se inclina sobre 60 °/s, y caminando no pasa de unos 40 °/s. Lo que queda es solo marcha.

![Pasada que parte sentada](img/fig_sentado.png)

*Figura 13. Qué tramos entran al cálculo en una pasada que parte sentada.*

### 6.4 Procesar todas las pasadas de una vez

No es necesario abrirlas una por una. Abajo a la izquierda de «Procesar sesión», pulsa **Procesar todas las
pasadas…**:

1. Elige **Pruebas** o **Estudio**.
2. Deja marcada **Extraer los puntos con MediaPipe en las que no los tienen** si hay pasadas sin procesar. Es lo
   que más tarda: más o menos lo que dura cada video.
3. Marca **Recalcular también las que ya están procesadas** si cambiaste de versión o quieres rehacer todo.
4. Pulsa **Procesar**.

A cada pasada le aplica lo mismo que harías a mano: el desfase de los relojes, la pasada completa, y sin giros,
ratos quietos ni el pararse. Al final queda una tabla con cada pasada: **válida**, **NO válida** (con el motivo) o
**error**. Revisa a mano solo las que salieron raras.

![Procesar todas las pasadas](img/win_lote.png)

*Figura 14. Resultado de «Procesar todas las pasadas». En naranjo, las no válidas con su motivo; en Detalle, lo
que la app corrigió sola.*

## 7. Concordancia cámara–IMU

Con varias pasadas procesadas, la pestaña **Concordancia** evalúa el acuerdo entre ambos instrumentos con el
análisis de Bland-Altman y el coeficiente de correlación intraclase (ICC).

![Pestaña Concordancia](img/win_concordancia.png)

*Figura 15. Concordancia de las pruebas: resumen con los criterios del plan, tendencia del gráfico y separación
por posición al partir. Los triángulos son pasadas que partieron sentado; los cuadrados, pasadas grabadas antes de
que la app guardara ese dato.*

1. Elige el conjunto de datos (**Estudio** o **Pruebas**) y mantén activa **Usar solo pasadas válidas**.
2. Revisa en el panel izquierdo si se cumplen los criterios del plan de validación:
   - **Sesgo** (diferencia media): dentro de ±0,05 Hz.
   - **Límites de acuerdo:** dentro de ±0,10 Hz.
   - **ICC(A,1):** 0,90 o más a nivel global y 0,75 o más a velocidad normal.
3. En el Bland-Altman, cada punto es una pasada; mientras más cerca de la línea del cero, mejor.
4. **Tendencia del gráfico:** la línea gris punteada muestra si la diferencia sube o baja con el promedio, con su
   pendiente y su valor p, junto con cuánto varía cada instrumento entre pasadas. Si la cámara varía bastante más
   que la IMU, una recta que sube no significa que la cámara se equivoque más al caminar rápido: es la forma que
   toma el gráfico cuando un instrumento tiene más error al azar. La app lo explica en palabras.
5. **Por posición al partir:** si hay pasadas de pie y sentado, aparece el sesgo y los límites de cada grupo. Para
   el informe conviene mirarlos por separado, porque dos pasadas de una misma persona no son independientes.
6. **Exportar gráfico y resumen** genera la figura y el texto para los informes.

> **El ICC en las pruebas:** el ICC mide qué tan bien se distinguen personas que caminan distinto. Si todas las
> pasadas son de una misma persona a velocidades parecidas, las frecuencias quedan muy juntas y el ICC sale bajo
> aunque cámara e IMU coincidan. En las pruebas, fíjate en el sesgo y en los límites de acuerdo; el ICC tiene
> sentido con los participantes del estudio.

## 8. La app de Android

La aplicación tiene cuatro pestañas. En una sesión normal solo se usa la pestaña 4 (Cámara); las tres primeras
sirven para ver si un celular sirve como sensor o para trabajar sin PC.

> Las imágenes de esta sección son esquemas hechos con los textos reales de la app, no capturas de un celular.

### 8.1 Pestaña 1: Prueba

Revisa sola si el teléfono entrega los datos que necesita el proyecto (acelerómetro y giroscopio a 100 Hz, rango
de ±4 g o más, reposo cercano a 1 g y conexión WiFi).

1. La prueba corre sola al abrir la app. Para repetirla, deja el celular quieto sobre una mesa durante 6 segundos
   y toca **REPETIR PRUEBA**.
2. Revisa el veredicto final: **APTO** (sirve como IMU de prueba en la pestaña 2 y como receptor en la pestaña 3),
   **APTO CON OBSERVACIONES** (lee las advertencias) o **NO APTO** (ese celular solo sirve como receptor o cámara).

![Pestaña 1. Prueba](img/a_prueba.png)

### 8.2 Pestaña 2: Emisor

Permite usar el celular como IMU (envía la aceleración y el giro del teléfono, o una marcha simulada a 1,90 Hz).
Sirve para ensayar sin el Stick o como respaldo si el Stick falla.

1. **Activar modo remoto (el PC controla este celular):** el celular va en el cinturón y el PC lo inicia y lo
   detiene solo. Es la opción recomendada cuando se usa el teléfono como IMU en una sesión.
2. **Destino de los paquetes (uso manual):** «Este teléfono» permite probar todo en un solo equipo (emisor y
   receptor a la vez). Para trabajar con el PC, deja «Toda la red WiFi».
3. **Iniciar emisor / Grabar respaldo aquí:** inicia el envío a mano (puerto UDP 5005) y guarda además una copia en
   el teléfono.

![Pestaña 2. Emisor](img/a_emisor.png)

### 8.3 Pestaña 3: Receptor

Sirve para trabajar sin PC: el celular recibe los paquetes de la IMU por el puerto 5005, muestra la señal en vivo
y guarda el CSV en `Descargas/IMU_Marcha`.

1. **Nombre del archivo:** usa siempre el código del participante (por ejemplo `P01_normal_1`), nunca el nombre
   de la persona.
2. **Largo del recorrido y posición al partir:** quedan guardados en un archivo `.json` junto al CSV.
3. **Iniciar receptor:** con «Segundos» en 60 la grabación se detiene sola; con 0 hay que pulsar **Detener
   receptor**.
4. **Compartir último CSV:** para enviar el registro por correo o subirlo a Drive.

![Pestaña 3. Receptor](img/a_receptor.png)

### 8.4 Pestaña 4: Cámara

Se abre desde **4. Cámara → Abrir la cámara**. Debe quedar abierta toda la sesión, con el celular derecho en un
trípode.

1. Cuando dice «Lista. Esperando que el PC inicie el registro», el celular ya aparece en la tabla de la app de
   Windows. Al iniciar el registro graba solo y al detener el PC descarga el video.
2. **Configuración recomendada:** posición frontal o lateral según dónde esté el trípode; orientación igual a como
   está puesto el celular (vertical si está derecho); 60 cuadros/s (si el equipo no puede, graba a 30 y lo avisa);
   tamaño de video **«liviano»** (≈30 MB/min). «Mínimo» baja más rápido, pero con poca luz MediaPipe pierde más
   cuadros y la pasada puede quedar no válida. **Grabar a mano** es solo para probar sin PC.

![Pantalla de la cámara](img/a_camara.png)

Consejos para que MediaPipe detecte bien a la persona:

- Encuadrar el cuerpo entero, de la cabeza a los pies, durante todo el recorrido.
- Luz pareja, sin ventanas ni luces fuertes detrás del participante.
- Trípode firme: si el celular se mueve, el video no sirve.
- Un mismo celular no puede ser cámara e IMU al mismo tiempo.

## 9. Problemas comunes

| Lo que pasa | Qué hacer |
|---|---|
| La IMU no aparece en la tabla del PC | Confirmar que el PC y la IMU estén en la misma red (la IP sale en la pantalla de la IMU). Permitir IMU_Marcha en el Firewall de Windows (redes privadas). No usar redes de invitados, porque aíslan a los equipos. |
| «Puerto 5005 bloqueado» o error 10013 | Otro programa ocupa el puerto; la app dice cuál. Si es `wmpnetwk.exe`, en PowerShell como administrador: `sc.exe stop WMPNetworkSvc` y `sc.exe config WMPNetworkSvc start= disabled`. |
| La IMU no se conecta al router | Tiene que ser de 2.4 GHz (no 5 GHz). Si no lo encuentra en 10 s, la IMU vuelve sola a su red IMU-Marcha. |
| Volver a la red IMU-Marcha | Encender la IMU con el botón principal apretado, o usar la página de configuración (sección 5.7). |
| No se abre la página de configuración | Escribir `192.168.4.1` en el navegador (con la IMU en su red propia) o la IP de la pantalla (con router). Si el celular pregunta si quieres seguir en una red «sin internet», responder que sí. |
| «MEM. LLENA» en la pantalla | Pulsar **Recuperar respaldos…** en la app de Windows para bajar y borrar los respaldos acumulados. |
| La cámara USB no aparece al buscar | Revisar el cable y cerrar los programas que la estén usando (Teams, Zoom, la app Cámara). Desconectarla y volver a conectarla, y buscar de nuevo. |
| La cámara aparece pero no «lista» | La pantalla Cámara tiene que estar abierta en el celular. Si no admite 60 cuadros/s, graba a 30 y sirve igual. |
| El video tarda mucho en descargar | Usar un router en vez de la red directa de la IMU y el tamaño de video «liviano». |
| Franja ámbar «la IMU se reinició» | Repetir la pasada y revisar la batería. |
| Pasada «no válida» por duración | Los tramos rectos sumaron menos de 6 s. Hacer más recorridos de ida y vuelta. |
| Pasada «no válida» por cuadros perdidos | MediaPipe no vio a la persona en más del 10 % de los cuadros. Mejorar la luz, encuadrar el cuerpo entero y no usar el tamaño «mínimo». |
| La cámara da la mitad que la IMU (por ejemplo 0,8 contra 1,6 Hz) | El video quedó girado. Desde la v41 la app lo corrige: vuelve a calcular esas pasadas (o usa «Procesar todas» con «Recalcular»). |
| El «Desde» quedó después del «Hasta», o el desfase se movió solo | Pasaba con giros que parecían salto en el video. Desde la v43 no ocurre: abre la pasada de nuevo y calcula sin tocar el desfase. |
| Error al subir el firmware: «This chip is ESP32-S3, not ESP32» | Placa equivocada en el Arduino IDE: elegir ESP32S3 Dev Module (tabla de la sección 3.3). |
| El Arduino IDE no detecta el puerto | Probar otro cable USB de datos. En el M5StickS3, mantener el botón de reinicio 2 s para entrar en modo descarga. |
| El PC se apagó en medio de la sesión | Al abrir la app de nuevo, aceptar la recuperación de la sesión para bajar los respaldos de los equipos. |
| Quedaron datos en la memoria de la IMU | Usar **Recuperar respaldos…** en la pestaña Registro. |

## 10. Para quien quiera modificar el sistema

Esta sección es para quien sepa algo de Python, Arduino o Android. Cada parte se puede cambiar por separado,
siempre que se respete el formato de los datos (sección 10.5).

### 10.1 Estructura del repositorio

| Ruta en `imu-marcha-app/` | Qué hace |
|---|---|
| `firmware/imu_marcha/imu_marcha.ino` | Firmware único para M5StickS3, M5StickC Plus2 y ESP32 + MPU-6050 (incluye la página de configuración). |
| `firmware/imu_marcha/partitions.csv` | Reparto de la memoria de los Stick (respaldo de unos 4,8 MB). |
| `windows/lanzar.py` | Punto de entrada de la aplicación de escritorio. |
| `windows/imu_marcha_pc/app.py` | Ventana y pestañas (Registro, Procesar, Concordancia, Ayuda) y «Procesar todas». |
| `windows/imu_marcha_pc/registro.py` | Control de equipos, inicio y detención, descargas y verificación de archivos. |
| `windows/imu_marcha_pc/analisis.py` | Espectros, sincronización, giros, pararse, video girado y concordancia. |
| `windows/imu_marcha_pc/protocolo.py` | Formato de los paquetes UDP, puertos y condiciones de las pruebas. |
| `windows/imu_marcha_pc/camara_usb.py` | Cámaras USB del PC: se presentan a la app igual que un celular cámara y graban en un proceso aparte. |
| `windows/imu_marcha_pc/simulador.py`, `estilo.py` | IMU simulada; colores e iconos de la interfaz. |
| `windows/pruebas/`, `requirements.txt` | Pruebas automáticas (`pytest`) y bibliotecas de Python. |
| `android/.../cl/unab/imumarcha/` | `MainActivity.kt` (pestañas), `CamaraActivity.kt`, `Emisor.kt`, `ServicioEmisor.kt`, `Receptor.kt` y `Control.kt` (servidor HTTP). |
| `herramientas/` | Utilidades de depuración: `ver_imu.py` y `simulador_esp32.py`. |
| `.github/workflows/build.yml` | Compilación, pruebas y publicación automática en Releases. |

### 10.2 Parámetros que se pueden ajustar sin tocar la lógica

| Parámetro | Archivo y constante | Valor actual |
|---|---|---|
| Criterios de concordancia | `analisis.py` → `CRITERIOS` | Sesgo 0,05 Hz; límites 0,10 Hz; ICC 0,90 global y 0,75 normal |
| Duración mínima válida | `analisis.py` → `MIN_DURACION_S` | 6 s |
| Umbral de riesgo (Etapa 1) | `analisis.py` → `UMBRAL_RIESGO_HZ` | 1,94 Hz |
| Detección de giros y reposo | `analisis.py` → `GIRO_UMBRAL_DPS`, `GIRO_ANGULO_MIN`, `GIRO_MARGEN_S`, `SEGMENTO_MIN_S`, `QUIETO_STD_G` | 40 °/s, 45°, 0,5 s, 2,5 s, 0,05 g |
| Detección del pararse | `analisis.py` → `LEVANTARSE_DPS`, `LEVANTARSE_BUSCAR_S` | 60 °/s, primeros y últimos 8 s |
| Video girado | `analisis.py` → `ANGULO_GIRADO` | 30° |
| Sincronización con saltos | `analisis.py` → `TOLERANCIA_SALTO_S` | 0,2 s |
| Versión del cálculo | `analisis.py` → `VERSION_ANALISIS` | Cambiarla cuando cambie el cálculo: «Procesar todas» rehace lo procesado antes |
| Largo fijo de las pruebas | `protocolo.py` → `DISTANCIA_FIJA_M` | TUG 3 m; marcha del SPPB 4 m |
| Pruebas que parten sentado | `protocolo.py` → `PARTE_SENTADO` | TUG y 5xSTS |
| Red directa de la IMU | `imu_marcha.ino` → `RED_WIFI`, `CLAVE_WIFI` | IMU-Marcha / marcha2026 |
| Página de configuración | `imu_marcha.ino` → `PAGINA` | HTML dentro del mismo archivo |
| Energía y pantalla de la IMU | `imu_marcha.ino` → `BRILLO`, `VOLUMEN`, `PANTALLA_MS`, `CPU_MHZ` | 60, 200, 20 s, 80 MHz |

*Si cambias el nombre de la red o la clave en el firmware, hay que cambiarlos en todas las IMU.*

### 10.3 Correr la app desde el código y probarla

Con Python 3.12 (la misma versión de la compilación oficial):

```
cd windows
pip install -r requirements.txt
python lanzar.py
```

Antes de subir cambios, corre `python -m pytest pruebas -q`. Todas las pruebas (simulador, fallas de red, botón de
la IMU, cámara y análisis) tienen que pasar.

### 10.4 Publicación de versiones nuevas

No hay que compilar a mano. Cada cambio subido a la rama `main` activa GitHub Actions
(`.github/workflows/build.yml`), que compila el firmware para los tres equipos, genera la APK y el ejecutable de
Windows, corre las pruebas y publica todo en Releases. Si algo no compila o una prueba falla, no se publica. Los
cambios en otras ramas se compilan para revisarlos, pero no se publican. Después, agrega una fila a la tabla
**Versiones publicadas** del README con la fecha, qué cambió y qué hay que reinstalar.

La APK se firma con una clave de depuración. Si esa clave cambia, Android no deja actualizar encima y hay que
desinstalar la versión anterior primero.

### 10.5 Lo que no hay que romper

- **Paquetes de datos (UDP, puerto 5005):** 164 bytes en little-endian: un contador de 32 bits y luego 10 muestras
  con tiempo (µs, 32 bits) y ax, ay, az, gx, gy, gz (16 bits con signo). Escalas: 8192 cuentas por g (±4 g) y 65,5
  cuentas por °/s (±500 °/s), definidas en `protocolo.py` (`FORMATO`, `ESC_ACC`, `ESC_GIRO`) y en el firmware.
- **Página de configuración (HTTP, puerto 80):** `/`, `/estado`, `/escanear` y `/guardar`. Es solo para personas;
  las apps usan el puerto 8080.
- **Control (HTTP, puerto 8080):** las rutas `/estado`, `/inicio`, `/fin`, `/archivos`, `/archivo`, `/borrar`,
  `/aviso`, `/suscribir` y las de la cámara, documentadas en el README.
- **Nombres de archivos:** todos empiezan con `<participante>_<condición>_<repetición>`.
- **Columnas de los CSV de resultados:** la pestaña Concordancia y los notebooks del repositorio principal leen las
  columnas por su nombre exacto. Las columnas nuevas se agregan al final.

### 10.6 Validación antes de evaluar personas

Todo cambio al firmware o a la grabación se prueba primero con pasadas en modo **Prueba de caminata**, revisando
que terminen en **Todo OK** y que la concordancia siga cumpliendo. Las sesiones con adultos mayores se registran
solo en modo **Estudio**, siguiendo el protocolo de la Etapa 2 del repositorio
[proyecto-marcha-practicaI](https://github.com/diegobustos-code/proyecto-marcha-practicaI).

---

*Manual escrito en diciembre de 2026, para el firmware 2.5 y las aplicaciones v52 o posteriores.*
