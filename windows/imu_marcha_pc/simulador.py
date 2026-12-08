"""Simulador de un equipo completo (como el firmware del Stick): envía una marcha sintética por UDP,
responde al control HTTP en el puerto 8080 y guarda un respaldo .bin mientras graba.

Sirve para probar la app de Windows sin hardware. También se puede ejecutar solo:
    python -m imu_marcha_pc.simulador --frecuencia 1.9 --perdida 0.05
"""
import argparse
import json
import socket
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from . import protocolo as P


class SimuladorEquipo:
    def __init__(self, frecuencia=1.9, perdida=0.0, destino="127.0.0.1", saltos=True,
                 carpeta=None, puerto_control=P.PUERTO_CONTROL, remoto=False):
        self.frecuencia = frecuencia
        self.perdida = perdida
        self.destino = destino
        self.saltos = saltos
        self.carpeta = Path(carpeta or tempfile.mkdtemp(prefix="sim_imu_"))
        self.carpeta.mkdir(parents=True, exist_ok=True)
        self.puerto_control = puerto_control
        self.activo = False
        self.grabando = False
        self.sesion = ""
        self.aviso = None              # último /aviso del PC (texto, ok)
        self.pitidos = []              # pitidos pedidos por el PC (firmware 2.4)
        self.boton = 0                 # veces que se mantuvo apretado el botón con un PC conectado
        self.archivo = None
        self.bytes = 0
        self.secuencia = 0
        self.inicio_grab = 0.0
        self.lock = threading.Lock()
        self.rng = np.random.default_rng(42)
        self.servidor = None
        self.sin_red_hasta = 0.0       # simula un corte del WiFi
        self.remoto = remoto           # como el celular en modo remoto: espera a que el PC lo encienda
        self.emitiendo = not remoto
        self.retomado = False
        self.suscriptores = {}         # ip -> hora de la última renovación (firmware 2.0)
        self.red_guardada = ""

    # ---------------------------------------------------------------- señal
    def muestra(self, k):
        t = k / P.FS
        ph = 2 * np.pi * self.frecuencia * t
        ax = 1.0 + 0.25 * np.sin(ph) + 0.08 * np.sin(ph / 2) + 0.03 * self.rng.standard_normal()
        if self.saltos and 3.0 <= t < 6.0:
            # tres saltos pequeños al inicio, como marca de sincronización
            fase = (t - 3.0) % 1.0
            ax = 1.0 + (1.8 if fase < 0.05 else (-0.9 if 0.2 < fase < 0.45 else 0.0))
        ay = 0.10 * np.sin(ph / 2) + 0.02 * self.rng.standard_normal()
        az = 0.15 * np.sin(ph + 1.0) + 0.02 * self.rng.standard_normal()
        g = (20 * np.sin(ph / 2), 10 * np.sin(ph), 5 * np.sin(ph / 2 + 0.5))
        return [int(t * 1e6) & 0xFFFFFFFF,
                *(int(round(v * P.ESC_ACC)) for v in (ax, ay, az)),
                *(int(round(v * P.ESC_GIRO)) for v in g)]

    def bucle(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        k = 0
        t0 = time.perf_counter()
        while self.activo:
            lote = [self.muestra(k + i) for i in range(P.POR_PAQUETE)]
            datos = P.codificar(self.secuencia, lote)
            self.secuencia += 1
            k += P.POR_PAQUETE
            with self.lock:
                if self.grabando:
                    self.archivo.write(datos)
                    self.archivo.flush()
                    self.bytes += len(datos)
            if k % P.FS == 0 and time.time() >= self.sin_red_hasta and (self.remoto or self.boton):
                # como el firmware 2.2: aviso cada segundo con el contador del botón
                aviso = {"equipo": "Simulador", "modo": "emitiendo" if self.emitiendo else "espera", "control": 8080,
                         "rol": "imu", "boton": self.boton}
                try:
                    s.sendto(b"IMUM" + json.dumps(aviso).encode(), (self.destino, P.PUERTO_DATOS))
                except OSError:
                    pass
            if self.emitiendo and self.rng.random() >= self.perdida and time.time() >= self.sin_red_hasta:
                try:
                    s.sendto(datos, (self.destino, P.PUERTO_DATOS))
                except OSError:
                    pass
            espera = t0 + k / P.FS - time.perf_counter()
            if espera > 0:
                time.sleep(espera)
        s.close()

    # ---------------------------------------------------------------- control
    def estado(self):
        ahora = time.time()
        n_sus = sum(1 for t in self.suscriptores.values() if ahora - t < 15)
        return {"equipo": "Simulador", "version": "2.0", "mac": "00:00:00:00:00:00",
                "modo_red": "router" if self.red_guardada else "directo",
                "red": self.red_guardada or "IMU-Marcha", "red_guardada": self.red_guardada, "rssi": -50 if self.red_guardada else 0,
                "suscripcion": True, "suscriptores": n_sus,
                "grabando": self.grabando, "sesion": self.sesion, "retomado": self.retomado,
                "segundos": round(time.time() - self.inicio_grab, 1) if self.grabando else 0.0,
                "bytes": self.bytes, "secuencia": self.secuencia, "descartados": 0,
                "bateria": 100, "libre_kb": 100000, "fs_hz": 100}

    def iniciar_grabacion(self, sesion):
        with self.lock:
            if self.grabando:
                return
            self.sesion = "".join(c for c in sesion if c.isalnum() or c in "_-")[:40] or "sesion"
            for viejo in self.carpeta.glob(f"{self.sesion}_cont*.bin"):
                viejo.unlink()
            self.archivo = open(self.carpeta / f"{self.sesion}.bin", "wb")
            self.bytes = 0
            self.inicio_grab = time.time()
            self.grabando = True

    def detener_grabacion(self):
        with self.lock:
            if self.grabando:
                self.grabando = False
                self.archivo.close()

    def es_activo(self, nombre):
        """Como el firmware 2.3: el archivo que se está escribiendo (base o _contN) no se lee ni se borra."""
        with self.lock:
            return self.grabando and self.archivo is not None and Path(self.archivo.name).name == nombre

    # ---------------------------------------------------------------- fallas simuladas
    def apretar_boton(self):
        """Como mantener apretado 1 s el botón de la IMU con un PC conectado: pide iniciar o detener."""
        self.boton += 1

    def cortar_red(self, segundos):
        """Ni datos ni control durante unos segundos (el equipo sigue grabando su respaldo)."""
        self.sin_red_hasta = time.time() + segundos

    def reiniciar(self):
        """Como el firmware: la secuencia vuelve a 0 y, si estaba grabando, sigue en X_contN.bin."""
        with self.lock:
            self.secuencia = 0
            self.retomado = False
            if self.grabando:
                self.archivo.close()
                k = 1
                while (self.carpeta / f"{self.sesion}_cont{k}.bin").exists():
                    k += 1
                self.archivo = open(self.carpeta / f"{self.sesion}_cont{k}.bin", "wb")
                self.retomado = True

    def manejador(self):
        sim = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def enviar(self, codigo, cuerpo, tipo="application/json"):
                b = cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo).encode()
                self.send_response(codigo)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                if time.time() < sim.sin_red_hasta:
                    self.close_connection = True          # sin red: no responde
                    return
                u = urllib.parse.urlparse(self.path)
                q = dict(urllib.parse.parse_qsl(u.query))
                if u.path == "/estado":
                    self.enviar(200, sim.estado())
                elif u.path == "/suscribir":
                    sim.suscriptores[self.client_address[0]] = time.time()
                    self.enviar(200, sim.estado())
                elif u.path == "/desuscribir":
                    sim.suscriptores.pop(self.client_address[0], None)
                    self.enviar(200, sim.estado())
                elif u.path == "/red":
                    if "ssid" not in q and "ssid=" not in u.query:
                        self.enviar(200, sim.estado())
                    elif sim.grabando:
                        self.enviar(409, {"error": "grabando; primero /fin"})
                    else:
                        clave = q.get("clave", "")
                        if 0 < len(clave) < 8:
                            self.enviar(400, {"error": "clave de 8 a 63 caracteres (o vacía)"})
                        else:
                            sim.red_guardada = q.get("ssid", "")
                            self.enviar(200, {"ok": True, "reinicia": True,
                                              "modo_red": "router" if sim.red_guardada else "directo"})
                elif u.path == "/inicio":
                    sim.iniciar_grabacion(q.get("sesion", ""))
                    self.enviar(200, sim.estado())
                elif u.path == "/emisor/iniciar":
                    sim.emitiendo = True
                    self.enviar(200, sim.estado())
                elif u.path == "/emisor/detener":
                    sim.emitiendo = False
                    self.enviar(200, sim.estado())
                elif u.path == "/fin":
                    sim.detener_grabacion()
                    self.enviar(200, sim.estado())
                elif u.path == "/archivos":
                    self.enviar(200, [{"nombre": f.name, "bytes": f.stat().st_size} for f in sim.carpeta.glob("*.bin")])
                elif u.path == "/archivo":
                    f = sim.carpeta / Path(q.get("n", "")).name
                    if sim.es_activo(f.name):
                        self.enviar(409, {"error": "grabando"})
                    elif not f.is_file():
                        self.enviar(404, {"error": "no existe"})
                    else:
                        self.enviar(200, f.read_bytes(), "application/octet-stream")
                elif u.path == "/borrar":
                    f = sim.carpeta / Path(q.get("n", "")).name
                    if sim.es_activo(f.name):
                        self.enviar(409, {"error": "grabando"})
                        return
                    ok = f.is_file()
                    if ok:
                        f.unlink()
                    self.enviar(200 if ok else 404, {"ok": ok})
                elif u.path == "/aviso":                 # firmware 2.1: aviso del PC en la pantalla
                    sim.aviso = (q.get("txt", ""), q.get("ok", "1") != "0")
                    if q.get("pitido"):
                        sim.pitidos.append(q["pitido"])
                    self.enviar(200, {"ok": True})
                else:
                    self.enviar(404, {"error": "ruta desconocida"})
        return H

    def iniciar(self):
        self.activo = True
        self.servidor = ThreadingHTTPServer(("127.0.0.1", self.puerto_control), self.manejador())
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        threading.Thread(target=self.bucle, daemon=True).start()
        return self

    def detener(self):
        self.activo = False
        self.detener_grabacion()
        if self.servidor:
            self.servidor.shutdown()
            self.servidor.server_close()


