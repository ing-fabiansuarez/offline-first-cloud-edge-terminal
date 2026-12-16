"""E5, parte sin PyTorch: lectura de OULAD, secuencias, partición, AUC y el clasificador HDC.

Tarea: con el historial de evaluaciones de un estudiante, predecir si en la siguiente obtiene 40 o más
(el umbral de aprobación de OULAD). Cada evaluación (id_assessment) es un ítem.
"""
import csv
import os
import random

import numpy as np

UMBRAL = 40.0
SEMILLA_PARTICION = 20261125


def leer_oulad(carpeta):
    """Devuelve {id_student: [(fecha, id_assessment, acierto), ...]} ordenado por fecha.
    Se excluyen las filas sin puntaje y las convalidadas (is_banked = 1)."""
    ruta = os.path.join(carpeta, "studentAssessment.csv")
    secuencias = {}
    with open(ruta, newline="", encoding="utf-8") as f:
        for fila in csv.DictReader(f):
            puntaje = (fila.get("score") or "").strip()
            if puntaje in ("", "?") or fila.get("is_banked", "0").strip() == "1":
                continue
            fecha = (fila.get("date_submitted") or "").strip()
            secuencias.setdefault(fila["id_student"], []).append(
                (float(fecha) if fecha not in ("", "?") else 0.0, int(fila["id_assessment"]), float(puntaje) >= UMBRAL)
            )
    for s in secuencias.values():
        s.sort()
    return secuencias


def preparar(secuencias, min_largo=2):
    """Mapea ítems a índices 0..Q-1 y deja solo estudiantes con al menos dos evaluaciones."""
    items = sorted({i for s in secuencias.values() for _, i, _ in s})
    indice = {i: k for k, i in enumerate(items)}
    datos = {
        e: ([indice[i] for _, i, _ in s], [int(a) for _, _, a in s])
        for e, s in sorted(secuencias.items()) if len(s) >= min_largo
    }
    return datos, len(items)


def particion(estudiantes, prop_prueba=0.2, prop_validacion=0.1, semilla=SEMILLA_PARTICION):
    """Partición fija por estudiante: ninguno aparece en dos conjuntos."""
    orden = sorted(estudiantes)
    random.Random(semilla).shuffle(orden)
    n_prueba = int(round(len(orden) * prop_prueba))
    prueba, resto = orden[:n_prueba], orden[n_prueba:]
    n_val = int(round(len(resto) * prop_validacion))
    return resto[n_val:], resto[:n_val], prueba


def sinteticos(n_estudiantes=600, n_items=40, semilla=1):
    """Datos inventados SOLO para probar que el código corre (--rapido). No son resultados."""
    azar = np.random.default_rng(semilla)
    dificultad = azar.normal(0, 1, n_items)
    datos = {}
    for e in range(n_estudiantes):
        habilidad = azar.normal(0, 1)
        largo = int(azar.integers(2, 15))
        items = azar.integers(0, n_items, largo).tolist()
        aciertos = [int(azar.random() < 1 / (1 + np.exp(-(habilidad - dificultad[i])))) for i in items]
        datos[f"s{e}"] = (items, aciertos)
    return datos, n_items


def contar_pares(datos, estudiantes):
    return sum(len(datos[e][0]) - 1 for e in estudiantes)


def auc(etiquetas, puntajes):
    """Área bajo la curva ROC por rangos (Mann-Whitney), con empates promediados."""
    y = np.asarray(etiquetas, dtype=np.int64)
    s = np.asarray(puntajes, dtype=np.float64)
    positivos, negativos = int(y.sum()), int(len(y) - y.sum())
    if positivos == 0 or negativos == 0:
        return float("nan")
    _, inversa, conteos = np.unique(s, return_inverse=True, return_counts=True)
    fin = np.cumsum(conteos)
    rango_medio = fin - (conteos - 1) / 2.0  # rangos desde 1
    rangos = rango_medio[inversa]
    return float((rangos[y == 1].sum() - positivos * (positivos + 1) / 2) / (positivos * negativos))


# ---------------------------------------------------------------- HDC
def pares_hdc(datos, estudiantes, k):
    """Para cada predicción: ítem objetivo, las k interacciones previas (relleno -1) y la etiqueta."""
    objetivo, hist_i, hist_r, etiqueta = [], [], [], []
    for e in estudiantes:
        items, aciertos = datos[e]
        for t in range(1, len(items)):
            previos = list(range(max(0, t - k), t))[::-1]  # la más reciente primero
            hi = [items[j] for j in previos] + [-1] * (k - len(previos))
            hr = [aciertos[j] for j in previos] + [0] * (k - len(previos))
            objetivo.append(items[t])
            hist_i.append(hi)
            hist_r.append(hr)
            etiqueta.append(aciertos[t])
    return (np.array(objetivo, dtype=np.int64), np.array(hist_i, dtype=np.int64),
            np.array(hist_r, dtype=np.int64), np.array(etiqueta, dtype=np.int64))


