"""Calcula las métricas M1 a M6 de una corrida. Uso: python metricas.py <carpeta_de_la_corrida>"""
import csv
import glob
import json
import os
import sqlite3
import sys


def _medidas(carpeta):
    filas = []
    for ruta in glob.glob(os.path.join(carpeta, "medidas_*.csv")):
        with open(ruta, newline="", encoding="utf-8") as f:
            filas += [(float(t), nodo, tipo, det) for t, nodo, tipo, det in csv.reader(f)]
    return filas


def _json(carpeta, nombre):
    ruta = os.path.join(carpeta, nombre)
    if not os.path.exists(ruta):
        return None
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def calcular(carpeta):
    filas = _medidas(carpeta)
    cortes = _json(carpeta, "cortes.json") or []  # lista de [inicio, fin]
    generados = sum(1 for f in filas if f[2] == "evento_generado")
    operaciones = [f for f in filas if f[2] == "operacion"]
    r = {"generados": generados, "operaciones": len(operaciones)}

    # M3: operaciones completadas durante los cortes
    en_corte = [f for f in operaciones if any(a <= f[0] <= b for a, b in cortes)]
    r["M3_disponibilidad_local"] = (
        sum(f[3] == "ok" for f in en_corte) / len(en_corte) if en_corte else None
    )

    db = os.path.join(carpeta, "nube.db")
    if os.path.exists(db):
        con = sqlite3.connect(db)
        recibidos = con.execute("SELECT COUNT(DISTINCT event_id) FROM eventos").fetchone()[0]
        ultimo = con.execute("SELECT MAX(recibido) FROM eventos").fetchone()[0]
        r["M5_perdidos"] = generados - recibidos
        r["M6_duplicados"] = con.execute(
            "SELECT COUNT(*) FROM (SELECT event_id FROM eventos GROUP BY event_id HAVING COUNT(*)>1)"
        ).fetchone()[0]
        r["reenvios_detectados"] = con.execute("SELECT COUNT(*) FROM repetidos").fetchone()[0]
        con.close()
        # M4: desde el fin del último corte hasta el último evento confirmado en la Nube
        if cortes and ultimo is not None:
            r["M4_recuperacion_s"] = max(0.0, ultimo - cortes[-1][1])

    # M1: desde la publicación hasta que el último Terminal activa el modelo
    manifiesto = _json(os.path.join(carpeta, "nube_modelos"), "manifiesto.json")
    activados = [f for f in filas if f[2] == "modelo_activado"]
    if manifiesto and activados:
        r["terminales_con_modelo"] = len({f[1] for f in activados})
        r["M1_distribucion_s"] = max(f[0] for f in activados) - manifiesto["publicado"]

    # M2: bytes por el enlace externo, medidos en la compuerta
    trafico = _json(carpeta, "trafico.json")
    if trafico:
        r["M2_trafico_externo_bytes"] = trafico["despues"] - trafico["antes"]
    return r


if __name__ == "__main__":
    print(json.dumps(calcular(sys.argv[1]), indent=2))
