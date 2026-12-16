"""Lee bases y archivos de una corrida desde dentro de un contenedor (los archivos son del usuario root).

Uso:  python src/inspeccion.py '<json>'   con  {"nombre": ["patron_glob", "consulta SQL"], ...}
      Si la consulta es "sha256" devuelve la huella del archivo; si es "json", su contenido.
Imprime {"nombre": {"archivo": resultado}}.
"""
import glob
import hashlib
import json
import sqlite3
import sys
import time


def leer(ruta, consulta):
    if consulta == "sha256":
        with open(ruta, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    if consulta == "json":
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    for intento in range(10):  # otra escritura puede tener la base bloqueada un instante
        try:
            con = sqlite3.connect(ruta, timeout=5)
            try:
                return con.execute(consulta).fetchall()
            finally:
                con.close()
        except sqlite3.OperationalError:
            if intento == 9:
                raise
            time.sleep(0.5)


if __name__ == "__main__":
    pedido = json.loads(sys.argv[1])
    print(json.dumps({n: {r: leer(r, c) for r in sorted(glob.glob(p))} for n, (p, c) in pedido.items()}))
