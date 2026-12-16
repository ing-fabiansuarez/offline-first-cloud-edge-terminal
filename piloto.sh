#!/usr/bin/env bash
# Piloto del README: tres corridas cortas para comprobar el montaje antes de la campaña. Unos 15 minutos.
# Las cifras del piloto NO son resultados; se guardan aparte, en piloto/.
set -eu
cd "$(dirname "$0")"
mkdir -p registros
REG="registros/piloto_$(date +%Y%m%d_%H%M%S).log"
{
python3 ejecutar.py --experimento e1 --config c3 --perfil P1 --n 3 --rep 0 --salida piloto
python3 ejecutar.py --experimento e1 --config c2 --perfil P1 --n 3 --rep 0 --salida piloto
python3 ejecutar.py --experimento e2 --config c3 --perfil P1 --n 3 --rep 0 --salida piloto --espera-max 900
} 2>&1 | tee "$REG"

python3 - <<'EOF'
import json, os
ref = {"e1_c3_P1_n3_r0": 44.8, "e1_c2_P1_n3_r0": 120.0}  # modelo de referencia del README, 10 MB
for nombre in sorted(os.listdir("piloto")):
    ruta = os.path.join("piloto", nombre, "metricas.json")
    if not os.path.exists(ruta):
        print(f"{nombre}: SIN metricas.json, revisar")
        continue
    m = json.load(open(ruta))
    linea = (f"{nombre}: M1={m.get('M1_distribucion_s')}  M2={m.get('M2_trafico_externo_bytes')}"
             f"  M5={m.get('M5_perdidos')}  M6={m.get('M6_duplicados')}")
    if nombre in ref and m.get("M1_distribucion_s"):
        linea += f"  (referencia sin sobrecarga {ref[nombre]} s; razón {m['M1_distribucion_s'] / ref[nombre]:.2f})"
    print(linea)
print("Revisa: en C3, M5 y M6 deben ser 0. Si M1 se aleja mucho de la referencia, revisa el montaje antes de seguir.")
EOF
echo "Registro: $REG"
