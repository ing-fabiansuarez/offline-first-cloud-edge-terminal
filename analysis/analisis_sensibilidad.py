"""Análisis de la campaña de sensibilidad (versión 0708ac5) junto con la campaña base df769fd.

Uso: python3 analisis_sensibilidad.py <raiz corridas_nbt> <carpeta_salida>
Parte A: M1 y M2 de E1 con artefactos de 0,18 MB (modelo real, campaña base), 1 MB y 5 MB.
Parte B: M4 corregida, M5, M6, M3 y M2 de E2 (P1, N=30) con topes de reintento de 15, 30 y 60 s (base).
"""
import glob
import json
import os
import re
import sqlite3
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analisis_articulo import cliff, cuartiles, mann_whitney_exacta  # noqa: E402

PAT = re.compile(r"^(e[12])_(c[123])_(P[123])_n(\d+)_r(\d+)$")


def corridas(carpeta):
    out = []
    for d in sorted(glob.glob(os.path.join(carpeta, "e*_c*_P*_n*_r*"))):
        m = PAT.match(os.path.basename(d))
        f = os.path.join(d, "metricas.json")
        if m and os.path.exists(f):
            with open(f, encoding="utf-8") as fh:
                met = json.load(fh)
            out.append({"dir": d, "exp": m.group(1), "cfg": m.group(2), "per": m.group(3), "n": int(m.group(4)),
                        "rep": int(m.group(5)), **met})
    return out


def m4_por_corte(d):
    """Misma definición que recalcular_m4.py."""
    with open(os.path.join(d, "cortes.json"), encoding="utf-8") as f:
        cortes = json.load(f)
    gen = {}
    for ruta in glob.glob(os.path.join(d, "medidas_*.csv")):
        with open(ruta, encoding="utf-8") as f:
            for linea in f:
                t, _n, tipo, det = linea.rstrip("\n").split(",", 3)
                if tipo == "evento_generado":
                    gen[det] = float(t)
    con = sqlite3.connect(f"file:{os.path.join(d, 'nube.db')}?mode=ro", uri=True)
    rec = dict(con.execute("SELECT event_id, MIN(recibido) FROM eventos GROUP BY event_id"))
    reenv = con.execute("SELECT COUNT(*) FROM repetidos").fetchone()[0]
    con.close()
    res = []
    for ini, fin in cortes:
        llegados = [rec[e] for e, t in gen.items() if t <= fin and e in rec]
        pend = sum(1 for e, t in gen.items() if t <= fin and e not in rec)
        res.append((max(0.0, max(llegados) - fin) if llegados else None, pend))
    return res, reenv


def med(v):
    return statistics.median(v) if v else None


