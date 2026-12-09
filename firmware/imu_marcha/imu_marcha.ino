// IMU Marcha · firmware único para la IMU lumbar del Proyecto 1 (UNAB).
//
// Funciona en:
//   - M5StickS3 y M5StickC Plus2 (M5Unified reconoce cuál es)   -> dejar EQUIPO_M5STICK
//   - ESP32 DevKit + MPU-6050 (montaje del informe del profesor) -> cambiar a EQUIPO_MPU6050
//
// Qué hace:
//   1. Lee aceleración y giro a 100 Hz exactos (tarea propia, no depende del WiFi).
//   2. Los envía por UDP al puerto 5005 con el MISMO formato de 164 bytes de imu_esp32_udp.ino.
//      Si un PC o celular se "suscribió" (/suscribir, lo hace solo la app de Windows), los envía directo
//      a esa dirección (unicast): el WiFi confirma y reenvía cada paquete, y casi no se pierden.
//      Si nadie se suscribió, los difunde a toda la red como antes (ver_imu.py sigue funcionando).
//   3. Se controla a distancia por HTTP (puerto 8080): iniciar, detener, estado, descargar y red.
//   4. Mientras graba, guarda un respaldo en su memoria interna (LittleFS): los mismos paquetes,
//      uno tras otro. Al terminar, la app de Windows lo descarga y rellena lo perdido por WiFi.
//   5. Protecciones: el respaldo se asienta en la memoria cada segundo; si el equipo se reinicia
//      mientras graba (batería, golpe), al encender sigue grabando en <sesion>_contN.bin, y la app
//      de Windows une todos los archivos; si la memoria se llena, cierra el archivo sin corromperlo.
//
//   6. Red sin recompilar: modo "router" (se une a una red 2.4 GHz guardada con /red) o modo "directo"
//      (crea la red IMU-Marcha). Si el router no aparece en 10 s, cae solo al modo directo. Mantener
//      apretado el botón grande al encender fuerza el modo directo en ese encendido.
//   7. Ahorro de batería: pantalla atenuada que se apaga sola a los 20 s (un toque al botón la enciende,
//      sin tocar la grabación), procesador a 80 MHz y, con router, WiFi en reposo entre paquetes
//      mientras no graba. Durante la grabación el WiFi queda siempre despierto: el ahorro nunca toca
//      el muestreo, el envío ni el respaldo.
//   8. Versión 2.1: pantalla con más información (PC conectado, señal, batería y carga, temperatura,
//      respaldos guardados) y aviso del PC (/aviso) cuando la sesión quedó guardada y verificada en el PC
//      y el respaldo se borró de la memoria.
//   9. Botón grande: un toque solo enciende la pantalla. Mantenerlo apretado 1 s inicia o detiene:
//      - con un PC conectado, le pide al PC que inicie o detenga el registro completo (IMU, cámaras
//        y datos), con los datos de la sesión que estén en la app; el PC lo confirma en pantalla;
//      - sin PC, graba o detiene un respaldo local (boton_<segundos>.bin), como antes.
//  10. Versión 2.3: el archivo que se está escribiendo queda protegido aunque sea una continuación
//      (<sesion>_contN.bin después de un reinicio): /archivo y /borrar responden 409 mientras graba.
//  11. Versión 2.4: pitidos para quien hace la prueba solo, con la IMU en la espalda (solo los Stick):
//      el PC pide por /aviso?pitido=inicio un pitido largo cuando todo está grabando (señal para empezar
//      a caminar), pitido=ok (dos cortos) al terminar bien y pitido=revisar (tres graves) si hay que
//      mirar el PC. Sin PC, el botón también pita al iniciar y al detener el respaldo local.
//  12. Versión 2.5: página de configuración en el navegador (puerto 80). En modo directo se abre sola al
//      conectarse a la red IMU-Marcha (o en http://192.168.4.1); con router, en http://<IP de la pantalla>.
//      Muestra el estado y deja elegir la red propia o un WiFi de la lista de redes cercanas. Mientras
//      graba no deja buscar redes ni cambiar nada. Para los Stick, partitions.csv (junto a este archivo)
//      deja ~4,8 MB para respaldos (unos 49 min) en vez de 1,5 MB.
//
// Arduino IDE: paquete "esp32" de Espressif; para los Stick, además la biblioteca M5Unified.
// Particiones: los Stick (8 MB) usan partitions.csv de esta carpeta, que el Arduino IDE toma solo.
// Para un ESP32 DevKit de 4 MB, borrar partitions.csv y elegir "Default 4MB with spiffs".

#define EQUIPO_M5STICK
// #define EQUIPO_MPU6050

#include <WiFi.h>
#include <WiFiUdp.h>
#include <WebServer.h>
#include <LittleFS.h>
#include <Preferences.h>
#include <DNSServer.h>
#include <esp_wifi.h>
#ifdef EQUIPO_M5STICK
#include <M5Unified.h>
#else
#include <Wire.h>
#endif

// ---------------------------------------------------------------- configuración
const char*    RED_WIFI      = "IMU-Marcha";     // red que crea el equipo
const char*    CLAVE_WIFI    = "marcha2026";
const char*    RED_EXISTENTE = "";               // red por defecto si no hay una guardada con /red
const char*    CLAVE_EXISTENTE = "";
const uint16_t PUERTO_DATOS  = 5005;
const uint16_t PUERTO_CONTROL = 8080;
const int      POR_PAQUETE   = 10;
const char*    VERSION       = "2.5";
const uint32_t CPU_MHZ       = 80;               // 80 MHz basta para 100 Hz + WiFi y gasta menos que 240
const uint8_t  BRILLO        = 60;               // 0 a 255
const uint8_t  VOLUMEN       = 200;              // pitidos (0 a 255)
const uint32_t PANTALLA_MS   = 20000;            // la pantalla se apaga sola después de esto
const uint32_t SUSCRIPCION_MS = 15000;           // una suscripción vence si no se renueva
const int      MAX_SUSCRIPTORES = 4;

