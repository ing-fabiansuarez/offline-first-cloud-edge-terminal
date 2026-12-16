"""Perfil del estudiante derivado de eventos y selección del siguiente contenido.

Los eventos no se modifican: solo se agregan. El perfil se calcula a partir de ellos, de modo que
dos equipos con los mismos eventos llegan al mismo perfil, sin importar el orden en que los recibieron.
Es una regla mínima para probar la arquitectura; no es un modelo pedagógico validado.
"""

DOMINIO_INICIAL = 0.5
UMBRAL_DOMINIO = 0.7


def calcular_perfil(eventos, estudiante, alfa=0.3):
    """Devuelve {concepto: dominio entre 0 y 1}. Ordena por tiempo e id, e ignora repetidos."""
    unicos = {}
    for e in eventos:
        p = e.get("payload")
        if isinstance(p, dict) and p.get("estudiante") == estudiante:
            unicos[e["event_id"]] = e
    perfil = {}
    for e in sorted(unicos.values(), key=lambda x: (x["timestamp"], x["event_id"])):
        p = e["payload"]
        actual = perfil.get(p["concepto"], DOMINIO_INICIAL)
        perfil[p["concepto"]] = (1 - alfa) * actual + alfa * (1.0 if p["acierto"] else 0.0)
    return perfil


def siguiente_concepto(perfil, grafo, umbral=UMBRAL_DOMINIO):
    """Elige el concepto menos dominado cuyos prerrequisitos ya están dominados."""
    dominio = lambda c: perfil.get(c, DOMINIO_INICIAL)  # noqa: E731
    candidatos = [
        c for c, prerrequisitos in grafo.items()
        if dominio(c) < umbral and all(dominio(p) >= umbral for p in prerrequisitos)
    ]
    return min(candidatos, key=lambda c: (dominio(c), c)) if candidatos else None
