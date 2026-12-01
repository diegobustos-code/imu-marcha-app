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
//      mientras no graba.
//
// Arduino IDE: paquete "esp32" de Espressif; para los Stick, además la biblioteca M5Unified.
// Esquema de particiones: elegir uno con espacio para archivos (por ejemplo "8M with spiffs").

#define EQUIPO_M5STICK
// #define EQUIPO_MPU6050

#include <WiFi.h>
#include <WiFiUdp.h>
#include <WebServer.h>
#include <LittleFS.h>
#include <Preferences.h>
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
const char*    VERSION       = "2.0";
const uint32_t CPU_MHZ       = 80;               // 80 MHz basta para 100 Hz + WiFi y gasta menos que 240
const uint8_t  BRILLO        = 60;               // 0 a 255
const uint32_t PANTALLA_MS   = 20000;            // la pantalla se apaga sola después de esto
const uint32_t SUSCRIPCION_MS = 15000;           // una suscripción vence si no se renueva
const int      MAX_SUSCRIPTORES = 4;

// ---------------------------------------------------------------- formato (igual que el informe)
struct __attribute__((packed)) Muestra { uint32_t t_us; int16_t ax, ay, az, gx, gy, gz; };
struct __attribute__((packed)) Paquete { uint32_t secuencia; Muestra m[POR_PAQUETE]; };

WiFiUDP udp;
WebServer servidor(PUERTO_CONTROL);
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
volatile uint32_t descartados = 0;    // paquetes que no cupieron en la cola
String   sesion = "";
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
void ajustarReposoWifi();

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
  sesion = limpiar(nombre);
  if (sesion.length() == 0) sesion = "sesion_" + String(millis() / 1000);
  // restos de una sesión anterior con el mismo nombre no deben mezclarse con esta
  for (int k = 1; k < 100; k++) {
    String c = "/" + sesion + "_cont" + String(k) + ".bin";
    if (!LittleFS.exists(c)) break;
    LittleFS.remove(c);
  }
  archivo = LittleFS.open("/" + sesion + ".bin", FILE_WRITE);
  bytesGrabados = 0;
  inicioGrabacion = millis();
  ultimoFlush = millis();
  retomado = false;
  memoriaLlena = false;
  grabando = (bool)archivo;
  if (grabando) marcarGrabando(true);
  ajustarReposoWifi();
  despertarPantalla(5000);
}

void detenerGrabacion() {
  if (!grabando) return;
  grabando = false;
  archivo.flush();
  archivo.close();
  marcarGrabando(false);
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
  archivo = LittleFS.open("/" + sesion + "_cont" + String(k) + ".bin", FILE_WRITE);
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
    if (grabando && n == sesion + ".bin") { responder(409, "{\"error\":\"grabando\"}"); return; }
    File f = LittleFS.open("/" + n, FILE_READ);
    if (!f) { responder(404, "{\"error\":\"no existe\"}"); return; }
    servidor.streamFile(f, "application/octet-stream");
    f.close();
  });
  servidor.on("/borrar", [] {
    String n = servidor.arg("n");
    if (grabando && n == sesion + ".bin") { responder(409, "{\"error\":\"grabando\"}"); return; }
    bool ok = LittleFS.remove("/" + n);
    responder(ok ? 200 : 404, ok ? "{\"ok\":true}" : "{\"error\":\"no existe\"}");
  });
  servidor.onNotFound([] { responder(404, "{\"error\":\"ruta desconocida\"}"); });
  servidor.begin();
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
             ",\"suscripcion\":true,\"version\":\"" + String(VERSION) + "\"}";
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
  d.startWrite();
  d.fillScreen(grabando ? TFT_RED : TFT_BLACK);
  d.setTextColor(TFT_WHITE);
  d.setCursor(4, 4);
  d.setTextSize(2);
  d.println(grabando ? (retomado ? "GRABANDO*" : "GRABANDO") : (memoriaLlena ? "MEMORIA LLENA" : "LISTO"));
  d.setTextSize(1);
  d.println();
  if (grabando) {
    d.printf("%s\n%.0f s  %u kB\n", sesion.c_str(), (millis() - inicioGrabacion) / 1000.0, bytesGrabados / 1024);
  }
  if (WiFi.getMode() == WIFI_STA) d.printf("Router: %s (%d dBm)\n", WiFi.SSID().c_str(), (int)WiFi.RSSI());
  else d.printf("Directo: red %s\n", RED_WIFI);
  d.printf("IP: %s\n", miIP().toString().c_str());
  int ns = nSuscriptores();
  if (ns > 0) d.printf("Envio directo a %d equipo(s)\n", ns);
  else d.println("Sin PC: difusion");
  d.printf("Bateria: %d %%\n", (int)bateria);
  size_t libre = LittleFS.totalBytes() - LittleFS.usedBytes();
  d.printf("Memoria libre: %u kB (~%u min)\n", (unsigned)(libre / 1024), (unsigned)(libre / 1640 / 60));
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
  nombreEquipo = (M5.getBoard() == m5::board_t::board_M5StickCPlus2) ? "M5StickC Plus2" : "M5StickS3";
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
  setCpuFrequencyMhz(CPU_MHZ);       // antes del WiFi; 80 MHz es el mínimo con el que el WiFi funciona
  iniciarRed();
  ajustarReposoWifi();
  despertarPantalla();
  udp.begin(PUERTO_DATOS);
  configurarServidor();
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
  if (millis() - ultimoFaro > 1000) { ultimoFaro = millis(); enviarFaro(); }
  if (reiniciarPronto && (int32_t)(millis() - reiniciarEn) > 0) {
    mensaje("Cambiando de red...");
    delay(200);
    ESP.restart();
  }

#ifdef EQUIPO_M5STICK
  M5.update();
  if (M5.BtnA.wasPressed()) {
    if (!pantallaEncendida) despertarPantalla();          // con la pantalla apagada, solo la enciende
    else {                                                // respaldo manual con el botón
      if (grabando) detenerGrabacion();
      else iniciarGrabacion("boton_" + String(millis() / 1000));
    }
  }
  if (bateria >= 0 && bateria < 15 && !pantallaEncendida) {
    static uint32_t ultimoAviso = 0;                       // batería baja: la muestra un momento cada minuto
    if (millis() - ultimoAviso > 60000) { ultimoAviso = millis(); despertarPantalla(5000); }
  }
#endif
  static uint32_t ultimaPantalla = 0;
  if (millis() - ultimaPantalla > 1000) { ultimaPantalla = millis(); mostrarPantalla(); apagarPantallaSiCorresponde(); }
  delay(1);
}
