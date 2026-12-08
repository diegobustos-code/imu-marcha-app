"""Recepción de los equipos, control remoto y guardado de sesiones.

Cada equipo se identifica por la dirección IP desde la que llegan sus paquetes, así que el PC
puede recibir a la vez del celular y de cualquier IMU (M5StickS3, M5StickC Plus2 o ESP32 + MPU-6050).

Los celulares con la pantalla «Cámara» abierta también aparecen como equipos (rol «camara»): no envían
datos, pero graban video al iniciar el registro y, al detener, el PC descarga el video con el nombre de la
sesión a la misma carpeta que los datos de la IMU.

Nombres: todo lo de una sesión empieza con su nombre, para que el video y los datos se emparejen solos:
<sesión>_imu_<equipo>.csv y <sesión>_video_<cámara>.mp4 (por ejemplo P01_tug_1_imu_M5StickS3.csv y
P01_tug_1_video_frontal.mp4). En el celular el video se llama <sesión>.mp4 y en la IMU el respaldo <sesión>.bin.

Memoria de los equipos: cuando el respaldo (o el video) se descargó completo y se comprobó su tamaño, el PC lo
borra del equipo y le avisa (firmware 2.1 lo muestra en pantalla). Si algo falla, no se borra nada.

Tipo de registro: «estudio» guarda en <carpeta>/<participante>/<sesión>; «prueba» guarda en
<carpeta>/_pruebas/<participante>/<sesión>, y sus resultados no entran a resultados_etapa2.csv.
"""
import collections
import json
import os
import socket
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from . import protocolo as P
from . import reloj as R

# Condiciones para considerar a un equipo "listo para grabar"
LISTO_HZ = (95, 105)
LISTO_PERDIDA_PCT = 1.0
LISTO_BATERIA_PCT = 20
LISTO_MEMORIA_KB = 1000          # ~10 minutos de respaldo
LISTO_VIDEO_MB = 1500            # ~10 minutos de video a 1080p y 60 cuadros por segundo
ESPERA_VIDEO_S = 30              # lo que puede tardar el celular en cerrar el archivo de video


# ---------------------------------------------------------------- control HTTP
def pedir(ip, ruta, timeout=2.0, binario=False):
    url = f"http://{ip}:{P.PUERTO_CONTROL}{ruta}"
    with urllib.request.urlopen(url, timeout=timeout) as r:
        datos = r.read()
    return datos if binario else json.loads(datos.decode("utf-8"))


def descargar_a_archivo(ip, ruta, destino, bytes_esperados=None, timeout=60, progreso=None):
    """Descarga en trozos directo al disco (los videos pesan cientos de MB). Primero a un temporal; si el
    tamaño no coincide con el esperado, lanza un error y no deja el archivo a medias."""
    destino = Path(destino)
    tmp = destino.with_suffix(destino.suffix + ".tmp")
    url = f"http://{ip}:{P.PUERTO_CONTROL}{ruta}"
    total = 0
    with urllib.request.urlopen(url, timeout=timeout) as r, open(tmp, "wb") as f:
        while True:
            trozo = r.read(1 << 20)
            if not trozo:
                break
            f.write(trozo)
            total += len(trozo)
            if progreso:
                progreso(total)
    if bytes_esperados is not None and total != bytes_esperados:
        tmp.unlink(missing_ok=True)
        raise IOError(f"descarga incompleta ({total} de {bytes_esperados} bytes)")
    os.replace(tmp, destino)
    return total


def pedir_reintentando(ip, ruta, intentos=3, espera=1.0, **kw):
    """Igual que pedir(), pero reintenta si la red falla (WiFi intermitente)."""
    ultimo = None
    for k in range(intentos):
        try:
            return pedir(ip, ruta, **kw)
        except Exception as e:          # noqa: BLE001
            ultimo = e
            if k < intentos - 1:
                time.sleep(espera)
    raise ultimo


