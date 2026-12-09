"""Análisis de la Etapa 2: frecuencia dominante desde la IMU y desde el video, sincronización
por los saltos del inicio, regla de errores gruesos y concordancia (Bland-Altman e ICC).

Las funciones pasabajo() y espectro() son las mismas del notebook 01 (LTMM) y de marcha_video.py,
para que la cámara y la IMU se midan exactamente igual que en el modelo.
"""
import numpy as np
import pandas as pd
from scipy import signal

FS_IMU = 100
CORTE_RUIDO_HZ = 20
CORTE_VIDEO_HZ = 6
VISIBILIDAD_MIN = 0.5
MAX_PERDIDOS = 0.10
MIN_DURACION_S = 6
UMBRAL_RIESGO_HZ = 1.94                 # Etapa 1, análisis con fl017 corregido (03-12-2026)

# Criterios fijados en el plan de la Etapa 2 (sección 4), antes de medir
CRITERIOS = {"sesgo_max_hz": 0.05, "loa_max_hz": 0.10, "icc_min_global": 0.90, "icc_min_normal": 0.75}

# Regla de errores gruesos: frecuencia dominante frente a la cadencia contando pasos
RAZON_MIN, RAZON_MAX = 0.75, 1.33
MIN_PASOS = 3

HOMBRO_IZQ, HOMBRO_DER, CADERA_IZQ, CADERA_DER = 11, 12, 23, 24


# ------------------------------------------------------------------ funciones del notebook 01
def pasabajo(x, fs, fc, orden=4):
    b, a = signal.butter(orden, fc / (fs / 2), btype="low")
    return signal.filtfilt(b, a, x, axis=0)


def welch(v, fs):
    return signal.welch(v, fs=fs, nperseg=min(len(v), int(10 * fs)), nfft=8192)


def espectro(v, fs):
    f, p = welch(v, fs)
    banda = (f >= 0.5) & (f <= 3.0)
    i = int(np.argmax(np.where(banda, p, 0)))
    mitad = p[i] / 2
    izq = i
    while izq > 0 and p[izq] > mitad:
        izq -= 1
    der = i
    while der < len(p) - 1 and p[der] > mitad:
        der += 1
    return f[i], p[i], f[der] - f[izq]


def contar_pasos(v, fs):
    suave = pasabajo(v, fs, 3)
    picos, _ = signal.find_peaks(suave, distance=int(0.3 * fs), prominence=0.3 * np.std(suave))
    if len(picos) < 3:
        return np.nan, len(picos)
    return 60 / np.median(np.diff(picos) / fs), len(picos)


def frecuencia_con_control(v, fs):
    """Frecuencia dominante + regla de errores gruesos.

    Si la razón entre la frecuencia dominante y la cadencia contando pasos queda fuera de 0,75-1,33,
    se toma el pico del espectro más cercano a la cadencia contada. Con menos de 3 pasos la pasada
    se descarta.
    """
    fd, _, ancho = espectro(v, fs)
    cad, n = contar_pasos(v, fs)
    res = {"frec_dominante_hz": fd, "ancho_pico_hz": ancho, "cadencia_conteo_pasos_min": cad,
           "n_pasos": n, "corregida": False, "descartada": False, "frec_original_hz": fd}
    if n < MIN_PASOS or not np.isfinite(cad):
        res["descartada"] = True
        return res
    razon = fd * 60 / cad
    if not (RAZON_MIN <= razon <= RAZON_MAX):
        f, p = welch(v, fs)
        banda = (f >= 0.5) & (f <= 3.0)
        picos, _ = signal.find_peaks(np.where(banda, p, 0))
        if len(picos):
            objetivo = cad / 60
            k = picos[np.argmin(np.abs(f[picos] - objetivo))]
            res["frec_dominante_hz"] = float(f[k])
            res["corregida"] = True
    return res


# ------------------------------------------------------------------ IMU
def leer_imu(ruta):
    d = pd.read_csv(ruta)
    t = d["t_s"].to_numpy(float)
    acc = d[["ax_g", "ay_g", "az_g"]].to_numpy(float)
    return t, acc


def imu_a_grilla(t, acc, fs=FS_IMU):
    """Rellena los huecos (paquetes perdidos) en una grilla uniforme de 100 Hz."""
    tn = np.arange(t[0], t[-1], 1 / fs)
    return tn, np.column_stack([np.interp(tn, t, acc[:, j]) for j in range(acc.shape[1])])


def eje_vertical(acc):
    return int(np.argmax(np.abs(acc.mean(axis=0))))