class SimuladorCamara:
    """Simula un celular con la pantalla «Cámara» abierta: avisa a la red (paquete IMUM con rol «camara»),
    responde a las rutas /camara/... y «graba» un archivo .mp4 de relleno con su .json de datos.
    Usa otra dirección de loopback (127.0.0.2) para no chocar con el simulador de la IMU."""

    def __init__(self, ip="127.0.0.2", carpeta=None, nombre="Cámara frontal (simulada)", desfase_reloj_ms=0.0,
                 bytes_por_s=200_000):
        self.ip = ip
        self.carpeta = Path(carpeta or tempfile.mkdtemp(prefix="sim_cam_"))
        self.carpeta.mkdir(parents=True, exist_ok=True)
        self.nombre = nombre
        self.desfase = desfase_reloj_ms
        self.bytes_por_s = bytes_por_s
        self.activo = False
        self.grabando = False
        self.sesion = ""
        self.inicio_ms = None
        self.lente = "trasera"
        self.fps = 60
        self.lock = threading.Lock()
        self.servidor = None
        self.sin_red_hasta = 0.0

    def ahora_ms(self):
        return time.time() * 1000 + self.desfase

    def estado(self):
        return {"equipo": self.nombre, "rol": "camara", "lista": True, "grabando": self.grabando,
                "cerrando": False, "sesion": self.sesion, "libre_mb": 20000, "bateria": 80,
                "fps_pedido": self.fps, "fps_usado": 30 if self.lente == "delantera" else self.fps,
                "resolucion": "1080p", "camara": self.lente}

    def iniciar_grabacion(self, sesion):
        with self.lock:
            if self.grabando:
                return
            self.sesion = "".join(c for c in sesion if c.isalnum() or c in "_-")[:40] or "sesion"
            self.inicio_ms = self.ahora_ms()
            self.grabando = True

    def detener_grabacion(self):
        with self.lock:
            if not self.grabando:
                return
            self.grabando = False
            dur = (self.ahora_ms() - self.inicio_ms) / 1000
            datos = bytes((k * 7) % 256 for k in range(int(dur * self.bytes_por_s)))
            (self.carpeta / f"{self.sesion}.mp4").write_bytes(datos)
            (self.carpeta / f"{self.sesion}.json").write_text(json.dumps({
                "sesion": self.sesion, "archivo": f"{self.sesion}.mp4", "equipo": self.nombre,
                "inicio_ms": self.inicio_ms, "fin_ms": self.ahora_ms(), "duracion_s": round(dur, 3),
                "cuadros": int(dur * 60), "fps_pedido": 60, "fps_real": 60.0, "resolucion": "1920x1080",
                "camara": "trasera", "orientacion": "vertical", "posicion": "frontal"}), encoding="utf-8")

    def faro(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.bind((self.ip, 0))
            while self.activo:
                if time.time() >= self.sin_red_hasta:
                    info = {"equipo": self.nombre, "rol": "camara", "modo": "camara", "control": P.PUERTO_CONTROL,
                            "grabando": self.grabando, "lista": True, "version": "1.2"}
                    try:
                        s.sendto(b"IMUM" + json.dumps(info).encode(), ("127.0.0.1", P.PUERTO_DATOS))
                    except OSError:
                        pass
                time.sleep(0.5)
        finally:
            s.close()

    def manejador(self):
        sim = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def enviar(self, codigo, cuerpo, tipo="application/json"):
                b = cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo).encode()
                self.send_response(codigo)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                if time.time() < sim.sin_red_hasta:
                    self.close_connection = True
                    return
                u = urllib.parse.urlparse(self.path)
                q = dict(urllib.parse.parse_qsl(u.query))
                if u.path in ("/estado", "/camara/estado"):
                    self.enviar(200, sim.estado())
                elif u.path == "/camara/hora":
                    self.enviar(200, {"t_ms": sim.ahora_ms()})
                elif u.path == "/camara/inicio":
                    sim.iniciar_grabacion(q.get("sesion", ""))
                    self.enviar(200, sim.estado())
                elif u.path == "/camara/config":        # como la app: no se cambia mientras graba
                    if sim.grabando:
                        self.enviar(409, {"error": "está grabando; detén primero"})
                    else:
                        sim.lente = q.get("lente", sim.lente)
                        sim.fps = int(q.get("fps", sim.fps))
                        self.enviar(200, sim.estado())
                elif u.path == "/camara/fin":
                    sim.detener_grabacion()
                    self.enviar(200, sim.estado())
                elif u.path == "/camara/archivos":
                    self.enviar(200, [{"nombre": f.name, "bytes": f.stat().st_size}
                                      for f in sorted(sim.carpeta.iterdir()) if f.is_file()])
                elif u.path == "/camara/archivo":
                    f = sim.carpeta / Path(q.get("n", "")).name
                    if not f.is_file():
                        self.enviar(404, {"error": "no existe"})
                    elif f.suffix == ".json":
                        self.enviar(200, f.read_bytes())
                    else:
                        self.enviar(200, f.read_bytes(), "video/mp4")
                elif u.path == "/camara/borrar":
                    f = sim.carpeta / Path(q.get("n", "")).name
                    ok = f.is_file()
                    if ok:
                        f.unlink()
                    self.enviar(200 if ok else 404, {"ok": ok})
                else:
                    self.enviar(404, {"error": "ruta desconocida"})
        return H

    def iniciar(self):
        self.activo = True
        self.servidor = ThreadingHTTPServer((self.ip, P.PUERTO_CONTROL), self.manejador())
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        threading.Thread(target=self.faro, daemon=True).start()
        return self

    def detener(self):
        self.activo = False
        if self.servidor:
            self.servidor.shutdown()
            self.servidor.server_close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frecuencia", type=float, default=1.9)
    ap.add_argument("--perdida", type=float, default=0.0)
    ap.add_argument("--destino", default="127.0.0.1")
    a = ap.parse_args()
    sim = SimuladorEquipo(a.frecuencia, a.perdida, a.destino).iniciar()
    print(f"Simulador enviando a {a.destino}:{P.PUERTO_DATOS}, control en http://127.0.0.1:{P.PUERTO_CONTROL}. Ctrl+C para salir.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        sim.detener()


if __name__ == "__main__":
    main()
