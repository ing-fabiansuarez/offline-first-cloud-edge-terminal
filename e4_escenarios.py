"""E4: nueve escenarios de fallo en el montaje real (C3, perfil P1, 10 Terminales).

Uso:  python3 e4_escenarios.py [--solo S1,S5] [--n 10] [--salida resultados]
Cada escenario queda en <salida>/e4/<escenario>/ con sus datos y resultado.json, que tiene el criterio,
las medidas y PASA o NO_PASA. Un escenario terminado no se repite. Al final se escribe
<salida>/e4/resultados_e4.json y .csv.

Los criterios están escritos en CRITERIOS antes de ejecutar, y el veredicto sale de las medidas.
M7 (versión correcta) es la fracción de nodos que tienen activa la versión esperada en cada muestra.
"""
import argparse
import csv
import json
import os
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(BASE, "src"))
from metricas import calcular  # noqa: E402

CRITERIOS = {
    "S1": "Terminal sin Internet con Borde: durante un corte WAN de 120 s, M3 = 1 y los eventos llegan al Borde"
          " (crece SINCRONIZADO_EDGE en los Terminales); al volver, M5 = 0 y M6 = 0.",
    "S2": "Terminal sin acceso al Borde: durante un corte de la LAN del Borde de 120 s, M3 = 1 y los eventos se"
          " acumulan en los Terminales; al volver, M5 = 0 y M6 = 0.",
    "S3": "Borde sin Internet: durante un corte WAN de 300 s el Borde acumula eventos PENDIENTE_NUBE; al volver"
          " los envía, M5 = 0, M6 = 0 y se mide M4.",
    "S4": "Transferencia interrumpida: un corte WAN de 30 s a los 5 s de publicar un modelo de 20 MiB no deja"
          " ninguna activación con huella distinta y, al volver, todos los Terminales activan el modelo.",
    "S5": "Evento enviado dos veces: reenviar 20 eventos ya confirmados, dos veces directo a la Nube y una por el"
          " Borde, no crea filas nuevas: M6 = 0 y la Nube registra los reenvíos en 'repetidos'.",
    "S6": "Descarga incompleta: con v1 activa, un corte WAN de 60 s durante la descarga de v2 (20 MiB) mantiene"
          " M7 = 100 % con v1 en todas las muestras y deja un archivo parcial en el Borde; al volver, todos"
          " activan v2.",
    "S7": "Versión incompatible: una versión que pide 65 536 MB de RAM se rechaza en el Borde y ningún nodo la"
          " activa (M7 = 100 % con la versión anterior).",
    "S8": "Sin Borde con RESPALDO_DIRECTO=1: al detener el Borde, los Terminales envían directo a la Nube tras la"
          " espera de 30 s; los eventos nuevos llegan, M6 = 0, y al reanudar el Borde M5 = 0.",
    "S9": "Coincidencia del perfil: 30 respuestas de un estudiante en el Terminal 1; el Terminal 2 trae el"
          " historial desde el Borde y calcula exactamente el mismo perfil.",
}