def senal_imu(t, acc, ventana=None):
    t, acc = imu_a_grilla(np.asarray(t, float), np.asarray(acc, float))
    eje = eje_vertical(acc)
    if ventana is not None:
        m = (t >= ventana[0]) & (t <= ventana[1])
        t, acc = t[m], acc[m]
    v = pasabajo(acc[:, eje], FS_IMU, CORTE_RUIDO_HZ)
    v = v - v.mean()
    return t, v, "xyz"[eje]


def frecuencia_imu(t, acc, ventana=None):
    tt, v, eje = senal_imu(t, acc, ventana)
    if len(v) < 4 * FS_IMU:
        raise ValueError("Tramo de IMU demasiado corto (< 4 s)")
    r = frecuencia_con_control(v, FS_IMU)
    r.update({"duracion_s": len(v) / FS_IMU, "eje_vertical": eje})
    return r


# ------------------------------------------------------------------ video
def extraer_puntos(video, modelo, progreso=None, cancelar=None):
    """MediaPipe Pose sobre el video: un cuadro por fila con caderas y hombros (como marcha_video.py)."""
    import cv2
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision

    opciones = vision.PoseLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=str(modelo)),
        running_mode=vision.RunningMode.VIDEO, num_poses=1)
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
    filas, i = [], 0
    with vision.PoseLandmarker.create_from_options(opciones) as detector:
        while True:
            if cancelar is not None and cancelar():
                break
            ok, cuadro = cap.read()
            if not ok:
                break
            rgb = cv2.cvtColor(cuadro, cv2.COLOR_BGR2RGB)
            imagen = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
            res = detector.detect_for_video(imagen, int(round(i * 1000 / fps)))
            fila = {"cuadro": i, "tiempo_s": i / fps}
            if res.pose_landmarks:
                p = res.pose_landmarks[0]
                for nombre, k in [("cadera_izq", CADERA_IZQ), ("cadera_der", CADERA_DER),
                                  ("hombro_izq", HOMBRO_IZQ), ("hombro_der", HOMBRO_DER)]:
                    fila[f"{nombre}_x"], fila[f"{nombre}_y"] = p[k].x, p[k].y
                    fila[f"{nombre}_vis"] = p[k].visibility
            filas.append(fila)
            i += 1
            if progreso is not None and i % 15 == 0:
                progreso(i, total)
    cap.release()
    df = pd.DataFrame(filas)
    df.attrs["fps"] = fps
    return df


class RevisorEncuadre:
    """MediaPipe en una sola imagen, para ubicar la cámara: dice si se ve el cuerpo completo (cabeza a pies) y
    devuelve los puntos para dibujar el esqueleto. Solo para la vista previa: no se usa en las mediciones."""
    NARIZ, TOBILLO_IZQ, TOBILLO_DER = 0, 27, 28
    UNIONES = [(11, 12), (11, 23), (12, 24), (23, 24), (11, 13), (13, 15), (12, 14), (14, 16),
               (23, 25), (25, 27), (24, 26), (26, 28)]

    def __init__(self, modelo):
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision
        op = vision.PoseLandmarkerOptions(base_options=mp_python.BaseOptions(model_asset_path=str(modelo)),
                                          running_mode=vision.RunningMode.IMAGE, num_poses=1)
        self.detector = vision.PoseLandmarker.create_from_options(op)

    def revisar(self, rgb):
        import mediapipe as mp
        res = self.detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb)))
        if not res.pose_landmarks:
            return {"persona": False, "puntos": [], "texto": "No veo a ninguna persona"}
        p = res.pose_landmarks[0]
        puntos = [(q.x, q.y, q.visibility) for q in p]
        def visible(k):
            x, y, v = puntos[k]
            return v >= 0.5 and 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0
        faltan = []
        if not visible(self.NARIZ):
            faltan.append("la cabeza")
        if not (visible(self.TOBILLO_IZQ) or visible(self.TOBILLO_DER)):
            faltan.append("los pies")
        if not all(visible(k) for k in (11, 12, 23, 24)):
            faltan.append("hombros y caderas")
        completo = not faltan
        alto = (max(y for _, y, _ in puntos) - min(y for _, y, _ in puntos)) if completo else None
        texto = ("Cuerpo completo: se ve de la cabeza a los pies" if completo
                 else "Falta " + " y ".join(faltan) + ": aleja o sube la cámara")
        dx = (puntos[23][0] + puntos[24][0] - puntos[11][0] - puntos[12][0]) / 2
        dy = (puntos[23][1] + puntos[24][1] - puntos[11][1] - puntos[12][1]) / 2
        girada = abs(np.degrees(np.arctan2(dx, dy))) > ANGULO_GIRADO
        if girada:
            completo = False
            texto = "La persona sale girada en la imagen: endereza la cámara (o cambia su orientación)"
        elif completo and alto is not None and alto < 0.25:
            texto += " (pero se ve chica: acércate o acerca la cámara)"
        return {"persona": True, "completo": completo, "girada": girada, "puntos": puntos, "texto": texto}

    def cerrar(self):
        self.detector.close()


