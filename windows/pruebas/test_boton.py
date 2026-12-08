"""Botón de la IMU (firmware 2.2): mantenerlo apretado inicia y detiene el registro desde el PC, sin
ventanas. Se prueba con la interfaz sin pantalla y el simulador."""
import json
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets  # noqa: E402

from imu_marcha_pc.app import Ventana  # noqa: E402
from imu_marcha_pc.simulador import SimuladorEquipo  # noqa: E402


def test_boton_inicia_y_detiene(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = Ventana()
    reg = w.p_reg
    reg.ed_base.setText(str(tmp_path / "d"))
    reg.cb_tipo.setCurrentIndex(1)                       # prueba
    reg.cb_cond.setCurrentText("tug")                    # TUG: 3 m y parte sentado
    sim = SimuladorEquipo(frecuencia=1.9, carpeta=tmp_path / "imu").iniciar()

    def esperar(seg, cond):
        fin = time.time() + seg
        while time.time() < fin and not cond():
            app.processEvents()
            time.sleep(0.02)
        return cond()

    try:
        sim.apretar_boton()                              # el primer contador visto solo se anota
        assert esperar(25, lambda: any(e.listo()[0] for e in w.rx.lista()) and reg.botones)
        sim.apretar_boton()
        assert esperar(5, lambda: reg.registro is not None), "el botón no inició el registro"
        assert sim.grabando
        assert esperar(5, lambda: sim.pitidos == ["inicio"]), sim.pitidos   # pitido largo: a caminar
        assert sim.aviso[0].startswith("GRABANDO")
        esperar(4, lambda: False)
        sim.apretar_boton()
        assert esperar(30, lambda: reg.registro is None and not reg.lbl_ok.isHidden()), reg.log.toPlainText()
        assert "Todo OK" in reg.lbl_ok.text()
        assert esperar(5, lambda: sim.pitidos == ["inicio", "ok"]), sim.pitidos
        assert (tmp_path / "d" / "_pruebas").exists()
        meta = json.loads(next((tmp_path / "d" / "_pruebas").rglob("sesion.json")).read_text(encoding="utf-8"))
        assert meta["largo_m"] == 3.0 and meta["inicio_posicion"] == "sentado" and meta["condicion"] == "tug", meta
    finally:
        sim.detener()
        w.rx.activo = False
        w.close()