// ---------------------------------------------------------------- formato (igual que el informe)
struct __attribute__((packed)) Muestra { uint32_t t_us; int16_t ax, ay, az, gx, gy, gz; };
struct __attribute__((packed)) Paquete { uint32_t secuencia; Muestra m[POR_PAQUETE]; };

WiFiUDP udp;
WebServer servidor(PUERTO_CONTROL);
WebServer portal(80);              // página de configuración para el navegador (firmware 2.5)
DNSServer dns;                     // en modo directo, toda dirección lleva a la página (portal cautivo)
bool     dnsActivo = false;
bool     volverAP = false;         // se pasó a AP+STA solo para buscar redes
uint32_t busquedaHora = 0;
QueueHandle_t cola;
IPAddress difusion;                 // dirección de difusión de la red (si nadie se suscribió)
struct Suscriptor { IPAddress ip; uint32_t visto; };
Suscriptor suscriptores[MAX_SUSCRIPTORES];
Preferences prefs;
String   redRouter = "";            // red guardada (vacía = modo directo)
String   claveRouter = "";
bool     forzarDirecto = false;
bool     pantallaEncendida = true;
uint32_t pantallaHasta = 0;
uint32_t ultimoFaro = 0;
bool     reiniciarPronto = false;
uint32_t reiniciarEn = 0;

volatile bool     grabando = false;
volatile uint32_t secuenciaActual = 0;
volatile int      bateria = -1;
volatile bool     cargando = false;
volatile float    temperatura = NAN;  // °C del chip de la IMU (sube con el WiFi, el procesador y la carga)
int      nArchivos = 0;               // respaldos .bin guardados en la memoria
String   aviso = "";                  // último aviso del PC (por ejemplo, sesión guardada y verificada)
bool     avisoOk = true;
uint32_t avisoHora = 0;
// pitidos pendientes: frecuencia (Hz), duración (ms) y pausa después (ms); se tocan desde loop() sin bloquear
struct Nota { uint16_t hz, ms, pausa; };
Nota     notas[4];
uint8_t  nNotas = 0, iNota = 0;
uint32_t proximaNota = 0;
uint32_t botonPedidos = 0;            // veces que se pidió al PC iniciar o detener con el botón
volatile uint32_t descartados = 0;    // paquetes que no cupieron en la cola
String   sesion = "";
String   archivoActivo = "";       // nombre del archivo que se está escribiendo (base o _contN)
File     archivo;
uint32_t bytesGrabados = 0;
uint32_t inicioGrabacion = 0;
uint32_t ultimoFlush = 0;
bool     retomado = false;        // la grabación siguió después de un reinicio
bool     memoriaLlena = false;
String   nombreEquipo = "ESP32";
const char* MARCA_GRABANDO = "/grabando.txt";   // existe mientras hay una grabación abierta

IPAddress miIP();
void despertarPantalla(uint32_t ms = PANTALLA_MS);
void pitar(const String& tipo);
void ajustarReposoWifi();
void terminarBusqueda();

// ---------------------------------------------------------------- lectura del sensor
#ifdef EQUIPO_MPU6050
const uint8_t MPU = 0x68;
void escribirRegistro(uint8_t reg, uint8_t valor) {
  Wire.beginTransmission(MPU); Wire.write(reg); Wire.write(valor); Wire.endTransmission();
}
int16_t leer16() {
  uint8_t alto = Wire.read();
  uint8_t bajo = Wire.read();
  return (int16_t)((alto << 8) | bajo);
}
#endif

int16_t aCuentas(float valor, float escala) {
  float c = valor * escala;
  if (c > 32767) c = 32767;
  if (c < -32768) c = -32768;
  return (int16_t)lroundf(c);
}

void leerSensor(Muestra &s) {
#ifdef EQUIPO_M5STICK
  float ax, ay, az, gx, gy, gz;
  M5.Imu.update();
  M5.Imu.getAccel(&ax, &ay, &az);           // g
  M5.Imu.getGyro(&gx, &gy, &gz);            // °/s
  s.t_us = micros();
  s.ax = aCuentas(ax, 8192.0); s.ay = aCuentas(ay, 8192.0); s.az = aCuentas(az, 8192.0);
  s.gx = aCuentas(gx, 65.5);   s.gy = aCuentas(gy, 65.5);   s.gz = aCuentas(gz, 65.5);
#else
  Wire.beginTransmission(MPU); Wire.write(0x3B); Wire.endTransmission(false);
  Wire.requestFrom(MPU, (uint8_t)14);
  s.t_us = micros();
  s.ax = leer16(); s.ay = leer16(); s.az = leer16();
  leer16();                                  // temperatura
  s.gx = leer16(); s.gy = leer16(); s.gz = leer16();
#endif
}

// Tarea de muestreo: 100 Hz exactos, independiente del WiFi y de la memoria.
void tareaMuestreo(void*) {
  Paquete p;
  int n = 0;
  uint32_t sec = 0;
  uint32_t ultimaBateria = 0;
  TickType_t siguiente = xTaskGetTickCount();
  for (;;) {
    vTaskDelayUntil(&siguiente, pdMS_TO_TICKS(10));
    leerSensor(p.m[n]);
    if (++n == POR_PAQUETE) {
      p.secuencia = sec++;
      secuenciaActual = sec;
      if (xQueueSend(cola, &p, 0) != pdTRUE) descartados++;
      n = 0;
    }
#ifdef EQUIPO_M5STICK
    if (millis() - ultimaBateria > 2000) {   // mismo hilo que la IMU: evita choques en el bus I2C
      ultimaBateria = millis();
      bateria = M5.Power.getBatteryLevel();
      cargando = ((int)M5.Power.isCharging() == 1);   // bool en M5Unified nuevo, enum (1 = cargando) en el antiguo
      float tc;
      if (M5.Imu.getTemp(&tc)) temperatura = tc;
    }
#endif
  }
}

