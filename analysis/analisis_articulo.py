"""Análisis estadístico del Artículo #2 sobre la campaña df769fd (solo biblioteca estándar de Python).

Uso: python analisis_articulo.py <carpeta Campana_df769fd_2026-12-01> <carpeta_salida>
Salidas: estadisticas_articulo.json y estadisticas_articulo.md (las cifras que cita el manuscrito).

Pruebas: Mann-Whitney U bilateral exacta (enumeración de todas las particiones; con n <= 10 por grupo es
viable) y delta de Cliff como tamaño del efecto (C3 frente a C2: negativo = C3 menor).
"""
import csv
import itertools
import json
import os
import statistics
import sys


def leer(ruta):
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def num(x):
    if x in (None, "", "None"):
        return None
    return float(str(x).replace(",", "."))


def cuartiles(v):
    v = sorted(v)
    if len(v) < 2:
        return v[0], v[0], v[0]
    q = statistics.quantiles(v, n=4, method="inclusive")
    return q[0], statistics.median(v), q[2]


def u_estadistico(a, b):
    u = 0.0
    for x in a:
        for y in b:
            u += 1.0 if x > y else (0.5 if x == y else 0.0)
    return u


def mann_whitney_exacta(a, b):
    """p bilateral exacta: proporción de reasignaciones con |U - media| >= observado."""
    todos = list(a) + list(b)
    n, m = len(a), len(b)
    media = n * m / 2
    obs = abs(u_estadistico(a, b) - media)
    total = extremos = 0
    for idx in itertools.combinations(range(n + m), n):
        s = set(idx)
        ga = [todos[i] for i in idx]
        gb = [todos[i] for i in range(n + m) if i not in s]
        total += 1
        if abs(u_estadistico(ga, gb) - media) >= obs - 1e-12:
            extremos += 1
    return u_estadistico(a, b), extremos / total


def cliff(a, b):
    """delta de Cliff de a frente a b: P(a>b) - P(a<b)."""
    mayor = sum(1 for x in a for y in b if x > y)
    menor = sum(1 for x in a for y in b if x < y)
    return (mayor - menor) / (len(a) * len(b))


def comparar(c3, c2):
    u, p = mann_whitney_exacta(c3, c2)
    return {"U": u, "p": p, "delta_cliff": cliff(c3, c2),
            "mediana_c2": statistics.median(c2), "mediana_c3": statistics.median(c3),
            "razon_medianas_c2_c3": statistics.median(c2) / statistics.median(c3)}


