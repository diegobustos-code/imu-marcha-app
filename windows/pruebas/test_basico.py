"""Pruebas sin hardware: registro con control remoto y respaldo, frecuencia dominante,
sincronización por saltos y concordancia. Ejecutar desde la carpeta windows:
    python -m pytest pruebas -q
"""
import json
import time

import numpy as np
import pandas as pd

from imu_marcha_pc import analisis as A
from imu_marcha_pc import protocolo as P
from imu_marcha_pc.registro import Receptor, Registro
from imu_marcha_pc.simulador import SimuladorEquipo


def test_registro_con_respaldo(tmp_path):
    sim = SimuladorEquipo(frecuencia=1.9, perdida=0.05, carpeta=tmp_path / "equipo").iniciar()
    rx = Receptor()
    rx.start()
    try:
        for _ in range(40):
            time.sleep(0.1)
            if rx.lista() and rx.lista()[0].control is not None:
                break
        eqs = rx.lista()
        assert len(eqs) == 1 and eqs[0].control is True and eqs[0].nombre == "Simulador"
        reg = Registro(eqs, tmp_path / "datos", "P01", "normal", 1)
        reg.iniciar()
        time.sleep(12)
        meta = reg.detener()
    finally:
        rx.activo = False
        sim.detener()
    info = meta["equipos"][0]
    assert info["con_respaldo"] and info["perdidos_en_vivo"] > 0
    assert info["faltantes_final"] == 0                      # el respaldo rellenó todo
    assert info["recuperados_del_respaldo"] >= info["perdidos_en_vivo"] - 2
    carpeta = tmp_path / "datos" / "P01" / "P01_normal_1"
    df = pd.read_csv(carpeta / "P01_normal_1_imu_Simulador.csv")
    assert list(df.columns) == P.COLUMNAS
    dt = np.diff(df["t_s"])
    assert abs(np.median(dt) - 0.01) < 1e-6 and dt.max() < 0.0105   # sin huecos
    t, acc = A.leer_imu(carpeta / "P01_normal_1_imu_Simulador.csv")
    # frecuencia después de los saltos (t > 7 s)
    r = A.frecuencia_imu(t, acc, ventana=(7, t[-1]))
    assert abs(r["frec_dominante_hz"] - 1.9) < 0.02, r
    guardado = json.loads((carpeta / "sesion.json").read_text(encoding="utf-8"))
    assert guardado["participante"] == "P01" and guardado["tipo"] == "estudio"
    # descarga verificada: el respaldo se borró del equipo y la sesión quedó OK
    assert info["liberado_en_equipo"] and guardado["todo_ok"], guardado.get("problemas")
    assert not list((tmp_path / "equipo").glob("P01_normal_1*.bin"))
    assert sim.aviso and sim.aviso[1] and "OK P01_normal_1" in sim.aviso[0]
    assert (carpeta / "respaldo_Simulador.bin").exists()          # la copia del PC se conserva


def test_regla_errores_gruesos():
    fs = 100
    t = np.arange(0, 30, 1 / fs)
    # el pico de zancada (0,95 Hz) domina, pero los pasos van a 1,9 Hz
    v = 1.0 * np.sin(2 * np.pi * 0.95 * t) + 0.6 * np.sin(2 * np.pi * 1.9 * t)
    r = A.frecuencia_con_control(v, fs)
    assert r["frec_original_hz"] < 1.2
    # sin un conteo de pasos coherente la regla no puede corregir; con señal de pasos clara sí
    v2 = 0.4 * np.sin(2 * np.pi * 0.95 * t) + 1.0 * np.sin(2 * np.pi * 1.9 * t)
    r2 = A.frecuencia_con_control(v2, fs)
    assert abs(r2["frec_dominante_hz"] - 1.9) < 0.02 and not r2["descartada"]