// ---------------------------------------------------------------- suscriptores (envío directo)
void suscribir(IPAddress ip) {
  if (ip == IPAddress(0, 0, 0, 0)) return;
  int libre = -1, viejo = 0;
  for (int i = 0; i < MAX_SUSCRIPTORES; i++) {
    if (suscriptores[i].ip == ip) { suscriptores[i].visto = millis(); return; }
    if (suscriptores[i].ip == IPAddress(0, 0, 0, 0) || millis() - suscriptores[i].visto > SUSCRIPCION_MS) {
      if (libre < 0) libre = i;
    }
    if (suscriptores[i].visto < suscriptores[viejo].visto) viejo = i;
  }
  int k = libre >= 0 ? libre : viejo;
  suscriptores[k].ip = ip;
  suscriptores[k].visto = millis();
}

bool vigente(int i) {
  return suscriptores[i].ip != IPAddress(0, 0, 0, 0) && millis() - suscriptores[i].visto < SUSCRIPCION_MS;
}

int nSuscriptores() {
  int n = 0;
  for (int i = 0; i < MAX_SUSCRIPTORES; i++) if (vigente(i)) n++;
  return n;
}

void enviar(const uint8_t* datos, size_t n) {
  bool alguno = false;
  for (int i = 0; i < MAX_SUSCRIPTORES; i++) {
    if (!vigente(i)) continue;
    udp.beginPacket(suscriptores[i].ip, PUERTO_DATOS);
    udp.write(datos, n);
    udp.endPacket();
    alguno = true;
  }
  if (!alguno) {
    udp.beginPacket(difusion, PUERTO_DATOS);
    udp.write(datos, n);
    udp.endPacket();
  }
}

// ---------------------------------------------------------------- control por HTTP
void contarArchivos() {
  int n = 0;
  File raiz = LittleFS.open("/");
  File f = raiz.openNextFile();
  while (f) {
    if (String(f.name()).endsWith(".bin")) n++;
    f = raiz.openNextFile();
  }
  nArchivos = n;
}

String limpiar(String s) {
  String r;
  for (char c : s) if (isalnum(c) || c == '_' || c == '-') r += c;
  if (r.length() > 40) r = r.substring(0, 40);
  return r;
}

String estadoJson() {
  size_t libre = LittleFS.totalBytes() - LittleFS.usedBytes();
  String j = "{";
  j += "\"equipo\":\"" + nombreEquipo + "\",";
  j += "\"version\":\"" + String(VERSION) + "\",";
  j += "\"mac\":\"" + WiFi.macAddress() + "\",";
  j += "\"grabando\":" + String(grabando ? "true" : "false") + ",";
  j += "\"sesion\":\"" + sesion + "\",";
  j += "\"retomado\":" + String(retomado ? "true" : "false") + ",";
  j += "\"memoria_llena\":" + String(memoriaLlena ? "true" : "false") + ",";
  j += "\"segundos\":" + String(grabando ? (millis() - inicioGrabacion) / 1000.0 : 0.0, 1) + ",";
  j += "\"bytes\":" + String(bytesGrabados) + ",";
  j += "\"secuencia\":" + String(secuenciaActual) + ",";
  j += "\"descartados\":" + String(descartados) + ",";
  j += "\"bateria\":" + String(bateria) + ",";
  j += "\"libre_kb\":" + String(libre / 1024) + ",";
  j += "\"archivos\":" + String(nArchivos) + ",";
  j += "\"boton\":" + String(botonPedidos) + ",";
  j += "\"cargando\":" + String(cargando ? "true" : "false") + ",";
  j += "\"temp_c\":" + (isnan(temperatura) ? String("null") : String(temperatura, 1)) + ",";
  j += "\"modo_red\":\"" + String(WiFi.getMode() == WIFI_STA ? "router" : "directo") + "\",";
  j += "\"red\":\"" + String(WiFi.getMode() == WIFI_STA ? WiFi.SSID() : String(RED_WIFI)) + "\",";
  j += "\"red_guardada\":\"" + redRouter + "\",";
  j += "\"rssi\":" + String(WiFi.getMode() == WIFI_STA ? WiFi.RSSI() : 0) + ",";
  j += "\"ip\":\"" + miIP().toString() + "\",";
  j += "\"suscripcion\":true,";
  j += "\"suscriptores\":" + String(nSuscriptores()) + ",";
  j += "\"pantalla\":" + String(pantallaEncendida ? "true" : "false") + ",";
  j += "\"cpu_mhz\":" + String(getCpuFrequencyMhz()) + ",";
  j += "\"fs_hz\":100}";
  return j;
}

void responder(int codigo, const String& json) {
  servidor.sendHeader("Access-Control-Allow-Origin", "*");
  servidor.send(codigo, "application/json", json);
}

void marcarGrabando(bool si) {
  if (si) {
    File f = LittleFS.open(MARCA_GRABANDO, FILE_WRITE);
    if (f) { f.print(sesion); f.close(); }
  } else {
    LittleFS.remove(MARCA_GRABANDO);
  }
}

void iniciarGrabacion(String nombre) {
  if (grabando) return;
  terminarBusqueda();                // una búsqueda de redes en curso cortaría el envío
  sesion = limpiar(nombre);
  if (sesion.length() == 0) sesion = "sesion_" + String(millis() / 1000);
  // restos de una sesión anterior con el mismo nombre no deben mezclarse con esta
  for (int k = 1; k < 100; k++) {
    String c = "/" + sesion + "_cont" + String(k) + ".bin";
    if (!LittleFS.exists(c)) break;
    LittleFS.remove(c);
  }
  archivoActivo = sesion + ".bin";
  archivo = LittleFS.open("/" + archivoActivo, FILE_WRITE);
  bytesGrabados = 0;
  inicioGrabacion = millis();
  ultimoFlush = millis();
  retomado = false;
  memoriaLlena = false;
  grabando = (bool)archivo;
  if (grabando) marcarGrabando(true);
  aviso = "";
  contarArchivos();
  ajustarReposoWifi();
  despertarPantalla(5000);
}

