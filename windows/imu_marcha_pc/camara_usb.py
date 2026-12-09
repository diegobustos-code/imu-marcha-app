"""Cámara USB (o la integrada del notebook) como un equipo más del registro.

Para el resto de la app se ve igual que un celular con la pantalla «Cámara» abierta: avisa a la red con un
paquete IMUM de rol «camara» y responde a las mismas rutas /camara/... en una dirección de loopback propia
(127.0.0.20 + índice). Así el registro, la sincronía, la descarga, la verificación y el borrado son los mismos
que con el celular, y nada de eso cambió.

La captura corre en un proceso aparte, para no quitarle tiempo a la recepción de la IMU. La cámara queda
abierta mientras está activa (la exposición se ajusta antes de grabar) y solo escribe el video entre /inicio y
/fin. Cada cuadro guarda la hora del PC en que llegó: el video comparte reloj con la IMU, sin depender del WiFi.
"""
import json
import multiprocessing as mp
import queue
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

from .simulador import SimuladorCamara

CALIDADES = {                      # nombre → (ancho, alto, cuadros por segundo pedidos)
    "720p, 30 cps": (1280, 720, 30),
    "1080p, 30 cps": (1920, 1080, 30),
    "720p, 60 cps": (1280, 720, 60),
}
CALIDAD_DEFECTO = "720p, 30 cps"
POSICIONES = ["frontal", "lateral", "otra"]
ESPERA_CIERRE_S = 15


def _backend():
    import cv2
    return cv2.CAP_DSHOW if sys.platform.startswith("win") else cv2.CAP_ANY


def abrir(fuente, ancho=None, alto=None, fps=None):
    """Abre una cámara por su índice (0, 1, …) o un archivo de video (solo para las pruebas)."""
    import cv2
    if isinstance(fuente, int):
        cap = cv2.VideoCapture(fuente, _backend())
        if sys.platform.startswith("win"):
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))   # sin esto muchas webcams no dan 30 cps
        if ancho:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, ancho)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, alto)
        if fps:
            cap.set(cv2.CAP_PROP_FPS, fps)
    else:
        cap = cv2.VideoCapture(str(fuente))
    return cap


def listar_camaras(maximo=5, ocupadas=()):
    """Índices de las cámaras que se pueden abrir y entregan un cuadro. Tarda ~1 s por índice en Windows."""
    import cv2
    encontradas = []
    for i in range(maximo):
        if i in ocupadas:
            continue
        cap = abrir(i)
        try:
            if cap is not None and cap.isOpened():
                ok, _ = cap.read()
                if ok:
                    encontradas.append({"indice": i, "ancho": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
                                        "alto": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))})
        finally:
            cap.release()
    return encontradas


