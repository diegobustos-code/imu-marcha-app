"""Celular en modo cámara: aparece en la tabla, graba con el nombre de la sesión y el PC baja el video a la
misma carpeta que la IMU. Si el video no se puede bajar al detener, queda pendiente y se recupera después."""
import json
import time

from imu_marcha_pc import registro as RG
from imu_marcha_pc.registro import Receptor, Registro
from imu_marcha_pc.simulador import SimuladorCamara, SimuladorEquipo


def esperar(cond, segundos=8):
    limite = time.time() + segundos
    while time.time() < limite:
        if cond():
            return True
        time.sleep(0.1)
    return False


def test_camara_e_imu_en_la_misma_sesion(tmp_path):
    imu = SimuladorEquipo(frecuencia=1.9, carpeta=tmp_path / "imu").iniciar()
    cam = SimuladorCamara(carpeta=tmp_path / "cam", desfase_reloj_ms=1500).iniciar()
    rx = Receptor(); rx.start()
    try:
        assert esperar(lambda: any(e.es_camara for e in rx.lista()) and
                       any(not e.es_camara and e.control for e in rx.lista()))
        camara = next(e for e in rx.lista() if e.es_camara)
        assert camara.disponible() and not camara.en_espera()
        assert camara.listo()[0], camara.listo()
        eqs = [e for e in rx.lista() if e.disponible()]
        reg = Registro(eqs, tmp_path / "d", "P01", "normal", 1)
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
    assert v["con_video"] and v["archivo"].startswith("video_") and v["archivo"].endswith(".mp4")
    assert (reg.carpeta / v["archivo"]).stat().st_size == v["bytes"] > 0
    assert (reg.carpeta / v["archivo"].replace(".mp4", ".json")).exists()
    assert abs(v["reloj_celular_menos_pc_ms"] - 1500) < 100       # diferencia de relojes medida
    assert abs(v["inicio_pc"] - time.time()) < 60
    assert meta["equipos"] and meta["equipos"][0]["faltantes_final"] == 0
    guardado = json.loads((reg.carpeta / "sesion.json").read_text(encoding="utf-8"))
    assert guardado["videos"][0]["archivo"] == v["archivo"]


def test_video_pendiente_se_recupera(tmp_path):
    cam = SimuladorCamara(carpeta=tmp_path / "cam").iniciar()
    rx = Receptor(); rx.start()
    try:
        assert esperar(lambda: any(e.es_camara for e in rx.lista()))
        reg = Registro([e for e in rx.lista() if e.es_camara], tmp_path / "d", "P02", "lenta", 1)
        reg.iniciar()
        time.sleep(1.5)
        cam.detener_grabacion()            # el celular cerró el video...
        cam.sin_red_hasta = time.time() + 6  # ...pero se fue de la red justo al detener
        meta = reg.detener()
        assert meta["pendientes"] and not meta["videos"][0]["con_video"]
        assert RG.leer_pendientes(tmp_path / "d")
        time.sleep(6.5)
        assert esperar(lambda: rx.lista()[0].disponible())
        mensajes = RG.procesar_pendientes(tmp_path / "d", rx.lista())
    finally:
        rx.activo = False
        cam.detener()
    assert not RG.leer_pendientes(tmp_path / "d"), mensajes
    guardado = json.loads((reg.carpeta / "sesion.json").read_text(encoding="utf-8"))
    assert guardado["videos"][0]["con_video"] and not guardado["pendientes"]
    assert (reg.carpeta / guardado["videos"][0]["archivo"]).exists()


def test_descartar_borra_el_video_del_celular(tmp_path):
    cam = SimuladorCamara(carpeta=tmp_path / "cam").iniciar()
    rx = Receptor(); rx.start()
    try:
        assert esperar(lambda: any(e.es_camara for e in rx.lista()))
        reg = Registro([e for e in rx.lista() if e.es_camara], tmp_path / "d", "P03", "normal", 1)
        reg.iniciar()
        time.sleep(1)
        destino = reg.descartar()
    finally:
        rx.activo = False
        cam.detener()
    assert destino is not None and not list((tmp_path / "cam").glob("*.mp4"))