void detenerGrabacion() {
  if (!grabando) return;
  grabando = false;
  archivo.flush();
  archivo.close();
  archivoActivo = "";
  marcarGrabando(false);
  contarArchivos();
  ajustarReposoWifi();
  despertarPantalla(memoriaLlena ? 60000 : 5000);
}

// Si al encender existe la marca, el equipo se reinició mientras grababa: se sigue en un archivo nuevo.
void retomarSiCorresponde() {
  if (!LittleFS.exists(MARCA_GRABANDO)) return;
  File f = LittleFS.open(MARCA_GRABANDO, FILE_READ);
  String s = f ? f.readString() : "";
  if (f) f.close();
  s.trim();
  if (s.length() == 0) { LittleFS.remove(MARCA_GRABANDO); return; }
  sesion = limpiar(s);
  int k = 1;
  while (LittleFS.exists("/" + sesion + "_cont" + String(k) + ".bin") && k < 99) k++;
  archivoActivo = sesion + "_cont" + String(k) + ".bin";
  archivo = LittleFS.open("/" + archivoActivo, FILE_WRITE);
  bytesGrabados = 0;
  inicioGrabacion = millis();
  ultimoFlush = millis();
  grabando = (bool)archivo;
  retomado = grabando;
  Serial.printf("Grabación retomada en %s_cont%d.bin\n", sesion.c_str(), k);
}

void configurarServidor() {
  servidor.on("/estado", [] { responder(200, estadoJson()); });
  servidor.on("/suscribir", [] {             // el PC lo renueva cada pocos segundos
    suscribir(servidor.client().remoteIP());
    responder(200, estadoJson());
  });
  servidor.on("/desuscribir", [] {
    IPAddress ip = servidor.client().remoteIP();
    for (int i = 0; i < MAX_SUSCRIPTORES; i++) if (suscriptores[i].ip == ip) suscriptores[i].ip = IPAddress(0, 0, 0, 0);
    responder(200, estadoJson());
  });
  servidor.on("/red", [] {
    // /red                      -> muestra la red actual
    // /red?ssid=X&clave=Y       -> guarda el router y reinicia (modo router)
    // /red?ssid=                -> olvida el router y reinicia (modo directo)
    if (!servidor.hasArg("ssid")) { responder(200, estadoJson()); return; }
    if (grabando) { responder(409, "{\"error\":\"grabando; primero /fin\"}"); return; }
    String ssid = servidor.arg("ssid");
    String clave = servidor.arg("clave");
    if (ssid.length() > 32 || clave.length() > 63 || (clave.length() > 0 && clave.length() < 8)) {
      responder(400, "{\"error\":\"red de hasta 32 caracteres y clave de 8 a 63 (o vacía)\"}");
      return;
    }
    prefs.putString("ssid", ssid);
    prefs.putString("clave", clave);
    responder(200, "{\"ok\":true,\"reinicia\":true,\"modo_red\":\"" +
                   String(ssid.length() ? "router" : "directo") + "\"}");
    reiniciarPronto = true;
    reiniciarEn = millis() + 1500;
  });
  servidor.on("/inicio", [] {
    suscribir(servidor.client().remoteIP());
    iniciarGrabacion(servidor.arg("sesion"));
    responder(grabando ? 200 : 500, estadoJson());
  });
  servidor.on("/fin", [] {
    detenerGrabacion();
    responder(200, estadoJson());
  });
  servidor.on("/archivos", [] {
    String j = "[";
    File raiz = LittleFS.open("/");
    File f = raiz.openNextFile();
    bool primero = true;
    while (f) {
      if (!primero) j += ",";
      j += "{\"nombre\":\"" + String(f.name()) + "\",\"bytes\":" + String(f.size()) + "}";
      primero = false;
      f = raiz.openNextFile();
    }
    j += "]";
    responder(200, j);
  });
  servidor.on("/archivo", [] {
    String n = servidor.arg("n");
    if (grabando && n == archivoActivo) { responder(409, "{\"error\":\"grabando\"}"); return; }
    File f = LittleFS.open("/" + n, FILE_READ);
    if (!f) { responder(404, "{\"error\":\"no existe\"}"); return; }
    servidor.streamFile(f, "application/octet-stream");
    f.close();
  });
  servidor.on("/borrar", [] {
    String n = servidor.arg("n");
    if (grabando && n == archivoActivo) { responder(409, "{\"error\":\"grabando\"}"); return; }
    bool ok = LittleFS.remove("/" + n);
    contarArchivos();
    responder(ok ? 200 : 404, ok ? "{\"ok\":true}" : "{\"error\":\"no existe\"}");
  });
  servidor.on("/aviso", [] {                  // el PC avisa, por ejemplo, que la sesión quedó guardada
    aviso = servidor.arg("txt");
    if (aviso.length() > 60) aviso = aviso.substring(0, 60);
    avisoOk = servidor.arg("ok") != "0";
    avisoHora = millis();
    pitar(servidor.arg("pitido"));             // firmware 2.4: "inicio", "ok" o "revisar"; vacío = sin pitido
    despertarPantalla(10000);
    responder(200, "{\"ok\":true}");
  });
  servidor.onNotFound([] { responder(404, "{\"error\":\"ruta desconocida\"}"); });
  servidor.begin();
}