COLS_Y = ["cadera_izq_y", "cadera_der_y", "hombro_izq_y", "hombro_der_y"]


def cadera_cruda(df):
    """Altura de la pelvis normalizada por el tronco (positiva hacia arriba), con huecos en NaN."""
    for c in COLS_Y:
        if c not in df:
            df[c] = np.nan
    vis_cols = [c.replace("_y", "_vis") for c in COLS_Y if c.replace("_y", "_vis") in df]
    vis = df[vis_cols].min(axis=1) if vis_cols else pd.Series(1.0, index=df.index)
    malo = (df[COLS_Y].isna().any(axis=1) | (vis < VISIBILIDAD_MIN)).to_numpy()
    cadera = (df["cadera_izq_y"] + df["cadera_der_y"]) / 2
    hombro = (df["hombro_izq_y"] + df["hombro_der_y"]) / 2
    ang = angulo_tronco(df, malo)
    if abs(ang) <= ANGULO_GIRADO:
        tronco = (cadera - hombro).abs()
        esc = tronco[~malo].median() if (~malo).any() else np.nan
        y = -(cadera / esc)
    else:
        # El video quedó girado (celular de lado): lo "vertical" de la persona va por el eje del tronco, no por
        # el eje y de la imagen. Se proyecta la cadera sobre ese eje; si no, se mediría el balanceo lateral,
        # que va a la mitad de la frecuencia de los pasos.
        cx = (df["cadera_izq_x"] + df["cadera_der_x"]) / 2
        hx = (df["hombro_izq_x"] + df["hombro_der_x"]) / 2
        ux, uy = np.sin(np.radians(ang)), np.cos(np.radians(ang))     # de hombros a cadera ("hacia abajo")
        tronco = np.hypot(cx - hx, cadera - hombro)
        esc = tronco[~malo].median() if (~malo).any() else np.nan
        y = -((cx * ux + cadera * uy) / esc)
    y[malo] = np.nan
    return df["tiempo_s"].to_numpy(float), y.to_numpy(float), malo


ANGULO_GIRADO = 30.0   # sobre este ángulo del tronco en la imagen, se considera que el video quedó girado


def angulo_tronco(df, malo=None):
    """Ángulo (grados) del vector hombros→cadera respecto al eje y de la imagen: 0 = persona derecha,
    ±90 = video girado. Si faltan las columnas x, se asume 0."""
    cols = ["cadera_izq_x", "cadera_der_x", "hombro_izq_x", "hombro_der_x"]
    if not all(c in df for c in cols):
        return 0.0
    dx = (df["cadera_izq_x"] + df["cadera_der_x"]) / 2 - (df["hombro_izq_x"] + df["hombro_der_x"]) / 2
    dy = (df["cadera_izq_y"] + df["cadera_der_y"]) / 2 - (df["hombro_izq_y"] + df["hombro_der_y"]) / 2
    if malo is not None:
        dx, dy = dx[~malo], dy[~malo]
    if dx.dropna().empty:
        return 0.0
    return float(np.degrees(np.arctan2(dx.median(), dy.median())))


def senal_cadera(df, fps, ventana=None):
    """Oscilación vertical de la pelvis lista para el espectro (igual que marcha_video.py)."""
    t, y, malo = cadera_cruda(df)
    if ventana is not None:
        m = (t >= ventana[0]) & (t <= ventana[1])
        t, y, malo = t[m], y[m], malo[m]
    ok = np.flatnonzero(~malo)
    if len(ok) < 2 * fps:
        raise ValueError("La persona aparece menos de 2 s en el tramo")
    t, y, malo = t[ok[0]:ok[-1] + 1], y[ok[0]:ok[-1] + 1], malo[ok[0]:ok[-1] + 1]
    perdido = float(malo.mean())
    y = pd.Series(y).interpolate(limit_direction="both").to_numpy()
    y = signal.detrend(y)
    b, a = signal.butter(2, 0.5 / (fps / 2), btype="high")
    y = signal.filtfilt(b, a, y)
    if fps > 2 * CORTE_VIDEO_HZ:
        y = pasabajo(y, fps, CORTE_VIDEO_HZ)
    return t, y, perdido