class Equipo:
    """Estado de un equipo que está enviando datos."""

    VENTANA = 10 * P.FS

    def __init__(self, ip):
        self.ip = ip
        self.nombre = f"Equipo {ip}"
        self.mac = ""
        self.control = None          # None = sin consultar, True/False = responde o no a HTTP
        self.estado = {}
        self.recibidos = 0
        self.perdidos = 0
        self.reinicios = 0
        self.ultima_sec = None
        self.ultimo_paquete = 0.0
        self.reloj = P.Reloj()
        self.buf_t = collections.deque(maxlen=self.VENTANA)
        self.buf_v = collections.deque(maxlen=self.VENTANA)
        self.lock = threading.Lock()
        self.sinc = R.Sincronizador()
        self.ult_faro = 0.0          # último aviso "estoy disponible" (celular en modo remoto)
        self.faro = {}
        self.encendido_por_pc = False
        self._ult_encendido = 0.0
        self.recientes = collections.deque()   # (t_pc, secuencia) de los últimos 10 s
        self._sinc_cache = (0.0, None)
        # registro en curso
        self.grabando = False
        self.diario = None           # archivo vivo_<equipo>.dat de la sesión
        self._ult_flush = 0.0
        self.rec_recibidos = 0
        self.rec_perdidos = 0
        self.rec_reinicios = 0

    def recibir(self, sec, m, t_pc, datos=None):
        with self.lock:
            if self.ultima_sec is not None and sec < self.ultima_sec and self.ultima_sec - sec > 50:
                self.reinicios += 1
                if self.grabando:
                    self.rec_reinicios += 1
                self.reloj.reinicio()
                self.sinc.reiniciar()
                self.recientes.clear()
            elif self.ultima_sec is not None and sec > self.ultima_sec + 1:
                self.perdidos += sec - self.ultima_sec - 1
                if self.grabando:
                    self.rec_perdidos += sec - self.ultima_sec - 1
            self.ultima_sec = sec
            self.recibidos += 1
            self.ultimo_paquete = t_pc
            vals = P.a_unidades(m)
            for k in range(P.POR_PAQUETE):
                self.buf_t.append(self.reloj.tiempo(int(m[k, 0])))
                self.buf_v.append(vals[k])
            self.sinc.agregar(self.buf_t[-1], t_pc)       # última muestra del paquete
            self.recientes.append((t_pc, sec))
            while self.recientes and t_pc - self.recientes[0][0] > 10:
                self.recientes.popleft()
            if self.grabando:
                self.rec_recibidos += 1
                if self.diario is not None:
                    try:
                        self.diario.write(P.registro_diario(t_pc, datos if datos is not None else P.codificar(sec, m)))
                        if t_pc - self._ult_flush > 1.0:          # al disco al menos una vez por segundo
                            self.diario.flush()
                            os.fsync(self.diario.fileno())
                            self._ult_flush = t_pc
                    except OSError:
                        pass

    def ventana(self):
        with self.lock:
            t = np.array(self.buf_t)
            v = np.array(self.buf_v) if self.buf_v else np.zeros((0, 6))
        return t, v

    @property
    def suscribible(self):
        """IMU con firmware 2.0 o más: puede enviar los datos directo a este PC."""
        return bool((self.estado or {}).get("suscripcion") or (self.faro or {}).get("suscripcion"))

    def red_texto(self):
        """Resumen de la red de una IMU con firmware 2.0 (vacío si no lo informa)."""
        est = self.estado or {}
        modo = est.get("modo_red")
        if not modo:
            return ""
        if modo == "router":
            rssi = est.get("rssi")
            senal = f" {rssi} dBm" if rssi else ""
            return f"router «{est.get('red', '')}»{senal}"
        return "directo (red IMU-Marcha)"

    @property
    def es_camara(self):
        return (self.faro or {}).get("rol") == "camara"

    def activo(self):
        return time.time() - self.ultimo_paquete < 2.0

    def disponible(self):
        """Se puede usar en un registro: envía datos o, si es una cámara, avisa que está abierta."""
        return self.activo() or (self.es_camara and time.time() - self.ult_faro < 3.5)

    def visible(self):
        """Envía datos o, al menos, avisa que está disponible (modo remoto)."""
        return self.activo() or time.time() - self.ult_faro < 3.5

    def en_espera(self):
        return not self.es_camara and not self.activo() and time.time() - self.ult_faro < 3.5

    def sincronia(self):
        """Estimación del reloj (se recalcula como máximo una vez por segundo)."""
        ahora = time.time()
        if ahora - self._sinc_cache[0] > 1.0:
            with self.lock:
                r = self.sinc.estimar()
            self._sinc_cache = (ahora, r)
        return self._sinc_cache[1]

    def ritmo(self):
        """(muestras por segundo, % de paquetes perdidos) en los últimos 10 s."""
        with self.lock:
            rec = list(self.recientes)
        if len(rec) < 2:
            return 0.0, 0.0
        dur = rec[-1][0] - rec[0][0]
        hz = (len(rec) - 1) * P.POR_PAQUETE / dur if dur > 0 else 0.0
        esperados = rec[-1][1] - rec[0][1] + 1
        perd = 100.0 * max(esperados - len(rec), 0) / esperados if esperados > 0 else 0.0
        return hz, perd

    def listo(self):
        """(listo, lista de motivos) para empezar un registro."""
        motivos = []
        if self.es_camara:
            return self.listo_camara()
        if self.en_espera():
            return False, ["en espera: el PC lo está encendiendo…"]
        if not self.activo():
            return False, ["no llegan datos"]
        if self.control is False:
            motivos.append("sin control remoto: no guardará respaldo")
        elif self.control is None:
            motivos.append("identificando el equipo…")
        hz, perd = self.ritmo()
        if len(self.recientes) >= 20:
            if not (LISTO_HZ[0] <= hz <= LISTO_HZ[1]):
                motivos.append(f"envía {hz:.0f} muestras/s (debe ser 100)")
            if perd > LISTO_PERDIDA_PCT:
                motivos.append(f"pierde {perd:.1f} % de los paquetes")
        else:
            motivos.append("midiendo el ritmo…")
        bat = self.estado.get("bateria", -1) if self.estado else -1
        if bat is not None and 0 <= bat < LISTO_BATERIA_PCT:
            motivos.append(f"batería baja ({bat} %)")
        libre = self.estado.get("libre_kb") if self.estado else None
        if libre is not None and libre < LISTO_MEMORIA_KB:
            motivos.append(f"poca memoria para el respaldo ({libre} kB ≈ {libre / 98:.0f} min)")
        _, nivel = R.estado_texto(self.sincronia())
        if nivel == "pendiente":
            motivos.append("reloj aún sin sincronizar")
        elif nivel == "malo":
            motivos.append("sincronización imprecisa (red con mucho retardo)")
        return len(motivos) == 0, motivos

    def listo_camara(self):
        motivos = []
        if time.time() - self.ult_faro > 3.5:
            return False, ["la cámara no responde (¿se cerró la pantalla Cámara?)"]
        est = self.estado or {}
        f = self.faro or {}
        if not f.get("lista", est.get("lista", True)):
            motivos.append("la cámara se está preparando…")
        if (est.get("grabando") or f.get("grabando")) and not self.grabando:
            motivos.append("ya está grabando otra sesión")
        libre = est.get("libre_mb")
        if libre is not None and libre < LISTO_VIDEO_MB:
            motivos.append(f"poca memoria para el video ({libre} MB)")
        bat = est.get("bateria", -1)
        if bat is not None and 0 <= bat < LISTO_BATERIA_PCT:
            motivos.append(f"batería baja ({bat} %)")
        return len(motivos) == 0, motivos


