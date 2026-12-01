"""Firmware 2.0: suscripción (envío directo al PC) y cambio de red, probados contra el simulador."""
import time
import urllib.error
import urllib.parse

from imu_marcha_pc.registro import Receptor, pedir
from imu_marcha_pc.simulador import SimuladorEquipo


def esperar_equipo(rx):
    for _ in range(40):
        time.sleep(0.1)
        if rx.lista() and rx.lista()[0].control is not None:
            return rx.lista()[0]
    raise AssertionError("el simulador no apareció")


def test_suscripcion_automatica(tmp_path):
    sim = SimuladorEquipo(carpeta=tmp_path).iniciar()
    rx = Receptor()
    rx.start()
    try:
        eq = esperar_equipo(rx)
        assert eq.suscribible                              # el PC se suscribió solo al identificarlo
        assert eq.estado["suscriptores"] == 1
        assert eq.red_texto() == "directo (red IMU-Marcha)"
        rx.apagar_encendidos()                             # al cerrar la app se desuscribe
        assert pedir("127.0.0.1", "/estado")["suscriptores"] == 0
    finally:
        rx.activo = False
        sim.detener()


def test_cambio_de_red(tmp_path):
    sim = SimuladorEquipo(carpeta=tmp_path).iniciar()
    try:
        q = urllib.parse.urlencode({"ssid": "Laboratorio", "clave": "corta"})
        try:
            pedir("127.0.0.1", "/red?" + q)
            raise AssertionError("debió rechazar una clave de menos de 8 caracteres")
        except urllib.error.HTTPError as e:
            assert e.code == 400
        q = urllib.parse.urlencode({"ssid": "Laboratorio", "clave": "clave1234"})
        r = pedir("127.0.0.1", "/red?" + q)
        assert r["ok"] and r["modo_red"] == "router"
        est = pedir("127.0.0.1", "/red")
        assert est["red_guardada"] == "Laboratorio"
        r = pedir("127.0.0.1", "/red?" + urllib.parse.urlencode({"ssid": "", "clave": ""}))
        assert r["modo_red"] == "directo"
    finally:
        sim.detener()