class HDC:
    """Clasificador hiperdimensional con vectores bipolares.

    Cada ítem y cada respuesta (acierto o fallo) tiene un hipervector aleatorio. El historial se codifica
    sumando las interacciones (ítem por respuesta), cada una permutada según su posición. Se combina con el
    ítem objetivo y se compara con dos prototipos (aprueba o no) que se ajustan con reentrenamiento."""

    def __init__(self, n_items, dim=4096, k=10, epocas=5, tasa=1.0, semilla=0):
        azar = np.random.default_rng(semilla)
        self.items = azar.choice(np.array([-1, 1], dtype=np.int8), size=(n_items, dim))
        self.respuestas = azar.choice(np.array([-1, 1], dtype=np.int8), size=(2, dim))
        self.dim, self.k, self.epocas, self.tasa = dim, k, epocas, tasa
        self.prototipos = np.zeros((2, dim), dtype=np.float32)

    def codificar(self, objetivo, hist_i, hist_r):
        h = np.zeros((len(objetivo), self.dim), dtype=np.float32)
        for j in range(self.k):
            valido = hist_i[:, j] >= 0
            if not valido.any():
                continue
            v = self.items[np.where(valido, hist_i[:, j], 0)] * self.respuestas[hist_r[:, j]]
            h += np.roll(v, j + 1, axis=1).astype(np.float32) * valido[:, None]
        h = np.where(h >= 0, 1.0, -1.0).astype(np.float32)
        destino = self.items[objetivo].astype(np.float32)
        return h * destino + np.roll(destino, -1, axis=1)

    def _puntaje_vectores(self, v):
        normas = np.linalg.norm(self.prototipos, axis=1) + 1e-9
        sim = (v @ self.prototipos.T) / (np.linalg.norm(v, axis=1, keepdims=True) + 1e-9) / normas
        return sim[:, 1] - sim[:, 0]

    def entrenar(self, objetivo, hist_i, hist_r, etiqueta, lote=2048):
        for a in range(0, len(objetivo), lote):
            v = self.codificar(objetivo[a:a + lote], hist_i[a:a + lote], hist_r[a:a + lote])
            y = etiqueta[a:a + lote]
            self.prototipos[1] += v[y == 1].sum(axis=0)
            self.prototipos[0] += v[y == 0].sum(axis=0)
        for _ in range(self.epocas):
            for a in range(0, len(objetivo), lote):
                v = self.codificar(objetivo[a:a + lote], hist_i[a:a + lote], hist_r[a:a + lote])
                y = etiqueta[a:a + lote]
                pred = (self._puntaje_vectores(v) > 0).astype(np.int64)
                mal = pred != y
                if mal.any():
                    for clase in (0, 1):
                        sel = mal & (y == clase)
                        if sel.any():
                            self.prototipos[clase] += self.tasa * v[sel].sum(axis=0)
                            self.prototipos[1 - clase] -= self.tasa * v[sel].sum(axis=0)

    def puntajes(self, objetivo, hist_i, hist_r, lote=2048):
        return np.concatenate([
            self._puntaje_vectores(self.codificar(objetivo[a:a + lote], hist_i[a:a + lote], hist_r[a:a + lote]))
            for a in range(0, len(objetivo), lote)
        ])

    def tamanos(self):
        """Bytes del modelo: hipervectores de ítems y respuestas en int8 y prototipos en float32 o int8."""
        base = self.items.nbytes + self.respuestas.nbytes
        return base + self.prototipos.astype(np.float32).nbytes, base + self.prototipos.size

    def guardar_int8(self, ruta):
        escala = np.abs(self.prototipos).max() / 127 if np.abs(self.prototipos).max() > 0 else 1.0
        np.savez(ruta, items=self.items, respuestas=self.respuestas,
                 prototipos=np.round(self.prototipos / escala).astype(np.int8), escala=np.float32(escala))

    def cuantizar_prototipos(self):
        """Copia con prototipos redondeados a int8, para medir la AUC tras la cuantización."""
        otro = HDC.__new__(HDC)
        otro.__dict__.update(self.__dict__)
        maximo = np.abs(self.prototipos).max()
        escala = maximo / 127 if maximo > 0 else 1.0
        otro.prototipos = (np.round(self.prototipos / escala) * escala).astype(np.float32)
        return otro