def frecuencia_video(df, fps, ventana=None):
    t, y, perdido = senal_cadera(df, fps, ventana)
    r = frecuencia_con_control(y, fps)
    dur = len(y) / fps
    r.update({"duracion_s": dur, "pct_cuadros_perdidos": 100 * perdido,
              "valida": bool(perdido <= MAX_PERDIDOS and dur >= MIN_DURACION_S and not r["descartada"]),
              "t_inicio_s": float(t[0]), "t_fin_s": float(t[-1])})
    return r


# ------------------------------------------------------------------ giros (tramos rectos)
GIRO_UMBRAL_DPS = 40.0      # velocidad de giro sobre el eje vertical (suavizada a 1 Hz) que marca un giro
GIRO_ANGULO_MIN = 45.0      # un giro de verdad suma al menos este ángulo (descarta el balanceo del tronco)
GIRO_MARGEN_S = 0.5         # se descarta además medio segundo antes y después (frenar y retomar el paso)
SEGMENTO_MIN_S = 2.5        # un tramo recto más corto que esto no entra al cálculo
QUIETO_STD_G = 0.05         # bajo esta variación de la aceleración vertical (en 1 s) la persona está quieta
VERSION_ANALISIS = "2026-12-09"  # cambiarla cuando cambie el cálculo: «Procesar todas» rehace lo anterior
LEVANTARSE_DPS = 60.0       # inclinación del tronco (giro fuera del eje vertical, suavizado a 2 Hz) al pararse
                            # o sentarse; caminando no pasa de ~40 °/s (pruebas del 08-12-2026: 77 a 117 al pararse)
LEVANTARSE_BUSCAR_S = 8.0   # se busca en los primeros y en los últimos segundos de la pasada


def leer_giroscopio(ruta):
    d = pd.read_csv(ruta)
    cols = ["gx_dps", "gy_dps", "gz_dps"]
    if not all(c in d for c in cols):
        return None
    return d[cols].to_numpy(float)


def giros_imu(t, acc, gyr):
    """Intervalos de giro [(ini, fin), ...] en el tiempo de la IMU, con el giroscopio sobre el eje vertical
    (el mismo eje donde la gravedad pesa más). Al caminar derecho ese giro oscila cerca de cero; al dar
    la vuelta en el pasillo sube a 100-200 °/s durante cerca de un segundo."""
    t = np.asarray(t, float)
    tg, a = imu_a_grilla(t, np.asarray(acc, float))
    _, g = imu_a_grilla(t, np.asarray(gyr, float))
    eje = eje_vertical(a)
    yaw = pasabajo(g[:, eje], FS_IMU, 1.0)
    activo = np.abs(yaw) > GIRO_UMBRAL_DPS
    giros = []
    i = 0
    while i < len(activo):
        if activo[i]:
            j = i
            while j < len(activo) and activo[j]:
                j += 1
            angulo = abs(np.sum(yaw[i:j]) / FS_IMU)
            if angulo >= GIRO_ANGULO_MIN:
                giros.append([tg[i] - GIRO_MARGEN_S, tg[j - 1] + GIRO_MARGEN_S])
            i = j
        else:
            i += 1
    unidos = []
    for g0, g1 in giros:                          # giros que se tocan quedan como uno
        if unidos and g0 <= unidos[-1][1]:
            unidos[-1][1] = max(unidos[-1][1], g1)
        else:
            unidos.append([g0, g1])
    return [tuple(x) for x in unidos]