def test_sincronizacion_saltos():
    fs = 100
    t = np.arange(0, 40, 1 / fs)
    acc = np.zeros((len(t), 3))
    acc[:, 0] = 1.0
    for s in (5.0, 6.0, 7.0):                         # aterrizajes en la IMU
        acc[(t >= s) & (t < s + 0.04), 0] = 2.6
    tiempos_imu = A.saltos_imu(t, acc)
    assert len(tiempos_imu) == 3
    fps = 30
    tv = np.arange(0, 35, 1 / fps)
    y_cadera = np.full(len(tv), 0.55)
    for s in (2.4, 3.4, 4.4):                         # en el video, los saltos 2,6 s antes
        m = (tv >= s - 0.2) & (tv < s)
        y_cadera[m] -= 0.08 * np.sin(np.pi * (tv[m] - (s - 0.2)) / 0.2)
    df = pd.DataFrame({"tiempo_s": tv, "cadera_izq_y": y_cadera, "cadera_der_y": y_cadera,
                       "hombro_izq_y": y_cadera - 0.3, "hombro_der_y": y_cadera - 0.3,
                       "cadera_izq_vis": 1.0, "cadera_der_vis": 1.0, "hombro_izq_vis": 1.0, "hombro_der_vis": 1.0})
    tiempos_vid = A.saltos_video(df, fps)
    assert len(tiempos_vid) == 3
    d, disp = A.desfase_por_saltos(tiempos_imu, tiempos_vid)
    assert abs(d - 2.6) < 0.1, (d, tiempos_imu, tiempos_vid)


def test_concordancia():
    rng = np.random.default_rng(1)
    imu = rng.uniform(1.6, 2.2, 30)
    cam = imu + rng.normal(0.01, 0.02, 30)
    tabla = pd.DataFrame({"frec_camara_hz": cam, "frec_imu_hz": imu,
                          "condicion": ["normal"] * 10 + ["lenta"] * 10 + ["rapida"] * 10})
    r = A.evaluar_criterios(tabla)
    assert r["cumple_sesgo"] and r["cumple_loa"] and r["cumple_icc_global"] and r["icc_global"] > 0.95
    assert abs(A.icc_a1(imu, imu) - 1.0) < 1e-9


def test_reloj_desfase_y_deriva():
    from imu_marcha_pc import reloj as R
    rng = np.random.default_rng(3)
    t_dev = np.arange(0, 60, 0.1)
    retardo = 0.002 + rng.exponential(0.008, len(t_dev))      # red con retardo variable
    t_pc = 1_700_000_000.0 + t_dev * (1 + 40e-6) + retardo
    r = R.ajustar(t_dev, t_pc)
    assert abs(r["desfase_s"] - (1_700_000_000.0 + 0.002)) < 0.003
    assert abs(r["deriva_ppm"] - 40) < 15
    assert r["incertidumbre_ms"] < 5
    assert R.ajustar(t_dev[:30], t_pc[:30]) is None             # menos de 8 s: aún sincronizando


def test_sesion_guarda_reloj(tmp_path):
    sim = SimuladorEquipo(frecuencia=1.9, perdida=0.0, carpeta=tmp_path / "eq").iniciar()
    rx = Receptor(); rx.start()
    try:
        for _ in range(40):
            time.sleep(0.1)
            if rx.lista() and rx.lista()[0].control is not None:
                break
        eq = rx.lista()[0]
        time.sleep(11)
        listo, motivos = eq.listo()
        assert listo, motivos
        reg = Registro([eq], tmp_path / "d", "P02", "lenta", 1)
        reg.iniciar(); time.sleep(10); meta = reg.detener()
    finally:
        rx.activo = False; sim.detener()
    rel = meta["equipos"][0]["reloj"]
    assert rel is not None and rel["incertidumbre_ms"] < 15 and abs(rel["inicio_pc"] - time.time()) < 60