// ---------------------------------------------------------------- página de configuración (2.5)
const char PAGINA[] PROGMEM = R"HTML(<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>IMU Marcha</title><style>
body{font-family:system-ui,sans-serif;margin:0;background:#f2f4f7;color:#222}
header{background:#1565c0;color:#fff;padding:14px 16px;font-size:19px;font-weight:600}
.c{background:#fff;margin:12px;padding:14px;border-radius:10px;box-shadow:0 1px 3px #0002}
h2{font-size:16px;margin:0 0 8px}p{margin:6px 0;line-height:1.4}.g{color:#666;font-size:14px}
button{background:#1976d2;color:#fff;border:0;border-radius:6px;padding:11px 14px;font-size:15px;width:100%;margin-top:8px}
button.s{background:#e3e7ec;color:#222}button:disabled{opacity:.5}
input{width:100%;box-sizing:border-box;padding:10px;font-size:15px;border:1px solid #bbb;border-radius:6px;margin-top:6px}
.red{display:flex;justify-content:space-between;padding:10px 6px;border-bottom:1px solid #eee;cursor:pointer}
.red.sel{background:#e3f2fd}.av{background:#fff3e0;border-left:4px solid #fb8c00}.ok{background:#e8f5e9;border-left:4px solid #43a047}
</style></head><body><header>IMU Marcha · configuración</header>
<div class="c" id="est"><p>Leyendo el estado…</p></div>
<div class="c av" id="graba" hidden><p><b>La IMU está grabando.</b> Detén el registro para cambiar la red.</p></div>
<div class="c ok" id="msj" hidden></div>
<div class="c"><h2>Conectarla a un WiFi</h2>
<p class="g">Tiene que ser una red de 2.4 GHz, no de invitados. La IMU, el PC y los celulares van en esa misma red.</p>
<button id="bb" onclick="buscar()">Buscar redes</button><div id="lista"></div>
<input id="ssid" placeholder="Nombre de la red" autocomplete="off">
<input id="clave" type="password" placeholder="Clave (8 caracteres o más)">
<button id="bc" onclick="guardar('router')">Conectar a esta red</button>
<p class="g">Si la IMU no encuentra la red en 10 s, vuelve sola a su red propia, IMU-Marcha.</p></div>
<div class="c"><h2>Usar la red propia (IMU-Marcha)</h2>
<p class="g">La IMU crea su red, clave marcha2026. Sirve sin router, por ejemplo donde no hay WiFi.</p>
<button class="s" id="bd" onclick="guardar('directo')">Usar la red propia</button></div>
<script>
let g=false;const $=i=>document.getElementById(i);
function txt(e,t){e.textContent=t;return e}
async function estado(){try{const r=await fetch('/estado');const e=await r.json();g=e.grabando;
const m=e.modo_red=='router'?'Conectada al WiFi «'+e.red+'» (señal '+e.rssi+' dBm)':'Red propia IMU-Marcha';
$('est').innerHTML='';[['b',e.equipo+' · firmware '+e.version],['',m],['','IP '+e.ip+' · batería '+(e.bateria<0?'--':e.bateria+' %')+(e.cargando?' (cargando)':'')],
['','Respaldos guardados: '+e.archivos+' · libre para unos '+Math.floor(e.libre_kb*1024/1640/60)+' min'],['',e.suscriptores>0?'PC conectado':'Sin PC conectado']]
.forEach(([b,t])=>{const p=document.createElement('p');if(b){const x=document.createElement('b');txt(x,t);p.appendChild(x)}else txt(p,t);$('est').appendChild(p)});
$('graba').hidden=!g;['bb','bc','bd'].forEach(i=>$(i).disabled=g);}catch(x){}}
async function buscar(){$('bb').disabled=true;txt($('bb'),'Buscando… (la conexión puede cortarse un momento)');$('lista').innerHTML='';
let r=await (await fetch('/escanear?nuevo=1')).json();for(let k=0;k<30&&r.buscando;k++){await new Promise(z=>setTimeout(z,700));
try{r=await (await fetch('/escanear')).json()}catch(x){}}
$('bb').disabled=g;txt($('bb'),'Buscar de nuevo');if(r.error){txt($('lista'),r.error);return}
if(!r.redes||!r.redes.length){txt($('lista'),'No se encontró ninguna red de 2.4 GHz.');return}
r.redes.forEach(n=>{const d=document.createElement('div');d.className='red';const a=document.createElement('span');txt(a,n.ssid+(n.abierta?' (abierta)':''));
const b=document.createElement('span');b.className='g';txt(b,n.rssi>-60?'señal buena':n.rssi>-72?'señal media':'señal débil');d.append(a,b);
d.onclick=()=>{document.querySelectorAll('.red').forEach(x=>x.classList.remove('sel'));d.classList.add('sel');$('ssid').value=n.ssid;$('clave').focus()};$('lista').appendChild(d)})}
async function guardar(modo){const f=new URLSearchParams();f.append('modo',modo);f.append('ssid',$('ssid').value.trim());f.append('clave',$('clave').value);
if(modo=='router'&&!$('ssid').value.trim()){alert('Elige una red de la lista o escribe su nombre.');return}
const r=await fetch('/guardar',{method:'POST',body:f});const j=await r.json();const m=$('msj');m.hidden=false;
if(j.error){m.className='c av';txt(m,j.error);return}m.className='c ok';
txt(m,modo=='router'?'Listo. La IMU se reinicia y se conecta a «'+$('ssid').value.trim()+'». Conecta tu PC o celular a esa misma red; la IP nueva aparece en la pantalla de la IMU.':'Listo. La IMU se reinicia con su red propia. Conéctate a IMU-Marcha (clave marcha2026).')}
estado();setInterval(estado,4000);
</script></body></html>)HTML";

String jsonTexto(const String& t) {
  String r;
  for (size_t i = 0; i < t.length(); i++) {
    char c = t[i];
    if (c == '"' || c == '\\') { r += '\\'; r += c; }
    else if ((uint8_t)c < 0x20) r += ' ';
    else r += c;
  }
  return r;
}

void portalJson(int codigo, const String& json) {
  portal.sendHeader("Cache-Control", "no-store");
  portal.send(codigo, "application/json", json);
}

// Vuelve al modo de antes de buscar redes y corta una búsqueda en curso.
void terminarBusqueda() {
  if (WiFi.scanComplete() == WIFI_SCAN_RUNNING) esp_wifi_scan_stop();
  if (volverAP) { WiFi.mode(WIFI_AP); volverAP = false; }
}

void configurarPortal() {
  portal.on("/", [] { portal.send_P(200, "text/html", PAGINA); });
  portal.on("/estado", [] { portalJson(200, estadoJson()); });
  portal.on("/escanear", [] {
    if (grabando) { portalJson(409, "{\"error\":\"La IMU está grabando: detén el registro primero.\"}"); return; }
    int n = WiFi.scanComplete();
    if (portal.hasArg("nuevo") && n != WIFI_SCAN_RUNNING) {
      WiFi.scanDelete();
      if (WiFi.getMode() == WIFI_AP) { WiFi.mode(WIFI_AP_STA); volverAP = true; }
      WiFi.scanNetworks(true, false);            // asíncrona: loop() sigue enviando mientras busca
      busquedaHora = millis();
      portalJson(200, "{\"buscando\":true}");
      return;
    }
    if (n == WIFI_SCAN_RUNNING) { portalJson(200, "{\"buscando\":true}"); return; }
    String j = "{\"redes\":[";
    int puestos = 0;
    for (int i = 0; i < n && puestos < 25; i++) {
      String id = WiFi.SSID(i);
      if (id.length() == 0) continue;
      bool repetida = false;                    // la misma red en varios puntos de acceso: se muestra una vez
      for (int k = 0; k < i; k++) if (WiFi.SSID(k) == id) { repetida = true; break; }
      if (repetida) continue;
      int mejor = WiFi.RSSI(i);
      for (int k = i + 1; k < n; k++) if (WiFi.SSID(k) == id && WiFi.RSSI(k) > mejor) mejor = WiFi.RSSI(k);
      if (puestos++) j += ",";
      j += "{\"ssid\":\"" + jsonTexto(id) + "\",\"rssi\":" + String(mejor) +
           ",\"abierta\":" + String(WiFi.encryptionType(i) == WIFI_AUTH_OPEN ? "true" : "false") + "}";
    }
    j += "]}";
    portalJson(200, j);
    if (volverAP) { WiFi.mode(WIFI_AP); volverAP = false; }   // la lista ya se entregó
  });
  portal.on("/guardar", HTTP_POST, [] {
    if (grabando) { portalJson(409, "{\"error\":\"La IMU está grabando: detén el registro primero.\"}"); return; }
    String ssid = portal.arg("modo") == "directo" ? String("") : portal.arg("ssid");
    String clave = ssid.length() ? portal.arg("clave") : String("");
    ssid.trim();
    if (portal.arg("modo") != "directo" && ssid.length() == 0) {
      portalJson(400, "{\"error\":\"Falta el nombre de la red.\"}"); return;
    }
    if (ssid.length() > 32 || clave.length() > 63 || (clave.length() > 0 && clave.length() < 8)) {
      portalJson(400, "{\"error\":\"El nombre de la red puede tener hasta 32 caracteres y la clave, de 8 a 63.\"}");
      return;
    }
    prefs.putString("ssid", ssid);
    prefs.putString("clave", clave);
    portalJson(200, "{\"ok\":true}");
    aviso = ssid.length() ? "Cambiando a " + ssid : String("Cambiando a red propia");
    avisoOk = true;
    avisoHora = millis();
    reiniciarPronto = true;
    reiniciarEn = millis() + 2500;               // tiempo para que la página reciba la respuesta
  });
  // cualquier otra dirección (los celulares y Windows prueban si hay internet): a la página
  portal.onNotFound([] {
    if (WiFi.getMode() != WIFI_STA) {
      portal.sendHeader("Location", "http://" + WiFi.softAPIP().toString() + "/");
      portal.send(302, "text/plain", "");
    } else {
      portal.send(404, "text/plain", "No existe. La configuración está en /");
    }
  });
  portal.begin();
  if (WiFi.getMode() != WIFI_STA) {
    dns.setErrorReplyCode(DNSReplyCode::NoError);
    dnsActivo = dns.start(53, "*", WiFi.softAPIP());
  }
}

// ---------------------------------------------------------------- pitidos
void pitar(const String& tipo) {
  if (tipo == "inicio")       { notas[0] = {2400, 700, 0}; nNotas = 1; }                    // largo: a caminar
  else if (tipo == "ok")      { notas[0] = {1800, 120, 90}; notas[1] = {2400, 160, 0}; nNotas = 2; }
  else if (tipo == "revisar") { notas[0] = {700, 220, 120}; notas[1] = {700, 220, 120}; notas[2] = {700, 220, 0}; nNotas = 3; }
  else return;
  iNota = 0;
  proximaNota = millis();
}

void tocarNotas() {
#ifdef EQUIPO_M5STICK
  if (iNota >= nNotas || (int32_t)(millis() - proximaNota) < 0) return;
  M5.Speaker.tone(notas[iNota].hz, notas[iNota].ms);
  proximaNota = millis() + notas[iNota].ms + notas[iNota].pausa;
  iNota++;
#endif
}

// ---------------------------------------------------------------- red
void leerRedGuardada() {
  prefs.begin("imu_marcha", false);
  if (prefs.isKey("ssid")) {
    redRouter = prefs.getString("ssid", "");
    claveRouter = prefs.getString("clave", "");
  } else {
    redRouter = RED_EXISTENTE;
    claveRouter = CLAVE_EXISTENTE;
  }
}

void mensaje(const char* txt) {
#ifdef EQUIPO_M5STICK
  M5.Display.fillScreen(TFT_BLACK);
  M5.Display.setCursor(4, 4);
  M5.Display.setTextColor(TFT_WHITE);
  M5.Display.setTextSize(1);
  M5.Display.println(txt);
#endif
  Serial.println(txt);
}

void iniciarRed() {
  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  if (redRouter.length() > 0 && !forzarDirecto) {
    WiFi.mode(WIFI_STA);
    WiFi.setHostname("imu-marcha");
    WiFi.begin(redRouter.c_str(), claveRouter.c_str());
    String t = "Conectando a " + redRouter + "...";
    mensaje(t.c_str());
    uint32_t t0 = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - t0 < 10000) delay(200);
    if (WiFi.status() == WL_CONNECTED) {
      IPAddress ip = WiFi.localIP(), m = WiFi.subnetMask();
      difusion = IPAddress(ip[0] | ~m[0], ip[1] | ~m[1], ip[2] | ~m[2], ip[3] | ~m[3]);
      return;
    }
    WiFi.disconnect(true);
    mensaje("Router no encontrado: modo directo");
  }
  WiFi.mode(WIFI_AP);
  WiFi.softAP(RED_WIFI, CLAVE_WIFI);
  WiFi.setSleep(false);
  difusion = IPAddress(192, 168, 4, 255);
}

// Con router, el WiFi puede dormir entre paquetes (gasta bastante menos); mientras graba se deja despierto.
void ajustarReposoWifi() {
  if (WiFi.getMode() == WIFI_STA) WiFi.setSleep(!grabando);
}

// Aviso cada segundo "estoy aquí" (como el celular en modo remoto), para que un PC o celular nuevo encuentre
// la IMU aunque los datos estén yendo directo a otro equipo.
void enviarFaro() {
  String j = "IMUM{\"equipo\":\"" + nombreEquipo + "\",\"rol\":\"imu\",\"modo\":\"emitiendo\",\"control\":" +
             String(PUERTO_CONTROL) + ",\"grabando\":" + String(grabando ? "true" : "false") +
             ",\"suscripcion\":true,\"boton\":" + String(botonPedidos) +
             ",\"version\":\"" + String(VERSION) + "\"}";
  udp.beginPacket(difusion, PUERTO_DATOS);
  udp.write((const uint8_t*)j.c_str(), j.length());
  udp.endPacket();
}

IPAddress miIP() { return WiFi.getMode() == WIFI_STA ? WiFi.localIP() : WiFi.softAPIP(); }

// ---------------------------------------------------------------- pantalla
void despertarPantalla(uint32_t ms) {
  uint32_t hasta = millis() + ms;
  if ((int32_t)(hasta - pantallaHasta) > 0) pantallaHasta = hasta;
#ifdef EQUIPO_M5STICK
  if (!pantallaEncendida) {
    M5.Display.wakeup();
    M5.Display.setBrightness(BRILLO);
    pantallaEncendida = true;
  }
#endif
}

void apagarPantallaSiCorresponde() {
#ifdef EQUIPO_M5STICK
  if (pantallaEncendida && (int32_t)(millis() - pantallaHasta) > 0) {
    M5.Display.setBrightness(0);
    M5.Display.sleep();
    pantallaEncendida = false;
  }
#endif
}

void mostrarPantalla() {
#ifdef EQUIPO_M5STICK
  if (!pantallaEncendida) return;
  auto& d = M5.Display;
  int W = d.width();
  d.startWrite();
  d.fillScreen(TFT_BLACK);
  // barra de estado: verde listo, rojo grabando, naranjo memoria llena
  uint16_t fondo = grabando ? TFT_RED : (memoriaLlena ? TFT_ORANGE : 0x0320);
  d.fillRect(0, 0, W, 24, fondo);
  d.setTextColor(TFT_WHITE, fondo);
  d.setTextSize(2);
  d.setCursor(4, 4);
  d.print(grabando ? (retomado ? "GRABANDO*" : "GRABANDO") : (memoriaLlena ? "MEM. LLENA" : "LISTO"));
  // batería arriba a la derecha
  d.setTextSize(1);
  String bat = (bateria >= 0 ? String((int)bateria) + "%" : String("--")) + (cargando ? " +" : "");
  d.setCursor(W - 6 * bat.length() - 4, 9);
  d.print(bat);
  d.setTextColor(TFT_WHITE, TFT_BLACK);
  int y = 28;
  if (grabando) {
    uint32_t s = (millis() - inicioGrabacion) / 1000;
    d.setCursor(4, y); d.print(sesion);
    y += 10;
    d.setTextSize(3);
    d.setCursor(4, y); d.printf("%02u:%02u", (unsigned)(s / 60), (unsigned)(s % 60));
    d.setTextSize(1);
    d.setCursor(110, y + 6); d.printf("%u kB", (unsigned)(bytesGrabados / 1024));
    y += 28;
  }
  int ns = nSuscriptores();
  d.setCursor(4, y);
  d.setTextColor(ns > 0 ? TFT_GREEN : TFT_YELLOW, TFT_BLACK);
  if (ns > 0) d.printf("PC conectado (%d)", ns); else d.print("Sin PC: datos a toda la red");
  d.setTextColor(TFT_WHITE, TFT_BLACK);
  y += 10;
  d.setCursor(4, y);
  if (WiFi.getMode() == WIFI_STA) d.printf("Router %s %d dBm", WiFi.SSID().c_str(), (int)WiFi.RSSI());
  else d.printf("Directo: red %s", RED_WIFI);
  y += 10;
  d.setCursor(4, y); d.printf("IP %s", miIP().toString().c_str());
  y += 10;
  size_t libre = LittleFS.totalBytes() - LittleFS.usedBytes();
  d.setCursor(4, y);
  d.setTextColor(nArchivos > 0 && !grabando ? TFT_YELLOW : TFT_WHITE, TFT_BLACK);
  d.printf("Respaldos: %d  libre ~%u min", nArchivos, (unsigned)(libre / 1640 / 60));
  d.setTextColor(TFT_WHITE, TFT_BLACK);
  y += 10;
  if (!isnan(temperatura) && y < d.height() - 10) {
    d.setCursor(4, y);
    d.setTextColor(temperatura > 50 ? TFT_ORANGE : TFT_WHITE, TFT_BLACK);
    d.printf("Temp %.0f C", (double)temperatura);
    if (cargando && grabando) d.print("  (cargando: mas calor)");
    d.setTextColor(TFT_WHITE, TFT_BLACK);
    y += 10;
  }
  // aviso del PC (se muestra hasta la próxima grabación)
  if (aviso.length() > 0 && (!grabando || millis() - avisoHora < 10000)) {
    int h = 14;
    uint16_t c = avisoOk ? 0x0320 : TFT_ORANGE;
    d.fillRect(0, d.height() - h, W, h, c);
    d.setTextColor(TFT_WHITE, c);
    d.setCursor(4, d.height() - h + 3);
    d.print(aviso);
  }
  d.endWrite();
#endif
}

// ---------------------------------------------------------------- inicio
void setup() {
  Serial.begin(115200);
#ifdef EQUIPO_M5STICK
  auto cfg = M5.config();
  M5.begin(cfg);                     // también mantiene encendido el Plus2 con batería
  M5.Display.setRotation(1);
  M5.Display.setBrightness(BRILLO);
  M5.update();
  forzarDirecto = M5.BtnA.isPressed();   // botón apretado al encender: modo directo en este encendido
  M5.BtnA.setHoldThresh(1000);           // 1 s apretado = iniciar o detener
  nombreEquipo = (M5.getBoard() == m5::board_t::board_M5StickCPlus2) ? "M5StickC Plus2" : "M5StickS3";
  M5.Speaker.setVolume(VOLUMEN);
  if (!M5.Imu.isEnabled()) {
    M5.Display.println("IMU ERROR");
  }
#else
  nombreEquipo = "ESP32 + MPU-6050";
  Wire.begin(21, 22);
  Wire.setClock(400000);
  Wire.beginTransmission(MPU); Wire.write(0x75); Wire.endTransmission(false);
  Wire.requestFrom(MPU, (uint8_t)1);
  uint8_t id = Wire.read();
  Serial.printf("WHO_AM_I = 0x%02X %s\n", id, id == 0x68 ? "(OK)" : "(revisar conexiones)");
  escribirRegistro(0x6B, 0x00);      // despertar
  escribirRegistro(0x1A, 0x03);      // filtro interno ~44 Hz
  escribirRegistro(0x1B, 0x08);      // ±500 °/s
  escribirRegistro(0x1C, 0x08);      // ±4 g
#endif
  if (!LittleFS.begin(true)) Serial.println("No se pudo montar LittleFS");
  leerRedGuardada();
  retomarSiCorresponde();
  contarArchivos();
  setCpuFrequencyMhz(CPU_MHZ);       // antes del WiFi; 80 MHz es el mínimo con el que el WiFi funciona
  iniciarRed();
  ajustarReposoWifi();
  despertarPantalla();
  udp.begin(PUERTO_DATOS);
  configurarServidor();
  configurarPortal();
  Serial.printf("%s listo. IP %s\n", nombreEquipo.c_str(), miIP().toString().c_str());

  cola = xQueueCreate(64, sizeof(Paquete));
  xTaskCreatePinnedToCore(tareaMuestreo, "muestreo", 4096, nullptr, 3, nullptr, 1);
}

void loop() {
  Paquete p;
  // enviar y respaldar todo lo que haya en la cola
  while (xQueueReceive(cola, &p, 0) == pdTRUE) {
    enviar((uint8_t*)&p, sizeof(p));
    if (grabando) {
      size_t w = archivo.write((uint8_t*)&p, sizeof(p));
      bytesGrabados += w;
      if (w != sizeof(p)) { memoriaLlena = true; detenerGrabacion(); }   // memoria llena
    }
  }
  if (grabando && millis() - ultimoFlush > 1000) {      // asentar el respaldo cada segundo
    archivo.flush();
    ultimoFlush = millis();
  }
  servidor.handleClient();
  portal.handleClient();
  if (dnsActivo) dns.processNextRequest();
  if (volverAP && millis() - busquedaHora > 30000) terminarBusqueda();   // nadie pidió la lista
  if (millis() - ultimoFaro > 1000) { ultimoFaro = millis(); enviarFaro(); }
  if (reiniciarPronto && (int32_t)(millis() - reiniciarEn) > 0) {
    mensaje("Cambiando de red...");
    delay(200);
    ESP.restart();
  }

#ifdef EQUIPO_M5STICK
  M5.update();
  if (M5.BtnA.wasClicked()) despertarPantalla();          // un toque: solo enciende la pantalla
  if (M5.BtnA.wasHold()) {                                // 1 s apretado: iniciar o detener
    despertarPantalla();
    if (nSuscriptores() > 0) {
      // le pide al PC que inicie o detenga el registro completo; el aviso se repite en cada faro
      botonPedidos++;
      aviso = grabando ? "Pidiendo al PC detener..." : "Pidiendo al PC iniciar...";
      avisoOk = true;
      avisoHora = millis();
      enviarFaro();
      ultimoFaro = millis();
    } else {                                              // sin PC: respaldo local, como antes
      if (grabando) { detenerGrabacion(); pitar("ok"); }
      else { iniciarGrabacion("boton_" + String(millis() / 1000)); pitar("inicio"); }
    }
  }
  if (bateria >= 0 && bateria < 15 && !pantallaEncendida) {
    static uint32_t ultimoAviso = 0;                       // batería baja: la muestra un momento cada minuto
    if (millis() - ultimoAviso > 60000) { ultimoAviso = millis(); despertarPantalla(5000); }
  }
#endif
  tocarNotas();
  static uint32_t ultimaPantalla = 0;
  if (millis() - ultimaPantalla > 1000) { ultimaPantalla = millis(); mostrarPantalla(); apagarPantallaSiCorresponde(); }
  delay(1);
}
