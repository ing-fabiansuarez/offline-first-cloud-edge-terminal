"""Une los metricas.json de E1, E2 y E3 en la tabla final y revisa los criterios de éxito.

Uso:  python3 resumir.py [--resultados resultados] [--salida resumen]
Crea tabla_resultados.csv y criterios.csv, listos para abrir en Excel en español.
No cubre E4, E5 ni E6, ni decide por sí solo las hipótesis.
"""
import argparse
import csv
import json
import os
import random
import re
import statistics

PATRON = re.compile(r"^(e\d+)_(c\d)_(P\d)_n(\d+)_r(\d+)$")
ESPERADAS = {"e1": 120, "e2": 45, "e3": 6}  # corridas de la Tabla 5 del protocolo
COLUMNAS = ["experimento", "config", "perfil", "n", "metrica", "corridas",
            "mediana", "q1", "q3", "riq", "ic95_inf", "ic95_sup"]


def leer_corridas(carpeta):
    """Devuelve las corridas terminadas y las carpetas que no tienen metricas.json."""
    corridas, incompletas = [], []
    if not os.path.isdir(carpeta):
        return corridas, incompletas
    for nombre in sorted(os.listdir(carpeta)):
        m = PATRON.match(nombre)
        if not m:
            continue  # por ejemplo, _interrumpidas
        ruta = os.path.join(carpeta, nombre, "metricas.json")
        if not os.path.exists(ruta):
            incompletas.append(nombre)
            continue
        with open(ruta, encoding="utf-8") as f:
            metricas = json.load(f)
        corridas.append({"nombre": nombre, "experimento": m[1], "config": m[2], "perfil": m[3],
                         "n": int(m[4]), "rep": int(m[5]), "metricas": metricas})
    return corridas, incompletas


def intervalo_bootstrap(valores, semilla, repeticiones=2000):
    """Intervalo del 95 % para la mediana. La semilla fija hace repetible la tabla."""
    if len(valores) < 2:
        return None, None
    azar = random.Random(semilla)
    medianas = sorted(statistics.median(azar.choices(valores, k=len(valores)))
                      for _ in range(repeticiones))
    return medianas[int(0.025 * repeticiones)], medianas[int(0.975 * repeticiones) - 1]


def resumir(corridas):
    """Calcula una fila por condición y métrica."""
    grupos = {}
    for c in corridas:
        for metrica, valor in c["metricas"].items():
            if metrica.startswith("M") and isinstance(valor, (int, float)):
                clave = (c["experimento"], c["config"], c["perfil"], c["n"], metrica)
                grupos.setdefault(clave, []).append(valor)
    filas = []
    for clave, valores in sorted(grupos.items()):
        q1, _, q3 = statistics.quantiles(valores, n=4, method="inclusive") if len(valores) > 1 else (valores[0],) * 3
        inf, sup = intervalo_bootstrap(valores, "_".join(map(str, clave)))
        filas.append(dict(zip(COLUMNAS, (*clave, len(valores), statistics.median(valores),
                                         q1, q3, q3 - q1, inf, sup))))
    return filas


def _fallidas(corridas, regla):
    """Separa las corridas que no cumplen de las que no tienen el dato."""
    malas = [c["nombre"] for c in corridas if regla(c["metricas"]) is False]
    sin_dato = [c["nombre"] for c in corridas if regla(c["metricas"]) is None]
    return malas, sin_dato


def _estado(criterio, condicion, corridas, regla):
    if not corridas:
        return [criterio, condicion, "Sin datos", ""]
    malas, sin_dato = _fallidas(corridas, regla)
    estado = "No cumple" if malas else "Sin datos" if sin_dato else "Cumple"
    return [criterio, condicion, estado, ", ".join(malas + sin_dato)]


def criterios(corridas, filas):
    """Revisa los criterios de la Tabla 6 que se pueden calcular con E1, E2 y E3."""
    def en_cero(m):
        if m.get("M5_perdidos") is None or m.get("M6_duplicados") is None:
            return None
        return m["M5_perdidos"] == 0 and m["M6_duplicados"] == 0

    def local_completa(m):
        return None if m.get("M3_disponibilidad_local") is None else m["M3_disponibilidad_local"] == 1

    sesiones = [c for c in corridas if c["experimento"] in ("e2", "e3") and c["config"] in ("c2", "c3")]
    salida = [
        _estado("Integridad de datos", "M5 = 0 y M6 = 0 en C3", [c for c in corridas if c["config"] == "c3"], en_cero),
        _estado("Función local", "M3 = 100 % en C2 y C3", sesiones, local_completa),
    ]
    indice = {(f["experimento"], f["config"], f["perfil"], f["n"], f["metrica"]): f for f in filas}
    for (exp, config, perfil, n, metrica), c3 in sorted(indice.items()):
        if config != "c3" or metrica not in ("M1_distribucion_s", "M2_trafico_externo_bytes"):
            continue
        c2 = indice.get((exp, "c2", perfil, n, metrica))
        condicion = f"Beneficio del Borde: {metrica}, {exp}, {perfil}, n={n}"
        if not c2 or c2["ic95_inf"] is None or c3["ic95_sup"] is None:
            estado = "Sin datos"
        elif c3["mediana"] < c2["mediana"] and c3["ic95_sup"] < c2["ic95_inf"]:
            estado = "Cumple"
        else:
            estado = "No cumple"
        salida.append(["Beneficio del Borde", condicion, estado, ""])
    return salida


def distribucion_incompleta(corridas):
    """Corridas de E1 en las que M1 no incluye a todos los Terminales."""
    return [c["nombre"] for c in corridas if c["experimento"] == "e1"
            and c["metricas"].get("terminales_con_modelo", 0) < c["n"]]


def _celda(valor):
    if valor is None:
        return ""
    return f"{valor:.3f}".replace(".", ",") if isinstance(valor, float) else valor


def escribir(ruta, encabezado, filas):
    with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
        salida = csv.writer(f, delimiter=";")
        salida.writerow(encabezado)
        salida.writerows([_celda(v) for v in fila] for fila in filas)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--resultados", default="resultados")
    p.add_argument("--salida", default="resumen")
    args = p.parse_args()

    corridas, incompletas = leer_corridas(args.resultados)
    filas = resumir(corridas)
    revision = criterios(corridas, filas)
    os.makedirs(args.salida, exist_ok=True)
    escribir(os.path.join(args.salida, "tabla_resultados.csv"), COLUMNAS, [[f[c] for c in COLUMNAS] for f in filas])
    escribir(os.path.join(args.salida, "criterios.csv"), ["criterio", "condicion", "estado", "corridas_a_revisar"], revision)

    print("Corridas terminadas:")
    for experimento, total in ESPERADAS.items():
        hechas = sum(c["experimento"] == experimento for c in corridas)
        print(f"  {experimento.upper()}: {hechas} de {total}")
    if incompletas:
        print("REVISAR, sin metricas.json (vuelve a lanzar correr_corridas.sh):", ", ".join(incompletas))
    incompletos = distribucion_incompleta(corridas)
    if incompletos:
        print("REVISAR, el modelo no llegó a todos los Terminales y M1 queda subestimado:", ", ".join(incompletos))
    print("Criterios:")
    for estado in ("Cumple", "No cumple", "Sin datos"):
        print(f"  {estado}: {sum(r[2] == estado for r in revision)}")
    print(f"Archivos guardados en {args.salida}. Faltan E4, E5 y E6, que no cubre este resumen.")


if __name__ == "__main__":
    main()