def test_revisar_sensor_quieto():
    rng = np.random.default_rng(1)
    n = 1000
    quieta = np.column_stack([rng.normal(0, 0.003, n), rng.normal(0, 0.003, n), rng.normal(1.0, 0.003, n),
                              rng.normal(0.8, 0.1, n), rng.normal(-0.5, 0.1, n), rng.normal(0.2, 0.1, n)])
    r = A.revisar_sensor_quieto(quieta)
    assert r["ok"] and r["quieta"] and abs(r["g_media"] - 1) < 0.01
    movida = quieta.copy(); movida[:, 2] += 0.3 * np.sin(np.arange(n) / 10)
    assert not A.revisar_sensor_quieto(movida)["quieta"]


def test_desfase_por_reloj_y_saltos():
    """El desfase sale de los relojes de sesion.json; un paso fuerte lejos de lo esperado no lo corre."""
    from imu_marcha_pc import analisis as A
    meta = {"equipos": [{"archivo": "s_imu_M5.csv", "reloj": {"inicio_pc": 1000.000}}],
            "videos": [{"archivo": "s_video_cam.mp4", "inicio_pc": 1000.050}]}
    d = A.desfase_por_reloj(meta, "s_imu_M5.csv", "s_video_cam.mp4")
    assert abs(d - 0.050) < 1e-9
    assert A.desfase_por_reloj(meta, "otro.csv", "s_video_cam.mp4") is None
    # salto del video en 3,00 s; la IMU tiene pasos en 0,5 y 1,1 s (antes se emparejaban) y el golpe real en 3,07 s
    d2, n = A.afinar_con_saltos(d, [0.5, 1.1, 3.07, 4.0], [3.00])
    assert n == 1 and abs(d2 - 0.07) < 1e-9
    d3, n3 = A.afinar_con_saltos(d, [0.5, 1.1], [3.00])          # sin golpe cerca: se queda con el reloj
    assert n3 == 0 and d3 == d
    # un giro que parece salto y calza con un golpe a 0,35 s de lo esperado (pasada 10 del 08-12): no se usa
    d4, n4 = A.afinar_con_saltos(d, [3.40], [3.00])
    assert n4 == 0 and d4 == d


def test_giros_y_tramos_rectos():
    """Un giro de 180° en 1 s (como dar la vuelta en el pasillo) se detecta y se saca; el balanceo del
    tronco al caminar derecho no cuenta como giro."""
    import numpy as np
    from imu_marcha_pc import analisis as A
    fs = 100
    t = np.arange(0, 20, 1 / fs)
    f = 1.8                                                     # pasos por segundo
    acc = np.column_stack([1 + 0.3 * np.sin(2 * np.pi * f * t), 0.05 * np.sin(2 * np.pi * f / 2 * t), 0 * t])
    gyr = np.zeros((len(t), 3))
    gyr[:, 0] = 15 * np.sin(2 * np.pi * f / 2 * t)              # balanceo: ±15 °/s
    giro = (t >= 9.5) & (t < 10.5)
    gyr[giro, 0] += 180                                          # 180° en 1 s
    giros = A.giros_imu(t, acc, gyr)
    assert len(giros) == 1 and giros[0][0] < 9.6 and giros[0][1] > 10.4, giros
    tramos = A.tramos_rectos(0, 20, giros)
    assert len(tramos) == 2 and abs(sum(b - a for a, b in tramos) - 20 + (giros[0][1] - giros[0][0])) < 0.05
    # la frecuencia con los dos tramos juntos sale la de los pasos
    _, v, _ = A.senal_imu(t, acc)
    segs = [v[(t >= a) & (t <= b)] for a, b in tramos]
    r = A.frecuencia_segmentos(segs, fs)
    assert abs(r["frec_dominante_hz"] - f) < 0.03, r
    assert A.tramos_rectos(0, 5, [(1, 4)]) == []                # lo que queda es muy corto


