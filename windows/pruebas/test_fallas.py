"""Pruebas de fallas: cierre del PC a mitad del registro, corte de WiFi al detener y reinicio del
equipo mientras graba. En los tres casos la sesión debe terminar sin muestras faltantes."""
import json
import time
import urllib.error
import urllib.request

import numpy as np
import pandas as pd

from imu_marcha_pc import registro as RG
from imu_marcha_pc.registro import Receptor, Registro
from imu_marcha_pc.simulador import SimuladorEquipo


def preparar(tmp_path, perdida=0.05):
    sim = SimuladorEquipo(frecuencia=1.9, perdida=perdida, carpeta=tmp_path / "equipo").iniciar()
    rx = Receptor(); rx.start()
    for _ in range(50):
        time.sleep(0.1)
        if rx.lista() and rx.lista()[0].control is not None:
            break
    return sim, rx


def revisar_csv(carpeta, etiqueta="Simulador", reinicios=0):
    meta = json.loads((carpeta / "sesion.json").read_text(encoding="utf-8"))
    e = next(x for x in meta["equipos"] if x["etiqueta"] == etiqueta)
    assert e["faltantes_final"] == 0, e
    assert e["reinicios"] == reinicios, e
    df = pd.read_csv(carpeta / RG.archivo_imu(carpeta.name, etiqueta))
    dt = np.diff(df["t_s"])
    assert dt.max() < 0.0105 and dt.min() > 0.0095, (dt.min(), dt.max())
    return meta, e, df


def test_cierre_del_pc(tmp_path):
    sim, rx = preparar(tmp_path)
    try:
        reg = Registro(rx.lista(), tmp_path / "d", "P01", "normal", 1)
        reg.iniciar()
        time.sleep(6)
        # el PC "se cae": se pierde el objeto Registro sin detener; el equipo sigue grabando
        rx.activo = False
        for eq in reg.equipos:
            eq.grabando = False
            eq.diario.close()
        time.sleep(3)
        pendientes = RG.sesiones_sin_terminar(tmp_path / "d")
        assert len(pendientes) == 1
        meta = RG.recuperar_sesion(pendientes[0].parent)
    finally:
        sim.detener()
    assert meta["recuperada"] and not meta["pendientes"]
    _, e, df = revisar_csv(reg.carpeta)
    assert e["duracion_s"] > 8                     # incluye lo grabado después de la caída del PC
    assert not (reg.carpeta / "en_curso.json").exists()


def test_corte_de_wifi_al_detener(tmp_path):
    sim, rx = preparar(tmp_path)
    try:
        reg = Registro(rx.lista(), tmp_path / "d", "P01", "rapida", 1)
        reg.iniciar()
        time.sleep(5)
        sim.cortar_red(6)                          # se corta el WiFi justo antes de detener
        time.sleep(1)
        meta = reg.detener()
        assert meta["pendientes"] == ["Simulador"]
        assert RG.leer_pendientes(tmp_path / "d")
        # vuelve la red: el procesador de pendientes cierra el registro y baja el respaldo
        for _ in range(40):
            time.sleep(0.5)
            msgs = RG.procesar_pendientes(tmp_path / "d", rx.lista())
            if not RG.leer_pendientes(tmp_path / "d"):
                break
    finally:
        rx.activo = False
        sim.detener()
    assert not RG.leer_pendientes(tmp_path / "d"), msgs
    meta, e, _ = revisar_csv(reg.carpeta)
    assert e["con_respaldo"] and not meta["pendientes"]


def test_reinicio_del_equipo(tmp_path):
    sim, rx = preparar(tmp_path)
    try:
        reg = Registro(rx.lista(), tmp_path / "d", "P01", "lenta", 1)
        reg.iniciar()
        time.sleep(7)
        sim.reiniciar()                             # el equipo se reinicia mientras graba
        time.sleep(2)
        # el archivo que se está escribiendo (_cont1) no se puede leer ni borrar mientras graba
        for ruta in ("/archivo", "/borrar"):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{sim.puerto_control}{ruta}?n={sim.sesion}_cont1.bin", timeout=3)
                codigo = 200
            except urllib.error.HTTPError as err:
                codigo = err.code
            assert codigo == 409, (ruta, codigo)
        time.sleep(4)
        meta = reg.detener()
    finally:
        rx.activo = False
        sim.detener()
    _, e, df = revisar_csv(reg.carpeta, reinicios=1)
    assert e["tramos_respaldo"] == 2
    assert (reg.carpeta / "respaldo_Simulador_cont1.bin").exists()
    assert set(df.columns) == {"t_s", "ax_g", "ay_g", "az_g", "gx_dps", "gy_dps", "gz_dps"}
    ok, problemas = RG.veredicto(meta)              # el plan pide repetir la pasada si la IMU se reinicia
    assert not ok and any("reinició" in p for p in problemas), problemas


def test_celular_en_modo_remoto_y_descartar(tmp_path):
    """Un equipo en espera avisa a la red; el PC lo enciende solo, graba y luego descarta la sesión."""
    sim = SimuladorEquipo(frecuencia=1.9, perdida=0.0, carpeta=tmp_path / "eq", remoto=True).iniciar()
    rx = Receptor(); rx.start()
    try:
        for _ in range(80):
            time.sleep(0.1)
            if rx.lista() and rx.lista()[0].activo():
                break
        eq = rx.lista()[0]
        assert eq.activo() and eq.encendido_por_pc and sim.emitiendo
        reg = Registro([eq], tmp_path / "d", "P03", "normal", 1)
        reg.iniciar(); time.sleep(3)
        destino = reg.descartar()
        assert destino is not None and destino.parent.name == "_descartadas"
        assert not reg.carpeta.exists() and not sim.grabando
        assert not list((tmp_path / "eq").glob("P03_normal_1*.bin"))       # memoria del equipo liberada
        rx.apagar_encendidos()
        time.sleep(0.5)
        assert not sim.emitiendo
    finally:
        rx.activo = False
        sim.detener()


def test_detener_para_la_imu_antes_de_descargar(tmp_path, monkeypatch):
    """Al detener, la IMU deja de grabar de inmediato, antes de las descargas (videos y respaldos)."""
    sim, rx = preparar(tmp_path)
    estado_al_descargar = []
    original = RG.finalizar

    def finalizar_espia(*a, **k):
        estado_al_descargar.append(sim.grabando)       # cómo está la IMU cuando empiezan las descargas
        return original(*a, **k)
    monkeypatch.setattr(RG, "finalizar", finalizar_espia)
    try:
        reg = Registro(rx.lista(), tmp_path / "d", "P01", "normal", 1)
        reg.iniciar()
        time.sleep(3)
        reg.detener()
    finally:
        rx.activo = False
        sim.detener()
    assert estado_al_descargar == [False]