def _proceso_captura(fuente, ancho, alto, fps, ordenes, respuestas, vistas=None):
    """Proceso aparte: lee cuadros todo el tiempo y los escribe solo mientras hay una grabación abierta."""
    import cv2
    cap = abrir(fuente, ancho, alto, fps)
    if not cap.isOpened():
        respuestas.put(("error", "no se pudo abrir la cámara (¿la está usando otro programa?)"))
        return
    ok, cuadro = cap.read()
    if not ok:
        respuestas.put(("error", "la cámara se abrió pero no entrega imagen"))
        cap.release()
        return
    alto_r, ancho_r = cuadro.shape[:2]
    es_archivo = not isinstance(fuente, int)
    respuestas.put(("lista", {"ancho": ancho_r, "alto": alto_r, "fps": cap.get(cv2.CAP_PROP_FPS) or fps}))
    escritor, tiempos, siguiente = None, [], time.time()
    while True:
        try:
            orden = ordenes.get_nowait()
        except queue.Empty:
            orden = None
        if orden is not None:
            if orden[0] == "salir":
                break
            if orden[0] == "grabar" and escritor is None:
                escritor = cv2.VideoWriter(orden[1], cv2.VideoWriter_fourcc(*"mp4v"), float(fps), (ancho_r, alto_r))
                tiempos = []
                if not escritor.isOpened():
                    escritor = None
                    respuestas.put(("error", "no se pudo crear el archivo de video"))
                else:
                    respuestas.put(("grabando", None))
            elif orden[0] == "vista" and vistas is not None and escritor is None and cuadro is not None:
                # imagen chica para ubicar la cámara; mientras graba no se pide (no le quita tiempo al video)
                h0, w0 = cuadro.shape[:2]
                esc = min(1.0, 640 / w0)
                chico = cv2.resize(cuadro, (int(w0 * esc), int(h0 * esc))) if esc < 1 else cuadro
                ok_j, jpg = cv2.imencode(".jpg", chico, [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ok_j:
                    try:
                        vistas.put_nowait(jpg.tobytes())
                    except queue.Full:
                        pass
            elif orden[0] == "parar":
                if escritor is not None:
                    escritor.release()
                    escritor = None
                respuestas.put(("grabado", tiempos))
        if es_archivo:                               # un archivo se lee al ritmo real, en bucle
            siguiente += 1.0 / fps
            time.sleep(max(0.0, siguiente - time.time()))
        ok, cuadro = cap.read()
        t = time.time()
        if not ok:
            if es_archivo:
                cap.release()
                cap = abrir(fuente)
            else:
                time.sleep(0.01)
            continue
        if escritor is not None:
            escritor.write(cuadro)
            tiempos.append(t)
    if escritor is not None:
        escritor.release()
    cap.release()


class CamaraUSB(SimuladorCamara):
    """Una cámara conectada al PC, presentada como un «celular cámara» en 127.0.0.(20 + índice)."""

    def __init__(self, fuente, posicion="frontal", calidad=CALIDAD_DEFECTO, nombre=None, ip=None, carpeta=None):
        idx = fuente if isinstance(fuente, int) else 9
        super().__init__(ip=ip or f"127.0.0.{20 + idx}",
                         carpeta=carpeta or tempfile.mkdtemp(prefix="cam_usb_"),
                         nombre=nombre or f"Cámara USB {idx} del PC")
        self.fuente = fuente
        self.posicion = posicion if posicion in POSICIONES else "frontal"
        self.calidad = calidad if calidad in CALIDADES else CALIDAD_DEFECTO
        self.ancho, self.alto, self.fps = CALIDADES[self.calidad]
        self.lista = False
        self.error = ""
        self.resolucion = ""
        self.cerrando = False
        self.proceso = None
        self.ordenes = None
        self.respuestas = None
        self.vistas = None
        self.lente = "usb"

    # ---- proceso de captura
    def _esperar(self, tipos, segundos):
        limite = time.time() + segundos
        while time.time() < limite:
            try:
                tipo, dato = self.respuestas.get(timeout=0.2)
            except queue.Empty:
                if self.proceso is not None and not self.proceso.is_alive():
                    return "error", "el proceso de la cámara se cerró"
                continue
            if tipo in tipos or tipo == "error":
                return tipo, dato
        return None, None

    def iniciar(self):
        ctx = mp.get_context("spawn")
        self.ordenes, self.respuestas, self.vistas = ctx.Queue(), ctx.Queue(), ctx.Queue(maxsize=2)
        self.proceso = ctx.Process(target=_proceso_captura, daemon=True,
                                   args=(self.fuente, self.ancho, self.alto, self.fps, self.ordenes, self.respuestas,
                                         self.vistas))
        self.proceso.start()
        tipo, dato = self._esperar({"lista"}, 25)
        if tipo != "lista":
            self.error = dato or "la cámara no respondió"
            self.detener()
            raise RuntimeError(self.error)
        self.resolucion = f"{dato['ancho']}x{dato['alto']}"
        self.lista = True
        return super().iniciar()

    def detener(self):
        try:
            if self.grabando:
                self.detener_grabacion()
            if self.ordenes is not None:
                self.ordenes.put(("salir",))
            if self.proceso is not None:
                self.proceso.join(3)
                if self.proceso.is_alive():
                    self.proceso.terminate()
        finally:
            self.lista = False
            super().detener()

    def vista(self, espera_s=1.0):
        """Último cuadro como JPEG (máx. 640 px de ancho) para ubicar la cámara. None si está grabando."""
        if self.grabando or not self.lista or self.vistas is None:
            return None
        try:
            while True:                                    # descarta imágenes viejas
                self.vistas.get_nowait()
        except queue.Empty:
            pass
        self.ordenes.put(("vista",))
        try:
            return self.vistas.get(timeout=espera_s)
        except queue.Empty:
            return None

    # ---- lo mismo que responde el celular
    def estado(self):
        libre = shutil.disk_usage(self.carpeta).free // 1_000_000
        return {"equipo": self.nombre, "rol": "camara", "lista": self.lista and not self.error,
                "grabando": self.grabando, "cerrando": self.cerrando, "sesion": self.sesion,
                "libre_mb": int(libre), "bateria": -1, "fps_pedido": self.fps, "fps_usado": self.fps,
                "resolucion": self.resolucion, "camara": "usb", "posicion": self.posicion,
                "error": self.error or None}

    def iniciar_grabacion(self, sesion):
        with self.lock:
            if self.grabando or not self.lista:
                return
            self.sesion = "".join(c for c in sesion if c.isalnum() or c in "_-")[:40] or "sesion"
            self.ordenes.put(("grabar", str(self.carpeta / f"{self.sesion}.mp4")))
            tipo, dato = self._esperar({"grabando"}, 5)
            if tipo != "grabando":
                self.error = dato or "la cámara no empezó a grabar"
                return
            self.error = ""
            self.inicio_ms = self.ahora_ms()
            self.grabando = True

    def detener_grabacion(self):
        with self.lock:
            if not self.grabando:
                return
            self.grabando = False
            self.cerrando = True
            try:
                self.ordenes.put(("parar",))
                tipo, tiempos = self._esperar({"grabado"}, ESPERA_CIERRE_S)
                tiempos = tiempos if tipo == "grabado" and tiempos else []
                n = len(tiempos)
                inicio_ms = tiempos[0] * 1000 if n else self.inicio_ms      # hora del PC del primer cuadro
                fin_ms = tiempos[-1] * 1000 if n else self.ahora_ms()
                dur = (fin_ms - inicio_ms) / 1000
                fps_real = (n - 1) / dur if n > 1 and dur > 0 else None
                datos = {"sesion": self.sesion, "archivo": f"{self.sesion}.mp4", "equipo": self.nombre,
                         "inicio_ms": inicio_ms, "fin_ms": fin_ms, "duracion_s": round(dur, 3), "cuadros": n,
                         "fps_pedido": self.fps, "fps_real": round(fps_real, 3) if fps_real else None,
                         "resolucion": self.resolucion, "camara": "usb", "orientacion": "horizontal",
                         "posicion": self.posicion,
                         # hora de cada cuadro (ms desde el primero): sirve si la cámara bajó los cps por poca luz
                         "t_cuadros_ms": [round((t - tiempos[0]) * 1000, 1) for t in tiempos]}
                if tipo != "grabado":
                    datos["error"] = "la cámara no confirmó el cierre del video"
                (self.carpeta / f"{self.sesion}.json").write_text(json.dumps(datos), encoding="utf-8")
            finally:
                self.cerrando = False

    def faro(self):
        import socket
        from . import protocolo as P
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.bind((self.ip, 0))
            while self.activo:
                info = {"equipo": self.nombre, "rol": "camara", "modo": "camara", "control": P.PUERTO_CONTROL,
                        "grabando": self.grabando, "lista": self.lista and not self.error,
                        "posicion": self.posicion, "version": "usb-1"}
                try:
                    s.sendto(b"IMUM" + json.dumps(info).encode(), ("127.0.0.1", P.PUERTO_DATOS))
                except OSError:
                    pass
                time.sleep(0.5)
        finally:
            s.close()


class GestorCamarasUSB:
    """Las cámaras USB activas, con lo elegido guardado entre sesiones de la app."""

    def __init__(self):
        self.activas = {}          # índice → CamaraUSB
        self.lock = threading.RLock()   # una activación a la vez (al abrir la app y desde la ventana)

    def activar(self, indice, posicion, calidad):
        with self.lock:
            cam = self.activas.get(indice)
            if cam is not None and cam.posicion == posicion and cam.calidad == calidad:
                return cam
            self.desactivar(indice)
            cam = CamaraUSB(indice, posicion=posicion, calidad=calidad).iniciar()
            self.activas[indice] = cam
            return cam

    def desactivar(self, indice):
        with self.lock:
            cam = self.activas.pop(indice, None)
            if cam is not None:
                cam.detener()

    def detener_todas(self):
        for i in list(self.activas):
            self.desactivar(i)