class Montaje:
    def __init__(self, carpeta, n, generar=True, respaldo=False):
        self.carpeta, self.n = carpeta, n
        os.makedirs(carpeta, exist_ok=True)
        self.entorno = dict(os.environ, CORRIDA_DIR=carpeta, MODO="c3", SEMILLA=os.path.basename(carpeta),
                            GENERAR_EVENTOS="1" if generar else "0", RESPALDO_DIRECTO="1" if respaldo else "0")

    def compose(self, *orden, capturar=True):
        r = subprocess.run(["docker", "compose", "--profile", "c3", *orden], cwd=BASE, env=self.entorno,
                           check=True, text=True, stdout=subprocess.PIPE if capturar else None)
        return r.stdout.strip() if capturar else None

    def __enter__(self):
        self.compose("up", "-d", "--scale", f"terminal={self.n}", capturar=False)
        self.red("P1")
        time.sleep(20)  # conexión MQTT y primeros eventos
        return self

    def __exit__(self, *_):
        self.compose("down", "--timeout", "5", capturar=False)

    def red(self, orden, nodo="compuerta"):
        self.compose("exec", "-T", nodo, "sh", "red/enlace.sh", orden)

    def py(self, codigo, servicio="nube", indice=None):
        extra = ["--index", str(indice)] if indice else []
        return self.compose("exec", "-T", *extra, servicio, "python", "-c",
                            "import sys; sys.path.insert(0, 'src')\n" + codigo)

    def inspeccionar(self, pedido):
        return json.loads(self.compose("exec", "-T", "nube", "python", "src/inspeccion.py", json.dumps(pedido)))

    def estados_terminales(self):
        r = self.inspeccionar({"t": ["/datos/terminales/*/cola.db",
                                     "SELECT sync_status, COUNT(*) FROM eventos GROUP BY sync_status"]})["t"]
        total = {}
        for filas in r.values():
            for estado, k in filas:
                total[estado] = total.get(estado, 0) + k
        return total

    def pendientes_borde(self):
        r = self.inspeccionar({"b": ["/datos/borde.db",
                                     "SELECT COUNT(*) FROM eventos WHERE sync_status != 'SINCRONIZADO_NUBE'"]})["b"]
        return sum(f[0][0] for f in r.values()) if r else 0

    def versiones_activas(self):
        r = self.inspeccionar({"t": ["/datos/terminales/*/modelos/estado.json", "json"],
                               "b": ["/datos/borde_modelos/estado.json", "json"]})
        return [e["activa"] for e in r["t"].values()], [e["activa"] for e in r["b"].values()]

    def publicar(self, version, mb, ram=0):
        with open(os.path.join(self.carpeta, f"modelo_v{version}.bin"), "wb") as f:
            f.write(os.urandom(int(mb * 1024 * 1024)))
        return json.loads(self.compose("exec", "-T", "nube", "python", "src/nube.py", "publicar",
                                       f"/datos/modelo_v{version}.bin", str(version), str(ram)))

    def esperar(self, condicion, maximo, paso=2):
        limite = time.time() + maximo
        while time.time() < limite:
            if condicion():
                return True
            time.sleep(paso)
        return False

    def cerrar_eventos(self, maximo=900):
        open(os.path.join(self.carpeta, "detener_eventos"), "w").close()
        return self.esperar(lambda: calcular(self.carpeta).get("M5_perdidos") == 0, maximo, 5)


def corte(m, segundos, orden_corte="cortar", orden_volver="P1", nodo="compuerta", durante=None):
    """Corta, toma muestras con `durante` cada 10 s y restaura. Guarda el corte en cortes.json para M3 y M4."""
    m.red(orden_corte, nodo)
    a = time.time()
    muestras = []
    while time.time() - a < segundos:
        time.sleep(min(10, max(0, segundos - (time.time() - a))))
        if durante:
            muestras.append(durante())
    m.red(orden_volver, nodo)
    with open(os.path.join(m.carpeta, "cortes.json"), "w", encoding="utf-8") as f:
        json.dump([[a, time.time()]], f)
    return muestras


def s1(m):
    antes = m.estados_terminales().get("SINCRONIZADO_EDGE", 0)
    muestras = corte(m, 120, durante=lambda: m.estados_terminales().get("SINCRONIZADO_EDGE", 0))
    en_borde = m.pendientes_borde()
    vacio = m.cerrar_eventos()
    r = calcular(m.carpeta)
    medidas = {"edge_antes": antes, "edge_durante": muestras, "pendientes_borde_al_volver": en_borde,
               "colas_vaciadas": vacio, **r}
    ok = (r.get("M3_disponibilidad_local") == 1.0 and len(muestras) > 1 and muestras[-1] > muestras[0]
          and vacio and r.get("M5_perdidos") == 0 and r.get("M6_duplicados") == 0)
    return ok, medidas


