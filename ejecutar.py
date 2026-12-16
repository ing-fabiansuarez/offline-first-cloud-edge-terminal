"""Ejecuta una corrida de E1, E2 o E3 y guarda sus métricas.

Ejemplo:  python3 ejecutar.py --experimento e1 --config c3 --perfil P1 --n 10 --rep 1
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))
from metricas import calcular  # noqa: E402

BASE = os.path.dirname(os.path.abspath(__file__))
PLAN_CORTES = {  # minuto de inicio, minuto de fin y red; duración total en minutos
    "e2": ([(5, 10, "wan"), (13, 15, "lan")], 20),
    "e3": ([(1, 61, "wan")], 62),
}


def sh(*orden, capturar=False):
    r = subprocess.run(orden, cwd=BASE, check=True, text=True, stdout=subprocess.PIPE if capturar else None)
    return r.stdout.strip() if capturar else None


def compose(*orden, capturar=False):
    return sh("docker", "compose", *PERFILES, *orden, capturar=capturar)


def contar_trafico():
    return int(compose("exec", "-T", "compuerta", "sh", "red/enlace.sh", "contar", capturar=True))


def cortar(red, config, perfil):
    if red == "lan" and config == "c3":
        compose("exec", "-T", "borde", "sh", "red/enlace.sh", "cortar_lan")
    else:  # sin Borde, un corte de la red local también deja al Terminal sin Nube
        compose("exec", "-T", "compuerta", "sh", "red/enlace.sh", "cortar")


def restaurar(red, config, perfil):
    if red == "lan" and config == "c3":
        compose("exec", "-T", "borde", "sh", "red/enlace.sh", "borde_lan")
    else:
        compose("exec", "-T", "compuerta", "sh", "red/enlace.sh", perfil)


def distribuir(corrida, args):
    destino = os.path.join(corrida, "modelo.bin")
    if args.modelo_archivo:  # el modelo real elegido en E5
        shutil.copyfile(args.modelo_archivo, destino)
    else:  # artefacto de prueba del tamaño indicado
        with open(destino, "wb") as f:
            f.write(os.urandom(int(args.modelo_mb * 1024 * 1024)))
    compose("exec", "-T", "nube", "python", "src/nube.py", "publicar", "/datos/modelo.bin", "1")
    limite = time.time() + args.espera_max
    while time.time() < limite:
        if calcular(corrida).get("terminales_con_modelo", 0) >= args.n:
            return
        time.sleep(2)
    print("AVISO: no todos los Terminales activaron el modelo a tiempo", file=sys.stderr)


def sesion(corrida, args):
    plan, duracion = PLAN_CORTES[args.experimento]
    inicio = time.time()
    cortes = []
    for desde, hasta, red in plan:
        time.sleep(max(0, inicio + desde * 60 - time.time()))
        cortar(red, args.config, args.perfil)
        a = time.time()
        time.sleep(max(0, inicio + hasta * 60 - time.time()))
        restaurar(red, args.config, args.perfil)
        cortes.append([a, time.time()])
        with open(os.path.join(corrida, "cortes.json"), "w", encoding="utf-8") as f:
            json.dump(cortes, f)
    time.sleep(max(0, inicio + duracion * 60 - time.time()))
    open(os.path.join(corrida, "detener_eventos"), "w").close()
    limite = time.time() + args.espera_max
    while time.time() < limite:  # espera a que se vacíen las colas
        m = calcular(corrida)
        if args.config == "c1" or m.get("M5_perdidos") == 0:
            return
        time.sleep(5)
    print("AVISO: quedaron eventos sin llegar a la Nube", file=sys.stderr)


def apartar_interrumpida(corrida):
    """Guarda en _interrumpidas una corrida sin metricas.json, para reportarla como descartada."""
    destino = os.path.join(os.path.dirname(corrida), "_interrumpidas")
    os.makedirs(destino, exist_ok=True)
    destino = os.path.join(destino, f"{os.path.basename(corrida)}_{time.strftime('%Y%m%d_%H%M%S')}")
    os.rename(corrida, destino)
    return destino


def main():
    global PERFILES
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--experimento", required=True, choices=["e1", "e2", "e3"])
    p.add_argument("--config", required=True, choices=["c1", "c2", "c3"])
    p.add_argument("--perfil", required=True, choices=["P1", "P2", "P3"])
    p.add_argument("--n", type=int, required=True)
    p.add_argument("--rep", type=int, required=True)
    p.add_argument("--modelo-mb", type=float, default=10)
    p.add_argument("--modelo-archivo", help="archivo de modelo real para E1; si se da, reemplaza a --modelo-mb")
    p.add_argument("--espera-max", type=int, default=3600, help="segundos máximos de espera al final")
    p.add_argument("--salida", default="resultados")
    p.add_argument("--tope-reintento", type=float, default=60.0,
                   help="tope en segundos de la espera entre reintentos (campaña de sensibilidad)")
    args = p.parse_args()
    if args.experimento == "e1" and args.config == "c1":
        p.error("E1 no aplica a C1")

    nombre = f"{args.experimento}_{args.config}_{args.perfil}_n{args.n}_r{args.rep}"
    corrida = os.path.abspath(os.path.join(BASE, args.salida, nombre))
    if os.path.exists(os.path.join(corrida, "metricas.json")):
        p.error(f"La corrida ya terminó y no se sobrescribe: {corrida}")
    if os.path.exists(corrida):  # quedó a medias: limpia contenedores que sigan activos y la aparta
        sh("docker", "compose", "--profile", "c3", "down", "--timeout", "5")
        print(f"AVISO: corrida interrumpida guardada en {apartar_interrumpida(corrida)}", file=sys.stderr)
    os.makedirs(corrida)
    PERFILES = ["--profile", "c3"] if args.config == "c3" else []
    os.environ.update(
        CORRIDA_DIR=corrida,
        MODO=args.config,
        SEMILLA=f"{nombre}",
        GENERAR_EVENTOS="0" if args.experimento == "e1" else "1",
        TOPE_REINTENTO_S=str(args.tope_reintento),
    )
    try:
        compose("up", "-d", "--scale", f"terminal={args.n}")
        compose("exec", "-T", "compuerta", "sh", "red/enlace.sh", args.perfil)
        antes = contar_trafico()
        distribuir(corrida, args) if args.experimento == "e1" else sesion(corrida, args)
        with open(os.path.join(corrida, "trafico.json"), "w", encoding="utf-8") as f:
            json.dump({"antes": antes, "despues": contar_trafico()}, f)
    finally:
        compose("down", "--timeout", "5")
    resultado = calcular(corrida)
    if args.experimento == "e1":
        resultado["artefacto_bytes"] = os.path.getsize(os.path.join(corrida, "modelo.bin"))
        resultado["artefacto_origen"] = os.path.basename(args.modelo_archivo) if args.modelo_archivo else "aleatorio"
    resultado["tope_reintento_s"] = args.tope_reintento
    if args.experimento == "e1" and not args.modelo_archivo:
        resultado["modelo_mb"] = args.modelo_mb
    resultado["version_codigo"] = sh("git", "rev-parse", "--short", "HEAD", capturar=True) if os.path.isdir(os.path.join(BASE, ".git")) else "sin_git"
    temporal = os.path.join(corrida, "metricas.tmp")  # metricas.json solo aparece cuando está completo
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(resultado, f, indent=2)
    os.replace(temporal, os.path.join(corrida, "metricas.json"))
    print(json.dumps(resultado, indent=2))


if __name__ == "__main__":
    main()
