"""E5: compara DKT, SAKT y HDC sobre OULAD y elige el modelo que se distribuye en E1.

Uso normal (dentro del contenedor de E5, ver correr_todo.sh):
    python e5/e5_benchmark.py --oulad /datos/oulad --salida /resultados/e5
Prueba rápida con datos inventados (solo comprueba que el código corre; no son resultados):
    python e5/e5_benchmark.py --rapido --salida /tmp/e5_prueba

Cada combinación modelo x repetición corre en un proceso aparte para medir su memoria pico.
Regla de selección, fijada antes de correr (ver REGLA): entre los modelos que cumplen los límites del
equipo de referencia, el de mayor AUC mediana en INT8; si el siguiente está a menos de 0,01, el más pequeño.
"""
import argparse
import csv
import json
import os
import shutil
import statistics
import subprocess
import sys
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import comun  # noqa: E402

MODELOS = ["DKT", "SAKT", "HDC"]
SEMILLAS = [11, 22, 33, 44, 55]
REGLA = {
    "ram_pico_max_mb": 4096,      # teléfono de referencia del diagnóstico: 4 GB
    "latencia_p50_max_ms": 100,   # una predicción, un hilo
    "margen_auc": 0.01,
}


def cargar(args):
    if args.rapido:
        datos, q = comun.sinteticos()
    else:
        datos, q = comun.preparar(comun.leer_oulad(args.oulad))
    entreno, validacion, prueba = comun.particion(list(datos))
    return datos, q, entreno, validacion, prueba


def rss_pico_mb():
    try:
        import resource

        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # Linux: KB
    except ImportError:
        return None


def una(args):
    """Entrena y evalúa un modelo con una semilla. Escribe un JSON con todas las medidas."""
    import random

    import numpy as np

    semilla = SEMILLAS[args.rep - 1]
    random.seed(semilla)
    np.random.seed(semilla)
    datos, q, entreno, validacion, prueba = cargar(args)
    r = {"modelo": args.modelo, "rep": args.rep, "semilla": semilla, "n_items": q,
         "estudiantes": {"entreno": len(entreno), "validacion": len(validacion), "prueba": len(prueba)},
         "pares": {"entreno": comun.contar_pares(datos, entreno), "prueba": comun.contar_pares(datos, prueba)}}
    destino_modelo = os.path.join(args.salida, "modelos")
    os.makedirs(destino_modelo, exist_ok=True)

    if args.modelo == "HDC":
        k = 10
        tr = comun.pares_hdc(datos, entreno + validacion, k)
        te = comun.pares_hdc(datos, prueba, k)
        m = comun.HDC(q, dim=args.hdc_dim, k=k, epocas=1 if args.rapido else 5, semilla=semilla)
        t0 = time.perf_counter()
        m.entrenar(*tr)
        r["entrenamiento_s"] = time.perf_counter() - t0
        p = m.puntajes(*te[:3])
        r["auc"] = comun.auc(te[3], p)
        r["accuracy"] = float(((p > 0).astype(int) == te[3]).mean())
        mq = m.cuantizar_prototipos()
        r["auc_int8"] = comun.auc(te[3], mq.puntajes(*te[:3]))
        r["bytes_float32"], r["bytes_int8"] = m.tamanos()
        tiempos = []
        for j in range(500):
            sel = slice(j % len(te[0]), j % len(te[0]) + 1)
            a = time.perf_counter()
            mq.puntajes(te[0][sel], te[1][sel], te[2][sel])
            tiempos.append((time.perf_counter() - a) * 1000)
        ruta = os.path.join(destino_modelo, f"HDC_r{args.rep}_int8.npz")
        mq.guardar_int8(ruta)
    else:
        import torch

        import redes

        torch.manual_seed(semilla)
        torch.set_num_threads(args.hilos)
        clase = redes.DKT if args.modelo == "DKT" else redes.SAKT
        m = clase(q)
        tr = redes.ventanas(datos, entreno, q)
        va = redes.ventanas(datos, validacion, q)
        te = redes.ventanas(datos, prueba, q)
        t0 = time.perf_counter()
        r["historial"] = redes.entrenar(m, tr, va, q, comun.auc, epocas=1 if args.rapido else 20, semilla=semilla)
        r["entrenamiento_s"] = time.perf_counter() - t0
        y, p = redes.predecir(m, te, q)
        r["auc"] = comun.auc(y, p)
        r["accuracy"] = float(((p >= 0.5).astype(int) == y).mean())
        mq = redes.cuantizar(m)
        y8, p8 = redes.predecir(mq, te, q)
        r["auc_int8"] = comun.auc(y8, p8)
        r["bytes_float32"] = redes.bytes_modelo(m)
        r["bytes_int8"] = redes.bytes_modelo(mq)
        torch.set_num_threads(1)  # latencia en un solo hilo, como un equipo modesto
        tiempos = redes.latencias(mq, te, q)
        ruta = os.path.join(destino_modelo, f"{args.modelo}_r{args.rep}_int8.pt")
        torch.save(mq.state_dict(), ruta)
        r["torch"] = torch.__version__
    r["archivo_int8"] = os.path.basename(ruta)
    r["bytes_archivo_int8"] = os.path.getsize(ruta)
    r["latencia_p50_ms"] = statistics.median(tiempos)
    r["latencia_p95_ms"] = sorted(tiempos)[int(0.95 * (len(tiempos) - 1))]
    r["ram_pico_mb"] = rss_pico_mb()
    with open(args.json, "w", encoding="utf-8") as f:
        json.dump(r, f, indent=2)