def s2(m):
    def locales():
        e = m.estados_terminales()
        return e.get("PENDIENTE_LOCAL", 0) + e.get("ERROR_REINTENTABLE", 0)

    antes = locales()
    muestras = corte(m, 120, "cortar_lan", "borde_lan", nodo="borde", durante=locales)
    vacio = m.cerrar_eventos()
    r = calcular(m.carpeta)
    ok = (r.get("M3_disponibilidad_local") == 1.0 and muestras and max(muestras) > antes
          and vacio and r.get("M5_perdidos") == 0 and r.get("M6_duplicados") == 0)
    return ok, {"locales_antes": antes, "locales_durante": muestras, "colas_vaciadas": vacio, **r}


def s3(m):
    muestras = corte(m, 300, durante=m.pendientes_borde)
    vacio = m.cerrar_eventos()
    r = calcular(m.carpeta)
    ok = (muestras and max(muestras) > 0 and vacio and r.get("M5_perdidos") == 0
          and r.get("M6_duplicados") == 0 and r.get("M4_recuperacion_s") is not None)
    return ok, {"pendientes_borde_durante": muestras, "colas_vaciadas": vacio, **r}


def _huellas(m, version):
    r = m.inspeccionar({"t": [f"/datos/terminales/*/modelos/modelo_v{version}.bin", "sha256"]})["t"]
    return list(r.values())


def s4(m):
    manifiesto = m.publicar(1, 20)
    time.sleep(5)
    corte(m, 30)
    todos = m.esperar(lambda: m.versiones_activas()[0].count(1) == m.n, 1800, 5)
    huellas = _huellas(m, 1)
    r = calcular(m.carpeta)
    ok = todos and len(huellas) == m.n and all(h == manifiesto["sha256"] for h in huellas)
    return ok, {"activos_v1": m.versiones_activas()[0].count(1), "huellas_correctas":
                sum(h == manifiesto["sha256"] for h in huellas), **r}


def s5(m):
    # Con Borde, el Terminal deja sus eventos en SINCRONIZADO_EDGE (no ve la confirmación de la Nube), así que
    # "ya confirmados" se toma de la Nube: 20 eventos de un mismo Terminal que ya están en nube.db.
    # Cada Terminal genera unos 6 eventos por minuto: se espera hasta que alguno tenga 20 (máximo 10 min).
    consulta = "SELECT event_id, datos FROM eventos WHERE sync_status IN ('SINCRONIZADO_EDGE', 'SINCRONIZADO_NUBE')"
    lote = []

    def buscar():
        nonlocal lote
        r = m.inspeccionar({"c": ["/datos/terminales/*/cola.db", consulta],
                            "n": ["/datos/nube.db", "SELECT DISTINCT event_id FROM eventos"]})
        en_nube = {fila[0] for filas in r["n"].values() for fila in filas}
        for filas in r["c"].values():
            lote = [datos for event_id, datos in filas if event_id in en_nube][:20]  # eventos en texto JSON
            if len(lote) == 20:
                return True
        return False

    m.esperar(buscar, 600, 15)
    reenvio = (
        "import json, os; from red import post_json, BusMqtt\n"
        f"lote = [json.loads(x) for x in json.loads({json.dumps(json.dumps(lote))})]\n"
        "post_json(os.environ['URL_NUBE'] + '/eventos', lote)\n"
        "post_json(os.environ['URL_NUBE'] + '/eventos', lote)\n"
        "import socket, time; b = BusMqtt('broker', socket.gethostname() + '-s5'); time.sleep(2)\n"
        "b.publicar('terminal/' + lote[0]['device_id'] + '/eventos', lote); time.sleep(5)\n"
        "print(len(lote))")
    enviados = int(m.py(reenvio, servicio="terminal", indice=1).splitlines()[-1])
    time.sleep(15)  # que el Borde reenvíe a la Nube
    vacio = m.cerrar_eventos()
    r = calcular(m.carpeta)
    ok = enviados == 20 and r.get("M6_duplicados") == 0 and r.get("reenvios_detectados", 0) >= 40
    return ok, {"eventos_reenviados": enviados, "colas_vaciadas": vacio, **r}