def principal(campana, salida):
    res = {}
    # E1
    e1 = leer(os.path.join(campana, "E1_distribucion_modelo", "metricas_por_corrida.csv"))
    res["E1"] = {}
    for perfil in ("P1", "P2", "P3"):
        for n in ("10", "30"):
            g = {c: [r for r in e1 if r["config"] == c and r["perfil"] == perfil and r["n"] == n] for c in ("c2", "c3")}
            fila = {}
            for met in ("M1_distribucion_s", "M2_trafico_externo_bytes"):
                c2 = [num(r[met]) for r in g["c2"]]
                c3 = [num(r[met]) for r in g["c3"]]
                fila[met] = comparar(c3, c2)
                fila[met]["cuartiles_c2"] = cuartiles(c2)
                fila[met]["cuartiles_c3"] = cuartiles(c3)
            fila["terminales_con_modelo_min"] = min(int(num(r["terminales_con_modelo"])) for r in g["c2"] + g["c3"])
            res["E1"][f"{perfil}_n{n}"] = fila
    # E2 y E3
    for exp, carpeta in (("E2", "E2_sesion_con_cortes"), ("E3", "E3_corte_largo")):
        filas = leer(os.path.join(campana, carpeta, "metricas_por_corrida.csv"))
        m4 = leer(os.path.join(campana, carpeta, "M4_corregida_por_corrida.csv"))
        res[exp] = {}
        for perfil in sorted({r["perfil"] for r in filas}):
            for cfg in ("c1", "c2", "c3"):
                g = [r for r in filas if r["config"] == cfg and r["perfil"] == perfil]
                if not g:
                    continue
                d = {"corridas": len(g)}
                for met in ("generados", "M5_perdidos", "M6_duplicados", "M3_disponibilidad_local", "M2_trafico_externo_bytes"):
                    v = [num(r[met]) for r in g if num(r.get(met)) is not None]
                    d[met] = {"mediana": statistics.median(v), "min": min(v), "max": max(v)} if v else None
                d["perdida_pct_mediana"] = statistics.median(
                    [100 * num(r["M5_perdidos"]) / num(r["generados"]) for r in g])
                for corte in sorted({r["corte"] for r in m4}):
                    v = [num(r["M4_s"]) for r in m4 if r["config"] == cfg and r["perfil"] == perfil and r["corte"] == corte and num(r["M4_s"]) is not None]
                    pend = sum(int(num(r["pendientes"])) for r in m4 if r["config"] == cfg and r["perfil"] == perfil and r["corte"] == corte)
                    if v:
                        d[f"M4_corte{corte}"] = {"cuartiles": cuartiles(v), "max": max(v), "pendientes": pend}
                res[exp][f"{perfil}_{cfg}"] = d
            c2 = [num(r["M2_trafico_externo_bytes"]) for r in filas if r["config"] == "c2" and r["perfil"] == perfil]
            c3 = [num(r["M2_trafico_externo_bytes"]) for r in filas if r["config"] == "c3" and r["perfil"] == perfil]
            res[exp][f"{perfil}_M2_c3_vs_c2"] = comparar(c3, c2)
    # E4, E5, E6
    res["E4"] = leer(os.path.join(campana, "E4_escenarios_falla", "resultados_e4.csv"))
    with open(os.path.join(campana, "E5_seleccion_modelo", "resumen_e5.json"), encoding="utf-8") as f:
        res["E5"] = json.load(f)
    res["E6"] = leer(os.path.join(campana, "E6_grafo_prerrequisitos", "resultados_e6.csv"))
    os.makedirs(salida, exist_ok=True)
    with open(os.path.join(salida, "estadisticas_articulo.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=2, ensure_ascii=False)
    # resumen legible
    L = ["# Estadísticas del Artículo #2 (campaña df769fd)", "",
         "## E1: C3 frente a C2 (Mann-Whitney exacta, delta de Cliff C3 vs C2)", "",
         "| Caso | M1 C2 med [Q1-Q3] | M1 C3 med [Q1-Q3] | p | delta | M2 C2 (MB) | M2 C3 (MB) | p M2 | delta M2 |",
         "|---|---|---|---|---|---|---|---|---|"]
    for k, v in res["E1"].items():
        a, b = v["M1_distribucion_s"], v["M2_trafico_externo_bytes"]
        q2, q3 = a["cuartiles_c2"], a["cuartiles_c3"]
        L.append(f"| {k} | {q2[1]:.2f} [{q2[0]:.2f}-{q2[2]:.2f}] | {q3[1]:.2f} [{q3[0]:.2f}-{q3[2]:.2f}] | {a['p']:.4g} | {a['delta_cliff']:+.2f} | "
                 f"{b['mediana_c2']/1e6:.2f} | {b['mediana_c3']/1e6:.3f} | {b['p']:.4g} | {b['delta_cliff']:+.2f} |")
    for exp in ("E2", "E3"):
        L += ["", f"## {exp}", "", "| Caso | corridas | generados | M5 | pérdida % | M6 | M3 | M2 (MB) | M4 corte1 med [Q1-Q3] | M4 corte2 med [Q1-Q3] |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for k, v in res[exp].items():
            if "vs" in k:
                L.append(f"| {k} | M2: p={v['p']:.4g}, delta={v['delta_cliff']:+.2f}, razón C2/C3={v['razon_medianas_c2_c3']:.1f} | | | | | | | | |")
                continue
            def m4(c):
                x = v.get(f"M4_corte{c}")
                return f"{x['cuartiles'][1]:.1f} [{x['cuartiles'][0]:.1f}-{x['cuartiles'][2]:.1f}] pend={x['pendientes']}" if x else "-"
            m3 = v["M3_disponibilidad_local"]
            L.append(f"| {k} | {v['corridas']} | {v['generados']['mediana']:.0f} | {v['M5_perdidos']['mediana']:.0f} ({v['M5_perdidos']['min']:.0f}-{v['M5_perdidos']['max']:.0f}) | "
                     f"{v['perdida_pct_mediana']:.1f} | {v['M6_duplicados']['max']:.0f} | {m3['mediana'] if m3 else '-'} | "
                     f"{v['M2_trafico_externo_bytes']['mediana']/1e6:.2f} | {m4('1')} | {m4('2')} |")
    with open(os.path.join(salida, "estadisticas_articulo.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    principal(sys.argv[1], sys.argv[2])