def test_video_girado_usa_eje_del_tronco():
    """Celular de lado: la persona sale girada 90° en la imagen. La frecuencia tiene que salir igual que con
    el video derecho (antes salía la mitad, porque se medía el balanceo lateral)."""
    fps, f_paso = 30.0, 1.6
    t = np.arange(0, 12, 1 / fps)
    alto = 0.01 * np.sin(2 * np.pi * f_paso * t)            # sube y baja una vez por paso
    lado = 0.02 * np.sin(2 * np.pi * f_paso / 2 * t)        # balanceo lateral: una vez por zancada
    def puntos(girado):
        # persona derecha: hombros arriba (y menor) y cadera abajo; girada: el tronco va a lo largo de x
        cx, cy = 0.5 + lado, 0.6 - alto
        hx, hy = 0.5 + lado, 0.45 - alto
        if girado:                                          # rotar 90°: x' = y, y' = 1 - x
            cx, cy, hx, hy = cy, 1 - cx, hy, 1 - hx
        d = {"cuadro": np.arange(len(t)), "tiempo_s": t}
        for lado_ in ("izq", "der"):
            d.update({f"cadera_{lado_}_x": cx, f"cadera_{lado_}_y": cy, f"cadera_{lado_}_vis": 1.0,
                      f"hombro_{lado_}_x": hx, f"hombro_{lado_}_y": hy, f"hombro_{lado_}_vis": 1.0})
        return pd.DataFrame(d)
    derecho, girado = puntos(False), puntos(True)
    assert abs(A.angulo_tronco(derecho)) < 5 and abs(abs(A.angulo_tronco(girado)) - 90) < 5
    f1 = A.frecuencia_video(derecho, fps)["frec_dominante_hz"]
    f2 = A.frecuencia_video(girado, fps)["frec_dominante_hz"]
    assert abs(f1 - f_paso) < 0.05 and abs(f2 - f_paso) < 0.05, (f1, f2)


def test_levantarse_de_la_silla():
    """Al pararse el tronco se inclina a 80-120 °/s fuera del eje vertical; caminando no pasa de ~40. Solo se
    marca el primer movimiento del inicio y el último del final."""
    fs = A.FS_IMU
    t = np.arange(0, 20, 1 / fs)
    acc = np.zeros((len(t), 3)); acc[:, 0] = 1.0                 # eje x vertical
    gyr = np.zeros((len(t), 3))
    gyr[:, 1] = 25 * np.sin(2 * np.pi * 1.6 * t)                 # balanceo al caminar
    pararse = (t > 1.5) & (t < 2.7)
    gyr[pararse, 1] = 100 * np.sin(np.pi * (t[pararse] - 1.5) / 1.2)
    sentarse = (t > 17.5) & (t < 18.7)
    gyr[sentarse, 2] = 90 * np.sin(np.pi * (t[sentarse] - 17.5) / 1.2)
    tramos = A.levantarse_imu(t, acc, gyr)
    assert len(tramos) == 2, tramos
    assert tramos[0][0] < 2.0 and 2.4 < tramos[0][1] < 3.4, tramos
    assert tramos[1][0] < 18.0 and tramos[1][1] > 18.3, tramos
    gyr[pararse, 1] = 25 * np.sin(2 * np.pi * 1.6 * t[pararse])    # de pie: no hay nada que sacar
    gyr[sentarse, 2] = 0
    assert A.levantarse_imu(t, acc, gyr) == []


def test_tendencia_bland_altman_por_ruido():
    """Cámara con más error al azar que la IMU: la recta sube aunque no haya sesgo proporcional."""
    rng = np.random.default_rng(1)
    real = rng.uniform(1.4, 1.8, 200)
    cam = real + rng.normal(0, 0.06, 200)
    imu = real + rng.normal(0, 0.01, 200)
    t = A.tendencia_bland_altman(cam, imu)
    assert t["pendiente"] > 0 and t["p"] < 0.05 and t["de_camara_hz"] > t["de_imu_hz"]
    assert A.tendencia_bland_altman([1.5, 1.6], [1.5, 1.6]) is None