class Receptor(threading.Thread):
    """Escucha el puerto 5005 y reparte los paquetes por equipo."""

    def __init__(self):
        super().__init__(daemon=True)
        self.encender_solos = True    # enciende a distancia los celulares en modo remoto
        self.equipos = {}
        self.lock = threading.Lock()
        self.error = None
        self.activo = True

    def abrir(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        if os.name != "nt":
            # En Windows SO_REUSEADDR deja que otro programa "robe" el puerto; ahí no se usa.
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("", P.PUERTO_DATOS))
        s.settimeout(0.5)
        return s

    def run(self):
        s = None
        while self.activo and s is None:          # si el puerto está bloqueado, se reintenta cada 3 s
            try:
                s = self.abrir()
                self.error = None
            except OSError as e:
                self.error = f"No se pudo abrir el puerto {P.PUERTO_DATOS}: {e}"
                time.sleep(3)
        if s is None:
            return
        while self.activo:
            try:
                datos, (ip, _) = s.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                continue
            if datos[:4] == b"IMUM":
                self.faro(ip, datos[4:])
                continue
            d = P.decodificar(datos)
            if d is None:
                continue
            with self.lock:
                eq = self.equipos.get(ip)
                if eq is None:
                    eq = self.equipos[ip] = Equipo(ip)
                    threading.Thread(target=self.identificar, args=(eq,), daemon=True).start()
            eq.recibir(d[0], d[1], time.time(), datos)
        s.close()

    def faro(self, ip, cuerpo):
        """Aviso de un celular en modo remoto: se muestra en la tabla y, si está en espera, se enciende."""
        try:
            info = json.loads(cuerpo.decode("utf-8"))
        except Exception:  # noqa: BLE001
            return
        with self.lock:
            eq = self.equipos.get(ip)
            if eq is None:
                eq = self.equipos[ip] = Equipo(ip)
        eq.ult_faro = time.time()
        eq.faro = info
        eq.nombre = info.get("equipo", eq.nombre)
        eq.control = True
        if (self.encender_solos and info.get("modo") == "espera" and not eq.activo()
                and time.time() - eq._ult_encendido > 5):
            eq._ult_encendido = time.time()
            threading.Thread(target=self.encender, args=(eq,), daemon=True).start()

    def encender(self, eq):
        try:
            eq.estado = pedir(eq.ip, "/emisor/iniciar", timeout=3)
            eq.encendido_por_pc = True
            eq.mac = eq.estado.get("mac", eq.mac)
        except Exception:  # noqa: BLE001
            pass

    def apagar_encendidos(self):
        """Al cerrar la app: apaga el envío de los celulares que encendió el PC y deja de recibir directo de las IMU."""
        for eq in self.lista():
            if eq.suscribible and not eq.grabando:
                try:
                    pedir(eq.ip, "/desuscribir", timeout=1.5)
                except Exception:  # noqa: BLE001
                    pass
            if eq.encendido_por_pc and not eq.grabando:
                try:
                    pedir(eq.ip, "/emisor/detener", timeout=1.5)
                except Exception:  # noqa: BLE001
                    pass

    def identificar(self, eq):
        try:
            est = pedir(eq.ip, "/estado")
            if est.get("suscripcion"):
                # firmware 2.0: pedir que los datos vengan directo a este PC (unicast, con reenvío del WiFi)
                est = pedir(eq.ip, "/suscribir")
            eq.estado = est
            eq.nombre = est.get("equipo", eq.nombre)
            eq.mac = est.get("mac", "")
            eq.control = True
        except Exception:
            eq.control = False
            if eq.ip.startswith("127."):
                eq.nombre = "Simulador (este PC)"
            else:
                eq.nombre = f"IMU sin control ({eq.ip})"

    def lista(self):
        with self.lock:
            return list(self.equipos.values())


# ---------------------------------------------------------------- sesiones
def limpiar(txt):
    return "".join(c for c in txt if c.isalnum() or c in "_-")[:40]


def nombre_sesion(participante, condicion, repeticion):
    return limpiar(f"{participante}_{condicion}_{repeticion}")


CARPETA_PRUEBAS = "_pruebas"


def carpeta_sesion(base, participante, sesion, tipo="estudio"):
    raiz = Path(base) / CARPETA_PRUEBAS if tipo == "prueba" else Path(base)
    return raiz / limpiar(participante) / sesion


def es_prueba(carpeta):
    return CARPETA_PRUEBAS in Path(carpeta).parts


def archivo_imu(sesion, etiqueta):
    return f"{sesion}_imu_{etiqueta}.csv"


def archivo_video(sesion, etiqueta, ext="mp4"):
    return f"{sesion}_video_{etiqueta}.{ext}"


def etiqueta_archivo(eq):
    return limpiar(eq.nombre.replace(" ", "_").replace("+", "")) or eq.ip.replace(".", "_")


