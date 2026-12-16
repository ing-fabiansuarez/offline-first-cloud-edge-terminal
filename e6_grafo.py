"""E6: grafo de prerrequisitos. Valida los grafos, mide las consultas en el equipo y en el Borde,
y mide cuánto tarda el grafo en llegar de la Nube al Borde y del Borde al Terminal en el montaje C3/P1.

Uso:  python3 e6_grafo.py [--grafo-base e6/grafo_base.json] [--consultas 200] [--salida resultados]
      python3 e6_grafo.py --solo-local        (sin Docker: solo validación y consultas en el equipo)
Resultados en <salida>/e6/: resultados_e6.json, resultados_e6.csv y los grafos usados.
"""
import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(BASE, "src"))
import ejecutar  # noqa: E402
import grafo as g  # noqa: E402

# (nombre, nodos, relaciones, semilla). El primero tiene el tamaño del grafo base del proyecto.
SINTETICOS = [
    ("sintetico_84", 55, 84, 6001),
    ("sintetico_1000", 200, 1000, 6002),
    ("sintetico_10000", 2000, 10000, 6003),
    ("sintetico_100000", 20000, 100000, 6004),
]
PERFIL = "P1"


def huella(ruta):
    with open(ruta, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def compose(*orden, entrada=None, capturar=True):
    r = subprocess.run(["docker", "compose", "--profile", "c3", *orden], cwd=BASE, check=True, text=True,
                       input=entrada, stdout=subprocess.PIPE if capturar else None)
    return r.stdout.strip() if capturar else None


MEDIR_DESCARGA = r"""
import json, os, statistics, time, urllib.request
url = os.environ["URL_BORDE"] + "/contenido/grafo"
t = []
for _ in range(%d):
    a = time.perf_counter()
    with urllib.request.urlopen(url, timeout=60) as r:
        datos = r.read()
    t.append((time.perf_counter() - a) * 1000)
print(json.dumps({"bytes": len(datos), "descarga_p50_ms": statistics.median(t), "descarga_max_ms": max(t)}))
"""


def preparar_grafos(carpeta, base):
    grafos = []
    if base:
        destino = os.path.join(carpeta, "grafo_base.json")
        with open(base, encoding="utf-8") as f, open(destino, "w", encoding="utf-8") as d:
            json.dump(json.load(f), d)
        grafos.append(("base", destino))
    for nombre, nodos, relaciones, semilla in SINTETICOS:
        destino = os.path.join(carpeta, f"{nombre}.json")
        with open(destino, "w", encoding="utf-8") as f:
            json.dump(g.generar(nodos, relaciones, semilla), f)
        grafos.append((nombre, destino))
    return grafos


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--grafo-base", help="grafo real del proyecto, si existe (formato {concepto: [prerrequisitos]})")
    p.add_argument("--consultas", type=int, default=200)
    p.add_argument("--descargas", type=int, default=20)
    p.add_argument("--salida", default="resultados")
    p.add_argument("--solo-local", action="store_true")
    p.add_argument("--espera-max", type=int, default=900)
    args = p.parse_args()

    carpeta = os.path.abspath(os.path.join(BASE, args.salida, "e6"))
    if os.path.exists(os.path.join(carpeta, "resultados_e6.json")):
        p.error(f"E6 ya terminó y no se sobrescribe: {carpeta}")
    os.makedirs(carpeta, exist_ok=True)
    base = args.grafo_base or (os.path.join(BASE, "e6", "grafo_base.json")
                               if os.path.exists(os.path.join(BASE, "e6", "grafo_base.json")) else None)
    grafos = preparar_grafos(carpeta, base)

    filas = []
    for i, (nombre, ruta) in enumerate(grafos):
        with open(ruta, encoding="utf-8") as f:
            datos = json.load(f)
        errores = g.validar(datos)
        fila = {"grafo": nombre, "valido": not errores, "errores": len(errores), "bytes_json": os.path.getsize(ruta)}
        fila.update({f"local_{k}": v for k, v in g.medir(datos, args.consultas, 7000 + i).items()
                     if k not in ("nodos", "relaciones", "raices", "hojas")})
        fila.update(g.resumen(datos))
        filas.append(fila)
        print(f"local {nombre}: {fila}", flush=True)

    if not args.solo_local:
        corrida = os.path.join(carpeta, "montaje")
        os.makedirs(corrida, exist_ok=True)
        os.environ.update(CORRIDA_DIR=corrida, MODO="c3", SEMILLA="e6", GENERAR_EVENTOS="0")
        try:
            compose("up", "-d", "--scale", "terminal=1", capturar=False)
            compose("exec", "-T", "compuerta", "sh", "red/enlace.sh", PERFIL)
            for i, ((nombre, ruta), fila) in enumerate(zip(grafos, filas)):
                with open(ruta, encoding="utf-8") as f:
                    contenido = f.read()
                objetivo = huella(ruta)
                copia = os.path.join(corrida, "borde_servir", "grafo.json")
                inicio = time.time()
                compose("exec", "-T", "nube", "sh", "-c", "cat > /datos/nube_modelos/grafo.tmp && "
                        "mv /datos/nube_modelos/grafo.tmp /datos/nube_modelos/grafo.json", entrada=contenido)
                llegada = None
                while time.time() - inicio < args.espera_max:
                    if os.path.exists(copia) and huella(copia) == objetivo:
                        llegada = time.time() - inicio
                        break
                    time.sleep(0.5)
                # el Borde consulta la Nube cada 5 s, así que el tiempo incluye hasta 5 s de espera
                fila["nube_a_borde_s"] = llegada
                if llegada is None:
                    print(f"AVISO: el grafo {nombre} no llegó al Borde", file=sys.stderr)
                    continue
                med = json.loads(compose("exec", "-T", "borde", "python", "src/grafo.py", "medir",
                                         "/datos/borde_servir/grafo.json", str(args.consultas), str(7000 + i)))
                fila.update({f"borde_{k}": v for k, v in med.items()
                             if k not in ("nodos", "relaciones", "raices", "hojas")})
                des = json.loads(compose("exec", "-T", "terminal", "python", "-c", MEDIR_DESCARGA % args.descargas))
                fila.update({f"terminal_{k}": v for k, v in des.items()})
                print(f"montaje {nombre}: {fila}", flush=True)
        finally:
            compose("down", "--timeout", "5", capturar=False)

    resultado = {
        "fecha": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "perfil_red": None if args.solo_local else PERFIL,
        "consultas_por_grafo": args.consultas,
        "grafo_base_incluido": bool(base),
        "version_codigo": ejecutar.sh("git", "rev-parse", "--short", "HEAD", capturar=True)
        if os.path.isdir(os.path.join(BASE, ".git")) else "sin_git",
        "grafos": filas,
    }
    with open(os.path.join(carpeta, "resultados_e6.json"), "w", encoding="utf-8") as f:
        json.dump(resultado, f, indent=2, ensure_ascii=False)
    columnas = sorted({k for fila in filas for k in fila})
    with open(os.path.join(carpeta, "resultados_e6.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=columnas, delimiter=";")
        w.writeheader()
        w.writerows(filas)
    print(f"E6 terminado: {carpeta}")


if __name__ == "__main__":
    main()