def s6(m):
    m.publicar(1, 1)
    listos = m.esperar(lambda: m.versiones_activas()[0].count(1) == m.n, 600, 3)
    m.publicar(2, 20)
    time.sleep(5)

    def muestra():
        t, b = m.versiones_activas()
        parcial = m.inspeccionar({"p": ["/datos/borde_modelos/descarga_v2.bin.parcial", "sha256"]})["p"]
        return {"m7": (t.count(1) + b.count(1)) / (len(t) + len(b)), "parcial_en_borde": bool(parcial)}

    muestras = corte(m, 60, durante=muestra)
    final = m.esperar(lambda: m.versiones_activas()[0].count(2) == m.n, 1800, 5)
    ok = (listos and muestras and all(x["m7"] == 1.0 for x in muestras)
          and any(x["parcial_en_borde"] for x in muestras) and final)
    return ok, {"v1_en_todos_antes": listos, "muestras_durante_corte": muestras, "v2_en_todos_al_final": final,
                **calcular(m.carpeta)}


def s7(m):
    m.publicar(1, 1)
    listos = m.esperar(lambda: m.versiones_activas()[0].count(1) == m.n, 600, 3)
    m.publicar(2, 1, ram=65536)
    time.sleep(40)
    t, b = m.versiones_activas()
    rechazos = 0
    ruta = os.path.join(m.carpeta, "medidas_borde.csv")
    if os.path.exists(ruta):
        with open(ruta, encoding="utf-8") as f:
            rechazos = sum(1 for fila in csv.reader(f) if fila[2] == "modelo_rechazado")
    m7 = (t.count(1) + b.count(1)) / (len(t) + len(b))
    return listos and rechazos > 0 and m7 == 1.0, {"rechazos_en_borde": rechazos, "M7_version_correcta": m7}


def s8(m):
    m.compose("stop", "borde", capturar=False)
    parada = time.time()
    time.sleep(120)
    nuevos = m.inspeccionar({"n": ["/datos/nube.db", f"SELECT COUNT(*) FROM eventos WHERE generado > {parada + 30}"]})
    nuevos = sum(f[0][0] for f in nuevos["n"].values())
    duplicados = calcular(m.carpeta).get("M6_duplicados")
    retenidos = m.pendientes_borde()  # confirmados por el Borde antes de detenerse y aún sin enviar
    m.compose("start", "borde", capturar=False)
    vacio = m.cerrar_eventos()
    r = calcular(m.carpeta)
    ok = nuevos > 0 and duplicados == 0 and vacio and r.get("M5_perdidos") == 0 and r.get("M6_duplicados") == 0
    return ok, {"eventos_directos_a_nube": nuevos, "retenidos_en_borde_detenido": retenidos,
                "colas_vaciadas_al_reanudar": vacio, **r}


