"""Interfaz de IMU Marcha para Windows (PySide6 + pyqtgraph)."""
import json
import os
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
from pathlib import Path

import numpy as np
import pandas as pd
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from . import __version__
from . import analisis as A
from . import protocolo as P
from . import reloj as R
from . import estilo as E
from . import red as RED
from . import registro as RG
from . import camara_usb as CU
from .registro import Receptor, Registro, carpeta_sesion, nombre_sesion, pedir

CARPETA_POR_DEFECTO = r"F:\Practica_I\Etapa2_datos"
CONDICIONES = ["normal", "lenta", "rapida", "caminata_1min", "tug", "sppb_equilibrio", "tau", "sppb_marcha_4m", "5xsts", "prueba"]
AZUL = "#1F5FA8"
NARANJA = "#D65C28"
pg.setConfigOptions(antialias=True, background="w", foreground="#333")


def configuracion():
    return QtCore.QSettings("UNAB", "IMU Marcha")


def ruta_modelo():
    candidatos = []
    if getattr(sys, "_MEIPASS", None):
        candidatos.append(Path(sys._MEIPASS) / "pose_landmarker_full.task")
    candidatos += [Path(sys.argv[0]).resolve().parent / "pose_landmarker_full.task",
                   Path(__file__).resolve().parent.parent / "pose_landmarker_full.task"]
    guardado = configuracion().value("modelo", "")
    if guardado:
        candidatos.insert(0, Path(guardado))
    for c in candidatos:
        if c.is_file():
            return c
    return None


class Trabajo(QtCore.QThread):
    """Ejecuta una función larga fuera de la interfaz."""
    progreso = QtCore.Signal(int, int, str)
    listo = QtCore.Signal(object)
    fallo = QtCore.Signal(str)

    def __init__(self, funcion):
        super().__init__()
        self.funcion = funcion
        self.cancelado = False

    def run(self):
        try:
            self.listo.emit(self.funcion(self))
        except Exception:
            self.fallo.emit(traceback.format_exc(limit=3))