def escribir_json(ruta, datos):
    """Escritura atómica: primero a un temporal y después se reemplaza (un corte no deja el archivo a medias)."""
    ruta = Path(ruta)
    tmp = ruta.with_suffix(ruta.suffix + ".tmp")
    tmp.write_text(json.dumps(datos, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, ruta)


def leer_json(ruta, defecto=None):
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return defecto


# ---------------------------------------------------------------- respaldo del equipo
def archivos_de_sesion(lista, sesion):
    """Del listado /archivos, los de esta sesión en orden: X.bin, X_cont1.bin, X_cont2.bin…"""
    nombres = {f["nombre"].lstrip("/"): f["bytes"] for f in lista}
    orden = []
    if f"{sesion}.bin" in nombres:
        orden.append(f"{sesion}.bin")
    k = 1
    while f"{sesion}_cont{k}.bin" in nombres:
        orden.append(f"{sesion}_cont{k}.bin")
        k += 1
    return [(n, nombres[n]) for n in orden]


def descargar_respaldo(ip, sesion, carpeta, etiqueta, intentos=3):
    """Descarga todos los archivos de respaldo de la sesión (el principal y los de continuación después
    de un reinicio), comprueba su tamaño y devuelve una lista de tramos de paquetes."""
    lista = pedir_reintentando(ip, "/archivos", intentos=intentos, timeout=5)
    archivos = archivos_de_sesion(lista, sesion)
    if not archivos:
        raise FileNotFoundError(f"el equipo no tiene el respaldo {sesion}.bin")
    tramos = []
    for k, (nombre, tam) in enumerate(archivos):
        destino = carpeta / (f"respaldo_{etiqueta}.bin" if k == 0 else f"respaldo_{etiqueta}_cont{k}.bin")
        for intento in range(intentos):
            try:
                datos = pedir(ip, "/archivo?n=" + urllib.parse.quote(nombre), timeout=60, binario=True)
                if len(datos) != tam:
                    raise IOError(f"descarga incompleta de {nombre} ({len(datos)} de {tam} bytes)")
                break
            except Exception:  # noqa: BLE001
                if intento == intentos - 1:
                    raise
                time.sleep(1.5)
        tmp = destino.with_suffix(".tmp")
        tmp.write_bytes(datos)
        os.replace(tmp, destino)
        tramos.append(P.leer_bin(destino))
    return tramos


def respaldo_local(carpeta, etiqueta):
    """Tramos del respaldo ya descargado antes (si existe)."""
    tramos = []
    base = carpeta / f"respaldo_{etiqueta}.bin"
    if base.exists():
        tramos.append(P.leer_bin(base))
        k = 1
        while (carpeta / f"respaldo_{etiqueta}_cont{k}.bin").exists():
            tramos.append(P.leer_bin(carpeta / f"respaldo_{etiqueta}_cont{k}.bin"))
            k += 1
    return tramos


# ---------------------------------------------------------------- armado de los archivos de un equipo
def muestras_saturadas(df):
    """Muestras con algún eje en el tope del formato (±4 g o ±500 °/s): el firmware recorta ahí."""
    if not len(df):
        return 0
    acc = df[["ax_g", "ay_g", "az_g"]].abs().to_numpy() >= 32767 / P.ESC_ACC
    giro = df[["gx_dps", "gy_dps", "gz_dps"]].abs().to_numpy() >= 32767 / P.ESC_GIRO
    return int((acc.any(axis=1) | giro.any(axis=1)).sum())


def armar_equipo(carpeta, info, vivos, tramos_resp):
    """Une lo recibido en vivo con el respaldo, tramo por tramo (un tramo por cada encendido del equipo),
    y escribe imu_<equipo>.csv y paquetes_<equipo>.csv. Devuelve el resumen para sesion.json."""
    etiqueta = info["etiqueta"]
    nombre_csv = archivo_imu(Path(carpeta).name, etiqueta)
    tramos_vivo = P.separar_tramos(vivos)
    n = max(len(tramos_vivo), len(tramos_resp))
    tramos_finales, recuperados, faltantes, perdidos_vivo = [], 0, 0, 0
    for k in range(n):
        tv = tramos_vivo[k] if k < len(tramos_vivo) else []
        tr = tramos_resp[k] if k < len(tramos_resp) else []
        sv = {s for s, _, _ in tv}
        if tv:
            perdidos_vivo += max(max(sv) - min(sv) + 1 - len(sv), 0)
        comb = {}
        for s_, m in tr:
            comb.setdefault(s_, m)
        for s_, m, _ in tv:
            comb.setdefault(s_, m)
        if tr:
            lo, hi = min(s_ for s_, _ in tr), max(s_ for s_, _ in tr)
            if tv:      # lo recibido en vivo justo antes de /inicio o después de /fin también sirve
                lo, hi = min(lo, min(sv)), max(hi, max(sv))
            recuperados += len(set(comb) - sv)
        orden = sorted(comb.items())
        if orden:
            faltantes += orden[-1][0] - orden[0][0] + 1 - len(orden)
        tramos_finales.append(orden)
    df, reinicios = P.paquetes_a_tabla(None, tramos=tramos_finales)
    if len(df):
        P.guardar_csv(df, carpeta / nombre_csv)
    reloj, relojes = None, []
    if vivos and len(df):
        for k, tv in enumerate(tramos_vivo):
            sub = df[df["tramo"] == k]
            ult = sub.groupby("secuencia")["t_s"].max()
            pares = [(ult[s_], t) for s_, _, t in tv if s_ in ult.index]
            r = R.ajustar(*np.array(pares).T) if len(pares) >= 10 else None
            if r:
                # hora del PC (epoch) en t_s = 0 de este tramo
                r["inicio_pc"] = r["desfase_s"]
                r["inicio_pc_hora"] = datetime.fromtimestamp(r["desfase_s"]).isoformat(timespec="milliseconds")
                r["formula"] = "t_pc = inicio_pc + t_s * (1 + deriva_ppm / 1e6)"
                r["tramo"] = k
            relojes.append(r)
        reloj = relojes[0] if relojes else None
        pd.DataFrame({"secuencia": [s_ for s_, _, _ in vivos],
                      "t_pc_s": [round(t - vivos[0][2], 4) for _, _, t in vivos],
                      "hora_pc": [datetime.fromtimestamp(t).isoformat(timespec="milliseconds") for _, _, t in vivos]}
                     ).to_csv(carpeta / f"paquetes_{etiqueta}.csv", index=False)
    return {
        "equipo": info["nombre"], "ip": info["ip"], "mac": info.get("mac", ""), "etiqueta": etiqueta,
        "archivo": nombre_csv, "paquetes_en_vivo": len(vivos), "perdidos_en_vivo": perdidos_vivo,
        "recuperados_del_respaldo": recuperados, "faltantes_final": max(faltantes, 0),
        "muestras": int(len(df)), "duracion_s": round(float(df["t_s"].iloc[-1]), 2) if len(df) else 0.0,
        "reinicios": reinicios, "con_respaldo": bool(tramos_resp), "tramos_respaldo": len(tramos_resp),
        "muestras_saturadas": muestras_saturadas(df),
        "reloj": reloj, "reloj_por_tramo": relojes if len(relojes) > 1 else None,
    }


# ---------------------------------------------------------------- respaldos pendientes
def ruta_pendientes(base):
    return Path(base) / "pendientes.json"


def leer_pendientes(base):
    return leer_json(ruta_pendientes(base), []) or []


def guardar_pendientes(base, lista):
    Path(base).mkdir(parents=True, exist_ok=True)
    escribir_json(ruta_pendientes(base), lista)


def agregar_pendiente(base, item):
    lista = [p for p in leer_pendientes(base) if not (p["carpeta"] == item["carpeta"] and p["etiqueta"] == item["etiqueta"])]
    lista.append(item)
    guardar_pendientes(base, lista)


def cerrar_y_bajar(info, sesion, carpeta, mensajes, intentos=3):
    """Envía /fin si el equipo sigue grabando esta sesión y descarga el respaldo.
    Devuelve (tramos_respaldo, fin_ok, descarga_ok)."""
    ip = info["ip"]
    fin_ok = False
    try:
        est = pedir_reintentando(ip, "/estado", intentos=intentos, timeout=2)
        if est.get("grabando") and est.get("sesion") == sesion:
            pedir_reintentando(ip, "/fin", intentos=intentos, timeout=3)
        fin_ok = True
    except Exception as e:  # noqa: BLE001
        mensajes.append(f"{info['nombre']}: no respondió a /fin ({e}).")
        return [], False, False
    try:
        return descargar_respaldo(ip, sesion, carpeta, info["etiqueta"], intentos=intentos), fin_ok, True
    except Exception as e:  # noqa: BLE001
        mensajes.append(f"{info['nombre']}: no se pudo descargar el respaldo ({e}).")
        return [], fin_ok, False


# ---------------------------------------------------------------- cámaras
def medir_reloj_camara(ip, veces=5):
    """Diferencia entre el reloj del celular y el del PC, con la consulta de menor retardo (como NTP).
    Devuelve (reloj_celular − reloj_PC en ms, retardo de ida y vuelta en ms) o None."""
    mejor = None
    for _ in range(veces):
        try:
            t0 = time.time()
            r = pedir(ip, "/camara/hora", timeout=2)
            t1 = time.time()
        except Exception:  # noqa: BLE001
            continue
        rtt = (t1 - t0) * 1000
        desfase = r["t_ms"] - (t0 + t1) / 2 * 1000
        if mejor is None or rtt < mejor[1]:
            mejor = (desfase, rtt)
    return (round(mejor[0], 1), round(mejor[1], 1)) if mejor else None


def iniciar_camara(info, sesion):
    """Ordena grabar a la cámara y guarda la diferencia de relojes medida justo antes."""
    info["reloj"] = medir_reloj_camara(info["ip"])
    est = pedir_reintentando(info["ip"], "/camara/inicio?sesion=" + urllib.parse.quote(sesion), intentos=3, timeout=4)
    if not est.get("grabando"):
        raise RuntimeError(est.get("error") or "la cámara no empezó a grabar")
    info["inicio_pc"] = time.time()
    return est


def resumen_video(info, meta_video=None, archivo=None, bytes_=0, ok=False):
    m = meta_video or {}
    rel = info.get("reloj")
    r = {"equipo": info["nombre"], "ip": info["ip"], "etiqueta": info["etiqueta"], "tipo": "camara",
         "archivo": archivo, "bytes": bytes_, "con_video": ok,
         "fps_pedido": m.get("fps_pedido"), "fps_real": m.get("fps_real"), "cuadros": m.get("cuadros"),
         "duracion_s": m.get("duracion_s"), "resolucion": m.get("resolucion"), "camara": m.get("camara"),
         "orientacion": m.get("orientacion"), "posicion": m.get("posicion"),
         "inicio_celular_ms": m.get("inicio_ms"),
         "reloj_celular_menos_pc_ms": rel[0] if rel else None, "retardo_red_ms": rel[1] if rel else None}
    if m.get("inicio_ms") is not None and rel:
        # hora del PC en el primer cuadro (aprox.; la sincronización fina se hace con los saltos)
        inicio_pc = (m["inicio_ms"] - rel[0]) / 1000
        r["inicio_pc"] = round(inicio_pc, 3)
        r["inicio_pc_hora"] = datetime.fromtimestamp(inicio_pc).isoformat(timespec="milliseconds")
    if m.get("error"):
        r["error_celular"] = m["error"]
    return r


def cerrar_y_bajar_video(info, sesion, carpeta, mensajes, progreso=lambda t: None, intentos=3):
    """Detiene la cámara (si sigue grabando esta sesión), espera a que cierre el archivo y descarga el
    video y sus datos. Devuelve (resumen, descarga_ok)."""
    ip, etiqueta = info["ip"], info["etiqueta"]
    try:
        est = pedir_reintentando(ip, "/camara/estado", intentos=intentos, timeout=3)
        if est.get("grabando") and est.get("sesion") == sesion:
            pedir_reintentando(ip, "/camara/fin", intentos=intentos, timeout=5)
        limite = time.time() + ESPERA_VIDEO_S
        while time.time() < limite:
            est = pedir_reintentando(ip, "/camara/estado", intentos=intentos, timeout=3)
            if not est.get("grabando") and not est.get("cerrando"):
                break
            time.sleep(0.5)
        lista = {f["nombre"]: f["bytes"] for f in pedir_reintentando(ip, "/camara/archivos", intentos=intentos, timeout=5)}
    except Exception as e:  # noqa: BLE001
        mensajes.append(f"{info['nombre']}: no respondió al detener la cámara ({e}).")
        return resumen_video(info), False
    if f"{sesion}.mp4" not in lista:
        mensajes.append(f"{info['nombre']}: el celular no tiene el video {sesion}.mp4.")
        return resumen_video(info), False
    meta_video = {}
    try:
        meta_video = pedir_reintentando(ip, "/camara/archivo?n=" + urllib.parse.quote(f"{sesion}.json"),
                                        intentos=intentos, timeout=10)
        escribir_json(carpeta / archivo_video(sesion, etiqueta, "json"), meta_video)
    except Exception:  # noqa: BLE001
        pass
    archivo = archivo_video(sesion, etiqueta)
    tam = lista[f"{sesion}.mp4"]
    for k in range(intentos):
        try:
            progreso(f"Descargando el video de {info['nombre']} ({tam / 1e6:.0f} MB)…")
            descargar_a_archivo(ip, "/camara/archivo?n=" + urllib.parse.quote(f"{sesion}.mp4"), carpeta / archivo,
                                bytes_esperados=tam, timeout=60)
            return resumen_video(info, meta_video, archivo, tam, True), True
        except Exception as e:  # noqa: BLE001
            if k == intentos - 1:
                mensajes.append(f"{info['nombre']}: no se pudo descargar el video ({e}).")
            time.sleep(1.5)
    return resumen_video(info, meta_video), False


def actualizar_video_en_sesion(carpeta, resumen):
    meta = leer_json(carpeta / "sesion.json", {}) or {}
    vids = [v for v in meta.get("videos", []) if v.get("etiqueta") != resumen["etiqueta"]]
    vids.append(resumen)
    meta["videos"] = vids
    meta["pendientes"] = [p for p in meta.get("pendientes", []) if p != resumen["etiqueta"]]
    meta["todo_ok"], meta["problemas"] = veredicto(meta)
    escribir_json(carpeta / "sesion.json", meta)


def borrar_video_en_camara(ip, sesion):
    for n in (f"{sesion}.mp4", f"{sesion}.json"):
        try:
            pedir(ip, "/camara/borrar?n=" + urllib.parse.quote(n), timeout=3)
        except Exception:  # noqa: BLE001
            pass


def actualizar_equipo_en_sesion(carpeta, resumen):
    meta = leer_json(carpeta / "sesion.json", {}) or {}
    eqs = [e for e in meta.get("equipos", []) if e.get("etiqueta") != resumen["etiqueta"]]
    eqs.append(resumen)
    meta["equipos"] = eqs
    meta["pendientes"] = [p for p in meta.get("pendientes", []) if p != resumen["etiqueta"]]
    meta["todo_ok"], meta["problemas"] = veredicto(meta)
    escribir_json(carpeta / "sesion.json", meta)


def procesar_pendientes(base, equipos_activos, mensajes=None):
    """Intenta cerrar y descargar los respaldos que quedaron pendientes. equipos_activos: lista de Equipo
    que hoy están enviando datos (se reconocen por su MAC o, si no la tienen, por su IP)."""
    mensajes = mensajes if mensajes is not None else []
    lista = leer_pendientes(base)
    if not lista:
        return mensajes
    quedan = []
    for p in lista:
        if p.get("tipo") == "camara":
            eq = next((e for e in equipos_activos if e.es_camara and e.disponible() and
                       (e.nombre == p["nombre"] or e.ip == p["ip"])), None)
            if eq is None:
                quedan.append(p)
                continue
            carpeta = Path(p["carpeta"])
            resumen, ok = cerrar_y_bajar_video(dict(p, ip=eq.ip), p["sesion"], carpeta, mensajes, intentos=2)
            if not ok:
                quedan.append(p)
                continue
            resumen["liberado_en_equipo"] = liberar_video(dict(p, ip=eq.ip), p["sesion"], carpeta, resumen)
            actualizar_video_en_sesion(carpeta, resumen)
            mensajes.append(f"{p['nombre']}: video pendiente de {p['sesion']} descargado ({resumen['archivo']}).")
            continue
        eq = next((e for e in equipos_activos if e.control and e.activo() and
                   ((p.get("mac") and e.mac == p.get("mac")) or (not p.get("mac") and e.ip == p["ip"]))), None)
        if eq is None:
            quedan.append(p)
            continue
        info = dict(p, ip=eq.ip)
        carpeta = Path(p["carpeta"])
        tramos, _, ok = cerrar_y_bajar(info, p["sesion"], carpeta, mensajes, intentos=2)
        if not ok:
            quedan.append(p)
            continue
        vivos = P.leer_diario(carpeta / f"vivo_{p['etiqueta']}.dat")
        resumen = armar_equipo(carpeta, info, vivos, tramos)
        resumen["liberado_en_equipo"] = liberar_respaldo(info, p["sesion"], carpeta, resumen)
        actualizar_equipo_en_sesion(carpeta, resumen)
        mensajes.append(f"{p['nombre']}: respaldo pendiente de {p['sesion']} recuperado; "
                        f"faltantes {resumen['faltantes_final']}.")
    guardar_pendientes(base, quedan)
    return mensajes


# ---------------------------------------------------------------- memoria de los equipos
def avisar_equipo(ip, texto, ok=True, pitido=None):
    """Muestra un aviso en la pantalla de la IMU (firmware 2.1; los anteriores lo ignoran). pitido: "inicio",
    "ok" o "revisar" (firmware 2.4 en los Stick; los anteriores no pitan)."""
    args = {"txt": texto[:60], "ok": "1" if ok else "0"}
    if pitido:
        args["pitido"] = pitido
    try:
        pedir(ip, "/aviso?" + urllib.parse.urlencode(args), timeout=2)
    except Exception:  # noqa: BLE001
        pass


def respaldo_verificado(ip, sesion, carpeta, etiqueta):
    """True si cada archivo de la sesión en el equipo tiene una copia en el PC del mismo tamaño."""
    archivos = archivos_de_sesion(pedir(ip, "/archivos", timeout=5), sesion)
    if not archivos:
        return False
    for k, (_, tam) in enumerate(archivos):
        local = Path(carpeta) / (f"respaldo_{etiqueta}.bin" if k == 0 else f"respaldo_{etiqueta}_cont{k}.bin")
        if not local.exists() or local.stat().st_size != tam:
            return False
    return True


def liberar_respaldo(info, sesion, carpeta, resumen):
    """Borra el respaldo de la IMU solo si la copia del PC está completa (mismo tamaño, archivo por archivo)
    y el CSV de la sesión quedó escrito. Devuelve True si quedó borrado."""
    if not resumen.get("muestras") or not (Path(carpeta) / resumen["archivo"]).exists():
        return False
    try:
        if not respaldo_verificado(info["ip"], sesion, carpeta, info["etiqueta"]):
            return False
        for nombre, _ in archivos_de_sesion(pedir(info["ip"], "/archivos", timeout=5), sesion):
            pedir_reintentando(info["ip"], "/borrar?n=" + urllib.parse.quote(nombre), intentos=2, timeout=3)
        return not archivos_de_sesion(pedir(info["ip"], "/archivos", timeout=5), sesion)
    except Exception:  # noqa: BLE001
        return False


def liberar_video(info, sesion, carpeta, resumen):
    """Borra el video del celular solo si la copia del PC tiene el mismo tamaño que el original."""
    local = Path(carpeta) / (resumen.get("archivo") or "")
    if not resumen.get("con_video") or not local.is_file() or local.stat().st_size != resumen.get("bytes"):
        return False
    borrar_video_en_camara(info["ip"], sesion)
    try:
        lista = {f["nombre"] for f in pedir(info["ip"], "/camara/archivos", timeout=5)}
        return f"{sesion}.mp4" not in lista
    except Exception:  # noqa: BLE001
        return False


def veredicto(meta):
    """(todo_ok, lista de problemas) de una sesión ya guardada."""
    problemas = []
    for e in meta.get("equipos", []):
        if not e.get("muestras"):
            problemas.append(f"{e['equipo']}: no se guardaron datos")
        elif e.get("faltantes_final"):
            problemas.append(f"{e['equipo']}: faltan {e['faltantes_final']} paquetes")
        if e.get("muestras") and e.get("reinicios"):
            # Los tramos se unen seguidos: los segundos que tardó en volver a encender no quedan medidos
            # y el tiempo después del reinicio queda corrido. El plan dice que esa pasada se repite.
            problemas.append(f"{e['equipo']}: se reinició durante el registro ({e['reinicios']} vez/veces); "
                             "el tiempo del reinicio no queda medido, repita la pasada")
    for v in meta.get("videos", []):
        if not v.get("con_video"):
            problemas.append(f"{v['equipo']}: el video no se descargó")
    for p in meta.get("pendientes", []):
        problemas.append(f"{p}: quedó pendiente")
    return not problemas, problemas


# ---------------------------------------------------------------- sesión
def finalizar(carpeta, equipos_info, meta, mensajes, progreso=lambda t: None, recuperada=False):
    """Cierra una sesión (normal o recuperada): /fin, descarga, unión y sesion.json."""
    base = Path(meta["base"])
    liberar = meta.get("liberar", True)
    resumen, pendientes, videos = [], [], []
    for info in equipos_info:
        if info.get("tipo") == "camara":
            progreso(f"Deteniendo la cámara {info['nombre']}…")
            r, ok = cerrar_y_bajar_video(info, meta["sesion"], carpeta, mensajes, progreso)
            if ok and liberar:
                r["liberado_en_equipo"] = liberar_video(info, meta["sesion"], carpeta, r)
            if not ok:
                pendientes.append(info["etiqueta"])
                agregar_pendiente(base, {**info, "carpeta": str(carpeta), "sesion": meta["sesion"]})
                mensajes.append(f"{info['nombre']}: el video quedó en el celular; se descargará solo cuando la "
                                "pantalla Cámara vuelva a estar abierta en la red.")
            videos.append(r)
            continue
        tramos, fin_ok, ok = [], False, False
        if info.get("control"):
            progreso(f"Cerrando y descargando el respaldo de {info['nombre']}…")
            tramos, fin_ok, ok = cerrar_y_bajar(info, meta["sesion"], carpeta, mensajes)
        if not ok:
            tramos = respaldo_local(carpeta, info["etiqueta"])      # por si ya se había bajado antes
        vivos = P.leer_diario(carpeta / f"vivo_{info['etiqueta']}.dat")
        r = armar_equipo(carpeta, info, vivos, tramos)
        if ok and liberar:
            progreso(f"Comprobando la copia y liberando la memoria de {info['nombre']}…")
            r["liberado_en_equipo"] = liberar_respaldo(info, meta["sesion"], carpeta, r)
        if info.get("control") and not ok:
            pendientes.append(info["etiqueta"])
            agregar_pendiente(base, {**info, "carpeta": str(carpeta), "sesion": meta["sesion"]})
            mensajes.append(f"{info['nombre']}: el respaldo quedó pendiente; se descargará solo cuando el equipo "
                            "vuelva a la red (o con «Recuperar respaldos»).")
        resumen.append(r)
    meta = dict(meta)
    meta.update({"equipos": resumen, "videos": videos, "mensajes": mensajes, "pendientes": pendientes,
                 "recuperada": recuperada})
    meta["todo_ok"], meta["problemas"] = veredicto(meta)
    escribir_json(carpeta / "sesion.json", meta)
    (carpeta / "en_curso.json").unlink(missing_ok=True)
    for info in equipos_info:
        if info.get("tipo") != "camara" and info.get("control"):
            e = next((x for x in resumen if x["etiqueta"] == info["etiqueta"]), {})
            pitar = meta.get("pitidos", False)
            if meta["todo_ok"]:
                avisar_equipo(info["ip"], f"OK {meta['sesion']}" + (" (borrado)" if e.get("liberado_en_equipo") else ""),
                              pitido="ok" if pitar else None)
            else:
                avisar_equipo(info["ip"], f"REVISAR {meta['sesion']} en el PC", ok=False,
                              pitido="revisar" if pitar else None)
    return meta


def sesiones_sin_terminar(base):
    if not Path(base).exists():
        return []
    return sorted(list(Path(base).glob("*/*/en_curso.json")) + list((Path(base) / CARPETA_PRUEBAS).glob("*/*/en_curso.json")))


def recuperar_sesion(carpeta, progreso=lambda t: None):
    """Cierra una sesión que quedó abierta porque el PC se cerró durante el registro."""
    carpeta = Path(carpeta)
    meta = leer_json(carpeta / "en_curso.json")
    if meta is None:
        raise FileNotFoundError("no hay en_curso.json")
    mensajes = [f"Sesión recuperada después de un cierre inesperado del PC (iniciada {meta['inicio']})."]
    fin = datetime.now()
    meta["fin"] = fin.isoformat(timespec="seconds")
    meta["duracion_s"] = None       # se desconoce el momento real del término
    return finalizar(carpeta, meta["equipos_info"], meta, mensajes, progreso, recuperada=True)


def mover_a_descartadas(carpeta, base):
    """No se borra nada de forma definitiva: la sesión pasa a <base>/_descartadas/ con la fecha y hora."""
    carpeta, base = Path(carpeta), Path(base)
    if not carpeta.exists():
        return None
    destino = base / "_descartadas" / f"{carpeta.name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    destino.parent.mkdir(parents=True, exist_ok=True)
    os.replace(carpeta, destino)
    guardar_pendientes(base, [p for p in leer_pendientes(base) if Path(p["carpeta"]) != carpeta])
    return destino


def borrar_respaldo_en_equipo(ip, sesion):
    """Borra de la memoria del equipo los archivos de una sesión descartada (si responde)."""
    try:
        for nombre, _ in archivos_de_sesion(pedir(ip, "/archivos", timeout=3), sesion):
            pedir(ip, "/borrar?n=" + urllib.parse.quote(nombre), timeout=3)
    except Exception:  # noqa: BLE001
        pass


def descartar_sesion(carpeta, base):
    """Descarta una sesión ya guardada: la mueve a _descartadas y libera la memoria de los equipos."""
    meta = leer_json(Path(carpeta) / "sesion.json", {}) or {}
    for e in meta.get("equipos", []):
        if e.get("con_respaldo") or e.get("ip"):
            borrar_respaldo_en_equipo(e["ip"], meta.get("sesion", Path(carpeta).name))
    for v in meta.get("videos", []):
        if v.get("ip"):
            borrar_video_en_camara(v["ip"], meta.get("sesion", Path(carpeta).name))
    return mover_a_descartadas(carpeta, base)


class Registro:
    """Inicia, detiene y guarda una sesión con todos los equipos elegidos.

    Protecciones: cada paquete se escribe al disco apenas llega (vivo_<equipo>.dat), la sesión queda
    marcada con en_curso.json hasta que termina bien, las órdenes se reintentan, y si un respaldo no se
    puede bajar queda en pendientes.json para descargarlo cuando el equipo vuelva."""

    def __init__(self, equipos, base, participante, condicion, repeticion, notas="", tipo="estudio", liberar=True,
                 pitidos=False, largo_m=None, inicio_posicion="de_pie"):
        self.largo_m = largo_m
        self.inicio_posicion = inicio_posicion
        self.equipos = equipos
        self.tipo = tipo
        self.liberar = liberar
        self.pitidos = pitidos
        self.base = Path(base)
        self.participante = limpiar(participante)
        self.condicion = condicion
        self.repeticion = repeticion
        self.notas = notas
        self.sesion = nombre_sesion(participante, condicion, repeticion)
        self.carpeta = carpeta_sesion(base, participante, self.sesion, tipo)
        self.inicio = None
        self.mensajes = []
        self.infos = []

    def meta_base(self):
        return {"sesion": self.sesion, "participante": self.participante, "condicion": self.condicion,
                "repeticion": self.repeticion, "notas": self.notas, "base": str(self.base),
                "inicio": self.inicio.isoformat(timespec="seconds"), "fs_hz": P.FS,
                "tipo": self.tipo, "liberar": self.liberar, "pitidos": self.pitidos,
                "largo_m": self.largo_m, "inicio_posicion": self.inicio_posicion}

    def iniciar(self):
        self.carpeta.mkdir(parents=True, exist_ok=True)
        # una sesión anterior con el mismo nombre no debe mezclarse con esta
        for viejo in list(self.carpeta.glob("vivo_*.dat")) + list(self.carpeta.glob("respaldo_*.bin")):
            viejo.unlink()
        self.inicio = datetime.now()
        self.infos = [{"ip": eq.ip, "mac": eq.mac, "nombre": eq.nombre, "etiqueta": etiqueta_archivo(eq),
                       "control": bool(eq.control), **({"tipo": "camara"} if eq.es_camara else {})}
                      for eq in self.equipos]
        escribir_json(self.carpeta / "en_curso.json", {**self.meta_base(), "equipos_info": self.infos})
        # primero las cámaras, para que el video ya esté corriendo cuando empiecen los datos
        for eq, info in zip(self.equipos, self.infos):
            if info.get("tipo") != "camara":
                continue
            try:
                iniciar_camara(info, self.sesion)
                eq.grabando = True
            except Exception as e:  # noqa: BLE001
                self.mensajes.append(f"{eq.nombre}: la cámara no empezó a grabar ({e}).")
        escribir_json(self.carpeta / "en_curso.json", {**self.meta_base(), "equipos_info": self.infos})
        for eq, info in zip(self.equipos, self.infos):
            if info.get("tipo") == "camara":
                continue
            with eq.lock:
                eq.diario = open(self.carpeta / f"vivo_{info['etiqueta']}.dat", "ab")
                eq.rec_recibidos = eq.rec_perdidos = eq.rec_reinicios = 0
                eq.grabando = True
            if eq.control:
                try:
                    pedir_reintentando(eq.ip, "/inicio?sesion=" + urllib.parse.quote(self.sesion), intentos=3, timeout=2)
                except Exception as e:  # noqa: BLE001
                    self.mensajes.append(f"{eq.nombre}: no respondió a /inicio ({e}); se guarda solo lo recibido.")

    def avisar_inicio(self):
        """Cuando todo quedó grabando, la IMU pita largo: es la señal para empezar a caminar (firmware 2.4).
        Si una cámara o un equipo no partió, pita grave tres veces y muestra qué revisar."""
        ok = not self.mensajes
        texto = "GRABANDO: a caminar" if ok else "REVISAR: " + self.mensajes[0]
        for eq, info in zip(self.equipos, self.infos):
            if info.get("tipo") != "camara" and info.get("control"):
                avisar_equipo(eq.ip, texto, ok=ok, pitido=("inicio" if ok else "revisar") if self.pitidos else None)
        return ok

    def _cerrar_diarios(self):
        for eq in self.equipos:
            with eq.lock:
                eq.grabando = False
                if eq.diario is not None:
                    eq.diario.close()
                    eq.diario = None

    def descartar(self):
        """Cancela el registro en curso (por ejemplo, si algo salió mal al inicio): detiene la grabación en
        los equipos, borra su respaldo de esta sesión y mueve lo guardado a _descartadas."""
        self._cerrar_diarios()
        for info in self.infos:
            if info.get("tipo") == "camara":
                try:
                    pedir_reintentando(info["ip"], "/camara/fin", intentos=2, timeout=3)
                    time.sleep(1.0)
                except Exception:  # noqa: BLE001
                    pass
                borrar_video_en_camara(info["ip"], self.sesion)
                continue
            if info.get("control"):
                try:
                    pedir_reintentando(info["ip"], "/fin", intentos=2, timeout=2)
                except Exception:  # noqa: BLE001
                    pass
                borrar_respaldo_en_equipo(info["ip"], self.sesion)
        (self.carpeta / "en_curso.json").unlink(missing_ok=True)
        return mover_a_descartadas(self.carpeta, self.base)

    def detener(self, progreso=lambda txt: None):
        fin = datetime.now()
        # Todos los equipos paran a la vez y de inmediato: las cámaras y también las IMU. Antes la IMU recibía
        # /fin recién después de bajar y verificar el video, y seguía grabando (y en GRABANDO) varios segundos.
        # Las descargas vienen después, en finalizar().
        def parar(info):
            try:
                if info.get("tipo") == "camara":
                    pedir_reintentando(info["ip"], "/camara/fin", intentos=2, timeout=3)
                elif info.get("control"):
                    est = pedir_reintentando(info["ip"], "/estado", intentos=2, timeout=2)
                    if est.get("grabando") and est.get("sesion") == self.sesion:
                        pedir_reintentando(info["ip"], "/fin", intentos=2, timeout=3)
            except Exception:  # noqa: BLE001
                pass            # finalizar() vuelve a intentar /fin y avisa si no responde
        hilos = [threading.Thread(target=parar, args=(info,), daemon=True) for info in self.infos]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join(timeout=8)
        for eq in self.equipos:
            with eq.lock:
                eq.grabando = False
                if eq.diario is not None:
                    eq.diario.flush()
                    os.fsync(eq.diario.fileno())
                    eq.diario.close()
                    eq.diario = None
        meta = {**self.meta_base(), "fin": fin.isoformat(timespec="seconds"),
                "duracion_s": round((fin - self.inicio).total_seconds(), 1)}
        return finalizar(self.carpeta, self.infos, meta, self.mensajes, progreso)