def levantarse_imu(t, acc, gyr):
    """Intervalos en que la persona se para de la silla (al inicio) o se vuelve a sentar (al final), en el
    tiempo de la IMU. Se usan solo en pasadas que parten sentado: ese movimiento no es marcha y mueve mucho
    la cadera, en el video y en la IMU."""
    t = np.asarray(t, float)
    tg, a = imu_a_grilla(t, np.asarray(acc, float))
    _, g = imu_a_grilla(t, np.asarray(gyr, float))
    eje = eje_vertical(a)
    otros = [k for k in range(3) if k != eje]
    incl = pasabajo(np.linalg.norm(g[:, otros], axis=1), FS_IMU, 2.0)
    zona = (tg <= tg[0] + LEVANTARSE_BUSCAR_S) | (tg >= tg[-1] - LEVANTARSE_BUSCAR_S)
    activo = (incl > LEVANTARSE_DPS) & zona
    tramos, i = [], 0
    while i < len(activo):
        if activo[i]:
            j = i
            while j < len(activo) and activo[j]:
                j += 1
            a0, a1 = tg[i] - GIRO_MARGEN_S, tg[j - 1] + GIRO_MARGEN_S
            if tramos and a0 <= tramos[-1][1] + 1.0:       # inclinarse y enderezarse: un solo movimiento
                tramos[-1][1] = a1
            else:
                tramos.append([a0, a1])
            i = j
        else:
            i += 1
    # solo el primer movimiento del inicio (pararse) y el último del final (sentarse): lo de en medio es marcha
    t_ini, t_fin = tg[0] + LEVANTARSE_BUSCAR_S, tg[-1] - LEVANTARSE_BUSCAR_S
    elegidos = []
    inicio = [x for x in tramos if x[0] <= t_ini]
    final = [x for x in tramos if x[1] >= t_fin]
    if inicio:
        elegidos.append(inicio[0])
    if final and (not elegidos or final[-1] is not elegidos[0]):
        elegidos.append(final[-1])
    return [tuple(x) for x in elegidos]


def tramos_rectos(t0, t1, giros, min_s=SEGMENTO_MIN_S):
    """Partes de [t0, t1] que quedan al sacar los giros; solo las de al menos min_s."""
    tramos, ini = [], t0
    for g0, g1 in sorted(giros):
        if g1 <= t0 or g0 >= t1:
            continue
        if g0 > ini:
            tramos.append((ini, g0))
        ini = max(ini, g1)
    if t1 > ini:
        tramos.append((ini, t1))
    return [(a, b) for a, b in tramos if b - a >= min_s]


def quieto_imu(t, v, fs=FS_IMU, min_s=1.0):
    """Intervalos en que la persona está de pie quieta (antes de partir o al terminar), con la señal
    vertical de la IMU ya filtrada. No son marcha y se sacan igual que los giros."""
    s = pd.Series(v).rolling(int(fs), center=True, min_periods=1).std().to_numpy()
    q = s < QUIETO_STD_G
    tramos, i = [], 0
    while i < len(q):
        if q[i]:
            j = i
            while j < len(q) and q[j]:
                j += 1
            if (j - i) / fs >= min_s:
                tramos.append((t[i], t[j - 1]))
            i = j
        else:
            i += 1
    return tramos


def espectro_segmentos(segmentos, fs):
    """Espectro promedio de varios tramos (cada uno pesa según su largo)."""
    segs = [np.asarray(s, float) - np.mean(s) for s in segmentos if len(s) >= 2 * fs]
    if not segs:
        raise ValueError("No queda ningún tramo recto suficiente")
    total = sum(len(s) for s in segs)
    p = None
    for s in segs:
        f, ps = welch(s, fs)
        p = ps * len(s) / total if p is None else p + ps * len(s) / total
    return f, p, segs


def frecuencia_segmentos(segmentos, fs):
    """Frecuencia dominante con varios tramos rectos: se promedian sus espectros (cada uno pesa según su
    largo) y los pasos se cuentan en cada tramo por separado. Misma regla de errores gruesos que una sola
    señal. segmentos: lista de arreglos ya filtrados."""
    f, p, segs = espectro_segmentos(segmentos, fs)
    if len(segs) == 1:
        return frecuencia_con_control(segs[0], fs)
    banda = (f >= 0.5) & (f <= 3.0)
    i = int(np.argmax(np.where(banda, p, 0)))
    mitad = p[i] / 2
    izq, der = i, i
    while izq > 0 and p[izq] > mitad:
        izq -= 1
    while der < len(p) - 1 and p[der] > mitad:
        der += 1
    fd = float(f[i])
    intervalos, n = [], 0
    for s in segs:
        suave = pasabajo(s, fs, 3)
        picos, _ = signal.find_peaks(suave, distance=int(0.3 * fs), prominence=0.3 * np.std(suave))
        n += len(picos)
        intervalos.extend(np.diff(picos) / fs)
    cad = 60 / np.median(intervalos) if len(intervalos) >= 2 else np.nan
    res = {"frec_dominante_hz": fd, "ancho_pico_hz": float(f[der] - f[izq]), "cadencia_conteo_pasos_min": cad,
           "n_pasos": n, "corregida": False, "descartada": False, "frec_original_hz": fd}
    if n < MIN_PASOS or not np.isfinite(cad):
        res["descartada"] = True
        return res
    if not (RAZON_MIN <= fd * 60 / cad <= RAZON_MAX):
        picos, _ = signal.find_peaks(np.where(banda, p, 0))
        if len(picos):
            k = picos[np.argmin(np.abs(f[picos] - cad / 60))]
            res["frec_dominante_hz"] = float(f[k])
            res["corregida"] = True
    return res


