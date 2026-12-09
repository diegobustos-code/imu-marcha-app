# Manual de IMU Marcha

Este manual explica cómo usar el sistema de medición del Proyecto 1 (Análisis de marcha y riesgo de caída, UNAB):
la IMU que va en la espalda, la app de Windows y la app de Android. La idea es que cualquiera pueda retomar el
proyecto sin haber estado en él, incluso sin saber programar. La última parte es para quien quiera cambiar algo
del código.

Si algo de este manual no calza con lo que ves en pantalla, manda la versión que tienes instalada: lo que cambió
en cada versión está en la [bitácora del README](../README.md#versiones-publicadas).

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

Medimos la cadencia de la marcha (cuántos pasos por segundo da la persona) con dos instrumentos al mismo tiempo:
una cámara, cuyo video se analiza con MediaPipe, y una IMU puesta en la zona lumbar. Después comparamos las dos
mediciones para ver si coinciden. Ese es el objetivo de la Etapa 2.

![Esquema del sistema: IMU, red WiFi, PC y celular cámara](img/d_sistema.png)

Las piezas son tres y se hablan por WiFi:

- **La IMU** (un M5StickS3, un M5StickC Plus2 o un ESP32 con un sensor MPU-6050) mide aceleración y giro 100 veces
  por segundo. Manda los datos al PC y además guarda una copia en su memoria, por si el WiFi pierde algo.
- **El celular cámara** (app de Android, pestaña 4) filma la caminata. El PC le ordena cuándo grabar y después se
  baja el video solo.
- **El PC con la app de Windows** junta todo. Inicia y detiene los equipos, guarda los datos, procesa el video y
  compara las dos mediciones.

No necesitas internet. Basta con un router WiFi de 2.4 GHz, o con la red que crea la propia IMU.

## 2. Qué necesitas

| Cosa | Para qué | Nota |
|---|---|---|
| IMU (M5StickS3 recomendado) | Medir la marcha | Cargada. Con su clip o un cinturón elástico para la zona lumbar. |
| PC con Windows 10 u 11 | Registrar y procesar | Con WiFi. No necesita Python ni nada instalado. |
| Celular Android | Cámara | Android 10 o más nuevo. Con trípode. Un segundo celular sirve de cámara lateral. |
| Router WiFi 2.4 GHz | Red común | Opcional para pruebas rápidas; recomendado con cámaras, porque el video pesa. |
| Cable USB-C | Cargar la IMU y subirle el firmware | |
| Silla con apoyabrazos y un cono | TUG y 5xSTS | Solo para esas pruebas. |

## 3. Instalar

Todo se descarga de la página de versiones del repositorio:
**<https://github.com/diegobustos-code/imu-marcha-app/releases/latest>**. Ahí hay tres archivos:

| Archivo | Qué es |
|---|---|
| `IMU_Marcha_Windows.zip` | La app de Windows |
| `IMU_Marcha.apk` | La app de Android |
| `imu_marcha.ino` | El firmware de la IMU |

### 3.1 App de Windows

1. Descarga `IMU_Marcha_Windows.zip`.
2. Clic derecho sobre el zip → **Extraer todo…**. Déjalo en una carpeta fácil de encontrar, por ejemplo
   `Documentos\IMU_Marcha`. No la abras desde dentro del zip, porque así no funciona.
3. Entra a la carpeta y abre `IMU_Marcha.exe`.
4. La primera vez, Windows puede mostrar «Windows protegió su PC». Haz clic en **Más información** y luego en
   **Ejecutar de todas formas**. Sale porque el programa no está firmado por una empresa, no porque tenga algo malo.
5. Después aparece el aviso del Firewall de Windows. Marca **Redes privadas** y acepta. Si no lo haces, el PC no
   recibe los datos de la IMU.

Para actualizar, borra la carpeta anterior y repite los pasos con el zip nuevo. Los datos no se pierden: quedan en
la carpeta de datos que elegiste en la app, no dentro de la carpeta del programa.

### 3.2 App de Android

1. En el celular, abre la página de versiones y descarga `IMU_Marcha.apk`.
2. Ábrelo desde las descargas. Android te va a pedir permiso para **instalar apps de origen desconocido** desde el
   navegador o desde Archivos: dáselo y vuelve atrás.
3. Toca **Instalar**. Si Play Protect avisa, elige **Instalar de todas formas**.
4. Abre IMU Marcha y acepta los permisos de cámara y, si los pide, los de ubicación cercana o notificaciones.

### 3.3 Firmware de la IMU

Solo hay que hacerlo una vez, o cuando sale un firmware nuevo (la bitácora del README lo indica en la columna
«Actualizar»). Se hace con el **Arduino IDE** (versión 2), que se descarga gratis de arduino.cc.

**Preparar el Arduino IDE, una sola vez:**

1. **Archivo → Preferencias**. En «URLs adicionales de gestor de placas» pega:
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
2. **Herramientas → Placa → Gestor de placas**. Busca **esp32** (de Espressif Systems) e instálalo.
3. **Herramientas → Gestionar bibliotecas**. Busca **M5Unified** e instálala. Si pregunta por las dependencias,
   acepta instalarlas todas.

**Subir el firmware:**

1. Descarga `imu_marcha.ino` y déjalo dentro de una carpeta que se llame igual, `imu_marcha`. El Arduino IDE
   lo exige.
2. Ábrelo con el Arduino IDE.
3. Conecta la IMU por USB y elige en **Herramientas** lo que dice esta tabla para tu equipo:

![Ajustes del Arduino IDE para cada equipo](img/d_ide.png)

4. Aprieta la flecha **Subir** (→). Tarda uno o dos minutos. Termina bien cuando abajo dice «Hard resetting via
   RTS pin…» o algo parecido, sin letras rojas.
5. La IMU se reinicia sola y muestra **LISTO** en verde.

Si aparece este error, elegiste la placa equivocada (el M5StickS3 es ESP32-S3, no ESP32). Revisa el paso 3:

![Error de placa equivocada en el Arduino IDE](img/fw_error_chip.png)

## 4. Primera prueba sin equipos (simulador)

Antes de usar la IMU de verdad, conviene ver que la app de Windows funciona. Trae un simulador que inventa una
marcha a 1,9 pasos por segundo.

1. Abre la app de Windows.
2. En **Registro**, toca **Iniciar simulador (prueba sin equipo)**. En la tabla aparece «Simulador» con «✓ listo».
3. A la derecha se ve la señal subiendo y bajando, y abajo el espectro con un pico cerca de 1,9 Hz.
4. Escribe un participante cualquiera (por ejemplo `P01`), elige **Prueba de caminata (no entra al estudio)** y
   toca **Iniciar registro**. Espera unos 10 segundos y toca **Detener registro**.
5. Si al final aparece la franja verde **Todo OK**, la app quedó bien instalada. Toca **Detener simulador**.

## 5. Grabar una sesión

### 5.1 Antes de que llegue la persona

1. **Carga todo**: la IMU, los celulares y el PC.
2. **Arma la red.** Lo más simple es un router: el PC, la IMU y los celulares conectados a la misma red de
   2.4 GHz. Para que la IMU se una al router, en la app de Windows toca **Red de la IMU…** con la IMU en su red
   directa y escribe el nombre y la clave del router. Sin router, conecta el PC a la red **IMU-Marcha** (clave
   `marcha2026`), que crea la IMU; sirve para probar, pero es lenta para bajar videos.
3. **Pon la cámara.** En el celular, abre la app → **4. Cámara** → **Abrir la cámara**. Ponlo en el trípode y deja
   esa pantalla abierta toda la sesión. Más detalles en la [sección 8.4](#84-cámara).
4. **Abre la app de Windows.** En la tabla de **Registro** tienen que aparecer la IMU y la cámara, con «✓ listo»
   en la columna Listo. Si la IMU no aparece, revisa la red (sección 9).

![Pestaña Registro de la app de Windows, con un equipo listo](img/win_registro.png)

### 5.2 Llenar los datos de la sesión

En el cuadro **Sesión**, de arriba hacia abajo:

| Campo | Qué poner |
|---|---|
| Carpeta de datos | Dónde se guardan las sesiones. Elige una vez y la app la recuerda. |
| Participante | El **código** (por ejemplo `P01`). **Nunca el nombre** de la persona. |
| Tipo de registro | **Estudio** si la pasada cuenta para el estudio. **Prueba de caminata** para ensayar o probar equipos; se guarda aparte y no se mezcla. |
| Condición | La prueba que se va a hacer: normal, TUG, 5xSTS, marcha del SPPB, etc. |
| Largo del recorrido | Los metros del pasillo. El TUG (3 m) y la marcha del SPPB (4 m) se ponen solos. |
| Posición al partir | De pie para las caminatas; sentado para el TUG y el 5xSTS (se pone solo con la condición). |
| Repetición | Sube sola después de cada pasada. |
| Notas | Cualquier cosa que quieras recordar de esa pasada. |

Debajo del largo, la app calcula cuánto dura cada tramo recto. Si sale en naranjo, el pasillo es corto: no pasa
nada, camina ida y vuelta las veces que diga, porque al procesar la app saca los giros (sección 6.2).

### 5.3 Grabar

Hay dos formas y graban exactamente lo mismo.

**Desde el PC:** toca **Iniciar registro**. La IMU y la cámara parten al mismo tiempo. Cuando la persona termina,
toca **Detener registro**.

**Desde el botón de la IMU (para cuando estás solo):** la casilla «Iniciar y detener con el botón de la IMU» tiene
que estar marcada, y también «Pitar en la IMU…» si quieres los pitidos.

![Una pasada con el botón de la IMU: pitidos y tramos](img/d_pasada.png)

1. Ponte la IMU en la espalda y párate en el punto de partida.
2. **Mantén apretado el botón grande 1 segundo** (un toque corto solo enciende la pantalla).
3. Espera el **pitido largo**. Significa que la IMU, la cámara y el PC ya están grabando. Recién ahí empieza a
   caminar.
4. Al terminar, **otra vez 1 segundo apretado**.
5. Escucha el final: **dos pitidos cortos** quieren decir que todo quedó bien guardado; **tres pitidos graves**,
   que hay que mirar el PC. Espera ese pitido antes de la pasada siguiente, porque mientras tanto el PC está
   bajando el respaldo y el video.

Si nadie está frente al PC y algo no está listo, la IMU muestra en naranjo «PC: equipos no listos» y no parte.

![Registro en curso](img/win_grabando.png)

### 5.4 Qué pasa al detener

El PC detiene la IMU y la cámara al mismo tiempo, baja el respaldo de la IMU y el video, comprueba que las copias
estén completas y recién entonces los borra de los equipos. Al final muestra una franja:

- **Verde, Todo OK**: no faltó nada. Sigue con la pasada siguiente.
- **Ámbar**: dice qué revisar. Lo más común es que la IMU se haya reiniciado durante la pasada; en ese caso hay que
  **repetirla**.

Si una pasada partió mal (la persona se equivocó, alguien pasó por delante), toca **Descartar**. La carpeta se mueve
a `descartadas` y no se borra del todo.

### 5.5 La pantalla de la IMU

![Pantalla de la IMU: lista, grabando y terminado](img/d_pantalla.png)

La pantalla se apaga sola a los 20 segundos para ahorrar batería. Un toque la vuelve a encender sin afectar la
grabación.

### 5.6 Dónde quedan los datos

Cada pasada queda en su propia carpeta, con todos los archivos empezando con el nombre de la sesión:

```
Etapa2_datos\
  P01\
    P01_normal_1\
      P01_normal_1_imu_M5StickS3.csv        datos de la IMU (t_s, ax_g, ay_g, az_g, gx_dps, gy_dps, gz_dps)
      P01_normal_1_video_Cámara_frontal.mp4  video
      P01_normal_1_video_Cámara_frontal.json cuadros por segundo reales y hora de inicio del video
      sesion.json                            datos de la sesión, relojes, largo, posición, si quedó OK
      respaldo_M5StickS3.bin                 copia tal cual de la memoria de la IMU
  _pruebas\                                  lo mismo, para las pruebas de caminata
```

## 6. Procesar la sesión

Esto se hace después, con calma. No hace falta estar con la persona.

![Pestaña Procesar sesión con los giros en rojo](img/win_procesar.png)

### 6.1 Paso a paso

1. Ve a **Procesar sesión** y toca **Elegir…** junto a «Carpeta de la sesión». Elige la carpeta de la pasada.
   El archivo de la IMU y el video se cargan solos.
2. Toca **Extraer puntos con MediaPipe** y espera a que la barra llegue a 100 %. Tarda más o menos lo que dura el
   video. Solo se hace una vez por sesión: queda guardado en `puntos_video.csv`.
3. **Sincronización.** La app calcula el desfase entre la IMU y el video con los relojes que guardó al grabar.
   Toca **Detectar la marca de sincronización** si hiciste el salto al inicio; si no, deja el que viene.
4. Revisa el gráfico de arriba: la línea azul (IMU) y la naranja (cadera en el video) deberían subir y bajar
   juntas.
5. Deja marcada la casilla **Sacar los giros, los ratos quietos y el pararse** y toca **Calcular y guardar**.

Abajo aparecen la frecuencia de la cámara, la de la IMU, la diferencia y si la pasada es **Válida**. El resultado
se suma solo a `resultados_etapa2.csv` (estudio) o a `_pruebas\resultados_pruebas.csv` (pruebas).

### 6.2 Pasillos cortos y giros

En una casa el pasillo suele medir de 5 a 8 metros, y una caminata en línea recta de 6 segundos no cabe. Por eso
se camina ida y vuelta:

![Pasillo corto con ida y vuelta](img/d_pasillo.png)

La app reconoce cada giro con el giroscopio de la IMU (al dar la vuelta, el cuerpo gira rápido sobre el eje
vertical) y lo saca de la IMU y del video, con medio segundo de margen a cada lado. También saca los ratos de pie
quieto del principio y del final. En el gráfico los giros se ven en **rojo** y los ratos quietos en **gris**. Con
los tramos rectos que quedan calcula la frecuencia, y la pasada es válida si esos tramos suman al menos 6 segundos.

### 6.3 Si la persona partió sentada

Cuando en Registro elegiste **Posición al partir: sentado**, la app saca además el momento en que la persona se
para de la silla y, si al final se vuelve a sentar, también ese momento. Lo reconoce con el giroscopio, porque al
pararse el tronco se inclina hacia adelante mucho más rápido que al caminar. En el gráfico esos ratos se ven en
**morado**. Lo que queda es solo marcha, igual que en una pasada que partió de pie.

### 6.4 Procesar todas las pasadas de una vez

No hace falta abrirlas una por una. Abajo a la izquierda, en «Procesar sesión», toca **Procesar todas las
pasadas…**:

1. Elige **Pruebas** o **Estudio**.
2. Deja marcada **Extraer los puntos con MediaPipe en las que no los tienen** si hay pasadas sin procesar. Es lo
   que más tarda: más o menos lo que dura cada video.
3. Marca **Recalcular también las que ya están procesadas** si cambiaste de versión o quieres rehacer todo.
4. Toca **Procesar**.

A cada pasada le hace lo mismo que harías a mano: el desfase del reloj, la pasada completa y sin giros, sin ratos
quietos y sin el pararse. Al final queda una tabla con cada pasada: **válida**, **NO válida** (dice por qué) o
**error**. Revisa a mano solo las que salieron raras. Lo que la app corrigió sola, como un video girado, también
aparece en la columna Detalle.

## 7. Concordancia cámara–IMU

Cuando ya hay varias pasadas procesadas, la pestaña **Concordancia** dice si la cámara y la IMU miden lo mismo.

![Pestaña Concordancia con el gráfico de Bland-Altman](img/win_concordancia.png)

1. Arriba elige **Estudio** o **Pruebas**, según qué resultados quieras ver.
2. Deja marcada **Usar solo pasadas válidas**.
3. A la izquierda aparece el resumen con los criterios del plan. Cada uno dice **cumple** o **no cumple**:
   - sesgo (la diferencia promedio) dentro de ±0,05 Hz;
   - límites de acuerdo dentro de ±0,10 Hz;
   - ICC global de 0,90 o más, y de 0,75 o más a velocidad normal.
4. El gráfico es un Bland-Altman: cada punto es una pasada. Mientras más cerca de la línea del cero, mejor.
5. Si hay pasadas que partieron sentadas, aparece también una tabla **por posición al partir**, y en el
   gráfico esas pasadas se ven como triángulos. Para el informe conviene mirar cada grupo por separado, porque dos
   pasadas de una misma persona no son independientes.
6. **Exportar gráfico y resumen** guarda la imagen y el texto para el informe.

Debajo del resumen aparece la **tendencia del gráfico**: si la diferencia sube o baja con el promedio (la
recta gris punteada), con su pendiente y su valor p, y la variación de cada instrumento entre pasadas. Si la
cámara varía bastante más que la IMU, una recta que sube no quiere decir que la cámara se equivoque más al caminar
rápido: es la forma que toma el gráfico cuando un instrumento es más ruidoso que el otro. La app lo dice en palabras.

Ojo con el ICC en las pruebas: mide qué tanto se distinguen personas que caminan distinto. Si todas las pasadas son
de una misma persona a la misma velocidad, las frecuencias quedan muy juntas y el ICC sale bajo aunque cámara e IMU
coincidan bien. Con las pruebas fíjate en el sesgo y en los límites de acuerdo; el ICC tiene sentido con los
participantes del estudio.

## 8. La app de Android

La app tiene cuatro pestañas. En una sesión normal solo se usa la 4 (cámara). Las demás sirven para probar
celulares o para trabajar sin PC.

> Las imágenes de esta sección son esquemas hechos con los textos reales de la app, no capturas de un celular.
> Los colores pueden verse un poco distintos en tu teléfono.

### 8.1 Prueba

![Pestaña 1. Prueba](img/a_prueba.png)

### 8.2 Emisor

El celular hace de IMU. Sirve para ensayar sin el Stick o si el Stick falla.

![Pestaña 2. Emisor](img/a_emisor.png)

### 8.3 Receptor

![Pestaña 3. Receptor](img/a_receptor.png)

### 8.4 Cámara

![Pantalla de la cámara](img/a_camara.png)

Algunos consejos para que MediaPipe vea bien a la persona:

- Que se vea el cuerpo entero, de la cabeza a los pies, durante todo el recorrido.
- Luz pareja, sin una ventana detrás de la persona.
- Trípode firme. Si el celular se mueve, el video no sirve.
- El celular derecho, igual que la opción «Orientación» de la pantalla Cámara. Si queda de lado, la persona sale
  acostada en el video; la app lo corrige sola y lo avisa al procesar, pero es mejor evitarlo.
- Un mismo celular no puede ser cámara e IMU al mismo tiempo.

## 9. Problemas comunes

| Lo que pasa | Qué hacer |
|---|---|
| La IMU no aparece en la tabla del PC | ¿Están el PC y la IMU en la misma red? Mira la IP en la pantalla de la IMU. Revisa que el Firewall de Windows deje pasar la app (Panel de control → Firewall → Permitir una aplicación → IMU_Marcha, redes privadas). Las redes de invitados no sirven porque aíslan a los equipos. |
| «Puerto 5005 bloqueado» o error 10013 | Otro programa ocupa el puerto. La app dice cuál. Si es `wmpnetwk.exe`, en PowerShell como administrador: `sc.exe stop WMPNetworkSvc` y `sc.exe config WMPNetworkSvc start= disabled`. |
| La IMU no se une al router | Tiene que ser de 2.4 GHz (no 5 GHz). Si no lo encuentra en 10 s, la IMU vuelve sola a su red IMU-Marcha. |
| Quiero volver a la red IMU-Marcha | Enciende la IMU con el botón grande apretado. |
| La cámara aparece pero no «lista» | La pantalla Cámara tiene que estar abierta en el celular. Si dice que no admite 60 cuadros/s, graba a 30 y sirve igual. |
| El video tarda mucho en bajar | Usa un router en vez de la red IMU-Marcha y elige el tamaño «liviano» o «mínimo» en la cámara. |
| Franja ámbar «la IMU se reinició» | Repite la pasada. Revisa la batería. |
| La cámara da la mitad que la IMU (por ejemplo 0,8 contra 1,6 Hz) | El video quedó girado. Desde la v41 la app lo corrige sola: vuelve a tocar «Calcular y guardar» en esas pasadas. |
| La pasada sale «no válida» por duración | Los tramos rectos no sumaron 6 s. Camina más idas y vueltas. |
| Error al subir el firmware: «This chip is ESP32-S3, not ESP32» | Placa equivocada en el Arduino IDE; mira la tabla de la sección 3.3. |
| El Arduino IDE no encuentra el puerto | Prueba otro cable USB (algunos solo cargan). En el M5StickS3, mantén apretado el botón de reinicio 2 s para entrar al modo descarga. |
| El PC se apagó en medio de una sesión | Al abrir la app, ofrece recuperar la sesión: acepta, y baja los respaldos de los equipos. |
| Algo quedó en la memoria de la IMU | **Recuperar respaldos…** en la pestaña Registro lo baja. |

## 10. Para quien quiera modificar el sistema

Esta parte supone que sabes algo de Python, de Arduino o de Android. No hace falta saber los tres: cada parte se
puede cambiar por separado mientras se respete el formato de los datos (sección 10.5).

### 10.1 Dónde está cada cosa

```
imu-marcha-app/
  firmware/imu_marcha/imu_marcha.ino   firmware único para los tres equipos
  windows/
    lanzar.py                          punto de entrada de la app
    imu_marcha_pc/
      app.py                           ventana y pestañas (Registro, Procesar, Concordancia, Ayuda)
      registro.py                      grabación: equipos, inicio, detención, descargas, verificación
      analisis.py                      procesamiento: espectros, sincronización, giros, concordancia
      protocolo.py                     formato de los paquetes, puertos, condiciones de las pruebas
      simulador.py                     IMU simulada
      estilo.py                        colores e iconos
    pruebas/                           pruebas automáticas (pytest)
    requirements.txt                   bibliotecas de Python
  android/app/src/main/java/cl/unab/imumarcha/
    MainActivity.kt                    las cuatro pestañas
    CamaraActivity.kt                  pantalla de la cámara
    Emisor.kt, ServicioEmisor.kt       el celular como IMU
    Receptor.kt                        el celular como receptor
    Control.kt                         servidor HTTP del celular
  herramientas/                        ver_imu.py y simulador_esp32.py
  .github/workflows/build.yml          compilación y publicación automáticas
```

### 10.2 Valores que se pueden ajustar sin tocar la lógica

| Qué | Dónde | Valor actual |
|---|---|---|
| Criterios de concordancia | `analisis.py`, `CRITERIOS` | sesgo 0,05 Hz; límites 0,10 Hz; ICC 0,90 global y 0,75 normal |
| Duración mínima de una pasada | `analisis.py`, `MIN_DURACION_S` | 6 s |
| Umbral de riesgo (Etapa 1) | `analisis.py`, `UMBRAL_RIESGO_HZ` | 1,94 Hz |
| Detección de giros | `analisis.py`, `GIRO_UMBRAL_DPS`, `GIRO_ANGULO_MIN`, `GIRO_MARGEN_S`, `SEGMENTO_MIN_S`, `QUIETO_STD_G` | 40 °/s, 45°, 0,5 s, 2,5 s, 0,05 g |
| Largo fijo de cada prueba | `protocolo.py`, `DISTANCIA_FIJA_M` | TUG 3 m, marcha del SPPB 4 m |
| Pruebas que parten sentado | `protocolo.py`, `PARTE_SENTADO` | TUG y 5xSTS |
| Red propia de la IMU | `imu_marcha.ino`, `RED_WIFI` y `CLAVE_WIFI` | IMU-Marcha, marcha2026 |
| Brillo, volumen, apagado de pantalla, CPU | `imu_marcha.ino`, `BRILLO`, `VOLUMEN`, `PANTALLA_MS`, `CPU_MHZ` | 60, 200, 20 s, 80 MHz |

Si cambias la red o la clave en el firmware, cámbiala en todas las IMU.

### 10.3 Correr la app de Windows desde el código

Con Python 3.12 (la misma versión con que se compila en GitHub):

```
cd windows
pip install -r requirements.txt
python lanzar.py
```

Las pruebas automáticas se corren con `python -m pytest pruebas -q`. Tienen que pasar todas antes de subir un
cambio; prueban la grabación con el simulador, las fallas de red, el botón de la IMU, la cámara y el análisis.

### 10.4 Cómo se publica una versión nueva

No hay que compilar nada a mano. Cada cambio que se sube a la rama `main` en GitHub hace que GitHub Actions
(`.github/workflows/build.yml`) compile el firmware para los tres equipos, la APK y el ejecutable de Windows, corra
las pruebas y publique todo como una versión nueva en *Releases*. Si algo no compila o una prueba falla, no se
publica. Los cambios en otras ramas se compilan pero no se publican, así que sirven para probar.

Después de publicar, agrega una fila a la tabla **Versiones publicadas** del README con la fecha, qué cambió y qué
hay que reinstalar.

La APK se firma con una clave de depuración. Si algún día se cambia esa clave, Android no deja actualizar encima:
hay que desinstalar la app vieja primero.

### 10.5 Lo que no hay que romper

Las tres partes se entienden porque comparten un formato. Si cambias algo de esto, hay que cambiarlo en las tres:

- **Paquetes de datos (UDP, puerto 5005):** 164 bytes, un contador de 32 bits y luego 10 muestras de
  `tiempo (µs, 32 bits) + ax, ay, az, gx, gy, gz (16 bits con signo)`, en little-endian. Escalas: 8192 cuentas por g
  (±4 g) y 65,5 cuentas por °/s (±500 °/s). Está en `protocolo.py` (`FORMATO`, `ESC_ACC`, `ESC_GIRO`) y en el
  firmware.
- **Control (HTTP, puerto 8080):** las rutas `/estado`, `/inicio`, `/fin`, `/archivos`, `/archivo`, `/borrar`,
  `/aviso`, `/suscribir` y las de la cámara. Están todas en la tabla «Protocolo de control» del
  [README](../README.md#protocolo-de-control-http-puerto-8080).
- **Nombres de archivos:** todo empieza con el nombre de la sesión (`<participante>_<condición>_<repetición>`).
  Procesar busca los archivos por ese nombre.
- **Columnas de los CSV de resultados:** la pestaña Concordancia y los notebooks del proyecto principal leen esas
  columnas por su nombre.

### 10.6 Antes de grabar con personas

Cualquier cambio en el firmware o en la grabación se prueba primero con **Prueba de caminata**: varias pasadas,
revisando que salga **Todo OK** y que la concordancia de las pruebas siga cumpliendo. Las sesiones con adultos
mayores se graban solo como **Estudio** y siguiendo el protocolo de la Etapa 2, que está en el repositorio
[proyecto-marcha-practicaI](https://github.com/diegobustos-code/proyecto-marcha-practicaI).

---

Manual escrito en diciembre de 2026, para el firmware 2.4 y las apps publicadas desde esa fecha.
