"""Grafo de prerrequisitos para E6: validación, generación sintética y medición de consultas.

El grafo es un diccionario {concepto: [prerrequisitos]}, el mismo formato que usan la Nube, el Borde
y el Terminal (grafo.json). Uso dentro de un contenedor o en el equipo:

    python src/grafo.py generar <nodos> <relaciones> <semilla> <salida.json>
    python src/grafo.py validar <grafo.json>
    python src/grafo.py medir <grafo.json> <consultas> <semilla>     imprime un JSON con p50 y p95
"""
import json
import random
import statistics
import sys
import time

from adaptacion import UMBRAL_DOMINIO, siguiente_concepto


def validar(grafo):
    """Devuelve una lista de errores: prerrequisitos inexistentes, autociclos y ciclos (Kahn)."""
    errores = []
    for c, pre in grafo.items():
        for p in pre:
            if p not in grafo:
                errores.append(f"{c}: prerrequisito inexistente {p}")
            if p == c:
                errores.append(f"{c}: es prerrequisito de sí mismo")
    entrantes = {c: 0 for c in grafo}
    dependientes = {c: [] for c in grafo}
    for c, pre in grafo.items():
        for p in pre:
            if p in grafo:
                entrantes[c] += 1
                dependientes[p].append(c)
    cola = [c for c, k in entrantes.items() if k == 0]
    vistos = 0
    while cola:
        c = cola.pop()
        vistos += 1
        for d in dependientes[c]:
            entrantes[d] -= 1
            if entrantes[d] == 0:
                cola.append(d)
    if vistos < len(grafo):
        errores.append(f"hay ciclos: {len(grafo) - vistos} conceptos no se pueden ordenar")
    return errores


def resumen(grafo):
    relaciones = sum(len(p) for p in grafo.values())
    con_dependientes = {p for pre in grafo.values() for p in pre}
    return {
        "nodos": len(grafo),
        "relaciones": relaciones,
        "raices": sum(1 for p in grafo.values() if not p),
        "hojas": sum(1 for c in grafo if c not in con_dependientes),
    }


def generar(nodos, relaciones, semilla):
    """DAG sintético reproducible: cada relación va de un concepto anterior a uno posterior en un
    orden aleatorio fijo, así que nunca hay ciclos. Sirve para medir escala, no representa un currículo."""
    maximo = nodos * (nodos - 1) // 2
    if relaciones > maximo:
        raise ValueError(f"con {nodos} nodos caben como mucho {maximo} relaciones")
    azar = random.Random(semilla)
    orden = [f"k{i:05d}" for i in range(nodos)]
    azar.shuffle(orden)
    pares = set()
    # primero una cadena que conecta todos los conceptos, luego relaciones al azar
    for i in range(1, nodos):
        if len(pares) < relaciones:
            pares.add((azar.randrange(i), i))
    while len(pares) < relaciones:
        a, b = sorted(azar.sample(range(nodos), 2))
        pares.add((a, b))
    grafo = {c: [] for c in orden}
    for a, b in sorted(pares):
        grafo[orden[b]].append(orden[a])
    return grafo


def prerrequisitos_transitivos(grafo, concepto):
    """Todos los conceptos que hay que dominar antes de este (recorrido en profundidad)."""
    vistos, pila = set(), list(grafo.get(concepto, []))
    while pila:
        c = pila.pop()
        if c not in vistos:
            vistos.add(c)
            pila.extend(grafo.get(c, []))
    return vistos


def _percentil(valores, q):
    orden = sorted(valores)
    k = (len(orden) - 1) * q
    i = int(k)
    return orden[i] if i + 1 >= len(orden) else orden[i] + (orden[i + 1] - orden[i]) * (k - i)


def medir(grafo, consultas, semilla):
    """Mide dos consultas por repetición: siguiente_concepto con un perfil al azar y el cierre de
    prerrequisitos de un concepto al azar. Devuelve tiempos en milisegundos."""
    azar = random.Random(semilla)
    conceptos = sorted(grafo)
    t_sig, t_pre, exitos = [], [], 0
    for _ in range(consultas):
        # perfil: una parte de los conceptos ya dominados, como si el estudiante hubiera avanzado
        perfil = {c: (0.9 if azar.random() < 0.5 else 0.3) for c in conceptos}
        t0 = time.perf_counter()
        r = siguiente_concepto(perfil, grafo)
        t1 = time.perf_counter()
        objetivo = azar.choice(conceptos)
        t2 = time.perf_counter()
        prerrequisitos_transitivos(grafo, objetivo)
        t3 = time.perf_counter()
        t_sig.append((t1 - t0) * 1000)
        t_pre.append((t3 - t2) * 1000)
        # éxito: la respuesta es None o un concepto no dominado con todos sus prerrequisitos dominados
        if r is None or (perfil[r] < UMBRAL_DOMINIO and all(perfil[p] >= UMBRAL_DOMINIO for p in grafo[r])):
            exitos += 1
    return {
        **resumen(grafo),
        "consultas": consultas,
        "tasa_exito": exitos / consultas,
        "siguiente_p50_ms": statistics.median(t_sig),
        "siguiente_p95_ms": _percentil(t_sig, 0.95),
        "prerrequisitos_p50_ms": statistics.median(t_pre),
        "prerrequisitos_p95_ms": _percentil(t_pre, 0.95),
    }


def _leer(ruta):
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


if __name__ == "__main__":
    orden = sys.argv[1] if len(sys.argv) > 1 else ""
    if orden == "generar":
        g = generar(int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))
        with open(sys.argv[5], "w", encoding="utf-8") as f:
            json.dump(g, f)
        print(json.dumps(resumen(g)))
    elif orden == "validar":
        e = validar(_leer(sys.argv[2]))
        print(json.dumps({"valido": not e, "errores": e[:20]}, ensure_ascii=False))
        sys.exit(1 if e else 0)
    elif orden == "medir":
        print(json.dumps(medir(_leer(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))))
    else:
        print(__doc__)
        sys.exit(2)