def frecuencias_sin_giros(t, acc, gyr, df, fps, ventana_video, desfase, sentado=False):
    """Cámara e IMU con los mismos tramos rectos. Los giros se detectan con la IMU y se pasan al tiempo del
    video con el desfase (t_IMU = t_video + desfase). Con sentado=True se saca además el momento de pararse
    (y de sentarse al final). Devuelve (resultado_video, resultado_imu, detalle)."""
    v0, v1 = ventana_video
    giros_i = giros_imu(t, acc, gyr) if gyr is not None else []
    giros_v = [(a - desfase, b - desfase) for a, b in giros_i]
    ti_all, vi_all, _ = senal_imu(t, acc)
    quietos_v = [(a - desfase, b - desfase) for a, b in quieto_imu(ti_all, vi_all)]
    levantarse_v = ([(a - desfase, b - desfase) for a, b in levantarse_imu(t, acc, gyr)]
                    if sentado and gyr is not None else [])
    tramos_v = tramos_rectos(v0, v1, giros_v + quietos_v + levantarse_v)
    if not tramos_v:
        raise ValueError("Al sacar los giros no queda ningún tramo recto de al menos "
                         f"{SEGMENTO_MIN_S} s en la ventana elegida")
    # video: cada tramo recto se filtra por separado; si se filtrara la ventana entera, el salto brusco de la
    # cadera durante el giro (la persona se da vuelta frente a la cámara) se esparce a los tramos vecinos
    segs_v, perdidos_n, cuadros_n = [], 0.0, 0
    for a, b in tramos_v:
        _, ys, perd = senal_cadera(df, fps, (a, b))
        segs_v.append(ys)
        perdidos_n += perd * len(ys); cuadros_n += len(ys)
    perdido = perdidos_n / cuadros_n if cuadros_n else 1.0
    rv = frecuencia_segmentos(segs_v, fps)
    dur_recta = float(sum(b - a for a, b in tramos_v))
    rv.update({"duracion_s": dur_recta, "pct_cuadros_perdidos": 100 * perdido,
               "valida": bool(perdido <= MAX_PERDIDOS and dur_recta >= MIN_DURACION_S and not rv["descartada"]),
               "t_inicio_s": float(tramos_v[0][0]), "t_fin_s": float(tramos_v[-1][1])})
    ti, vi, eje = senal_imu(t, acc, (v0 + desfase, v1 + desfase))
    segs_i = [vi[(ti >= a + desfase) & (ti <= b + desfase)] for a, b in tramos_v]
    ri = frecuencia_segmentos(segs_i, FS_IMU)
    ri.update({"duracion_s": dur_recta, "eje_vertical": eje})
    detalle = {"giros_video_s": [(round(float(a), 2), round(float(b), 2)) for a, b in giros_v if b > v0 and a < v1],
               "tramos_rectos_video_s": [(round(float(a), 2), round(float(b), 2)) for a, b in tramos_v],
               "duracion_recta_s": round(dur_recta, 2), "n_giros": sum(1 for a, b in giros_v if b > v0 and a < v1),
               "quieto_video_s": [(round(float(a), 2), round(float(b), 2)) for a, b in quietos_v if b > v0 and a < v1],
               "levantarse_video_s": [(round(float(a), 2), round(float(b), 2)) for a, b in levantarse_v
                                      if b > v0 and a < v1],
               "segmentos_video": segs_v, "segmentos_imu": segs_i}
    return rv, ri, detalle


# ------------------------------------------------------------------ sincronización por saltos
def saltos_imu(t, acc, umbral_g=1.6, buscar_s=30):
    """Instantes de los aterrizajes de los saltos del inicio (picos de |a| sobre el umbral)."""
    tt, a = imu_a_grilla(np.asarray(t, float), np.asarray(acc, float))
    norma = np.linalg.norm(a, axis=1)
    m = tt <= tt[0] + buscar_s
    picos, _ = signal.find_peaks(norma[m], height=umbral_g, distance=int(0.35 * FS_IMU))
    return tt[m][picos]


