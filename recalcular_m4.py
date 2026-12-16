"""Recalcula M4 (tiempo de recuperación) desde las bases guardadas, sin repetir corridas.

Por qué: hasta la versión df769fd, metricas.py medía M4 como "último evento recibido por la Nube menos el fin
del último corte". Como los Terminales siguen generando eventos hasta el final de la sesión, eso mide casi el
tiempo que queda de sesión, no la recuperación.

Definición corregida, para cada corte k con fin f_k:
    M4_k = max(recibido de los eventos generados antes de f_k) - f_k   (0 si ya estaban todos antes de f_k)
Es el tiempo que tarda la Nube en tener todo lo que se generó hasta el fin del corte, es decir, en vaciar el
atraso acumulado. pendientes_k cuenta los eventos generados antes de f_k que nunca llegaron a la Nube; en C1
son los perdidos (sin cola local), y en C2 y C3 deben ser 0.

Uso: python recalcular_m4.py <carpeta_resultados> <carpeta_salida>
Escribe m4_por_corrida.csv y m4_resumen.csv (medianas y cuartiles por experimento, configuración y perfil).
"""
import csv
import glob
import json
import os
import re
import sqlite3
import statistics
import sys

PATRON = re.compile(r"^(e[23])_(c[123])_(P[123])_n(\d+)_r(\d+)$")


def m4_de_corrida(carpeta):
    with open(os.path.join(carpeta, "cortes.json"), encoding="utf-8") as f:
        cortes = json.load(f)
    generados = {}
    for ruta in glob.glob(os.path.join(carpeta, "medidas_*.csv")):
        with open(ruta, newline="", encoding="utf-8") as f:
            for t, _nodo, tipo, det in csv.reader(f):
                if tipo == "evento_generado":
                    generados[det] = float(t)
    con = sqlite3.connect(f"file:{os.path.join(carpeta, 'nube.db')}?mode=ro", uri=True)
    recibido = dict(con.execute("SELECT event_id, MIN(recibido) FROM eventos GROUP BY event_id"))
    con.close()
    salida = []
    for k, (inicio, fin) in enumerate(cortes, 1):
        antes = [e for e, t in generados.items() if t <= fin]
        llegados = [recibido[e] for e in antes if e in recibido]
        salida.append({
            "corte": k,
            "duracion_corte_s": round(fin - inicio, 1),
            "eventos_hasta_fin": len(antes),
            "pendientes": len(antes) - len(llegados),
            "M4_s": round(max(0.0, max(llegados) - fin), 2) if llegados else None,
        })
    return salida


def cuartiles(valores):
    v = sorted(valores)
    if len(v) == 1:
        return v[0], v[0], v[0]
    q = statistics.quantiles(v, n=4, method="inclusive")
    return q[0], statistics.median(v), q[2]


def principal(resultados, destino):
    filas = []
    for carpeta in sorted(glob.glob(os.path.join(resultados, "e[23]_*"))):
        m = PATRON.match(os.path.basename(carpeta))
        if not m or not os.path.exists(os.path.join(carpeta, "nube.db")):
            continue
        exp, config, perfil, n, rep = m.groups()
        for c in m4_de_corrida(carpeta):
            filas.append({"corrida": os.path.basename(carpeta), "experimento": exp, "config": config,
                          "perfil": perfil, "n": int(n), "rep": int(rep), **c})
    os.makedirs(destino, exist_ok=True)
    with open(os.path.join(destino, "m4_por_corrida.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]), delimiter=";")
        w.writeheader()
        w.writerows(filas)
    grupos = {}
    for r in filas:
        grupos.setdefault((r["experimento"], r["config"], r["perfil"], r["n"], r["corte"]), []).append(r)
    with open(os.path.join(destino, "m4_resumen.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["experimento", "config", "perfil", "n", "corte", "duracion_corte_s", "corridas",
                    "M4_mediana_s", "M4_q1_s", "M4_q3_s", "M4_max_s", "pendientes_total"])
        for clave, rs in sorted(grupos.items()):
            v = [r["M4_s"] for r in rs if r["M4_s"] is not None]
            q1, med, q3 = cuartiles(v) if v else (None, None, None)
            w.writerow([*clave, statistics.median(r["duracion_corte_s"] for r in rs), len(rs),
                        med, q1, q3, max(v) if v else None, sum(r["pendientes"] for r in rs)])
    print(f"{len(filas)} filas (corrida x corte) escritas en {destino}")


if __name__ == "__main__":
    principal(sys.argv[1], sys.argv[2])