def principal(raiz, salida):
    os.makedirs(salida, exist_ok=True)
    base = corridas(os.path.join(raiz, "resultados"))
    res = {"A": {}, "B": {}}
    L = ["# Campaña de sensibilidad (versión 0708ac5) frente a la campaña base df769fd", ""]
    # ---------------- Parte A
    grupos = {"0.18": [c for c in base if c["exp"] == "e1" and c["per"] in ("P1", "P2")]}
    for mb in ("1", "5"):
        grupos[mb] = corridas(os.path.join(raiz, "resultados_sens", f"e1_{mb}mb"))
    L += ["## A. Tamaño del artefacto (E1): mediana de M1 (s) y M2 (MB), 5 corridas por celda (10 en la base)", "",
          "| MB | Perfil | N | M1 C2 | M1 C3 | p | delta | razón C2/C3 | M2 C2 | M2 C3 | todos activaron |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for mb, cs in grupos.items():
        for per in ("P1", "P2"):
            for n in (10, 30):
                c2 = [c["M1_distribucion_s"] for c in cs if c["cfg"] == "c2" and c["per"] == per and c["n"] == n]
                c3 = [c["M1_distribucion_s"] for c in cs if c["cfg"] == "c3" and c["per"] == per and c["n"] == n]
                b2 = [c["M2_trafico_externo_bytes"] / 1e6 for c in cs if c["cfg"] == "c2" and c["per"] == per and c["n"] == n]
                b3 = [c["M2_trafico_externo_bytes"] / 1e6 for c in cs if c["cfg"] == "c3" and c["per"] == per and c["n"] == n]
                todos = all(c.get("terminales_con_modelo", 0) >= c["n"] for c in cs if c["per"] == per and c["n"] == n)
                if not c2 or not c3:
                    continue
                u, p = mann_whitney_exacta(c3, c2)
                d = cliff(c3, c2)
                fila = {"M1_c2": cuartiles(c2), "M1_c3": cuartiles(c3), "p": p, "delta": d,
                        "M2_c2": med(b2), "M2_c3": med(b3), "n_c2": len(c2), "n_c3": len(c3), "todos": todos,
                        "M1_c2_min_max": (min(c2), max(c2)), "M1_c3_min_max": (min(c3), max(c3))}
                res["A"][f"{mb}MB_{per}_n{n}"] = fila
                L.append(f"| {mb} | {per} | {n} | {med(c2):.1f} | {med(c3):.1f} | {p:.3g} | {d:+.2f} | {med(c2)/med(c3):.1f} | "
                         f"{med(b2):.2f} | {med(b3):.2f} | {todos} |")
    # ---------------- Parte B
    L += ["", "## B. Tope de reintentos (E2, P1, N=30): medianas", "",
          "| Tope (s) | Config | corridas | M4 WAN | M4 LAN | pendientes | M5 | M6 | M3 | M2 (MB) | reenvíos |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    grupos_b = {"60": [c for c in base if c["exp"] == "e2" and c["per"] == "P1" and c["cfg"] in ("c2", "c3")]}
    for t in ("15", "30"):
        grupos_b[t] = corridas(os.path.join(raiz, "resultados_sens", f"e2_tope{t}"))
    for t, cs in grupos_b.items():
        for cfg in ("c2", "c3"):
            g = [c for c in cs if c["cfg"] == cfg]
            wan, lan, pend, reenv = [], [], 0, []
            for c in g:
                cortes, rv = m4_por_corte(c["dir"])
                wan.append(cortes[0][0]); lan.append(cortes[1][0]); pend += cortes[0][1] + cortes[1][1]; reenv.append(rv)
            fila = {"corridas": len(g), "M4_wan": cuartiles(wan), "M4_lan": cuartiles(lan), "pendientes": pend,
                    "M5_max": max(c["M5_perdidos"] for c in g), "M6_max": max(c["M6_duplicados"] for c in g),
                    "M3_min": min(c["M3_disponibilidad_local"] for c in g),
                    "M2_MB": med([c["M2_trafico_externo_bytes"] / 1e6 for c in g]), "reenvios": med(reenv),
                    "wan_vals": wan, "lan_vals": lan}
            res["B"][f"tope{t}_{cfg}"] = fila
            L.append(f"| {t} | {cfg} | {len(g)} | {med(wan):.1f} [{fila['M4_wan'][0]:.1f}-{fila['M4_wan'][2]:.1f}] | "
                     f"{med(lan):.1f} [{fila['M4_lan'][0]:.1f}-{fila['M4_lan'][2]:.1f}] | {pend} | {fila['M5_max']} | "
                     f"{fila['M6_max']} | {fila['M3_min']} | {fila['M2_MB']:.2f} | {fila['reenvios']} |")
    for cfg in ("c2", "c3"):
        for corte in ("wan", "lan"):
            a = res["B"][f"tope15_{cfg}"][f"{corte}_vals"]
            b = res["B"][f"tope60_{cfg}"][f"{corte}_vals"]
            u, p = mann_whitney_exacta(a, b)
            L.append(f"- {cfg} {corte}: tope 15 vs 60, p = {p:.3g}, delta = {cliff(a, b):+.2f}")
    with open(os.path.join(salida, "sensibilidad.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(salida, "sensibilidad.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    principal(sys.argv[1], sys.argv[2])