def saltos_video(df, fps, buscar_s=30):
    """Instantes de los saltos en el video: máximos de la altura de la cadera claramente
    sobre su nivel de reposo, en los primeros segundos."""
    t, y, malo = cadera_cruda(df)
    m = (t <= t[0] + buscar_s) & ~malo
    if m.sum() < fps:
        return np.array([])
    tv, yv = t[m], y[m]
    base = np.median(yv)
    dev = np.median(np.abs(yv - base)) + 1e-6
    picos, _ = signal.find_peaks(yv, height=base + 6 * dev, distance=int(0.35 * fps))
    # La IMU marca el aterrizaje (golpe), no el punto más alto: en el video se busca el momento en
    # que la cadera vuelve casi a su nivel de reposo después de cada salto.
    aterrizajes = []
    for k in picos:
        nivel = base + 0.2 * (yv[k] - base)
        j = k
        while j < len(yv) - 1 and yv[j] > nivel:
            j += 1
        aterrizajes.append(tv[j])
    return np.array(aterrizajes)


def desfase_por_saltos(t_imu_saltos, t_vid_saltos):
    """Desfase tal que t_imu = t_video + desfase, usando los primeros saltos de cada uno.
    Se emparejan en orden; con al menos 2 saltos en ambos se informa la dispersión."""
    n = min(len(t_imu_saltos), len(t_vid_saltos), 3)
    if n == 0:
        return None, None
    d = np.asarray(t_imu_saltos[:n]) - np.asarray(t_vid_saltos[:n])
    return float(np.median(d)), (float(d.max() - d.min()) if n > 1 else None)


def desfase_por_reloj(meta, archivo_imu, archivo_video):
    """Desfase t_IMU = t_video + desfase a partir de los relojes guardados en sesion.json: la IMU tiene su
    hora de inicio en el PC (reloj sincronizado, incertidumbre de pocos ms) y la cámara la suya (hora del
    celular corregida al PC). Devuelve None si falta alguno (sesiones antiguas o IMU sin datos en vivo)."""
    try:
        eq = next(e for e in meta.get("equipos", []) if e.get("archivo") == archivo_imu)
        vid = next(v for v in meta.get("videos", []) if v.get("archivo") == archivo_video)
        ini_imu = (eq.get("reloj") or {}).get("inicio_pc")
        ini_vid = vid.get("inicio_pc")
        if ini_imu is None or ini_vid is None:
            return None
        return float(ini_vid) - float(ini_imu)
    except StopIteration:
        return None


TOLERANCIA_SALTO_S = 0.2   # el reloj de la sesión acierta a pocas centésimas: un "salto" más lejos no es el mismo


def afinar_con_saltos(desfase_reloj, t_imu_saltos, t_vid_saltos, tolerancia_s=TOLERANCIA_SALTO_S):
    """Usa los saltos del video para afinar el desfase del reloj: para cada salto del video busca un golpe de
    la IMU a menos de tolerancia_s de donde el reloj dice que debería estar. Así un paso fuerte al caminar,
    que también supera el umbral de la IMU, no se confunde con un salto. Devuelve (desfase, n_emparejados)."""
    d = []
    for tv in t_vid_saltos:
        esperado = tv + desfase_reloj
        cerca = [ti for ti in t_imu_saltos if abs(ti - esperado) <= tolerancia_s]
        if cerca:
            d.append(min(cerca, key=lambda ti: abs(ti - esperado)) - tv)
    if not d:
        return desfase_reloj, 0
    return float(np.median(d)), len(d)


# ------------------------------------------------------------------ concordancia
def bland_altman(cam, imu):
    cam, imu = np.asarray(cam, float), np.asarray(imu, float)
    d = cam - imu
    sesgo = float(d.mean())
    sd = float(d.std(ddof=1)) if len(d) > 1 else float("nan")
    return {"n": int(len(d)), "sesgo_hz": sesgo, "sd_hz": sd,
            "loa_inf_hz": sesgo - 1.96 * sd, "loa_sup_hz": sesgo + 1.96 * sd}


def tendencia_bland_altman(cam, imu):
    """Recta de la diferencia (cámara − IMU) contra el promedio. Una pendiente clara puede ser un sesgo
    proporcional, o solo que un instrumento tiene más ruido que el otro: con errores al azar mayores en la
    cámara, la diferencia y el promedio suben juntos aunque no haya sesgo. Por eso se informa también la
    desviación estándar de cada uno."""
    from scipy import stats
    cam, imu = np.asarray(cam, float), np.asarray(imu, float)
    if len(cam) < 3:
        return None
    r = stats.linregress((cam + imu) / 2, cam - imu)
    return {"pendiente": float(r.slope), "intercepto": float(r.intercept), "r": float(r.rvalue),
            "p": float(r.pvalue), "de_camara_hz": float(cam.std(ddof=1)), "de_imu_hz": float(imu.std(ddof=1))}


