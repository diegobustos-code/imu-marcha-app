"""Cámara USB del PC: aparece en la tabla como una cámara más, graba con el nombre de la sesión, el video queda
junto al de la IMU con la hora del PC del primer cuadro, y la memoria temporal se libera. Se usa un archivo de
video en vez de una cámara real (en GitHub no hay webcam)."""
import json
import time

import cv2
import numpy as np

from imu_marcha_pc.camara_usb import CamaraUSB
from imu_marcha_pc.registro import Receptor, Registro
from imu_marcha_pc.simulador import SimuladorEquipo


def esperar(cond, segundos=10):
    limite = time.time() + segundos
    while time.time() < limite:
        if cond():
            return True
        time.sleep(0.1)
    return False


def video_de_prueba(ruta, segundos=2, fps=30):
    w = cv2.VideoWriter(str(ruta), cv2.VideoWriter_fourcc(*"mp4v"), fps, (320, 240))
    for k in range(int(segundos * fps)):
        img = np.full((240, 320, 3), (k * 4) % 255, np.uint8)
        cv2.circle(img, (160, 120 + int(30 * np.sin(k / 5))), 20, (0, 0, 255), -1)
        w.write(img)
    w.release()
    return ruta


def test_camara_usb_graba_con_la_imu(tmp_path):
    fuente = video_de_prueba(tmp_path / "fuente.mp4")
    imu = SimuladorEquipo(frecuencia=1.9, carpeta=tmp_path / "imu").iniciar()
    cam = CamaraUSB(str(fuente), posicion="lateral", ip="127.0.0.29", carpeta=tmp_path / "usb").iniciar()
    rx = Receptor(); rx.start()
    try:
        assert esperar(lambda: any(e.es_camara for e in rx.lista()) and
                       any(not e.es_camara and e.control for e in rx.lista()))
        camara = next(e for e in rx.lista() if e.es_camara)
        assert camara.listo()[0], camara.listo()
        assert (camara.faro or {}).get("posicion") == "lateral"
        reg = Registro([e for e in rx.lista() if e.disponible()], tmp_path / "d", "P01", "normal", 1)
        reg.iniciar()
        assert cam.grabando and cam.sesion == reg.sesion
        time.sleep(3)
        meta = reg.detener()
    finally:
        rx.activo = False
        imu.detener(); cam.detener()
    assert not cam.grabando
    assert len(meta["videos"]) == 1 and not meta["pendientes"], meta
    v = meta["videos"][0]
    assert v["con_video"] and v["archivo"].startswith("P01_normal_1_video_")
    assert v["posicion"] == "lateral" and v["camara"] == "usb"
    assert abs(v["reloj_celular_menos_pc_ms"]) < 50                 # mismo PC: el mismo reloj
    assert 20 <= v["fps_real"] <= 40 and v["cuadros"] > 50
    info = json.loads((reg.carpeta / v["archivo"].replace(".mp4", ".json")).read_text(encoding="utf-8"))
    assert len(info["t_cuadros_ms"]) == info["cuadros"]
    cap = cv2.VideoCapture(str(reg.carpeta / v["archivo"]))
    assert cap.isOpened() and int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) == info["cuadros"]
    cap.release()
    assert not list((tmp_path / "usb").glob("*.mp4"))               # memoria temporal liberada


def test_vista_previa_y_no_mientras_graba(tmp_path):
    fuente = video_de_prueba(tmp_path / "fuente.mp4")
    cam = CamaraUSB(str(fuente), ip="127.0.0.28", carpeta=tmp_path / "usb").iniciar()
    try:
        jpg = cam.vista(2)
        assert jpg and jpg[:2] == b"\xff\xd8"                        # un JPEG
        img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
        assert img.shape[1] <= 640
        cam.iniciar_grabacion("P09_normal_1")
        assert cam.grabando and cam.vista(0.5) is None               # grabando: no se pide imagen
        cam.detener_grabacion()
        assert cam.vista(2)
    finally:
        cam.detener()