def mediana_ric(valores):
    v = sorted(x for x in valores if x is not None)
    if not v:
        return None, None
    if len(v) < 2:
        return v[0], 0.0
    c = statistics.quantiles(v, n=4, method="inclusive")
    return statistics.median(v), c[2] - c[0]


def elegir(resumen):
    aptos = [m for m in resumen if (resumen[m]["ram_pico_mb"] or 0) <= REGLA["ram_pico_max_mb"]
             and resumen[m]["latencia_p50_ms"] <= REGLA["latencia_p50_max_ms"]]
    if not aptos:
        return None, "ningún modelo cumple los límites"
    aptos.sort(key=lambda m: -resumen[m]["auc_int8"])
    mejor = aptos[0]
    if len(aptos) > 1 and resumen[mejor]["auc_int8"] - resumen[aptos[1]]["auc_int8"] < REGLA["margen_auc"]:
        mejor = min(aptos[:2], key=lambda m: resumen[m]["bytes_archivo_int8"])
        return mejor, "AUC INT8 a menos del margen: se elige el archivo más pequeño"
    return mejor, "mayor AUC mediana en INT8 entre los aptos"


def principal(args):
    os.makedirs(args.salida, exist_ok=True)
    crudos = os.path.join(args.salida, "corridas")
    os.makedirs(crudos, exist_ok=True)
    filas = []
    for modelo in args.modelos.split(","):
        for rep in range(1, args.reps + 1):
            ruta = os.path.join(crudos, f"{modelo}_r{rep}.json")
            if not os.path.exists(ruta):  # se retoma si se interrumpe
                print(f"=== {time.strftime('%F %T')} E5 {modelo} rep {rep}", flush=True)
                orden = [sys.executable, os.path.abspath(__file__), "una", "--modelo", modelo, "--rep", str(rep),
                         "--json", ruta + ".tmp", "--salida", args.salida, "--hilos", str(args.hilos),
                         "--hdc-dim", str(args.hdc_dim)]
                orden += ["--rapido"] if args.rapido else ["--oulad", args.oulad]
                subprocess.run(orden, check=True)
                os.replace(ruta + ".tmp", ruta)
            with open(ruta, encoding="utf-8") as f:
                filas.append(json.load(f))

    columnas = ["modelo", "rep", "semilla", "auc", "auc_int8", "accuracy", "entrenamiento_s", "latencia_p50_ms",
                "latencia_p95_ms", "bytes_float32", "bytes_int8", "bytes_archivo_int8", "ram_pico_mb"]
    with open(os.path.join(args.salida, "benchmark_e5.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(columnas)
        w.writerows([[fila.get(c) for c in columnas] for fila in filas])

    resumen = {}
    for modelo in sorted({fila["modelo"] for fila in filas}):
        grupo = [fila for fila in filas if fila["modelo"] == modelo]
        resumen[modelo] = {"repeticiones": len(grupo)}
        for c in columnas[3:]:
            med, ric = mediana_ric([fila.get(c) for fila in grupo])
            resumen[modelo][c] = med
            resumen[modelo][c + "_ric"] = ric
    elegido, motivo = elegir(resumen)
    salida = {
        "fecha": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "datos": "sinteticos_de_prueba (NO son resultados)" if args.rapido else "OULAD",
        "particion": {k: filas[0][k] for k in ("estudiantes", "pares", "n_items")} if filas else None,
        "regla_seleccion": REGLA,
        "resumen": resumen,
        "modelo_elegido": elegido,
        "motivo": motivo,
    }
    if elegido:
        rep_mediana = sorted((fila for fila in filas if fila["modelo"] == elegido), key=lambda x: x["auc_int8"])
        fila = rep_mediana[len(rep_mediana) // 2]
        origen = os.path.join(args.salida, "modelos", fila["archivo_int8"])
        extension = os.path.splitext(origen)[1]
        shutil.copyfile(origen, os.path.join(args.salida, f"modelo_seleccionado{extension}"))
        salida["archivo_para_E1"] = f"modelo_seleccionado{extension}"
        salida["bytes_archivo_para_E1"] = os.path.getsize(origen)
        salida["rep_exportada"] = fila["rep"]
    with open(os.path.join(args.salida, "resumen_e5.json"), "w", encoding="utf-8") as f:
        json.dump(salida, f, indent=2, ensure_ascii=False)
    print(json.dumps({"modelo_elegido": elegido, "motivo": motivo}, ensure_ascii=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("orden", nargs="?", default="todo", choices=["todo", "una"])
    p.add_argument("--oulad", help="carpeta con studentAssessment.csv de OULAD")
    p.add_argument("--salida", required=True)
    p.add_argument("--modelos", default=",".join(MODELOS))
    p.add_argument("--reps", type=int, default=5)
    p.add_argument("--hilos", type=int, default=4)
    p.add_argument("--hdc-dim", type=int, default=4096)
    p.add_argument("--rapido", action="store_true")
    p.add_argument("--modelo")
    p.add_argument("--rep", type=int)
    p.add_argument("--json")
    a = p.parse_args()
    if not a.rapido and not a.oulad:
        p.error("falta --oulad (o --rapido para la prueba con datos inventados)")
    una(a) if a.orden == "una" else principal(a)