# ====================================================================== 1. Registro
class PestanaRegistro(QtWidgets.QWidget):
    def __init__(self, receptor: Receptor):
        super().__init__()
        self.rx = receptor
        self.registro = None
        self.deteniendo = False
        self.botones = {}             # último contador de botón visto por equipo
        self.ult_boton = 0.0
        self.inicio = 0.0
        self.simulador = None
        self.usb = CU.GestorCamarasUSB()   # cámaras USB del PC (se ven como un celular cámara más)
        self.trabajo = None
        cfg = configuracion()

        izq = QtWidgets.QVBoxLayout()
        # aviso cuando Windows no deja abrir el puerto
        self.aviso_red = QtWidgets.QFrame(); self.aviso_red.setObjectName("aviso")
        av = QtWidgets.QVBoxLayout(self.aviso_red)
        self.lbl_aviso_red = QtWidgets.QLabel(); self.lbl_aviso_red.setWordWrap(True)
        self.lbl_aviso_red.setStyleSheet("color:white;")
        av.addWidget(self.lbl_aviso_red)
        fila_av = QtWidgets.QHBoxLayout()
        b_diag = QtWidgets.QPushButton(E.icono("diagnostico", "white"), " Ver causa y solución")
        b_diag.setStyleSheet("color:white;"); b_diag.clicked.connect(self.diagnosticar_red)
        fila_av.addWidget(b_diag); fila_av.addStretch()
        av.addLayout(fila_av)
        self.aviso_red.hide()
        izq.addWidget(self.aviso_red)
        caja = QtWidgets.QGroupBox("Equipos conectados")
        v = QtWidgets.QVBoxLayout(caja)
        self.tabla = QtWidgets.QTableWidget(0, 6)
        self.tabla.setHorizontalHeaderLabels(["Usar", "Equipo", "Batería", "Sincronía", "Listo", "Estado"])
        self.tabla.setMinimumHeight(130)
        cab = self.tabla.horizontalHeader()
        for col, modo in enumerate([QtWidgets.QHeaderView.ResizeToContents, QtWidgets.QHeaderView.Stretch,
                                    QtWidgets.QHeaderView.ResizeToContents, QtWidgets.QHeaderView.ResizeToContents,
                                    QtWidgets.QHeaderView.Stretch, QtWidgets.QHeaderView.Stretch]):
            cab.setSectionResizeMode(col, modo)
        self.tabla.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.tabla.verticalHeader().setVisible(False)
        self.tabla.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.tabla.customContextMenuRequested.connect(self.menu_equipo)
        self.tabla.setToolTip("Clic derecho sobre una cámara para cambiar entre la trasera y la delantera, "
                              "los cuadros por segundo o la calidad")
        v.addWidget(self.tabla)
        fila = QtWidgets.QHBoxLayout()
        self.btn_sim = QtWidgets.QPushButton(E.icono("onda"), " Iniciar simulador (prueba sin equipo)")
        self.btn_sim.clicked.connect(self.alternar_simulador)
        fila.addWidget(self.btn_sim)
        self.btn_usb = QtWidgets.QPushButton(E.icono("camara"), " Cámaras USB…")
        self.btn_usb.setToolTip("Usar una cámara conectada al PC (USB o la del notebook) como una cámara más: graba "
                                "con la IMU, con el mismo reloj del PC y sin bajar el video por WiFi.")
        self.btn_usb.clicked.connect(lambda: VentanaCamarasUSB(self).exec())
        self.btn_red = QtWidgets.QPushButton(E.icono("diagnostico"), " Red de la IMU…")
        self.btn_red.setToolTip("Elegir si la IMU crea su propia red (directo) o se une a un router 2.4 GHz")
        self.btn_red.clicked.connect(self.dialogo_red)
        fila.addWidget(self.btn_red)
        self.btn_sensor = QtWidgets.QPushButton(E.icono("onda"), " Revisar sensor…")
        self.btn_sensor.setToolTip("Con la IMU quieta sobre la mesa: revisa que mida 1 g y que el giroscopio no tenga "
                                   "un desvío grande, con los últimos 10 s del equipo seleccionado.")
        self.btn_sensor.clicked.connect(self.revisar_sensor)
        fila.addWidget(self.btn_sensor)
        fila.addStretch()
        v.addLayout(fila)
        fila_usb = QtWidgets.QHBoxLayout()
        fila_usb.addWidget(self.btn_usb)
        fila_usb.addStretch()
        v.addLayout(fila_usb)
        self.chk_encender = QtWidgets.QCheckBox("Encender solos los celulares en modo remoto")
        self.chk_encender.setChecked(True)
        self.chk_encender.setToolTip("Si un celular con la app en «modo remoto» aparece en la red, el PC enciende su envío "
                                     "de datos sin que haya que tocar el teléfono.")
        self.chk_encender.toggled.connect(lambda v: setattr(self.rx, "encender_solos", v))
        v.addWidget(self.chk_encender)
        self.chk_boton = QtWidgets.QCheckBox("Iniciar y detener con el botón de la IMU (mantener apretado 1 s)")
        self.chk_boton.setChecked(cfg.value("boton", "true") in (True, "true"))
        self.chk_boton.setToolTip("Con firmware 2.2: mantener apretado 1 s el botón grande de la IMU inicia o detiene el "
                                  "registro completo (IMU y cámaras) con los datos de la sesión de esta pantalla. Si un "
                                  "equipo no está listo, no inicia y la IMU lo muestra en naranja.")
        self.chk_boton.toggled.connect(lambda v: configuracion().setValue("boton", "true" if v else "false"))
        v.addWidget(self.chk_boton)
        self.chk_pitidos = QtWidgets.QCheckBox("Pitar en la IMU al iniciar (señal para caminar) y al terminar")
        self.chk_pitidos.setChecked(cfg.value("pitidos", "true") in (True, "true"))
        self.chk_pitidos.setToolTip("Con firmware 2.4 en el M5StickS3 o el Plus2: un pitido largo cuando la IMU, el PC y "
                                    "las cámaras ya están grabando; dos cortos si al terminar quedó todo OK y tres graves "
                                    "si hay que revisar el PC. Útil para hacer las pruebas solo, con la IMU puesta.")
        self.chk_pitidos.toggled.connect(lambda v: configuracion().setValue("pitidos", "true" if v else "false"))
        v.addWidget(self.chk_pitidos)
        self.lbl_sinc = QtWidgets.QLabel("Esperando equipos… Conecta el PC a la red IMU-Marcha o inicia el simulador.")
        self.lbl_sinc.setWordWrap(True)
        v.addWidget(self.lbl_sinc)
        izq.addWidget(caja)

        datos = QtWidgets.QGroupBox("Sesión")
        f = QtWidgets.QFormLayout(datos)
        self.ed_base = QtWidgets.QLineEdit(cfg.value("carpeta", CARPETA_POR_DEFECTO))
        b = QtWidgets.QPushButton(E.icono("carpeta"), "")
        b.setToolTip("Cambiar la carpeta de datos")
        b.clicked.connect(self.elegir_carpeta)
        h = QtWidgets.QHBoxLayout(); h.addWidget(self.ed_base); h.addWidget(b)
        f.addRow("Carpeta de datos:", h)
        self.ed_part = QtWidgets.QLineEdit(cfg.value("participante", "P01"))
        self.ed_part.setToolTip("Código del participante; nunca el nombre de la persona")
        f.addRow("Participante:", self.ed_part)
        self.cb_tipo = QtWidgets.QComboBox()
        self.cb_tipo.addItem("Estudio: agregar datos al estudio", "estudio")
        self.cb_tipo.addItem("Prueba de caminata (no entra al estudio)", "prueba")
        self.cb_tipo.setToolTip("«Prueba» guarda en la carpeta _pruebas y sus resultados no se suman a "
                                "resultados_etapa2.csv. Sirve para ensayar, calibrar o mostrar el equipo.")
        self.cb_tipo.setCurrentIndex(1 if cfg.value("tipo", "estudio") == "prueba" else 0)
        f.addRow("Tipo de registro:", self.cb_tipo)
        self.cb_cond = QtWidgets.QComboBox(); self.cb_cond.addItems(CONDICIONES)
        f.addRow("Condición:", self.cb_cond)
        self.sp_largo = QtWidgets.QDoubleSpinBox(); self.sp_largo.setRange(2.0, 40.0); self.sp_largo.setSingleStep(0.5)
        self.sp_largo.setDecimals(1); self.sp_largo.setSuffix(" m")
        self.sp_largo.setValue(float(cfg.value("largo", 8.0)))
        self.sp_largo.setToolTip("Largo del recorrido. En las caminatas es el largo del pasillo que tengas (en casa, "
                                 "5 a 8 m); el TUG usa 3 m y la marcha del SPPB 4 m. Queda guardado en sesion.json.")
        self.cb_inicio = QtWidgets.QComboBox()
        self.cb_inicio.addItem("De pie", "de_pie")
        self.cb_inicio.addItem("Sentado (se para, camina, gira, vuelve y se sienta)", "sentado")
        self.cb_inicio.setToolTip("Posición al partir. El TUG y el 5xSTS parten sentados en una silla con apoyabrazos; "
                                  "las caminatas parten de pie.")
        self.lbl_recorrido = QtWidgets.QLabel(); self.lbl_recorrido.setWordWrap(True)
        f.addRow("Largo del recorrido:", self.sp_largo)
        f.addRow("Posición al partir:", self.cb_inicio)
        f.addRow("", self.lbl_recorrido)
        self.sp_largo.valueChanged.connect(self.actualizar_recorrido)
        self.cb_inicio.currentIndexChanged.connect(self.actualizar_recorrido)
        self.cb_cond.currentIndexChanged.connect(self.condicion_cambiada)
        self.sp_rep = QtWidgets.QSpinBox(); self.sp_rep.setRange(1, 20)
        f.addRow("Repetición:", self.sp_rep)
        self.ed_notas = QtWidgets.QLineEdit()
        f.addRow("Notas:", self.ed_notas)
        self.chk_liberar = QtWidgets.QCheckBox("Borrar del equipo el respaldo y el video ya verificados en el PC")
        self.chk_liberar.setChecked(cfg.value("liberar", "true") in (True, "true"))
        self.chk_liberar.setToolTip("Al detener, el PC descarga el respaldo de la IMU y el video del celular, comprueba "
                                    "que la copia tenga el mismo tamaño y recién ahí los borra del equipo. "
                                    "Si algo falla, no se borra nada.")
        f.addRow("", self.chk_liberar)
        self.lbl_sesion = QtWidgets.QLabel()
        self.lbl_sesion.setWordWrap(True)
        f.addRow("Se guardará en:", self.lbl_sesion)
        for w in (self.ed_base, self.ed_part):
            w.textChanged.connect(self.actualizar_nombre)
        self.cb_cond.currentIndexChanged.connect(self.actualizar_nombre)
        self.cb_tipo.currentIndexChanged.connect(self.actualizar_nombre)
        self.sp_rep.valueChanged.connect(self.actualizar_nombre)
        izq.addWidget(datos)
        self.condicion_cambiada()

        self.btn = QtWidgets.QPushButton(E.icono("registro", "white"), "  Iniciar registro")
        self.btn.setObjectName("principal")
        self.btn.setIconSize(QtCore.QSize(22, 22))
        self.btn.setMinimumHeight(54)
        self.btn.clicked.connect(lambda: self.alternar())
        fila_b = QtWidgets.QHBoxLayout()
        fila_b.addWidget(self.btn, 1)
        self.btn_descartar = QtWidgets.QPushButton(E.icono("detener", E.ROJO), " Descartar")
        self.btn_descartar.setMinimumHeight(54)
        self.btn_descartar.setToolTip("Descarta el registro en curso o la última sesión guardada (por ejemplo, si hubo un "
                                      "error al inicio). No se borra: pasa a la carpeta _descartadas.")
        self.btn_descartar.clicked.connect(self.descartar)
        self.btn_descartar.setEnabled(False)
        fila_b.addWidget(self.btn_descartar)
        izq.addLayout(fila_b)
        self.ultima_sesion = None
        self.lbl_tiempo = QtWidgets.QLabel("Listo.")
        izq.addWidget(self.lbl_tiempo)
        self.lbl_alerta = QtWidgets.QLabel()
        self.lbl_alerta.setWordWrap(True)
        self.lbl_alerta.setStyleSheet("background:#B00;color:white;padding:6px;font-weight:bold;")
        self.lbl_alerta.hide()
        izq.addWidget(self.lbl_alerta)
        self.lbl_ok = QtWidgets.QLabel()
        self.lbl_ok.setWordWrap(True)
        self.lbl_ok.hide()
        izq.addWidget(self.lbl_ok)
        fila_p = QtWidgets.QHBoxLayout()
        self.lbl_pend = QtWidgets.QLabel()
        self.btn_recuperar = QtWidgets.QPushButton(E.icono("descargar"), " Recuperar respaldos…")
        self.btn_recuperar.clicked.connect(self.dialogo_respaldos)
        fila_p.addWidget(self.lbl_pend, 1); fila_p.addWidget(self.btn_recuperar)
        izq.addLayout(fila_p)
        self.log = QtWidgets.QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumBlockCount(500)
        self.log.setMinimumHeight(150)
        izq.addWidget(self.log, 1)

        der = QtWidgets.QVBoxLayout()
        self.lbl_graf = QtWidgets.QLabel("Selecciona un equipo para ver su señal")
        der.addWidget(self.lbl_graf)
        self.g_senal = pg.PlotWidget(); self.g_senal.setLabel("bottom", "tiempo (s)"); self.g_senal.setLabel("left", "aceleración vertical (g)")
        self.c_senal = self.g_senal.plot(pen=pg.mkPen(AZUL, width=1.5))
        self.g_esp = pg.PlotWidget(); self.g_esp.setLabel("bottom", "frecuencia (Hz)"); self.g_esp.setLabel("left", "potencia")
        self.g_esp.setXRange(0, 4)
        self.c_esp = self.g_esp.plot(pen=pg.mkPen(AZUL, width=1.5))
        self.l_fd = pg.InfiniteLine(angle=90, pen=pg.mkPen(NARANJA, width=1.5))
        self.g_esp.addItem(self.l_fd)
        self.l_fd.hide()
        self.lbl_fd = QtWidgets.QLabel(); f2 = self.lbl_fd.font(); f2.setPointSize(12); self.lbl_fd.setFont(f2)
        self.vacio = pg.TextItem("Sin datos todavía.\nConecta el PC a la red IMU-Marcha\no presiona «Iniciar simulador».",
                                 color=E.color_suave(), anchor=(0.5, 0.5))
        self.g_senal.addItem(self.vacio); self.vacio.setPos(0.5, 0.5)
        der.addWidget(self.g_senal, 1); der.addWidget(self.g_esp, 1); der.addWidget(self.lbl_fd)

        raiz = QtWidgets.QHBoxLayout(self)
        wi = QtWidgets.QWidget(); wi.setLayout(izq)
        # en pantallas de 1080 px o menos, el panel no cabe: se desplaza en vez de aplastar los textos
        sc = QtWidgets.QScrollArea(); sc.setWidget(wi); sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff); sc.setFrameShape(QtWidgets.QFrame.NoFrame)
        sc.setFixedWidth(585)
        raiz.addWidget(sc); raiz.addLayout(der, 1)

        self.usar = {}
        self.alertas_vistas = set()
        self.trabajo_pend = None
        self.actualizar_nombre()
        self.timer = QtCore.QTimer(self); self.timer.timeout.connect(self.refrescar); self.timer.start(500)
        self.timer_pend = QtCore.QTimer(self); self.timer_pend.timeout.connect(self.revisar_pendientes)
        self.timer_pend.start(5000)
        QtCore.QTimer.singleShot(800, self.revisar_sin_terminar)
        QtCore.QTimer.singleShot(1500, self.activar_usb_guardadas)
        self.actualizar_pendientes()

    def activar_usb_guardadas(self):
        """Vuelve a abrir las cámaras USB que se dejaron activas la última vez (en segundo plano)."""
        try:
            guardadas = json.loads(configuracion().value("camaras_usb", "[]") or "[]")
        except Exception:  # noqa: BLE001
            guardadas = []
        if not guardadas:
            return
        def abrir(_t):
            res = []
            for g in guardadas:
                try:
                    self.usb.activar(int(g["indice"]), g.get("posicion", "frontal"), g.get("calidad", CU.CALIDAD_DEFECTO))
                    res.append(f"Cámara USB {g['indice']} activa ({g.get('posicion', 'frontal')}).")
                except Exception as e:  # noqa: BLE001
                    res.append(f"No se pudo abrir la cámara USB {g['indice']}: {e}")
            return res
        self._trabajo_usb = Trabajo(abrir)
        self._trabajo_usb.listo.connect(lambda r: [self.escribir(x) for x in r])
        self._trabajo_usb.start()

    def escribir(self, txt):
        self.log.appendPlainText(time.strftime("%H:%M:%S  ") + txt)

    def elegir_carpeta(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Carpeta de datos", self.ed_base.text())
        if d:
            self.ed_base.setText(d)

    def tipo(self):
        return self.cb_tipo.currentData() or "estudio"

    def condicion_cambiada(self):
        """El TUG y el SPPB tienen distancia fija y el TUG y el 5xSTS parten sentados; se puede cambiar a mano."""
        c = self.cb_cond.currentText()
        self.sp_largo.blockSignals(True)
        self.sp_largo.setValue(P.DISTANCIA_FIJA_M.get(c, float(configuracion().value("largo", 8.0))))
        self.sp_largo.blockSignals(False)
        self.cb_inicio.setCurrentIndex(1 if c in P.PARTE_SENTADO else 0)
        self.actualizar_recorrido()

    def actualizar_recorrido(self):
        c = self.cb_cond.currentText()
        largo = self.sp_largo.value()
        if c not in P.DISTANCIA_FIJA_M:
            configuracion().setValue("largo", largo)          # se recuerda el largo del pasillo
        sinc = " Haz la marca de sincronización (salto) de pie, antes de sentarte."
        if c == "5xsts":
            txt, color = "Parte sentado, brazos cruzados: al pitido largo se para y se sienta 5 veces lo más rápido "\
                         "que pueda." + sinc, ""
        elif c == "sppb_marcha_4m":
            txt, color = f"Marcha de {largo:g} m del SPPB: se cronometra; no se usa para la frecuencia.", ""
        elif self.cb_inicio.currentData() == "sentado":
            txt = (f"Parte sentado: al pitido largo se para, camina {largo:g} m hasta el cono, gira, vuelve y se "
                   "sienta." + sinc)
            color = ""
        else:
            d = P.duracion_tramo_s(largo)
            txt = f"Con {largo:g} m, cada tramo recto dura unos {d:.0f} s a paso normal (mínimo {A.MIN_DURACION_S} s)."
            color = f"color:{E.AMBAR};" if d < A.MIN_DURACION_S and c not in P.DISTANCIA_FIJA_M else ""
            if color:
                n = int(np.ceil(A.MIN_DURACION_S / max(d, 0.1))) + 1   # un tramo de margen: los giros se recortan
                txt += (f" Camina ida y vuelta, al menos {n} tramos: al procesar, la app saca los giros y suma "
                        "los tramos rectos.")
        self.lbl_recorrido.setText(txt)
        self.lbl_recorrido.setStyleSheet(color)

    def actualizar_nombre(self):
        s = nombre_sesion(self.ed_part.text(), self.cb_cond.currentText(), self.sp_rep.value())
        ruta = carpeta_sesion(self.ed_base.text(), self.ed_part.text(), s, self.tipo())
        self.lbl_sesion.setText(str(ruta))
        self.lbl_sesion.setStyleSheet(f"color:{E.ROJO};" if ruta.exists() else "")
        self.lbl_sesion.setToolTip("Ya existe: sube la repetición para no sobrescribir" if ruta.exists() else "")

    def alternar_simulador(self):
        from .simulador import SimuladorEquipo
        if self.simulador:
            self.simulador.detener(); self.simulador = None
            self.btn_sim.setText("Iniciar simulador (prueba sin equipo)")
            self.escribir("Simulador detenido.")
        else:
            try:
                self.simulador = SimuladorEquipo(frecuencia=1.9, perdida=0.005).iniciar()
                self.btn_sim.setText("Detener simulador")
                self.escribir("Simulador iniciado: marcha de 1,90 Hz con tres saltos al inicio y 0,5 % de pérdidas.")
            except OSError as e:
                self.escribir(f"No se pudo iniciar el simulador: {e}")

    def equipos_elegidos(self):
        return [eq for eq in self.rx.lista() if self.usar.get(eq.ip, True) and eq.disponible()]

    def refrescar(self):
        if self.rx.error:
            self.lbl_aviso_red.setText("<b>No se pueden recibir datos.</b> Windows no dejó abrir el puerto 5005 "
                                       "(por eso la tabla está vacía). La app vuelve a intentarlo sola cada 3 s.")
            self.aviso_red.show()
        else:
            self.aviso_red.hide()
        lista = self.rx.lista()
        if self.tabla.rowCount() != len(lista):
            self.tabla.setRowCount(len(lista))
        for i, eq in enumerate(lista):
            chk = self.tabla.cellWidget(i, 0)
            if chk is None or chk.property("ip") != eq.ip:
                chk = QtWidgets.QCheckBox(); chk.setChecked(self.usar.get(eq.ip, True)); chk.setProperty("ip", eq.ip)
                chk.toggled.connect(lambda v, ip=eq.ip: self.usar.__setitem__(ip, v))
                self.tabla.setCellWidget(i, 0, chk)
            total = eq.recibidos + eq.perdidos
            pct = 100 * eq.perdidos / total if total else 0
            bat = eq.estado.get("bateria", -1) if eq.estado else -1
            if eq.es_camara:
                pos = (eq.faro or {}).get("posicion") or ""
                lente = (eq.estado or {}).get("camara")
                est = ("● GRABANDO VIDEO" if eq.grabando else
                       ("cámara lista" if eq.disponible() else "cámara sin respuesta")) + (f" · {pos}" if pos else "") + \
                    (f" · {lente} {(eq.estado or {}).get('fps_usado') or (eq.estado or {}).get('fps_pedido') or ''} cps"
                     if lente else "")
            elif eq.grabando:
                est = f"● GRABANDO ({eq.rec_recibidos} paq.)"
            elif eq.en_espera():
                est = "en espera: encendiendo…" if self.rx.encender_solos else "en espera (modo remoto)"
            elif not eq.activo():
                est = "sin datos"
            else:
                est = "control remoto OK" if eq.control else ("sin control (solo recepción)" if eq.control is False else "…")
                if eq.red_texto():
                    est += " · " + eq.red_texto()
                n_arch = (eq.estado or {}).get("archivos")
                if n_arch:
                    est += f" · {n_arch} respaldo(s) en memoria"
                temp = (eq.estado or {}).get("temp_c")
                if temp is not None and temp > 50:
                    est += f" · {temp:.0f} °C"
            sinc = eq.sincronia() if eq.activo() else None
            txt_sinc, nivel = R.estado_texto(sinc) if eq.activo() else ("—", "pendiente")
            listo, motivos = eq.listo()
            hz, perd = eq.ritmo()
            vals = [eq.nombre, f"{bat} %" if bat is not None and bat >= 0 else "—", txt_sinc,
                    "✔ listo" if listo else "✘ " + motivos[0], est]
            texto = E.color_texto()
            colores = {3: {"bueno": E.VERDE, "aceptable": E.AMBAR, "malo": E.ROJO, "pendiente": E.color_suave()}[nivel],
                       4: E.VERDE if listo else E.ROJO, 5: E.ROJO if eq.grabando else texto}
            for j, txt in enumerate(vals, start=1):
                it = self.tabla.item(i, j)
                if it is None:
                    it = QtWidgets.QTableWidgetItem(); self.tabla.setItem(i, j, it)
                it.setText(str(txt))
                it.setForeground(QtGui.QColor(colores.get(j, texto)))
            self.tabla.item(i, 1).setToolTip(f"IP {eq.ip}\nPaquetes recibidos {eq.recibidos}, perdidos {eq.perdidos} ({pct:.1f} %)")
            if eq.es_camara:
                est_c = eq.estado or {}
                self.tabla.item(i, 4).setToolTip("\n".join(motivos) if motivos else
                                                 f"Cámara lista: {est_c.get('resolucion', '?')} a "
                                                 f"{est_c.get('fps_pedido', '?')} cuadros/s, "
                                                 f"{est_c.get('libre_mb', '?')} MB libres")
            else:
                self.tabla.item(i, 4).setToolTip("\n".join(motivos) if motivos else
                                                 f"{hz:.0f} muestras/s, {perd:.1f} % perdidos, control remoto OK")
            if sinc:
                self.tabla.item(i, 3).setToolTip(
                    f"Desfase con el reloj del PC estimado en {sinc['ventanas']} ventanas de 2 s\n"
                    f"Deriva del reloj del equipo: {sinc['deriva_ppm']:+.0f} ppm")
        # sincronía entre equipos
        sincronizados = [(eq, eq.sincronia()) for eq in lista if eq.activo() and self.usar.get(eq.ip, True)]
        ok = [(eq, r) for eq, r in sincronizados if r is not None]
        if not sincronizados:
            self.lbl_sinc.setText("Esperando equipos…")
        elif len(ok) < len(sincronizados):
            self.lbl_sinc.setText(f"Sincronizando relojes: {len(ok)} de {len(sincronizados)} equipos listos "
                                  "(se necesitan unos 10 s de datos).")
            self.lbl_sinc.setStyleSheet(f"color:{E.color_suave()};")
        elif len(ok) == 1:
            self.lbl_sinc.setText(f"Reloj sincronizado con el PC (±{max(1, round(ok[0][1]['incertidumbre_ms']))} ms).")
            self.lbl_sinc.setStyleSheet(f"color:{E.VERDE};")
        else:
            entre = sorted(r["incertidumbre_ms"] for _, r in ok)[-2:]
            total = sum(entre)
            color = E.VERDE if total <= 2 * R.UMBRAL_BUENO_MS else (E.AMBAR if total <= 2 * R.UMBRAL_ACEPTABLE_MS else E.ROJO)
            self.lbl_sinc.setText(f"✔ {len(ok)} equipos sincronizados entre sí con el reloj del PC "
                                  f"(diferencia máxima estimada ±{total:.0f} ms).")
            self.lbl_sinc.setStyleSheet(f"color:{color};")
        # estado de batería cada ~5 s
        for eq in lista:
            periodo = 2 if eq.grabando else 5
            if eq.control and time.time() - getattr(eq, "_ult_estado", 0) > periodo:
                eq._ult_estado = time.time()
                QtCore.QThreadPool.globalInstance().start(lambda e=eq: self._estado(e))
        # gráfico del equipo seleccionado
        fila = self.tabla.currentRow()
        if lista:
            eq = lista[fila if 0 <= fila < len(lista) else 0]
            t, vals = eq.ventana()
            if len(t) > 10:
                eje = int(np.argmax(np.abs(vals[:, :3].mean(axis=0))))
                v = vals[:, eje]
                self.lbl_graf.setText(f"{eq.nombre} · eje vertical {'xyz'[eje]} (últimos 10 s)")
                self.vacio.hide()
                self.c_senal.setData(t, v)
                if len(t) >= 4 * P.FS:
                    tg = np.arange(t[0], t[-1], 1 / P.FS)
                    vg = np.interp(tg, t, v)
                    vg = vg - vg.mean()
                    f, p = A.welch(vg, P.FS)
                    m = f <= 4
                    self.c_esp.setData(f[m], p[m])
                    fd = A.espectro(vg, P.FS)[0]
                    self.l_fd.setValue(fd); self.l_fd.show()
                    self.lbl_fd.setText(f"Frecuencia dominante: {fd:.2f} Hz ({fd * 60:.0f} pasos/min)")
        self.revisar_botones(lista)
        if self.registro and self.deteniendo:
            self.lbl_alerta.hide()          # al detener, los equipos dejan de grabar a propósito: no es una alerta
        elif self.registro:
            seg = time.time() - self.inicio
            self.lbl_tiempo.setText(f"● GRABANDO {self.registro.sesion} · {seg:5.1f} s")
            self.revisar_alertas()
        else:
            self.lbl_alerta.hide()

    # ------------------------------------------------------------------ alertas y recuperación
    def revisar_alertas(self):
        avisos = []
        for eq in self.registro.equipos:
            if eq.es_camara:
                sin_aviso = time.time() - eq.ult_faro
                if sin_aviso > 4:
                    avisos.append((f"{eq.ip}-cam", f"{eq.nombre}: la cámara no responde hace {sin_aviso:.0f} s "
                                   "(¿se cerró la pantalla Cámara o se fue de la red?). El celular sigue grabando "
                                   "si la pantalla está abierta."))
                est = eq.estado or {}
                if est and est.get("grabando") is False and eq.grabando and time.time() - self.inicio > 5:
                    avisos.append((f"{eq.ip}-camgrab", f"{eq.nombre}: la cámara dejó de grabar "
                                   f"({est.get('error') or 'sin motivo informado'})."))
                bat = est.get("bateria", -1)
                if bat is not None and 0 <= bat < 15:
                    avisos.append((f"{eq.ip}-bat", f"{eq.nombre}: batería baja ({bat} %)."))
                continue
            sin_datos = time.time() - eq.ultimo_paquete
            if sin_datos > 3:
                avisos.append((f"{eq.ip}-datos", f"{eq.nombre}: no llegan datos hace {sin_datos:.0f} s "
                               "(revisa que esté encendido y cerca; el respaldo interno sigue grabando)."))
            est = eq.estado or {}
            bat = est.get("bateria", -1)
            if bat is not None and 0 <= bat < 15:
                avisos.append((f"{eq.ip}-bat", f"{eq.nombre}: batería baja ({bat} %)."))
            libre = est.get("libre_kb")
            if libre is not None and libre < 200:
                avisos.append((f"{eq.ip}-mem", f"{eq.nombre}: queda poca memoria para el respaldo ({libre} kB)."))
            if eq.control and est and sin_datos < 3 and est.get("grabando") is False and \
                    time.time() - self.inicio > 5:
                avisos.append((f"{eq.ip}-grab", f"{eq.nombre}: dejó de guardar su respaldo "
                               "(¿memoria llena o reinicio?). Lo recibido en vivo se sigue guardando."))
            if eq.rec_reinicios:
                avisos.append((f"{eq.ip}-rein{eq.rec_reinicios}", f"{eq.nombre}: se reinició durante el registro "
                               f"({eq.rec_reinicios} vez/veces); el respaldo continúa en un archivo aparte."))
        if avisos:
            self.lbl_alerta.setText("⚠ " + "\n⚠ ".join(t for _, t in avisos))
            self.lbl_alerta.show()
            for clave, texto in avisos:
                if clave not in self.alertas_vistas:
                    self.alertas_vistas.add(clave)
                    self.escribir("ALERTA: " + texto)
                    QtWidgets.QApplication.beep()
        else:
            self.lbl_alerta.hide()

    def actualizar_pendientes(self):
        n = len(RG.leer_pendientes(self.ed_base.text()))
        self.lbl_pend.setText(f"Respaldos pendientes: {n} (se bajan solos cuando el equipo vuelve)" if n else
                              "Sin respaldos pendientes.")
        self.lbl_pend.setStyleSheet(f"color:{E.AMBAR};" if n else f"color:{E.color_suave()};")

    def revisar_pendientes(self):
        self.actualizar_pendientes()
        if self.registro is not None or (self.trabajo_pend and self.trabajo_pend.isRunning()):
            return
        base = self.ed_base.text()
        if not RG.leer_pendientes(base):
            return
        equipos = self.rx.lista()

        def tarea(_tr):
            return RG.procesar_pendientes(base, equipos)

        self.trabajo_pend = Trabajo(tarea)
        self.trabajo_pend.listo.connect(lambda msgs: ([self.escribir(m) for m in msgs if "recuperado" in m],
                                                      self.actualizar_pendientes()))
        self.trabajo_pend.start()

    def revisar_sin_terminar(self):
        for f in RG.sesiones_sin_terminar(self.ed_base.text()):
            carpeta = f.parent
            if self.registro is not None and carpeta == self.registro.carpeta:
                continue
            r = QtWidgets.QMessageBox.question(
                self, "Sesión sin terminar",
                f"La sesión {carpeta.name} quedó abierta (el programa se cerró durante el registro).\n\n"
                "¿Recuperarla ahora? Se cierra el registro en los equipos que sigan grabando, se descargan sus "
                "respaldos y se unen con lo que alcanzó a llegar al PC.")
            if r != QtWidgets.QMessageBox.Yes:
                continue
            self.escribir(f"Recuperando {carpeta.name}…")
            tr = Trabajo(lambda _t, c=carpeta: RG.recuperar_sesion(c))
            tr.listo.connect(self.registro_terminado)
            tr.fallo.connect(lambda e: self.escribir("No se pudo recuperar:\n" + e))
            self._recuperacion = tr
            tr.start()
            break

    def dialogo_red(self):
        DialogoRed(self, self.rx).exec()

    def dialogo_respaldos(self):
        DialogoRespaldos(self, self.rx, self.ed_base.text()).exec()
        self.actualizar_pendientes()

    def diagnosticar_red(self):
        causa, texto = RED.diagnosticar(P.PUERTO_DATOS)
        caja = QtWidgets.QMessageBox(self)
        caja.setWindowTitle("Puerto 5005 bloqueado")
        caja.setIcon(QtWidgets.QMessageBox.Warning)
        caja.setText(texto)
        comandos = {"reservado": RED.COMANDOS_RESERVA, "wmp": RED.COMANDOS_WMP}.get(causa)
        if comandos:
            copiar = caja.addButton("Copiar comandos", QtWidgets.QMessageBox.ActionRole)
            copiar.setIcon(E.icono("copiar"))
        caja.addButton("Cerrar", QtWidgets.QMessageBox.AcceptRole)
        caja.exec()
        if comandos and caja.clickedButton() is copiar:
            QtWidgets.QApplication.clipboard().setText(comandos)
            self.escribir("Comandos copiados. Pégalos en PowerShell abierto como administrador.")

    def _estado(self, eq):
        # A las IMU con firmware 2.0 se les renueva la suscripción en la misma consulta (vence a los 15 s).
        ruta = "/camara/estado" if eq.es_camara else ("/suscribir" if eq.suscribible else "/estado")
        try:
            eq.estado = pedir(eq.ip, ruta, timeout=1.5)
        except Exception:
            pass

    def pitido_error(self):
        return "revisar" if self.chk_pitidos.isChecked() else None

    def alternar(self, desde_boton=None):
        """Inicia o detiene el registro. desde_boton: la IMU cuyo botón lo pidió; en ese caso no se abre ninguna
        ventana (nadie está frente al PC): si algo no está listo no inicia, y si la sesión ya existe sube la
        repetición hasta una libre."""
        if self.registro is None:
            eqs = self.equipos_elegidos()
            if not eqs:
                if desde_boton is None:
                    QtWidgets.QMessageBox.warning(self, "Sin equipos", "No hay equipos enviando datos. Revisa que el PC "
                                                  "esté conectado a la red IMU-Marcha (o inicia el simulador).")
                return
            problemas = []
            for eq in eqs:
                listo, motivos = eq.listo()
                if not listo:
                    problemas.append(f"• {eq.nombre}: " + "; ".join(motivos))
            if problemas and desde_boton is not None:
                self.escribir("Botón de la IMU: no se inició porque hay equipos que no están listos:\n" + "\n".join(problemas))
                RG.avisar_equipo(desde_boton.ip, "PC: equipos no listos", ok=False, pitido=self.pitido_error())
                return
            if problemas:
                r = QtWidgets.QMessageBox.question(
                    self, "Hay equipos que no están listos",
                    "\n".join(problemas) + "\n\n¿Iniciar el registro de todos modos?")
                if r != QtWidgets.QMessageBox.Yes:
                    return
            s = nombre_sesion(self.ed_part.text(), self.cb_cond.currentText(), self.sp_rep.value())
            destino = carpeta_sesion(self.ed_base.text(), self.ed_part.text(), s, self.tipo())
            if desde_boton is not None:
                while destino.exists() and any(destino.iterdir()) and self.sp_rep.value() < self.sp_rep.maximum():
                    self.sp_rep.setValue(self.sp_rep.value() + 1)
                    s = nombre_sesion(self.ed_part.text(), self.cb_cond.currentText(), self.sp_rep.value())
                    destino = carpeta_sesion(self.ed_base.text(), self.ed_part.text(), s, self.tipo())
            if destino.exists() and any(destino.iterdir()):
                if desde_boton is not None:
                    RG.avisar_equipo(desde_boton.ip, "PC: sesion ya existe", ok=False, pitido=self.pitido_error())
                    return
                r = QtWidgets.QMessageBox.question(self, "La sesión ya existe",
                                                   f"{destino}\nya tiene archivos. ¿Sobrescribir?")
                if r != QtWidgets.QMessageBox.Yes:
                    return
            cfg = configuracion()
            cfg.setValue("carpeta", self.ed_base.text()); cfg.setValue("participante", self.ed_part.text())
            cfg.setValue("tipo", self.tipo()); cfg.setValue("liberar", "true" if self.chk_liberar.isChecked() else "false")
            try:
                self.registro = Registro(eqs, self.ed_base.text(), self.ed_part.text(), self.cb_cond.currentText(),
                                         self.sp_rep.value(), self.ed_notas.text(), tipo=self.tipo(),
                                         liberar=self.chk_liberar.isChecked(), pitidos=self.chk_pitidos.isChecked(),
                                         largo_m=self.sp_largo.value(), inicio_posicion=self.cb_inicio.currentData())
                self.registro.iniciar()
                threading.Thread(target=self.registro.avisar_inicio, daemon=True).start()
            except Exception as e:
                if desde_boton is None:
                    QtWidgets.QMessageBox.critical(self, "No se pudo iniciar", str(e))
                else:
                    self.escribir(f"Botón de la IMU: no se pudo iniciar ({e}).")
                    RG.avisar_equipo(desde_boton.ip, "PC: no se pudo iniciar", ok=False, pitido=self.pitido_error())
                self.registro = None
                return
            self.inicio = time.time()
            self.lbl_ok.hide()
            for m in self.registro.mensajes:
                self.escribir(m)
            self.escribir(("PRUEBA (no entra al estudio) · " if self.tipo() == "prueba" else "") +
                          f"Registro iniciado: {self.registro.sesion} con {', '.join(e.nombre for e in eqs)} "
                          f"({self.sp_largo.value():g} m, parte {'sentado' if self.cb_inicio.currentData() == 'sentado' else 'de pie'}). "
                          "Recuerda la marca de sincronización (un salto, o 5 s de pie quieto en adultos mayores).")
            self.btn_descartar.setEnabled(True)
            self.btn_descartar.setText(" Descartar")
            self.btn.setText("  Detener registro")
            self.btn.setIcon(E.icono("detener", "white"))
            self.btn.setObjectName("detener"); self.btn.style().unpolish(self.btn); self.btn.style().polish(self.btn)
        else:
            reg = self.registro
            self.deteniendo = True
            self.lbl_alerta.hide()
            self.btn.setEnabled(False)
            self.lbl_tiempo.setText("Deteniendo y descargando respaldos…")

            def tarea(trabajo):
                return reg.detener(lambda txt: trabajo.progreso.emit(0, 0, txt))

            self.trabajo = Trabajo(tarea)
            self.trabajo.progreso.connect(lambda a, b, txt: self.escribir(txt))
            self.trabajo.listo.connect(self.registro_terminado)
            self.trabajo.fallo.connect(lambda e: (self.escribir("Error al guardar:\n" + e), self.registro_terminado(None)))
            self.trabajo.start()

    def descartar(self):
        if self.registro is not None:
            r = QtWidgets.QMessageBox.question(
                self, "Descartar el registro en curso",
                f"¿Descartar {self.registro.sesion}?\n\nSe detiene la grabación en los equipos, se borra su respaldo de "
                "esta sesión y lo guardado en el PC pasa a la carpeta _descartadas. La repetición no avanza, así que "
                "puedes volver a grabarla de inmediato.")
            if r != QtWidgets.QMessageBox.Yes:
                return
            reg = self.registro
            destino = reg.descartar()
            self.registro = None
            self.alertas_vistas.clear(); self.lbl_alerta.hide()
            self.btn.setText("  Iniciar registro"); self.btn.setIcon(E.icono("registro", "white"))
            self.btn.setObjectName("principal"); self.btn.style().unpolish(self.btn); self.btn.style().polish(self.btn)
            self.lbl_tiempo.setText(f"Descartado: {reg.sesion}")
            self.escribir(f"Registro {reg.sesion} descartado" + (f" (movido a {destino})." if destino else "."))
            self.btn_descartar.setEnabled(False)
            self.actualizar_nombre()
            return
        if self.ultima_sesion is None:
            return
        carpeta = self.ultima_sesion
        r = QtWidgets.QMessageBox.question(
            self, "Descartar la última sesión",
            f"¿Descartar la sesión guardada {carpeta.name}?\n\nPasa a la carpeta _descartadas y se libera la memoria del "
            "equipo. La repetición vuelve atrás para grabarla de nuevo.")
        if r != QtWidgets.QMessageBox.Yes:
            return
        destino = RG.descartar_sesion(carpeta, self.ed_base.text())
        self.escribir(f"Sesión {carpeta.name} descartada" + (f" (movida a {destino})." if destino else "."))
        self.ultima_sesion = None
        self.btn_descartar.setEnabled(False)
        self.sp_rep.setValue(max(1, self.sp_rep.value() - 1))
        self.actualizar_pendientes()
        self.actualizar_nombre()

    def registro_terminado(self, meta):
        self.registro = None
        self.deteniendo = False
        self.alertas_vistas.clear()
        self.lbl_alerta.hide()
        self.btn.setEnabled(True)
        self.btn.setText("  Iniciar registro")
        self.btn.setIcon(E.icono("registro", "white"))
        self.btn.setObjectName("principal"); self.btn.style().unpolish(self.btn); self.btn.style().polish(self.btn)
        if meta:
            for m in meta["mensajes"]:
                self.escribir(m)
            for v in meta.get("videos", []):
                if v.get("con_video"):
                    fps = f"{v['fps_real']:.1f}" if v.get("fps_real") else "?"
                    self.escribir(f"{v['equipo']}: video {v['archivo']} ({v['bytes'] / 1e6:.0f} MB, "
                                  f"{v.get('duracion_s') or '?'} s, {fps} cuadros/s reales)")
                    if v.get("fps_real") and v.get("fps_pedido") and v["fps_real"] < 0.9 * v["fps_pedido"]:
                        self.escribir(f"   ⚠ grabó a {fps} cuadros/s y se pidieron {v['fps_pedido']}.")
                else:
                    self.escribir(f"{v['equipo']}: el video no se descargó (queda pendiente).")
            for e in meta["equipos"]:
                self.escribir(f"{e['equipo']}: {e['muestras']} muestras ({e['duracion_s']} s); perdidos en vivo "
                              f"{e['perdidos_en_vivo']}, recuperados del respaldo {e['recuperados_del_respaldo']}, "
                              f"faltantes {e['faltantes_final']} → {e['archivo']}")
                if e.get("muestras_saturadas"):
                    self.escribir(f"   {e['muestras_saturadas']} muestras en el tope del sensor (±4 g o ±500 °/s)")
                if e.get("liberado_en_equipo"):
                    self.escribir("   copia verificada en el PC; respaldo borrado de la memoria del equipo")
                if e.get("reloj"):
                    rl = e["reloj"]
                    self.escribir(f"   reloj: inicio {rl['inicio_pc_hora']} (±{rl['incertidumbre_ms']:.0f} ms), "
                                  f"deriva {rl['deriva_ppm']:+.0f} ppm")
            tipo = meta.get("tipo", "estudio")
            self.ultima_sesion = carpeta_sesion(self.ed_base.text(), meta['participante'], meta['sesion'], tipo)
            self.escribir(f"Sesión guardada en {self.ultima_sesion}")
            self.mostrar_veredicto(meta)
            self.btn_descartar.setEnabled(True)
            self.btn_descartar.setText(" Descartar la última")
            if meta.get("pendientes"):
                self.escribir("⚠ Quedaron respaldos pendientes; se descargarán solos cuando el equipo vuelva a la red.")
            self.actualizar_pendientes()
            dur = f"{meta['duracion_s']} s" if meta.get("duracion_s") is not None else "recuperada"
            self.lbl_tiempo.setText(f"Guardado: {meta['sesion']} ({dur})")
            if not meta.get("recuperada"):
                self.sp_rep.setValue(self.sp_rep.value() + 1)
        self.actualizar_nombre()

    def revisar_botones(self, lista):
        """Mantener apretado el botón de una IMU (firmware 2.2) sube un contador que llega en su aviso de cada
        segundo. Si sube, se inicia o se detiene el registro. Se ignora mientras el PC guarda una sesión, y dos
        pedidos seguidos con menos de 3 s de diferencia cuentan como uno."""
        for eq in lista:
            n = (eq.faro or {}).get("boton")
            if n is None:
                continue
            previo = self.botones.get(eq.ip)
            self.botones[eq.ip] = n
            if previo is None or n <= previo:          # primera vez que se ve, o la IMU se reinició
                continue
            if not self.chk_boton.isChecked() or self.deteniendo or not self.btn.isEnabled():
                continue
            if time.time() - self.ult_boton < 3:
                continue
            self.ult_boton = time.time()
            if self.registro is None:
                self.escribir(f"Botón de {eq.nombre}: iniciar registro.")
                self.alternar(desde_boton=eq)
            else:
                self.escribir(f"Botón de {eq.nombre}: detener registro.")
                self.alternar()

    def menu_equipo(self, punto):
        """Clic derecho sobre una cámara: cambiar de cámara, cuadros por segundo o calidad desde el PC."""
        fila = self.tabla.rowAt(punto.y())
        lista = self.rx.lista()
        if not 0 <= fila < len(lista) or not lista[fila].es_camara:
            return
        eq = lista[fila]
        est = eq.estado or {}
        if est.get("camara") == "usb":                  # la cámara USB se configura en «Cámaras USB…»
            menu = QtWidgets.QMenu(self)
            a_ver = menu.addAction("Ver lo que ve la cámara…")
            a_cfg = menu.addAction("Configurar cámaras USB…")
            elegida = menu.exec(self.tabla.viewport().mapToGlobal(punto))
            cam = next((c for c in self.usb.activas.values() if c.ip == eq.ip), None)
            if elegida is a_ver and cam is not None:
                VentanaVistaUSB(self, cam).exec()
            elif elegida is a_cfg:
                VentanaCamarasUSB(self).exec()
            return
        menu = QtWidgets.QMenu(self)
        opciones = [("Usar la cámara delantera", "lente=delantera", est.get("camara") == "delantera"),
                    ("Usar la cámara trasera", "lente=trasera", est.get("camara") == "trasera"), None,
                    ("60 cuadros por segundo", "fps=60", est.get("fps_pedido") == 60),
                    ("30 cuadros por segundo", "fps=30", est.get("fps_pedido") == 30), None,
                    ("1080p", "calidad=1080p", est.get("resolucion") == "1080p"),
                    ("720p", "calidad=720p", est.get("resolucion") == "720p"), None,
                    ("Video normal (~100 MB por minuto a 1080p)", "peso=normal", est.get("peso") == "normal"),
                    ("Video liviano (~30 MB por minuto)", "peso=liviano", est.get("peso") == "liviano"),
                    ("Video mínimo (~15 MB por minuto)", "peso=minimo", est.get("peso") == "mínimo")]
        for o in opciones:
            if o is None:
                menu.addSeparator()
                continue
            a = menu.addAction(o[0]); a.setCheckable(True); a.setChecked(bool(o[2])); a.setData(o[1])
            a.setEnabled(not eq.grabando)
        elegida = menu.exec(self.tabla.viewport().mapToGlobal(punto))
        if not elegida:
            return
        try:
            r = pedir(eq.ip, "/camara/config?" + elegida.data(), timeout=5)
            eq.estado = r
            self.escribir(f"{eq.nombre}: cámara {r.get('camara')}, {r.get('fps_usado') or r.get('fps_pedido')} cuadros/s, "
                          f"{r.get('resolucion')}, video {r.get('peso', 'normal')}" +
                          (f" · ⚠ {r['aviso']}" if r.get("aviso") else ""))
        except urllib.error.HTTPError as e:
            try:
                motivo = json.loads(e.read().decode("utf-8")).get("error", str(e))
            except Exception:  # noqa: BLE001
                motivo = str(e)
            self.escribir(f"{eq.nombre}: no se pudo cambiar ({motivo}).")
        except Exception as e:  # noqa: BLE001
            self.escribir(f"{eq.nombre}: no se pudo cambiar ({e}). Si la app del celular es anterior a la v22, "
                          "cámbialo en la pantalla Cámara del celular.")

    def mostrar_veredicto(self, meta):
        """Franja verde si todo quedó bien guardado (y la memoria de los equipos liberada); ámbar si hay que revisar."""
        ok, problemas = meta.get("todo_ok"), meta.get("problemas") or []
        eqs = meta.get("equipos", []) + meta.get("videos", [])
        liberados = sum(1 for e in eqs if e.get("liberado_en_equipo"))
        prueba = " (prueba, no entra al estudio)" if meta.get("tipo") == "prueba" else ""
        if ok:
            txt = f"✔ Todo OK: {meta['sesion']}{prueba} quedó completo en el PC"
            if liberados:
                txt += f" y se liberó la memoria de {liberados} equipo(s)"
            self.lbl_ok.setStyleSheet(f"background:{E.VERDE};color:white;padding:6px;font-weight:bold;")
        else:
            txt = f"⚠ Revisar {meta['sesion']}{prueba}: " + "; ".join(problemas) + \
                  ". No se borró nada de los equipos que no quedó verificado."
            self.lbl_ok.setStyleSheet(f"background:{E.AMBAR};color:white;padding:6px;font-weight:bold;")
        self.lbl_ok.setText(txt)
        self.lbl_ok.show()
        self.escribir(txt)

    def revisar_sensor(self):
        lista = [eq for eq in self.rx.lista() if eq.activo() and not eq.es_camara]
        if not lista:
            QtWidgets.QMessageBox.information(self, "Revisar sensor", "No hay ninguna IMU enviando datos.")
            return
        fila = self.tabla.currentRow()
        todos = self.rx.lista()
        eq = todos[fila] if 0 <= fila < len(todos) and todos[fila] in lista else lista[0]
        t, v = eq.ventana()
        if len(t) < 5 * P.FS:
            QtWidgets.QMessageBox.information(self, "Revisar sensor", "Faltan datos: espera unos segundos con la IMU quieta.")
            return
        r = A.revisar_sensor_quieto(v)
        QtWidgets.QMessageBox.information(self, f"Revisar sensor · {eq.nombre}", r["texto"])
        self.escribir(f"Revisión del sensor de {eq.nombre}: " + r["resumen"])


class DialogoRed(QtWidgets.QDialog):
    """Configura la red de una IMU con firmware 2.0: router (red existente de 2.4 GHz) o directo (IMU-Marcha)."""

    def __init__(self, padre, rx):
        super().__init__(padre)
        self.setWindowTitle("Red de la IMU")
        self.resize(560, 420)
        self.rx = rx
        v = QtWidgets.QVBoxLayout(self)
        expl = QtWidgets.QLabel(
            "<b>Router</b>: la IMU, el PC y los celulares se conectan al mismo router de 2.4 GHz. Recomendado para "
            "las caminatas y obligatorio si hay cámaras (los videos son pesados). El router conviene ponerlo al medio "
            "del recorrido.<br><br>"
            "<b>Directo</b>: la IMU crea su propia red (IMU-Marcha) y el PC se conecta a ella. Sirve para pruebas "
            "rápidas sin router.<br><br>"
            "En los dos casos los datos van directo al PC y la IMU guarda el respaldo en su memoria. Si el router no "
            "aparece al encender, la IMU vuelve sola al modo directo. Mantener apretado el botón grande al encender "
            "también la deja en modo directo.")
        expl.setWordWrap(True)
        v.addWidget(expl)
        f = QtWidgets.QFormLayout()
        self.cb_eq = QtWidgets.QComboBox()
        self.equipos = [eq for eq in rx.lista() if eq.suscribible and eq.control]
        for eq in self.equipos:
            self.cb_eq.addItem(f"{eq.nombre} ({eq.ip})")
        self.cb_eq.currentIndexChanged.connect(self.mostrar_actual)
        f.addRow("IMU:", self.cb_eq)
        self.lbl_actual = QtWidgets.QLabel("—")
        f.addRow("Red actual:", self.lbl_actual)
        self.rb_router = QtWidgets.QRadioButton("Router (red existente de 2.4 GHz)")
        self.rb_directo = QtWidgets.QRadioButton("Directo (la IMU crea la red IMU-Marcha)")
        self.rb_router.setChecked(True)
        f.addRow(self.rb_router)
        self.ed_ssid = QtWidgets.QLineEdit(RED.ssid_actual())
        self.ed_ssid.setPlaceholderText("nombre de la red (2.4 GHz)")
        self.ed_clave = QtWidgets.QLineEdit()
        self.ed_clave.setEchoMode(QtWidgets.QLineEdit.Password)
        self.ed_clave.setPlaceholderText("clave del router (8 caracteres o más)")
        f.addRow("   Red:", self.ed_ssid)
        f.addRow("   Clave:", self.ed_clave)
        f.addRow(self.rb_directo)
        v.addLayout(f)
        self.rb_router.toggled.connect(lambda on: (self.ed_ssid.setEnabled(on), self.ed_clave.setEnabled(on)))
        self.lbl = QtWidgets.QLabel()
        self.lbl.setWordWrap(True)
        v.addWidget(self.lbl)
        h = QtWidgets.QHBoxLayout()
        self.btn_aplicar = QtWidgets.QPushButton("Aplicar y reiniciar la IMU")
        self.btn_aplicar.clicked.connect(self.aplicar)
        cerrar = QtWidgets.QPushButton("Cerrar")
        cerrar.clicked.connect(self.accept)
        h.addStretch(); h.addWidget(self.btn_aplicar); h.addWidget(cerrar)
        v.addLayout(h)
        if not self.equipos:
            self.lbl.setText("No hay IMU con firmware 2.0 en la red. Actualiza el firmware del Stick o revisa que el PC "
                             "esté en la misma red que la IMU.")
            self.btn_aplicar.setEnabled(False)
        self.mostrar_actual()

    def mostrar_actual(self):
        i = self.cb_eq.currentIndex()
        if i < 0 or i >= len(self.equipos):
            return
        eq = self.equipos[i]
        self.lbl_actual.setText(eq.red_texto() or "—")
        guardada = (eq.estado or {}).get("red_guardada")
        if guardada:
            self.ed_ssid.setText(guardada)

    def aplicar(self):
        i = self.cb_eq.currentIndex()
        if i < 0 or i >= len(self.equipos):
            return
        eq = self.equipos[i]
        if eq.grabando or (eq.estado or {}).get("grabando"):
            self.lbl.setText("La IMU está grabando. Detén el registro antes de cambiar la red.")
            return
        if self.rb_router.isChecked():
            ssid, clave = self.ed_ssid.text().strip(), self.ed_clave.text()
            if not ssid:
                self.lbl.setText("Escribe el nombre de la red del router.")
                return
            if clave and len(clave) < 8:
                self.lbl.setText("La clave de una red WiFi tiene 8 caracteres o más.")
                return
            despues = (f"La IMU se reinicia y se une a «{ssid}». Conecta este PC (y los celulares) a esa misma red. "
                       "Si en unos 15 s la IMU no aparece, revisa el nombre y la clave: al no encontrar el router, "
                       "vuelve sola al modo directo (red IMU-Marcha).")
        else:
            ssid, clave = "", ""
            despues = ("La IMU se reinicia en modo directo. Conecta este PC a la red IMU-Marcha "
                       "(clave marcha2026).")
        try:
            r = pedir(eq.ip, "/red?" + urllib.parse.urlencode({"ssid": ssid, "clave": clave}), timeout=3)
        except Exception as e:  # noqa: BLE001
            self.lbl.setText(f"La IMU no aceptó el cambio: {e}")
            return
        if not r.get("ok"):
            self.lbl.setText(f"La IMU no aceptó el cambio: {r.get('error', r)}")
            return
        self.lbl.setText(despues)
        self.btn_aplicar.setEnabled(False)


class DialogoRespaldos(QtWidgets.QDialog):
    """Lista los respaldos guardados en cada equipo conectado y permite bajarlos a su sesión."""

    def __init__(self, padre, rx, base):
        super().__init__(padre)
        self.setWindowTitle("Respaldos en los equipos")
        self.resize(760, 420)
        self.rx, self.base = rx, Path(base)
        v = QtWidgets.QVBoxLayout(self)
        v.addWidget(QtWidgets.QLabel(
            "Respaldos guardados en la memoria de las IMU conectadas. Los que tienen sesión en el PC se bajan y se unen "
            "con lo recibido en vivo. Los que no tienen sesión (por ejemplo, grabados con el botón del equipo) se bajan "
            "a la carpeta _sin_sesion como CSV. «Liberar» borra del equipo solo lo que ya tiene una copia completa "
            "en el PC."))
        self.tabla = QtWidgets.QTableWidget(0, 5)
        self.tabla.setHorizontalHeaderLabels(["", "Equipo", "Archivo", "Tamaño", "Sesión en el PC"])
        self.tabla.horizontalHeader().setStretchLastSection(True)
        v.addWidget(self.tabla, 1)
        self.lbl = QtWidgets.QLabel(); v.addWidget(self.lbl)
        h = QtWidgets.QHBoxLayout()
        for txt, fn in [("Actualizar", self.cargar), ("Bajar los marcados", self.bajar),
                        ("Liberar lo ya guardado en el PC", self.liberar),
                        ("Borrar del equipo los marcados", self.borrar), ("Cerrar", self.accept)]:
            b = QtWidgets.QPushButton(txt); b.clicked.connect(fn); h.addWidget(b)
        v.addLayout(h)
        self.filas = []
        self.cargar()

    def cargar(self):
        self.filas = []
        for eq in self.rx.lista():
            if not (eq.control and eq.activo()):
                continue
            try:
                lista = pedir(eq.ip, "/archivos", timeout=3)
            except Exception as e:  # noqa: BLE001
                self.lbl.setText(f"{eq.nombre}: no respondió ({e})")
                continue
            for f in lista:
                nombre = f["nombre"].lstrip("/")
                if not nombre.endswith(".bin"):
                    continue
                sesion = nombre[:-4].split("_cont")[0]
                carpetas = sorted(list(self.base.glob(f"*/{sesion}")) +
                                  list((self.base / RG.CARPETA_PRUEBAS).glob(f"*/{sesion}")))
                self.filas.append((eq, nombre, f["bytes"], sesion, carpetas[0] if carpetas else None))
        self.tabla.setRowCount(len(self.filas))
        for i, (eq, nombre, tam, sesion, carpeta) in enumerate(self.filas):
            chk = QtWidgets.QTableWidgetItem(); chk.setCheckState(QtCore.Qt.Unchecked)
            self.tabla.setItem(i, 0, chk)
            for j, txt in enumerate([eq.nombre, nombre, f"{tam / 1024:.0f} kB",
                                     str(carpeta) if carpeta else "— sin sesión (se baja a _sin_sesion)"], 1):
                self.tabla.setItem(i, j, QtWidgets.QTableWidgetItem(txt))
        self.lbl.setText(f"{len(self.filas)} respaldo(s) en {len({f[0].ip for f in self.filas})} equipo(s).")

    def marcados(self):
        return [self.filas[i] for i in range(self.tabla.rowCount())
                if self.tabla.item(i, 0).checkState() == QtCore.Qt.Checked]

    def bajar(self):
        hechos = set()
        msgs = []
        for eq, nombre, tam, sesion, carpeta in self.marcados():
            if carpeta is None:
                try:
                    destino = self.base / "_sin_sesion" / RG.etiqueta_archivo(eq)
                    destino.mkdir(parents=True, exist_ok=True)
                    datos = pedir(eq.ip, "/archivo?n=" + urllib.parse.quote(nombre), timeout=60, binario=True)
                    if len(datos) != tam:
                        raise IOError(f"descarga incompleta ({len(datos)} de {tam} bytes)")
                    (destino / nombre).write_bytes(datos)
                    df, _ = P.paquetes_a_tabla(P.leer_bin(destino / nombre))
                    if len(df):
                        P.guardar_csv(df, destino / (nombre[:-4] + "_imu.csv"))
                    msgs.append(f"{nombre}: bajado a {destino}")
                except Exception as e:  # noqa: BLE001
                    msgs.append(f"{nombre}: error ({e})")
                continue
            if (eq.ip, sesion) in hechos:
                continue
            hechos.add((eq.ip, sesion))
            meta = RG.leer_json(carpeta / "sesion.json", {}) or {}
            info = next((e for e in meta.get("equipos", []) if e.get("mac") == eq.mac or e.get("ip") == eq.ip), None)
            etiqueta = info["etiqueta"] if info else RG.etiqueta_archivo(eq)
            datos = {"ip": eq.ip, "mac": eq.mac, "nombre": eq.nombre, "etiqueta": etiqueta, "control": True}
            try:
                tramos = RG.descargar_respaldo(eq.ip, sesion, carpeta, etiqueta)
                vivos = P.leer_diario(carpeta / f"vivo_{etiqueta}.dat")
                r = RG.armar_equipo(carpeta, datos, vivos, tramos)
                r["liberado_en_equipo"] = False
                RG.actualizar_equipo_en_sesion(carpeta, r)
                RG.guardar_pendientes(self.base, [p for p in RG.leer_pendientes(self.base)
                                                  if not (p["carpeta"] == str(carpeta) and p["etiqueta"] == etiqueta)])
                msgs.append(f"{sesion}: unido, faltantes {r['faltantes_final']}")
            except Exception as e:  # noqa: BLE001
                msgs.append(f"{sesion}: error ({e})")
        self.lbl.setText(" · ".join(msgs) or "Marca al menos un respaldo con sesión en el PC.")

    def liberar(self):
        """Borra del equipo los respaldos que ya tienen una copia del mismo tamaño en su sesión del PC, o en
        _sin_sesion. No pregunta por cada uno porque no se pierde nada."""
        borrados, quedan = 0, 0
        for eq, nombre, tam, sesion, carpeta in self.filas:
            copia = None
            if carpeta is not None:
                meta = RG.leer_json(carpeta / "sesion.json", {}) or {}
                info = next((e for e in meta.get("equipos", []) if e.get("mac") == eq.mac or e.get("ip") == eq.ip), None)
                etiqueta = info["etiqueta"] if info else RG.etiqueta_archivo(eq)
                k = 0 if "_cont" not in nombre else int(nombre[:-4].split("_cont")[1])
                copia = carpeta / (f"respaldo_{etiqueta}.bin" if k == 0 else f"respaldo_{etiqueta}_cont{k}.bin")
            else:
                copia = self.base / "_sin_sesion" / RG.etiqueta_archivo(eq) / nombre
            if copia.is_file() and copia.stat().st_size == tam:
                try:
                    pedir(eq.ip, "/borrar?n=" + urllib.parse.quote(nombre), timeout=3)
                    borrados += 1
                except Exception:  # noqa: BLE001
                    quedan += 1
            else:
                quedan += 1
        self.cargar()
        self.lbl.setText(f"Liberados {borrados} respaldo(s) que ya estaban completos en el PC. "
                         + (f"Quedan {quedan} sin copia: bájalos primero." if quedan else "La memoria quedó limpia."))

    def borrar(self):
        sel = self.marcados()
        if not sel:
            return
        r = QtWidgets.QMessageBox.question(self, "Borrar respaldos",
                                           f"¿Borrar {len(sel)} archivo(s) de la memoria del equipo? "
                                           "Hazlo solo si ya los bajaste.")
        if r != QtWidgets.QMessageBox.Yes:
            return
        for eq, nombre, *_ in sel:
            try:
                pedir(eq.ip, "/borrar?n=" + nombre, timeout=3)
            except Exception:  # noqa: BLE001
                pass
        self.cargar()


# ====================================================================== 2. Procesar sesión
class PestanaProcesar(QtWidgets.QWidget):
    def __init__(self, pestana_registro):
        super().__init__()
        self.reg = pestana_registro
        self.carpeta = None
        self.puntos = None
        self.fps = None
        self.trabajo = None

        izq = QtWidgets.QVBoxLayout()
        g1 = QtWidgets.QGroupBox("1. Sesión")
        f1 = QtWidgets.QFormLayout(g1)
        self.ed_carpeta = QtWidgets.QLineEdit(); b = QtWidgets.QPushButton(E.icono("carpeta"), " Elegir…"); b.clicked.connect(self.elegir_sesion)
        h = QtWidgets.QHBoxLayout(); h.addWidget(self.ed_carpeta); h.addWidget(b)
        f1.addRow("Carpeta de la sesión:", h)
        self.cb_imu = QtWidgets.QComboBox(); f1.addRow("Archivo de la IMU:", self.cb_imu)
        self.lbl_meta = QtWidgets.QLabel(); self.lbl_meta.setWordWrap(True); f1.addRow(self.lbl_meta)
        izq.addWidget(g1)

        g2 = QtWidgets.QGroupBox("2. Video de la cámara")
        f2 = QtWidgets.QFormLayout(g2)
        self.ed_video = QtWidgets.QLineEdit(); b2 = QtWidgets.QPushButton(E.icono("carpeta"), " Elegir…"); b2.clicked.connect(self.elegir_video)
        h2 = QtWidgets.QHBoxLayout(); h2.addWidget(self.ed_video); h2.addWidget(b2)
        f2.addRow("Video:", h2)
        self.sp_fps = QtWidgets.QDoubleSpinBox(); self.sp_fps.setRange(1, 240); self.sp_fps.setDecimals(3)
        self.sp_fps.setToolTip("Cuadros por segundo reales. El valor del archivo puede no ser exacto.")
        f2.addRow("Cuadros por segundo:", self.sp_fps)
        self.btn_mp = QtWidgets.QPushButton(E.icono("procesar"), " Extraer puntos con MediaPipe"); self.btn_mp.clicked.connect(self.extraer)
        self.barra = QtWidgets.QProgressBar()
        f2.addRow(self.btn_mp); f2.addRow(self.barra)
        izq.addWidget(g2)

        g3 = QtWidgets.QGroupBox("3. Sincronización (salto o inicio de la marcha)")
        f3 = QtWidgets.QFormLayout(g3)
        self.btn_sync = QtWidgets.QPushButton(E.icono("onda"), " Detectar la marca de sincronización"); self.btn_sync.clicked.connect(self.sincronizar)
        f3.addRow(self.btn_sync)
        self.sp_desfase = QtWidgets.QDoubleSpinBox(); self.sp_desfase.setRange(-600, 600); self.sp_desfase.setDecimals(3)
        self.sp_desfase.setSingleStep(0.01); self.sp_desfase.setSuffix(" s")
        self.sp_desfase.setToolTip("t_IMU = t_video + desfase. Se puede ajustar a mano mirando el gráfico.")
        self.sp_desfase.valueChanged.connect(self.dibujar_sync)
        f3.addRow("Desfase (t_IMU − t_video):", self.sp_desfase)
        self.lbl_sync = QtWidgets.QLabel(); self.lbl_sync.setWordWrap(True); f3.addRow(self.lbl_sync)
        izq.addWidget(g3)

        g4 = QtWidgets.QGroupBox("4. Frecuencia dominante")
        f4 = QtWidgets.QFormLayout(g4)
        self.sp_t0 = QtWidgets.QDoubleSpinBox(); self.sp_t1 = QtWidgets.QDoubleSpinBox()
        for s in (self.sp_t0, self.sp_t1):
            s.setRange(0, 100000); s.setDecimals(2); s.setSuffix(" s (tiempo del video)")
        f4.addRow("Desde:", self.sp_t0); f4.addRow("Hasta:", self.sp_t1)
        self.chk_giros = QtWidgets.QCheckBox("Sacar los giros, los ratos quietos y el pararse (con la IMU)")
        self.chk_giros.setChecked(True)
        self.chk_giros.setToolTip("Si la persona da la vuelta en el pasillo, el giro se detecta con el giroscopio de la "
                                  "IMU (sube a 100-200 °/s sobre el eje vertical) y se saca, con medio segundo de margen, "
                                  "de la IMU y del video. La frecuencia se calcula con los tramos rectos que quedan; la "
                                  "pasada es válida si suman al menos 6 s. En el gráfico de arriba los giros salen en rojo.")
        self.chk_giros.toggled.connect(self.dibujar_sync)
        f4.addRow(self.chk_giros)
        self.btn_calc = QtWidgets.QPushButton(E.icono("concordancia"), " Calcular y guardar"); self.btn_calc.clicked.connect(self.calcular)
        f4.addRow(self.btn_calc)
        self.lbl_res = QtWidgets.QLabel(); self.lbl_res.setWordWrap(True)
        self.lbl_res.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        f4.addRow(self.lbl_res)
        izq.addWidget(g4)
        self.btn_lote = QtWidgets.QPushButton(E.icono("procesar"), " Procesar todas las pasadas…")
        self.btn_lote.setToolTip("Recorre todas las pasadas del estudio o de las pruebas: extrae los puntos con "
                                 "MediaPipe si faltan, sincroniza con los relojes, usa la pasada completa y guarda. "
                                 "Al final muestra una tabla para revisar a mano solo las que salieron raras.")
        self.btn_lote.clicked.connect(lambda: VentanaLote(self).exec())
        izq.addWidget(self.btn_lote)
        izq.addStretch()

        der = QtWidgets.QVBoxLayout()
        self.g_sync = pg.PlotWidget(title="IMU (azul) y cadera en el video (naranja), alineadas")
        self.g_sync.setLabel("bottom", "tiempo del video (s)")
        self.c_imu = self.g_sync.plot(pen=pg.mkPen(AZUL, width=1))
        self.c_vid = self.g_sync.plot(pen=pg.mkPen(NARANJA, width=1.5))
        self.region = pg.LinearRegionItem(brush=pg.mkBrush(31, 95, 168, 30))
        self.region.sigRegionChangeFinished.connect(self.region_cambio)
        self.g_sync.addItem(self.region)
        self.g_esp = pg.PlotWidget(title="Espectros del tramo")
        self.g_esp.setLabel("bottom", "frecuencia (Hz)"); self.g_esp.setXRange(0, 4); self.g_esp.addLegend()
        self.e_imu = self.g_esp.plot(pen=pg.mkPen(AZUL, width=1.5), name="IMU")
        self.e_vid = self.g_esp.plot(pen=pg.mkPen(NARANJA, width=1.5), name="Cámara")
        der.addWidget(self.g_sync, 3); der.addWidget(self.g_esp, 2)
        for s in (self.sp_t0, self.sp_t1):
            s.valueChanged.connect(self.tramo_cambio)

        raiz = QtWidgets.QHBoxLayout(self)
        wi = QtWidgets.QWidget(); wi.setLayout(izq); wi.setMaximumWidth(520)
        sc = QtWidgets.QScrollArea(); sc.setWidget(wi); sc.setWidgetResizable(True); sc.setMaximumWidth(540)
        raiz.addWidget(sc); raiz.addLayout(der, 1)

    # ------------------------------------------------------------------ sesión y video
    def elegir_sesion(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Carpeta de la sesión", self.reg.ed_base.text())
        if d:
            self.abrir_sesion(Path(d))

    def abrir_sesion(self, carpeta):
        self.carpeta = carpeta
        self.ed_carpeta.setText(str(carpeta))
        self.cb_imu.clear()
        self.cb_imu.addItems(sorted(p.name for p in carpeta.glob("*imu_*.csv")))
        meta = carpeta / "sesion.json"
        if meta.exists():
            m = json.loads(meta.read_text(encoding="utf-8"))
            self.lbl_meta.setText(f"{m['participante']} · {m['condicion']} · repetición {m['repeticion']} · "
                                  f"{m['duracion_s']} s · {m['inicio']}")
        else:
            self.lbl_meta.setText("Sin sesion.json (carpeta creada a mano).")
        self.puntos = None
        videos = sorted(carpeta.glob("*video_*.mp4"))
        if videos and not self.ed_video.text().startswith(str(carpeta)):
            self.ed_video.setText(str(videos[0]))
            info_v = carpeta / (videos[0].stem + ".json")
            try:
                fps_real = json.loads(info_v.read_text(encoding="utf-8")).get("fps_real")
                if fps_real:
                    self.sp_fps.setValue(round(float(fps_real), 2))
            except Exception:  # noqa: BLE001
                pass
            if len(videos) > 1:
                self.ed_video.setToolTip("Esta sesión tiene varios videos:\n" + "\n".join(v.name for v in videos) +
                                         "\nUsa «Elegir…» para cambiar de cámara.")
        pts = carpeta / "puntos_video.csv"
        if pts.exists():
            self.puntos = pd.read_csv(pts)
            info = carpeta / "video.json"
            if info.exists():
                vi = json.loads(info.read_text(encoding="utf-8"))
                self.ed_video.setText(vi.get("video", ""))
                self.sp_fps.setValue(vi.get("fps", 30))
            self.barra.setValue(100)
            self.sincronizar()
        res = carpeta / "resultado.json"
        if res.exists():
            r = json.loads(res.read_text(encoding="utf-8"))
            self.sp_desfase.setValue(r.get("desfase_s", 0))
            self.fijar_tramo(r.get("t0_video_s", 0), r.get("t1_video_s", 0))
            d_reloj = self.desfase_reloj()
            if d_reloj is not None and abs(r.get("desfase_s", 0) - d_reloj) > A.TOLERANCIA_SALTO_S:
                # resultado calculado con la versión que emparejaba pasos como saltos: se corrige el desfase
                self.sincronizar()               # también propone de nuevo el tramo (toda la pasada)
                self.lbl_sync.setText(self.lbl_sync.text() + f" ⚠ El resultado guardado usaba {r.get('desfase_s', 0):+.3f} s, "
                                      "que estaba corrido: vuelve a calcular esta sesión.")

    def elegir_video(self):
        a, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Video de la cámara", str(self.carpeta or ""),
                                                     "Videos (*.mp4 *.mov *.avi *.mkv);;Todos (*.*)")
        if a:
            self.ed_video.setText(a)
            try:
                import cv2
                cap = cv2.VideoCapture(a); fps = cap.get(cv2.CAP_PROP_FPS); cap.release()
                if fps:
                    self.sp_fps.setValue(fps)
            except Exception:
                pass

    def extraer(self):
        if not self.carpeta or not self.ed_video.text():
            QtWidgets.QMessageBox.information(self, "Falta información", "Elige la sesión y el video.")
            return
        modelo = ruta_modelo()
        if modelo is None:
            a, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Modelo de MediaPipe (pose_landmarker_full.task)", "", "*.task")
            if not a:
                return
            configuracion().setValue("modelo", a)
            modelo = Path(a)
        video = self.ed_video.text()
        self.btn_mp.setEnabled(False)
        self.barra.setValue(0)

        def tarea(tr):
            return A.extraer_puntos(video, modelo, progreso=lambda i, n: tr.progreso.emit(i, n, ""),
                                    cancelar=lambda: tr.cancelado)

        self.trabajo = Trabajo(tarea)
        self.trabajo.progreso.connect(lambda i, n, _: self.barra.setValue(int(100 * i / n) if n else 0))
        self.trabajo.listo.connect(self.puntos_listos)
        self.trabajo.fallo.connect(lambda e: (QtWidgets.QMessageBox.critical(self, "Error en MediaPipe", e),
                                              self.btn_mp.setEnabled(True)))
        self.trabajo.start()

    def puntos_listos(self, df):
        self.btn_mp.setEnabled(True)
        self.barra.setValue(100)
        self.puntos = df
        df.to_csv(self.carpeta / "puntos_video.csv", index=False, float_format="%.5f")
        (self.carpeta / "video.json").write_text(json.dumps(
            {"video": self.ed_video.text(), "fps": self.sp_fps.value(), "fps_archivo": df.attrs.get("fps")},
            indent=2, ensure_ascii=False), encoding="utf-8")
        detectados = df["cadera_izq_y"].notna().mean() * 100 if "cadera_izq_y" in df else 0
        self.lbl_sync.setText(f"MediaPipe detectó a la persona en el {detectados:.0f} % de los cuadros.")
        self.sincronizar()

    # ------------------------------------------------------------------ sincronización
    def datos_imu(self):
        if not self.carpeta or not self.cb_imu.currentText():
            return None
        return A.leer_imu(self.carpeta / self.cb_imu.currentText())

    def desfase_reloj(self):
        """t_IMU = t_video + desfase según los relojes de sesion.json (None si no están)."""
        try:
            meta = json.loads((self.carpeta / "sesion.json").read_text(encoding="utf-8"))
            return A.desfase_por_reloj(meta, self.cb_imu.currentText(), Path(self.ed_video.text()).name)
        except Exception:
            return None

    def sincronizar(self):
        imu = self.datos_imu()
        if imu is None or self.puntos is None:
            return
        t, acc = imu
        fps = self.sp_fps.value()
        pts = self.puntos.copy(); pts["tiempo_s"] = self.tiempos_video()
        si = A.saltos_imu(t, acc)
        sv = A.saltos_video(pts, fps)
        d_reloj = self.desfase_reloj()
        if d_reloj is not None:
            # El reloj guardado al grabar manda; los saltos solo lo afinan si calzan cerca. Antes se emparejaba
            # el primer golpe de la IMU con el primer salto del video, y los pasos fuertes (sobre 1,6 g)
            # corrían el desfase varios segundos.
            # En un giro el tronco cambia de forma en el video (sobre todo si el celular quedó de lado) y puede
            # parecer un salto: lo que cae en un giro de la IMU no se usa para sincronizar.
            gyr = A.leer_giroscopio(self.carpeta / self.cb_imu.currentText())
            if gyr is not None and len(sv):
                giros = [(a - d_reloj - 1.0, b - d_reloj + 1.0) for a, b in A.giros_imu(t, acc, gyr)]
                sv = np.array([x for x in sv if not any(a <= x <= b for a, b in giros)])
            d, n = A.afinar_con_saltos(d_reloj, si, sv)
            if n == 0:
                sv = np.array([])      # lo que parecía salto en el video no calzó con la IMU: no se usa
            txt = (f"Desfase por los relojes de la sesión: {d_reloj:+.3f} s"
                   + (f"; afinado con {n} salto(s): {d:+.3f} s." if n else
                      " (no hubo saltos que calzaran; se usa el del reloj)."))
            self.sp_desfase.setValue(d)
            self.lbl_sync.setText(txt)
            d = None; disp = None
            txt = self.lbl_sync.text() + " "
        else:
            d, disp = A.desfase_por_saltos(si, sv)
            txt = f"Sin relojes en sesion.json. Saltos en la IMU: {len(si)} · en el video: {len(sv)}. "
        if d is None and d_reloj is None:
            txt += "No se pudieron emparejar; ajusta el desfase a mano."
        elif d is not None:
            self.sp_desfase.setValue(d)
            txt += f"Desfase {d:.3f} s" + (f" (dispersión entre saltos {disp * 1000:.0f} ms)" if disp is not None else "")
            if disp is not None and disp > 0.1:
                txt += " ⚠ revisa a mano."
        self.lbl_sync.setText(txt)
        # tramo por defecto: desde 1 s después del último salto hasta el último cuadro válido
        tv, y, malo = A.cadera_cruda(pts)
        ok = np.flatnonzero(~malo)
        if len(ok):
            t0 = (sv[-1] + 1.0) if len(sv) else tv[ok[0]]
            self.fijar_tramo(max(t0, tv[ok[0]]), tv[ok[-1]])
        self.dibujar_sync()

    def tiempos_video(self):
        """Tiempos del video con el fps elegido (puede diferir del archivo)."""
        n = self.puntos["cuadro"].to_numpy()
        return n / self.sp_fps.value()

    def dibujar_sync(self):
        imu = self.datos_imu()
        if imu is None or self.puntos is None:
            return
        t, acc = imu
        tt, v, _ = A.senal_imu(t, acc)
        d = self.sp_desfase.value()
        tv_imu = tt - d
        s = np.std(v) or 1
        self.c_imu.setData(tv_imu, v / s)
        pts = self.puntos.copy(); pts["tiempo_s"] = self.tiempos_video()
        tv, y, malo = A.cadera_cruda(pts)
        yv = y - np.nanmedian(y)
        sy = 1.4826 * np.nanmedian(np.abs(yv)) or np.nanstd(yv) or 1   # escala robusta: un giro no aplana la marcha
        self.c_vid.setData(tv, np.clip(np.nan_to_num(yv / sy), -4, 4) + 4, connect="finite")
        # giros detectados con la IMU, en el tiempo del video (franjas rojas)
        for z in getattr(self, "zonas_giro", []):
            self.g_sync.removeItem(z)
        self.zonas_giro = []
        gyr = A.leer_giroscopio(self.carpeta / self.cb_imu.currentText()) if self.carpeta else None
        if gyr is not None and self.chk_giros.isChecked():
            for a, b in A.giros_imu(t, acc, gyr):
                z = pg.LinearRegionItem((a - d, b - d), movable=False, brush=pg.mkBrush(200, 40, 40, 45),
                                        pen=pg.mkPen(None))
                self.g_sync.addItem(z); self.zonas_giro.append(z)
            try:
                sentado = json.loads((self.carpeta / "sesion.json").read_text(encoding="utf-8")).get(
                    "inicio_posicion") == "sentado"
            except Exception:  # noqa: BLE001
                sentado = False
            if sentado:                                 # pararse de la silla y volver a sentarse (morado)
                for a, b in A.levantarse_imu(t, acc, gyr):
                    z = pg.LinearRegionItem((a - d, b - d), movable=False, brush=pg.mkBrush(130, 60, 170, 55),
                                            pen=pg.mkPen(None))
                    self.g_sync.addItem(z); self.zonas_giro.append(z)
            for a, b in A.quieto_imu(tt, v):          # de pie quieto: tampoco es marcha (gris)
                z = pg.LinearRegionItem((a - d, b - d), movable=False, brush=pg.mkBrush(120, 120, 120, 45),
                                        pen=pg.mkPen(None))
                self.g_sync.addItem(z); self.zonas_giro.append(z)
        self.tramo_cambio()

    def fijar_tramo(self, t0, t1):
        for sp, v in ((self.sp_t0, t0), (self.sp_t1, t1)):
            sp.blockSignals(True); sp.setValue(v); sp.blockSignals(False)
        self.region.blockSignals(True); self.region.setRegion((t0, t1)); self.region.blockSignals(False)

    def tramo_cambio(self, _=None):
        if self.sp_t1.value() > self.sp_t0.value():
            self.region.blockSignals(True)
            self.region.setRegion((self.sp_t0.value(), self.sp_t1.value()))
            self.region.blockSignals(False)

    def region_cambio(self):
        a, b = self.region.getRegion()
        self.sp_t0.blockSignals(True); self.sp_t1.blockSignals(True)
        self.sp_t0.setValue(a); self.sp_t1.setValue(b)
        self.sp_t0.blockSignals(False); self.sp_t1.blockSignals(False)

    # ------------------------------------------------------------------ cálculo
    def calcular(self, silencioso=False):
        """Calcula y guarda la pasada abierta. Con silencioso=True (Procesar todas) no abre ventanas: un problema
        se lanza como excepción y devuelve la fila guardada."""
        imu = self.datos_imu()
        if imu is None or self.puntos is None:
            if silencioso:
                raise ValueError("faltan la IMU o los puntos del video")
            QtWidgets.QMessageBox.information(self, "Falta información", "Necesitas la IMU y los puntos del video.")
            return
        t, acc = imu
        fps = self.sp_fps.value()
        d = self.sp_desfase.value()
        t0, t1 = self.sp_t0.value(), self.sp_t1.value()
        pts = self.puntos.copy(); pts["tiempo_s"] = self.tiempos_video()
        gyr = A.leer_giroscopio(self.carpeta / self.cb_imu.currentText())
        meta = {}
        if (self.carpeta / "sesion.json").exists():
            meta = json.loads((self.carpeta / "sesion.json").read_text(encoding="utf-8"))
        sentado = meta.get("inicio_posicion") == "sentado"
        detalle = {"n_giros": 0, "giros_video_s": [], "tramos_rectos_video_s": [], "duracion_recta_s": None,
                   "levantarse_video_s": []}
        try:
            if self.chk_giros.isChecked() and gyr is not None:
                # los giros (y, si partió sentado, el pararse) se detectan con el giroscopio de la IMU y se sacan
                # de las dos señales
                rv, ri, detalle = A.frecuencias_sin_giros(t, acc, gyr, pts, fps, (t0, t1), d, sentado=sentado)
            else:
                rv = A.frecuencia_video(pts, fps, ventana=(t0, t1))
                # el mismo tramo, en el tiempo de la IMU
                ri = A.frecuencia_imu(t, acc, ventana=(rv["t_inicio_s"] + d, rv["t_fin_s"] + d))
        except Exception as e:
            if silencioso:
                raise
            QtWidgets.QMessageBox.warning(self, "No se pudo calcular", str(e))
            return
        fila = {
            "sesion": meta.get("sesion", self.carpeta.name), "participante": meta.get("participante", ""),
            "condicion": meta.get("condicion", ""), "repeticion": meta.get("repeticion", ""),
            "equipo_imu": self.cb_imu.currentText(),
            "frec_camara_hz": rv["frec_dominante_hz"], "frec_imu_hz": ri["frec_dominante_hz"],
            "diferencia_hz": rv["frec_dominante_hz"] - ri["frec_dominante_hz"],
            "cadencia_camara_pasos_min": rv["cadencia_conteo_pasos_min"], "cadencia_imu_pasos_min": ri["cadencia_conteo_pasos_min"],
            "corregida_camara": rv["corregida"], "corregida_imu": ri["corregida"],
            "valida_camara": rv["valida"], "descartada_imu": ri["descartada"],
            "pct_cuadros_perdidos": rv["pct_cuadros_perdidos"], "duracion_s": rv["duracion_s"],
            "eje_vertical_imu": ri["eje_vertical"], "desfase_s": d, "t0_video_s": t0, "t1_video_s": t1, "fps": fps,
            "valida": bool(rv["valida"] and not ri["descartada"]),
            "riesgo_camara": rv["frec_dominante_hz"] < A.UMBRAL_RIESGO_HZ, "riesgo_imu": ri["frec_dominante_hz"] < A.UMBRAL_RIESGO_HZ,
            "n_giros": detalle["n_giros"], "duracion_recta_s": detalle["duracion_recta_s"],
            "tramos_rectos_video_s": json.dumps(detalle["tramos_rectos_video_s"]),
            "angulo_video_grados": round(A.angulo_tronco(pts), 1),
            "inicio_posicion": meta.get("inicio_posicion", ""), "largo_m": meta.get("largo_m", ""),
            "levantarse_video_s": json.dumps(detalle.get("levantarse_video_s", [])),
            "version_analisis": A.VERSION_ANALISIS,
            "procesado": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        (self.carpeta / "resultado.json").write_text(json.dumps(fila, indent=2, ensure_ascii=False, default=float), encoding="utf-8")
        if RG.es_prueba(self.carpeta):      # las pruebas no se suman a los resultados del estudio
            tabla = Path(self.reg.ed_base.text()) / RG.CARPETA_PRUEBAS / "resultados_pruebas.csv"
        else:
            tabla = Path(self.reg.ed_base.text()) / "resultados_etapa2.csv"
        try:
            tabla.parent.mkdir(parents=True, exist_ok=True)
            previo = pd.read_csv(tabla) if tabla.exists() else pd.DataFrame()
            if len(previo):
                previo = previo[~((previo["sesion"] == fila["sesion"]) & (previo["equipo_imu"] == fila["equipo_imu"]))]
            pd.concat([previo, pd.DataFrame([fila])], ignore_index=True).to_csv(tabla, index=False)
            guardado = f"Guardado en {tabla.name} y resultado.json."
        except PermissionError:
            guardado = f"⚠ No se pudo escribir {tabla} (¿está abierto en Excel?). Quedó en resultado.json."
        aviso = ""
        if detalle.get("levantarse_video_s"):
            aviso += "<br>Partió sentado: se sacó el momento de pararse" + (
                " y el de volver a sentarse." if len(detalle["levantarse_video_s"]) > 1 else ".")
        if abs(fila["angulo_video_grados"]) > A.ANGULO_GIRADO:
            aviso += (f"<br>⚠ En el video la persona aparece girada {fila['angulo_video_grados']:.0f}° (celular de lado). "
                      "Se corrigió usando el eje del tronco; para las próximas pasadas, deja el celular derecho.")
        if fila["condicion"] != "caminata_1min":
            aviso = f"\n(El umbral de {A.UMBRAL_RIESGO_HZ:.2f} Hz se aplica solo a la caminata de 1 minuto.)"
        self.lbl_res.setText(
            f"<b>Cámara:</b> {rv['frec_dominante_hz']:.3f} Hz ({rv['frec_dominante_hz'] * 60:.0f} pasos/min)"
            f"{' · corregida por la regla de errores gruesos' if rv['corregida'] else ''}<br>"
            f"<b>IMU:</b> {ri['frec_dominante_hz']:.3f} Hz (eje {ri['eje_vertical']})"
            f"{' · corregida' if ri['corregida'] else ''}<br>"
            f"<b>Diferencia:</b> {fila['diferencia_hz']:+.3f} Hz · "
            + (f"{detalle['n_giros']} giro(s) excluido(s), {rv['duracion_s']:.1f} s de tramo recto · "
               if detalle["n_giros"] else f"tramo {rv['duracion_s']:.1f} s · ") +
            f"cuadros perdidos {rv['pct_cuadros_perdidos']:.1f} %<br>"
            f"<b>{'Válida' if fila['valida'] else 'NO válida'}</b> · {guardado}{aviso}")
        # espectros
        try:
            if detalle.get("segmentos_imu"):          # los mismos tramos rectos que se usaron en el cálculo
                f, p, _ = A.espectro_segmentos(detalle["segmentos_imu"], A.FS_IMU)
                f2, p2, _ = A.espectro_segmentos(detalle["segmentos_video"], fps)
            else:
                _, vimu, _ = A.senal_imu(t, acc, (rv["t_inicio_s"] + d, rv["t_fin_s"] + d))
                f, p = A.welch(vimu, A.FS_IMU)
                _, yv, _ = A.senal_cadera(pts, fps, (t0, t1))
                f2, p2 = A.welch(yv, fps)
            m = f <= 4; m2 = f2 <= 4
            self.e_imu.setData(f[m], p[m] / p[m].max())
            self.e_vid.setData(f2[m2], p2[m2] / p2[m2].max())
        except Exception:
            pass
        return fila


class VentanaCamarasUSB(QtWidgets.QDialog):
    """Elegir qué cámaras conectadas al PC se usan, en qué posición y con qué calidad."""

    def __init__(self, reg):
        super().__init__(reg)
        self.reg = reg
        self.setWindowTitle("Cámaras USB del PC")
        self.resize(720, 380)
        lay = QtWidgets.QVBoxLayout(self)
        txt = QtWidgets.QLabel(
            "Una cámara conectada al PC (USB o la integrada del notebook) se usa igual que un celular cámara: aparece "
            "en la tabla, graba al iniciar el registro y el video queda junto al de la IMU, con el reloj del PC. "
            "Recomendado: 720p a 30 cps; 1080p o 60 cps solo si el PC no se pone lento. Con poca luz muchas webcams "
            "bajan a 15 cps (la app guarda la hora de cada cuadro y lo avisa).")
        txt.setWordWrap(True); lay.addWidget(txt)
        self.tabla = QtWidgets.QTableWidget(0, 4)
        self.tabla.setHorizontalHeaderLabels(["Usar", "Cámara", "Posición", "Calidad"])
        self.tabla.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        self.tabla.verticalHeader().setVisible(False)
        lay.addWidget(self.tabla, 1)
        self.lbl = QtWidgets.QLabel(""); self.lbl.setWordWrap(True); lay.addWidget(self.lbl)
        h = QtWidgets.QHBoxLayout()
        self.btn_buscar = QtWidgets.QPushButton(E.icono("actualizar"), " Buscar cámaras")
        self.btn_buscar.clicked.connect(self.buscar)
        self.btn_ok = QtWidgets.QPushButton("Aplicar"); self.btn_ok.clicked.connect(self.aplicar)
        self.btn_ver = QtWidgets.QPushButton(E.icono("camara"), " Ver lo que ve la cámara")
        self.btn_ver.setToolTip("Imagen en vivo para ubicar la cámara, con aviso de si se ve el cuerpo completo")
        self.btn_ver.clicked.connect(self.ver)
        b = QtWidgets.QPushButton("Cerrar"); b.clicked.connect(self.close)
        h.addWidget(self.btn_buscar); h.addWidget(self.btn_ver); h.addStretch(); h.addWidget(self.btn_ok); h.addWidget(b)
        lay.addLayout(h)
        self.filas = []                                # (índice, texto, posición, calidad, activa)
        for i, cam in sorted(self.reg.usb.activas.items()):
            self.filas.append((i, f"Cámara USB {i} ({cam.resolucion})", cam.posicion, cam.calidad, True))
        self.pintar()
        if not self.filas:
            self.buscar()

    def ver(self):
        activas = self.reg.usb.activas
        if not activas:
            self.lbl.setText("Primero activa una cámara (márcala y toca Aplicar).")
            return
        r = self.tabla.currentRow()
        i = self.filas[r][0] if 0 <= r < len(self.filas) and self.filas[r][0] in activas else sorted(activas)[0]
        VentanaVistaUSB(self, activas[i]).exec()

    def pintar(self):
        self.tabla.setRowCount(len(self.filas))
        for r, (i, texto, pos, cal, activa) in enumerate(self.filas):
            chk = QtWidgets.QCheckBox(); chk.setChecked(activa); self.tabla.setCellWidget(r, 0, chk)
            self.tabla.setItem(r, 1, QtWidgets.QTableWidgetItem(texto + ("  · activa" if i in self.reg.usb.activas else "")))
            cb = QtWidgets.QComboBox(); cb.addItems(CU.POSICIONES); cb.setCurrentText(pos); self.tabla.setCellWidget(r, 2, cb)
            cq = QtWidgets.QComboBox(); cq.addItems(list(CU.CALIDADES)); cq.setCurrentText(cal); self.tabla.setCellWidget(r, 3, cq)

    def buscar(self):
        self.btn_buscar.setEnabled(False); self.btn_ok.setEnabled(False)
        self.lbl.setText("Buscando cámaras conectadas al PC… (unos segundos)")
        ocupadas = set(self.reg.usb.activas)
        self._t = Trabajo(lambda _t: CU.listar_camaras(ocupadas=ocupadas))
        self._t.listo.connect(self.encontradas)
        self._t.fallo.connect(lambda e: (self.lbl.setText("No se pudo buscar: " + e.strip().splitlines()[-1]),
                                         self.btn_buscar.setEnabled(True), self.btn_ok.setEnabled(True)))
        self._t.start()

    def encontradas(self, lista):
        ya = {f[0] for f in self.filas}
        for c in lista:
            if c["indice"] not in ya:
                self.filas.append((c["indice"], f"Cámara USB {c['indice']} ({c['ancho']}x{c['alto']})",
                                   "frontal", CU.CALIDAD_DEFECTO, False))
        self.pintar()
        self.lbl.setText(f"{len(lista)} cámara(s) disponible(s). Marca las que quieras usar y toca Aplicar." if lista
                         else "No encontré cámaras libres. Revisa el cable, o cierra otros programas que la estén usando "
                              "(Teams, Zoom, la app Cámara de Windows).")
        self.btn_buscar.setEnabled(True); self.btn_ok.setEnabled(True)

    def aplicar(self):
        if self.reg.registro is not None:
            self.lbl.setText("Hay un registro en curso: detenlo antes de cambiar las cámaras.")
            return
        elegidas = []
        for r, (i, *_resto) in enumerate(self.filas):
            if self.tabla.cellWidget(r, 0).isChecked():
                elegidas.append({"indice": i, "posicion": self.tabla.cellWidget(r, 2).currentText(),
                                 "calidad": self.tabla.cellWidget(r, 3).currentText()})
        configuracion().setValue("camaras_usb", json.dumps(elegidas))
        self.btn_ok.setEnabled(False); self.btn_buscar.setEnabled(False)
        self.lbl.setText("Abriendo las cámaras…")
        gestor = self.reg.usb

        def hacer(_t):
            msgs = []
            quiero = {e["indice"]: e for e in elegidas}
            for i in list(gestor.activas):
                cam = gestor.activas[i]
                e = quiero.get(i)
                if e is None or e["posicion"] != cam.posicion or e["calidad"] != cam.calidad:
                    gestor.desactivar(i)
                    if e is None:
                        msgs.append(f"Cámara USB {i} desactivada.")
            for i, e in quiero.items():
                if i not in gestor.activas:
                    try:
                        cam = gestor.activar(i, e["posicion"], e["calidad"])
                        msgs.append(f"Cámara USB {i} activa: {e['posicion']}, {cam.resolucion}.")
                    except Exception as ex:  # noqa: BLE001
                        msgs.append(f"No se pudo abrir la cámara USB {i}: {ex}")
            return msgs

        self._t = Trabajo(hacer)
        self._t.listo.connect(self.aplicado)
        self._t.start()

    def aplicado(self, msgs):
        for m in msgs:
            self.reg.escribir(m)
        self.lbl.setText(" ".join(msgs) or "Sin cambios.")
        self.filas = [(i, t.split("  · ")[0], self.tabla.cellWidget(r, 2).currentText(),
                       self.tabla.cellWidget(r, 3).currentText(), self.tabla.cellWidget(r, 0).isChecked())
                      for r, (i, t, *_x) in enumerate(self.filas)]
        self.pintar()
        self.btn_ok.setEnabled(True); self.btn_buscar.setEnabled(True)


class VentanaVistaUSB(QtWidgets.QDialog):
    """Imagen en vivo de una cámara USB para ubicarla. Encima dibuja el esqueleto que ve MediaPipe y dice si
    entra el cuerpo completo. No graba nada; mientras hay un registro en curso no muestra imagen."""

    def __init__(self, padre, cam):
        super().__init__(padre)
        self.cam = cam
        self.setWindowTitle(f"{cam.nombre} · {cam.posicion} · {cam.resolucion}")
        self.resize(760, 560)
        lay = QtWidgets.QVBoxLayout(self)
        self.img = QtWidgets.QLabel("Esperando imagen…"); self.img.setAlignment(QtCore.Qt.AlignCenter)
        self.img.setMinimumSize(640, 400); lay.addWidget(self.img, 1)
        self.estado = QtWidgets.QLabel(""); self.estado.setWordWrap(True)
        self.estado.setStyleSheet("font-size:14px;font-weight:600"); lay.addWidget(self.estado)
        ayuda = QtWidgets.QLabel("Párate donde empieza y donde termina el tramo que se va a analizar: en los dos "
                                 "puntos debería decir «Cuerpo completo». La cámara va a la altura de la cadera "
                                 "(≈ 1 m), en trípode y sin luz fuerte detrás de la persona.")
        ayuda.setWordWrap(True); lay.addWidget(ayuda)
        self.chk_mp = QtWidgets.QCheckBox("Revisar con MediaPipe si se ve el cuerpo completo")
        self.chk_mp.setChecked(ruta_modelo() is not None); lay.addWidget(self.chk_mp)
        b = QtWidgets.QPushButton("Cerrar"); b.clicked.connect(self.close); lay.addWidget(b, 0, QtCore.Qt.AlignRight)
        self.revisor, self.ult_rev, self.resultado = None, 0.0, None
        self.timer = QtCore.QTimer(self); self.timer.timeout.connect(self.actualizar); self.timer.start(150)

    def actualizar(self):
        import cv2
        if self.cam.grabando:
            self.img.setText("La cámara está grabando un registro: la vista vuelve al terminar.")
            return
        jpg = self.cam.vista(0.5)
        if not jpg:
            return
        bgr = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:
            return
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        if self.chk_mp.isChecked() and time.time() - self.ult_rev > 0.6:
            self.ult_rev = time.time()
            try:
                if self.revisor is None:
                    modelo = ruta_modelo()
                    self.revisor = A.RevisorEncuadre(modelo) if modelo else None
                self.resultado = self.revisor.revisar(rgb) if self.revisor else None
            except Exception as e:  # noqa: BLE001
                self.resultado = {"persona": False, "puntos": [], "texto": f"MediaPipe no disponible: {e}"}
        h, w = rgb.shape[:2]
        if self.chk_mp.isChecked() and self.resultado:
            pts = self.resultado.get("puntos") or []
            color = (40, 170, 90) if self.resultado.get("completo") else (230, 120, 30)
            for a_, b_ in A.RevisorEncuadre.UNIONES:
                if a_ < len(pts) and b_ < len(pts) and pts[a_][2] > 0.3 and pts[b_][2] > 0.3:
                    cv2.line(rgb, (int(pts[a_][0] * w), int(pts[a_][1] * h)), (int(pts[b_][0] * w), int(pts[b_][1] * h)),
                             color, 3)
            ok = self.resultado.get("completo")
            self.estado.setText(("✓ " if ok else "⚠ ") + self.resultado["texto"])
            self.estado.setStyleSheet(f"font-size:14px;font-weight:600;color:{'#1a7f37' if ok else '#B26B00'}")
        elif not self.chk_mp.isChecked():
            self.estado.setText("")
        cv2.line(rgb, (w // 2, 0), (w // 2, h), (200, 200, 200), 1)            # guía: centro de la imagen
        qimg = QtGui.QImage(rgb.data, w, h, 3 * w, QtGui.QImage.Format_RGB888).copy()
        self.img.setPixmap(QtGui.QPixmap.fromImage(qimg).scaled(self.img.size(), QtCore.Qt.KeepAspectRatio,
                                                                 QtCore.Qt.SmoothTransformation))

    def closeEvent(self, e):
        self.timer.stop()
        if self.revisor is not None:
            self.revisor.cerrar()
        super().closeEvent(e)


class VentanaLote(QtWidgets.QDialog):
    """Procesar todas las pasadas de una vez, con los mismos pasos que a mano."""
    COLS = ["Pasada", "Parte", "Estado", "Cámara (Hz)", "IMU (Hz)", "Diferencia", "Detalle"]

    def __init__(self, procesar):
        super().__init__(procesar)
        self.pp = procesar
        self.setWindowTitle("Procesar todas las pasadas")
        self.resize(980, 560)
        self.cancelado = False
        lay = QtWidgets.QVBoxLayout(self)
        f = QtWidgets.QFormLayout()
        self.cb_fuente = QtWidgets.QComboBox()
        self.cb_fuente.addItem("Pruebas (_pruebas)", "prueba")
        self.cb_fuente.addItem("Estudio", "estudio")
        if self.pp.reg.tipo() != "prueba":
            self.cb_fuente.setCurrentIndex(1)
        f.addRow("Qué pasadas:", self.cb_fuente)
        self.chk_todas = QtWidgets.QCheckBox("Recalcular también las que ya están procesadas con esta versión")
        self.chk_mp = QtWidgets.QCheckBox("Extraer los puntos con MediaPipe en las que no los tienen (tarda lo que dura "
                                          "cada video)")
        self.chk_mp.setChecked(True)
        f.addRow(self.chk_todas); f.addRow(self.chk_mp)
        lay.addLayout(f)
        self.lbl = QtWidgets.QLabel("Usa el desfase de los relojes de la sesión y la pasada completa, sin giros, "
                                    "ratos quietos ni el momento de pararse. Lo que salga raro, revísalo a mano.")
        self.lbl.setWordWrap(True); lay.addWidget(self.lbl)
        self.tabla = QtWidgets.QTableWidget(0, len(self.COLS))
        self.tabla.setHorizontalHeaderLabels(self.COLS)
        self.tabla.horizontalHeader().setStretchLastSection(True)
        self.tabla.setColumnWidth(0, 190)
        self.tabla.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        lay.addWidget(self.tabla, 1)
        self.barra = QtWidgets.QProgressBar(); lay.addWidget(self.barra)
        h = QtWidgets.QHBoxLayout()
        self.btn_ir = QtWidgets.QPushButton(E.icono("procesar"), " Procesar"); self.btn_ir.clicked.connect(self.procesar)
        self.btn_parar = QtWidgets.QPushButton("Detener"); self.btn_parar.setEnabled(False)
        self.btn_parar.clicked.connect(lambda: setattr(self, "cancelado", True))
        b = QtWidgets.QPushButton("Cerrar"); b.clicked.connect(self.close)
        h.addWidget(self.btn_ir); h.addWidget(self.btn_parar); h.addStretch(); h.addWidget(b)
        lay.addLayout(h)

    def pasadas(self):
        """Carpetas <participante>/<sesión> con sesion.json (las pruebas en _pruebas; el estudio, fuera de las
        carpetas que empiezan con _ como _pruebas y _descartadas)."""
        base = Path(self.pp.reg.ed_base.text())
        if self.cb_fuente.currentData() == "prueba":
            salida = [s.parent for s in (base / RG.CARPETA_PRUEBAS).glob("*/*/sesion.json")]
        else:
            salida = [s.parent for s in base.glob("*/*/sesion.json")
                      if not s.parent.relative_to(base).parts[0].startswith("_")]
        def orden(c):
            m = leer_json_seguro(c / "sesion.json")
            return (str(m.get("participante", "")), str(m.get("condicion", "")), int(m.get("repeticion", 0) or 0))
        return sorted(salida, key=orden)

    def fila_tabla(self, valores, color=None):
        r = self.tabla.rowCount(); self.tabla.insertRow(r)
        for k, v in enumerate(valores):
            it = QtWidgets.QTableWidgetItem(str(v))
            if color:
                it.setForeground(QtGui.QColor(color))
            self.tabla.setItem(r, k, it)
        self.tabla.scrollToBottom()

    def extraer_esperando(self, video):
        modelo = ruta_modelo()
        if modelo is None:
            raise ValueError("falta el modelo de MediaPipe: extrae una pasada a mano primero para elegirlo")
        lazo = QtCore.QEventLoop()
        res = {}
        tr = Trabajo(lambda t: A.extraer_puntos(str(video), modelo, cancelar=lambda: self.cancelado))
        tr.listo.connect(lambda df: (res.update(df=df), lazo.quit()))
        tr.fallo.connect(lambda e: (res.update(error=e), lazo.quit()))
        tr.start(); lazo.exec(); tr.wait()
        if "error" in res:
            raise ValueError("MediaPipe: " + res["error"].strip().splitlines()[-1])
        return res["df"]

    def procesar(self):
        pasadas = self.pasadas()
        if not pasadas:
            self.lbl.setText("No encontré pasadas en esa carpeta. Revisa la carpeta de datos en la pestaña Registro.")
            return
        self.tabla.setRowCount(0); self.cancelado = False
        self.btn_ir.setEnabled(False); self.btn_parar.setEnabled(True)
        self.barra.setRange(0, len(pasadas))
        cuenta = {"ok": 0, "no": 0, "error": 0, "saltada": 0}
        for i, c in enumerate(pasadas):
            if self.cancelado:
                break
            self.barra.setValue(i)
            self.lbl.setText(f"Procesando {c.name} ({i + 1} de {len(pasadas)})…")
            QtWidgets.QApplication.processEvents()
            meta = leer_json_seguro(c / "sesion.json")
            parte = {"sentado": "sentado", "de_pie": "de pie"}.get(meta.get("inicio_posicion"), "")
            previo = leer_json_seguro(c / "resultado.json")
            if (previo.get("version_analisis") == A.VERSION_ANALISIS and not self.chk_todas.isChecked()):
                self.fila_tabla([c.name, parte, "ya estaba", f"{previo.get('frec_camara_hz', 0):.3f}",
                                 f"{previo.get('frec_imu_hz', 0):.3f}", f"{previo.get('diferencia_hz', 0):+.3f}",
                                 "procesada con esta versión"], "#777")
                cuenta["saltada"] += 1
                continue
            try:
                if not list(c.glob("*imu_*.csv")):
                    raise ValueError("no tiene archivo de la IMU")
                videos = sorted(c.glob("*video_*.mp4"))
                if not (c / "puntos_video.csv").exists():
                    if not videos:
                        raise ValueError("no tiene video")
                    if not self.chk_mp.isChecked():
                        raise ValueError("faltan los puntos de MediaPipe")
                    self.lbl.setText(f"{c.name}: extrayendo los puntos con MediaPipe…")
                    QtWidgets.QApplication.processEvents()
                    df = self.extraer_esperando(videos[0])
                    fps = leer_json_seguro(c / (videos[0].stem + ".json")).get("fps_real") or df.attrs.get("fps") or 30
                    df.to_csv(c / "puntos_video.csv", index=False, float_format="%.5f")
                    (c / "video.json").write_text(json.dumps({"video": str(videos[0]), "fps": float(fps),
                                                              "fps_archivo": df.attrs.get("fps")},
                                                             indent=2, ensure_ascii=False), encoding="utf-8")
                elif videos:
                    # video.json puede traer la ruta de otro PC o de antes de mover la carpeta
                    vj = leer_json_seguro(c / "video.json")
                    if vj and not Path(vj.get("video", "")).exists():
                        vj["video"] = str(videos[0])
                        (c / "video.json").write_text(json.dumps(vj, indent=2, ensure_ascii=False), encoding="utf-8")
                self.pp.ed_video.setText("")
                self.pp.abrir_sesion(c)
                self.pp.sincronizar()                  # desfase del reloj y pasada completa (no lo guardado antes)
                fila = self.pp.calcular(silencioso=True)
                valida = bool(fila["valida"])
                detalle = []
                if not fila["valida_camara"]:
                    if fila["pct_cuadros_perdidos"] > A.MAX_PERDIDOS * 100:
                        detalle.append(f"cuadros perdidos {fila['pct_cuadros_perdidos']:.1f} %")
                    if fila["duracion_s"] < A.MIN_DURACION_S:
                        detalle.append(f"tramo recto {fila['duracion_s']:.1f} s (mín. {A.MIN_DURACION_S:.0f})")
                if fila["descartada_imu"]:
                    detalle.append("IMU con muy pocos pasos")
                if abs(fila.get("angulo_video_grados", 0)) > A.ANGULO_GIRADO:
                    detalle.append("video girado (corregido)")
                if json.loads(fila.get("levantarse_video_s") or "[]"):
                    detalle.append("sin el pararse")
                self.fila_tabla([c.name, parte, "válida" if valida else "NO válida",
                                 f"{fila['frec_camara_hz']:.3f}", f"{fila['frec_imu_hz']:.3f}",
                                 f"{fila['diferencia_hz']:+.3f}", " · ".join(detalle)],
                                None if valida else "#B26B00")
                cuenta["ok" if valida else "no"] += 1
            except Exception as e:  # noqa: BLE001
                self.fila_tabla([c.name, parte, "error", "", "", "", str(e)], "#B00")
                cuenta["error"] += 1
            QtWidgets.QApplication.processEvents()
        self.barra.setValue(len(pasadas))
        self.btn_ir.setEnabled(True); self.btn_parar.setEnabled(False)
        self.lbl.setText(("Detenido. " if self.cancelado else "Listo. ") +
                         f"{cuenta['ok']} válidas, {cuenta['no']} no válidas, {cuenta['error']} con error, "
                         f"{cuenta['saltada']} ya estaban. Mira la concordancia en la pestaña siguiente.")


def leer_json_seguro(ruta):
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


# ====================================================================== 3. Concordancia
class PestanaConcordancia(QtWidgets.QWidget):
    def __init__(self, pestana_registro):
        super().__init__()
        self.reg = pestana_registro
        izq = QtWidgets.QVBoxLayout()
        self.cb_fuente = QtWidgets.QComboBox()
        self.cb_fuente.addItem("Estudio (resultados_etapa2.csv)", "estudio")
        self.cb_fuente.addItem("Pruebas (_pruebas/resultados_pruebas.csv)", "prueba")
        self.cb_fuente.setToolTip("Las sesiones grabadas como «Prueba de caminata» se guardan aparte y no se mezclan "
                                  "con el estudio; aquí puedes ver la concordancia de cualquiera de los dos.")
        self.cb_fuente.setCurrentIndex(1 if self.reg.tipo() == "prueba" else 0)   # parte con el tipo que se está grabando
        self.cb_fuente.currentIndexChanged.connect(self.actualizar)
        izq.addWidget(self.cb_fuente)
        b = QtWidgets.QPushButton(E.icono("actualizar"), " Actualizar"); b.clicked.connect(self.actualizar)
        izq.addWidget(b)
        self.chk_validas = QtWidgets.QCheckBox("Usar solo pasadas válidas"); self.chk_validas.setChecked(True)
        self.chk_validas.toggled.connect(self.actualizar)
        izq.addWidget(self.chk_validas)
        self.txt = QtWidgets.QTextBrowser(); izq.addWidget(self.txt, 1)
        b2 = QtWidgets.QPushButton(E.icono("descargar"), " Exportar gráfico y resumen"); b2.clicked.connect(self.exportar)
        izq.addWidget(b2)
        self.g = pg.PlotWidget(title="Bland-Altman: cámara − IMU")
        self.g.setLabel("bottom", "promedio de cámara e IMU (Hz)"); self.g.setLabel("left", "diferencia (Hz)")
        for eje in ("left", "bottom"):        # sin "x0.001": la diferencia se lee directo en Hz
            self.g.getAxis(eje).enableAutoSIPrefix(False)
        raiz = QtWidgets.QHBoxLayout(self)
        wi = QtWidgets.QWidget(); wi.setLayout(izq); wi.setMaximumWidth(480)
        raiz.addWidget(wi); raiz.addWidget(self.g, 1)
        self.resumen = ""

    def ruta_resultados(self):
        base = Path(self.reg.ed_base.text())
        if self.cb_fuente.currentData() == "prueba":
            return base / RG.CARPETA_PRUEBAS / "resultados_pruebas.csv"
        return base / "resultados_etapa2.csv"

    def actualizar(self):
        ruta = self.ruta_resultados()
        self.g.clear()
        if not ruta.exists():
            otra = "pruebas" if self.cb_fuente.currentData() == "estudio" else "estudio"
            self.txt.setHtml(f"Todavía no hay resultados en <i>{ruta.name}</i>. Procesa al menos dos sesiones en la "
                             f"pestaña anterior. Si grabaste como «{otra}», elige esa opción arriba.")
            return
        t = pd.read_csv(ruta)
        if self.chk_validas.isChecked() and "valida" in t:
            t = t[t["valida"].astype(str).str.lower() == "true"]
        if len(t) < 2:
            self.txt.setHtml(f"Hay {len(t)} resultado(s) válido(s); se necesitan al menos 2.")
            return
        t["condicion"] = t["condicion"].astype(str)
        r = A.evaluar_criterios(t)
        c = A.CRITERIOS
        ok = lambda x: "<span style='color:#1a7f37'>cumple</span>" if x else "<span style='color:#B00'>no cumple</span>"
        titulo = "PRUEBAS (no entran al estudio) · " if self.cb_fuente.currentData() == "prueba" else ""
        html = (f"<h3>{titulo}Concordancia cámara–IMU (n = {r['n']})</h3>"
                f"<p>Sesgo: <b>{r['sesgo_hz']:+.3f} Hz</b> (criterio ±{c['sesgo_max_hz']}) → {ok(r['cumple_sesgo'])}<br>"
                f"Límites de acuerdo: <b>{r['loa_inf_hz']:+.3f} a {r['loa_sup_hz']:+.3f} Hz</b> (criterio ±{c['loa_max_hz']}) → {ok(r['cumple_loa'])}<br>"
                f"ICC(A,1) global: <b>{r['icc_global']:.3f}</b> (criterio ≥ {c['icc_min_global']}) → {ok(r['cumple_icc_global'])}<br>"
                f"ICC(A,1) velocidad normal (n = {r['n_normal']}): <b>{r['icc_normal']:.3f}</b> (criterio ≥ {c['icc_min_normal']}) → {ok(r['cumple_icc_normal'])}</p>")
        un_min = t[t["condicion"] == "caminata_1min"]
        if len(un_min):
            acuerdo = (un_min["riesgo_camara"].astype(str) == un_min["riesgo_imu"].astype(str)).mean()
            html += (f"<p><b>Umbral de {A.UMBRAL_RIESGO_HZ:.2f} Hz (solo caminata de 1 minuto, análisis secundario):</b> "
                     f"cámara e IMU clasifican igual en el {100 * acuerdo:.0f} % de {len(un_min)} caminatas.</p>")
        html += "<p>Por condición:</p><table border=1 cellpadding=3 cellspacing=0><tr><th>Condición</th><th>n</th><th>Sesgo (Hz)</th></tr>"
        for cond, g in t.groupby("condicion"):
            html += f"<tr><td>{cond}</td><td>{len(g)}</td><td>{(g['frec_camara_hz'] - g['frec_imu_hz']).mean():+.3f}</td></tr>"
        html += "</table>"
        tend = A.tendencia_bland_altman(t["frec_camara_hz"], t["frec_imu_hz"])
        if tend:
            html += (f"<p><b>Tendencia en el gráfico</b> (diferencia contra promedio): pendiente {tend['pendiente']:+.2f}, "
                     f"r = {tend['r']:.2f}, p = {tend['p']:.3f}. Desviación estándar entre pasadas: cámara "
                     f"{tend['de_camara_hz']:.3f} Hz, IMU {tend['de_imu_hz']:.3f} Hz.<br>")
            if tend["p"] >= 0.05:
                html += "No hay una tendencia clara: la diferencia no depende de qué tan rápido se camina.</p>"
            elif tend["de_camara_hz"] > 1.3 * tend["de_imu_hz"] and tend["pendiente"] > 0:
                html += ("Los puntos suben con el promedio, pero la cámara varía más que la IMU entre pasadas: con "
                         "un instrumento más ruidoso el Bland-Altman se inclina así aunque no haya un sesgo que "
                         "crezca con la velocidad. Lo que indica es que la cámara mide con más error al azar "
                         "(tramos rectos cortos, video de baja calidad).</p>")
            elif tend["de_imu_hz"] > 1.3 * tend["de_camara_hz"] and tend["pendiente"] < 0:
                html += ("Los puntos bajan con el promedio, pero la IMU varía más que la cámara entre pasadas: puede "
                         "ser solo que la IMU tiene más error al azar, no un sesgo que cambie con la velocidad.</p>")
            else:
                html += ("La diferencia cambia con la velocidad y no se explica por el ruido de un solo instrumento: "
                         "puede haber un sesgo proporcional. Conviene revisarlo con más pasadas.</p>")
        if "inicio_posicion" in t:
            pos = t["inicio_posicion"].fillna("").astype(str).map(
                {"de_pie": "de pie", "sentado": "sentado"}).fillna("sin dato")
            if pos.nunique() > 1 or (pos != "sin dato").any():
                html += ("<p>Por posición al partir (dos pasadas de una misma persona no son independientes: para el "
                         "informe conviene mirar cada grupo por separado):</p><table border=1 cellpadding=3 "
                         "cellspacing=0><tr><th>Partió</th><th>n</th><th>Sesgo (Hz)</th><th>Límites de acuerdo (Hz)</th></tr>")
                for nombre, g in t.groupby(pos):
                    dd = g["frec_camara_hz"] - g["frec_imu_hz"]
                    loa = (f"{dd.mean() - 1.96 * dd.std(ddof=1):+.3f} a {dd.mean() + 1.96 * dd.std(ddof=1):+.3f}"
                           if len(g) > 1 else "—")
                    html += f"<tr><td>{nombre}</td><td>{len(g)}</td><td>{dd.mean():+.3f}</td><td>{loa}</td></tr>"
                html += "</table>"
        self.txt.setHtml(html)
        self.resumen = html
        media = (t["frec_camara_hz"] + t["frec_imu_hz"]) / 2
        dif = t["frec_camara_hz"] - t["frec_imu_hz"]
        colores = {"normal": AZUL, "lenta": "#2E8B57", "rapida": NARANJA, "caminata_1min": "#7B3FA0"}
        self.g.addLegend()
        pos = (t["inicio_posicion"].fillna("").astype(str) if "inicio_posicion" in t
               else pd.Series("", index=t.index))
        for (cond, p), g in t.groupby([t["condicion"], pos]):
            m = (g["frec_camara_hz"] + g["frec_imu_hz"]) / 2
            dd = g["frec_camara_hz"] - g["frec_imu_hz"]
            nombre = cond + (" · sentado" if p == "sentado" else " · de pie" if p == "de_pie" else
                             " · sin dato" if "inicio_posicion" in t else "")
            simbolo = {"sentado": "t", "de_pie": "o"}.get(p, "s" if "inicio_posicion" in t else "o")
            self.g.plot(m.to_numpy(), dd.to_numpy(), pen=None, symbol=simbolo,
                        symbolSize=9, symbolBrush=colores.get(cond, "#555"), name=nombre)
        if tend:                                   # recta de tendencia (gris punteada)
            xs = np.array([media.min(), media.max()])
            self.g.plot(xs, tend["intercepto"] + tend["pendiente"] * xs,
                        pen=pg.mkPen("#888", width=1, style=QtCore.Qt.DotLine))
        for y, estilo in [(r["sesgo_hz"], QtCore.Qt.SolidLine), (r["loa_inf_hz"], QtCore.Qt.DashLine), (r["loa_sup_hz"], QtCore.Qt.DashLine)]:
            self.g.addItem(pg.InfiniteLine(pos=y, angle=0, pen=pg.mkPen("#333", style=estilo)))
        for y in (-c["loa_max_hz"], c["loa_max_hz"]):
            self.g.addItem(pg.InfiniteLine(pos=y, angle=0, pen=pg.mkPen("#B00", style=QtCore.Qt.DotLine)))

    def exportar(self):
        base = self.ruta_resultados().parent
        try:
            from pyqtgraph.exporters import ImageExporter
            ImageExporter(self.g.plotItem).export(str(base / "bland_altman.png"))
            (base / "concordancia_resumen.html").write_text(self.resumen, encoding="utf-8")
            QtWidgets.QMessageBox.information(self, "Exportado", f"Guardado en {base}")
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, "No se pudo exportar", str(e))


# ====================================================================== 4. Ayuda
AYUDA = """
<h3>Cómo usar IMU Marcha</h3>
<ol>
<li><b>Red.</b> Enciende el Stick: crea la red WiFi <b>IMU-Marcha</b> (clave marcha2026). Conecta el PC a esa red.
Si usas el celular como IMU, conéctalo a la misma red, abre la app Android, pestaña <i>Emisor</i>, botón
<i>Toda la red WiFi</i> e <i>Iniciar emisor</i>.</li>
<li><b>Registro.</b> Los equipos aparecen solos en la tabla. Marca los que quieras usar, completa participante,
condición y repetición, y presiona <i>Iniciar registro</i>. El equipo en la zona lumbar empieza a guardar su
respaldo (en el Stick la pantalla se pone roja y dice GRABANDO).</li>
<li><b>Marca de sincronización.</b> Con la cámara grabando: en voluntarios jóvenes, <b>un salto con ambos pies</b> antes de
cada pasada (el software lo detecta solo). En adultos mayores <b>no se salta</b>: 5 s de pie quietos y luego caminar; el desfase se
ajusta a mano en <i>Procesar</i> alineando el inicio de la marcha (en la caminata de 1 minuto basta con esa marca).</li>
<li><b>Detener.</b> Al detener, el PC descarga el respaldo del equipo y rellena lo que se perdió por WiFi.
Se guardan <i>imu_&lt;equipo&gt;.csv</i> (mismas columnas que ver_imu.py), el respaldo .bin, la hora de llegada de cada
paquete y <i>sesion.json</i>.</li>
<li><b>Cámara.</b> En el celular que filma, abre la pestaña <i>4. Cámara</i> de la app Android y deja la pantalla
abierta: aparece en la tabla como cámara. Al iniciar el registro empieza a grabar sola, y al detener el PC baja el video
con el nombre de la sesión (<i>video_&lt;cámara&gt;.mp4</i>) a la misma carpeta de la IMU, junto con los cuadros por segundo
reales y la diferencia de reloj medida.</li>
<li><b>Procesar.</b> Elige la sesión (el video de la cámara se carga solo si se grabó desde la app), extrae los puntos con MediaPipe,
revisa la sincronización y el tramo, y calcula. El resultado se agrega a <i>resultados_etapa2.csv</i>.</li>
<li><b>Concordancia.</b> Bland-Altman e ICC con los criterios fijados en el plan (sesgo ±0,05 Hz, límites ±0,10 Hz,
ICC ≥ 0,90 global y ≥ 0,75 a velocidad normal).</li>
</ol>
<p>Puertos: datos UDP 5005 y control HTTP 8080. Si Windows pregunta por el firewall, permite el acceso en redes privadas.</p>
<p>Sin equipo: en <i>Registro</i>, botón <i>Iniciar simulador</i>.</p>
"""


class Ventana(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"IMU Marcha · Proyecto 1 · v{__version__}")
        self.resize(1300, 820)
        self.rx = Receptor(); self.rx.start()
        tabs = QtWidgets.QTabWidget()
        tabs.setIconSize(QtCore.QSize(18, 18))
        self.p_reg = PestanaRegistro(self.rx)
        tabs.addTab(self.p_reg, E.icono("registro"), "Registro")
        tabs.addTab(PestanaProcesar(self.p_reg), E.icono("procesar"), "Procesar sesión")
        self.p_conc = PestanaConcordancia(self.p_reg)
        tabs.addTab(self.p_conc, E.icono("concordancia"), "Concordancia")
        ayuda = QtWidgets.QTextBrowser(); ayuda.setHtml(AYUDA); ayuda.setOpenExternalLinks(True)
        tabs.addTab(ayuda, E.icono("ayuda"), "Ayuda")
        tabs.currentChanged.connect(lambda i: self.p_conc.actualizar() if i == 2 else None)
        # encabezado con el estado general
        cabecera = QtWidgets.QFrame()
        hc = QtWidgets.QHBoxLayout(cabecera); hc.setContentsMargins(12, 8, 12, 4)
        logo = QtWidgets.QLabel()
        ico = E.ruta_recurso("icono.png")
        if ico:
            logo.setPixmap(QtGui.QPixmap(str(ico)).scaled(34, 34, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))
        titulo = QtWidgets.QLabel("<span style='font-size:17px;font-weight:700'>IMU Marcha</span><br>"
                                  f"<span style='color:{E.color_suave()}'>Proyecto 1 · Etapa 2 · registro y validación</span>")
        hc.addWidget(logo); hc.addWidget(titulo); hc.addStretch()
        self.p_red, self.p_eqs, self.p_grab = E.Pildora(), E.Pildora(), E.Pildora()
        for p in (self.p_red, self.p_eqs, self.p_grab):
            hc.addWidget(p)
        central = QtWidgets.QWidget(); vc = QtWidgets.QVBoxLayout(central); vc.setContentsMargins(0, 0, 0, 0)
        vc.addWidget(cabecera); vc.addWidget(tabs, 1)
        self.setCentralWidget(central)
        t = QtCore.QTimer(self); t.timeout.connect(self.actualizar_cabecera); t.start(700)
        self.actualizar_cabecera()

    def actualizar_cabecera(self):
        if self.rx.error:
            self.p_red.fijar("Puerto 5005 bloqueado", "rojo")
        else:
            self.p_red.fijar("Recepción activa", "verde")
        activos = [e for e in self.rx.lista() if e.visible()]
        listos = [e for e in activos if e.listo()[0]]
        if not activos:
            self.p_eqs.fijar("Sin equipos", "gris")
        else:
            self.p_eqs.fijar(f"{len(listos)} de {len(activos)} equipo(s) listo(s)", "verde" if len(listos) == len(activos) else "ambar")
        if self.p_reg.registro is not None:
            self.p_grab.fijar(f"● Grabando {time.time() - self.p_reg.inicio:.0f} s", "rojo")
        else:
            self.p_grab.fijar("Sin grabar", "azul")

    def closeEvent(self, e):
        if self.p_reg.registro is not None:
            r = QtWidgets.QMessageBox.question(self, "Registro en curso", "Hay un registro en curso. ¿Detenerlo y salir?")
            if r != QtWidgets.QMessageBox.Yes:
                e.ignore(); return
            self.p_reg.registro.detener()
        if self.p_reg.simulador:
            self.p_reg.simulador.detener()
        self.p_reg.usb.detener_todas()
        self.rx.apagar_encendidos()
        self.rx.activo = False
        e.accept()


def autoprueba():
    """Comprobación rápida del ejecutable (la usa la compilación en GitHub)."""
    salida = Path(sys.argv[0]).resolve().parent / "autoprueba.txt"
    try:
        import cv2
        import mediapipe
        import scipy.signal  # noqa: F401
        modelo = ruta_modelo()
        assert modelo is not None, "falta pose_landmarker_full.task"
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision
        opciones = vision.PoseLandmarkerOptions(base_options=mp_python.BaseOptions(model_asset_path=str(modelo)),
                                                running_mode=vision.RunningMode.IMAGE)
        with vision.PoseLandmarker.create_from_options(opciones):
            pass
        salida.write_text(f"ok cv2 {cv2.__version__} mediapipe {mediapipe.__version__} modelo {modelo.name}", encoding="utf-8")
        return 0
    except Exception:
        salida.write_text("error\n" + traceback.format_exc(), encoding="utf-8")
        return 1


def main():
    if "--autoprueba" in sys.argv:
        sys.exit(autoprueba())
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("IMU Marcha")
    E.aplicar(app)
    E.configurar_graficos()
    w = Ventana(); w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