def s9(m):
    escribir = (
        "import glob, random, socket, time; from colas import Cola, crear_evento\n"
        "nodo = socket.gethostname(); c = Cola(f'/datos/terminales/{nodo}/cola.db'); azar = random.Random(9)\n"
        "for k in range(30):\n"
        "    c.agregar(crear_evento(nodo + '-s9', k + 1, {'estudiante': 'estudiante-s9', "
        "'concepto': f'c{azar.randint(1, 5)}', 'acierto': azar.random() < 0.6}))\n"
        "    time.sleep(0.05)\n"
        "print(nodo)")
    m.py(escribir, servicio="terminal", indice=1)
    traer = ("import json, os; from red import get_json\n"
             "print(len(get_json(os.environ['URL_BORDE'] + '/estudiantes/estudiante-s9/eventos')))")
    llegaron = m.esperar(lambda: int(m.py(traer, servicio="terminal", indice=2)) == 30, 300, 3)
    perfil_1 = m.py("import glob, json, socket; from colas import Cola; from adaptacion import calcular_perfil\n"
                    "c = Cola(f'/datos/terminales/{socket.gethostname()}/cola.db')\n"
                    "print(json.dumps(calcular_perfil(c.todos(), 'estudiante-s9'), sort_keys=True))",
                    servicio="terminal", indice=1)
    perfil_2 = m.py("import json, os; from red import get_json; from adaptacion import calcular_perfil\n"
                    "e = get_json(os.environ['URL_BORDE'] + '/estudiantes/estudiante-s9/eventos')\n"
                    "print(json.dumps(calcular_perfil(e, 'estudiante-s9'), sort_keys=True))",
                    servicio="terminal", indice=2)
    p1, p2 = json.loads(perfil_1), json.loads(perfil_2)
    return llegaron and p1 == p2 and len(p1) > 0, {"historial_completo_en_borde": llegaron,
                                                    "perfil_terminal_1": p1, "perfil_terminal_2": p2}


ESCENARIOS = {  # función, genera eventos, respaldo directo
    "S1": (s1, True, False), "S2": (s2, True, False), "S3": (s3, True, False),
    "S4": (s4, False, False), "S5": (s5, True, False), "S6": (s6, False, False),
    "S7": (s7, False, False), "S8": (s8, True, True), "S9": (s9, False, False),
}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--solo", help="escenarios separados por coma, por ejemplo S1,S5")
    p.add_argument("--n", type=int, default=10)
    p.add_argument("--salida", default="resultados")
    args = p.parse_args()
    raiz = os.path.abspath(os.path.join(BASE, args.salida, "e4"))
    elegidos = args.solo.split(",") if args.solo else list(ESCENARIOS)
    filas = []
    for nombre in ESCENARIOS:
        carpeta = os.path.join(raiz, nombre)
        ruta = os.path.join(carpeta, "resultado.json")
        if nombre in elegidos and not os.path.exists(ruta):
            if os.path.exists(carpeta):  # quedó a medias
                os.rename(carpeta, f"{carpeta}_interrumpida_{time.strftime('%Y%m%d_%H%M%S')}")
            funcion, generar, respaldo = ESCENARIOS[nombre]
            print(f"=== {time.strftime('%F %T')} E4 {nombre}", flush=True)
            inicio = time.time()
            try:
                with Montaje(carpeta, args.n, generar, respaldo) as m:
                    ok, medidas = funcion(m)
                error = None
            except Exception as e:  # el escenario no se pudo completar: se registra, no se oculta
                ok, medidas, error = False, {}, f"{type(e).__name__}: {e}"
            resultado = {"escenario": nombre, "criterio": CRITERIOS[nombre], "terminales": args.n,
                         "resultado": "PASA" if ok else "NO_PASA", "error": error,
                         "duracion_s": round(time.time() - inicio, 1), "medidas": medidas}
            os.makedirs(carpeta, exist_ok=True)
            with open(ruta, "w", encoding="utf-8") as f:
                json.dump(resultado, f, indent=2, ensure_ascii=False)
            print(f"{nombre}: {resultado['resultado']} {error or ''}", flush=True)
        if os.path.exists(ruta):
            with open(ruta, encoding="utf-8") as f:
                filas.append(json.load(f))
    with open(os.path.join(raiz, "resultados_e4.json"), "w", encoding="utf-8") as f:
        json.dump(filas, f, indent=2, ensure_ascii=False)
    with open(os.path.join(raiz, "resultados_e4.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["escenario", "resultado", "duracion_s", "error", "criterio"])
        w.writerows([[x["escenario"], x["resultado"], x["duracion_s"], x["error"], x["criterio"]] for x in filas])
    print(f"E4: {sum(x['resultado'] == 'PASA' for x in filas)}/{len(filas)} PASA")


if __name__ == "__main__":
    main()