def icc_a1(cam, imu):
    """ICC(A,1): dos vías, acuerdo absoluto, medida única (McGraw y Wong)."""
    x = np.column_stack([cam, imu]).astype(float)
    n, k = x.shape
    if n < 2:
        return float("nan")
    gm = x.mean()
    msr = k * ((x.mean(axis=1) - gm) ** 2).sum() / (n - 1)
    msc = n * ((x.mean(axis=0) - gm) ** 2).sum() / (k - 1)
    sse = ((x - x.mean(axis=1, keepdims=True) - x.mean(axis=0, keepdims=True) + gm) ** 2).sum()
    mse = sse / ((n - 1) * (k - 1))
    return float((msr - mse) / (msr + (k - 1) * mse + k * (msc - mse) / n))


def evaluar_criterios(tabla):
    """tabla: DataFrame con columnas frec_camara_hz, frec_imu_hz, condicion."""
    ba = bland_altman(tabla["frec_camara_hz"], tabla["frec_imu_hz"])
    icc = icc_a1(tabla["frec_camara_hz"], tabla["frec_imu_hz"])
    normal = tabla[tabla["condicion"].str.lower().str.startswith("normal")]
    icc_n = icc_a1(normal["frec_camara_hz"], normal["frec_imu_hz"]) if len(normal) > 1 else float("nan")
    loa = max(abs(ba["loa_inf_hz"]), abs(ba["loa_sup_hz"])) if np.isfinite(ba["sd_hz"]) else float("nan")
    c = CRITERIOS
    return {
        **ba, "icc_global": icc, "icc_normal": icc_n, "n_normal": int(len(normal)),
        "cumple_sesgo": bool(abs(ba["sesgo_hz"]) <= c["sesgo_max_hz"]),
        "cumple_loa": bool(np.isfinite(loa) and loa <= c["loa_max_hz"]),
        "cumple_icc_global": bool(np.isfinite(icc) and icc >= c["icc_min_global"]),
        "cumple_icc_normal": bool(np.isfinite(icc_n) and icc_n >= c["icc_min_normal"]),
    }


# ------------------------------------------------------------------ revisión del sensor quieto
def revisar_sensor_quieto(v):
    """Con la IMU quieta (columnas ax, ay, az en g y gx, gy, gz en °/s): revisa que el acelerómetro mida
    1 g y que el giroscopio no tenga un desvío grande. No corrige nada: la frecuencia dominante no depende
    de estos desvíos (es la posición del pico en el espectro), así que no hace falta calibrar para el estudio.
    Devuelve un dict con 'ok', 'resumen' y 'texto'."""
    v = np.asarray(v, dtype=float)
    acc, gir = v[:, :3], v[:, 3:6]
    mod = np.linalg.norm(acc, axis=1)
    g_media, g_sd = float(np.mean(mod)), float(np.std(mod))
    sesgo = np.mean(gir, axis=0)
    ruido = np.std(gir, axis=0)
    quieta = g_sd < 0.02 and float(np.max(ruido)) < 2.0
    problemas = []
    if not quieta:
        problemas.append("la IMU se movió durante la revisión: déjala quieta sobre la mesa y repite")
    if not 0.95 <= g_media <= 1.05:
        problemas.append(f"el acelerómetro mide {g_media:.3f} g en reposo (debería ser cerca de 1)")
    if float(np.max(np.abs(sesgo))) > 5:
        problemas.append("el giroscopio tiene un desvío de más de 5 °/s en reposo")
    ok = not problemas
    resumen = (f"|a| = {g_media:.3f} ± {g_sd:.3f} g; desvío del giroscopio "
               f"{sesgo[0]:+.1f} / {sesgo[1]:+.1f} / {sesgo[2]:+.1f} °/s; " + ("OK" if ok else "revisar"))
    texto = ("✔ El sensor está bien.\n\n" if ok else "⚠ Hay algo que revisar:\n• " + "\n• ".join(problemas) + "\n\n") + \
        f"Aceleración total en reposo: {g_media:.3f} g (variación {g_sd:.3f} g)\n" \
        f"Desvío del giroscopio en reposo: x {sesgo[0]:+.2f}, y {sesgo[1]:+.2f}, z {sesgo[2]:+.2f} °/s\n\n" \
        "Para el estudio no hace falta calibrar: la frecuencia dominante es la posición del pico del " \
        "espectro y no cambia con estos pequeños desvíos."
    return {"ok": ok, "quieta": quieta, "g_media": g_media, "g_sd": g_sd, "sesgo_giro": sesgo.tolist(),
            "resumen": resumen, "texto": texto}
