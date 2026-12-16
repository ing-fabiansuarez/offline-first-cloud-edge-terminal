#!/bin/bash
# Campaña de sensibilidad del Artículo #2 (1-2/12/2026). Una corrida a la vez; al repetirla omite las terminadas.
#   A) tamaño del artefacto en E1: 1 MB y 5 MB (el modelo real de 188.848 B ya está en la campaña df769fd)
#      C2 y C3 x P1 y P2 x N = 10 y 30 x 5 repeticiones  -> resultados_sens/e1_<mb>mb/
#   B) tope de reintentos en E2: 15 s y 30 s (60 s ya está en la campaña df769fd)
#      C2 y C3 x P1 x N = 30 x 5 repeticiones             -> resultados_sens/e2_tope<s>/
# Uso: INHIBIDO=1 bash correr_sensibilidad.sh [a] [b]   (sin argumentos: a y b)
cd "$(dirname "$0")"
ETAPAS=("$@"); [ ${#ETAPAS[@]} -eq 0 ] && ETAPAS=(a b)
mkdir -p registros resultados_sens
REG="registros/sensibilidad_$(date +%Y%m%d_%H%M%S).log"
echo "Campaña de sensibilidad, versión $(git rev-parse --short HEAD), inicio $(date '+%F %T')" | tee -a "$REG"

corrida() { # salida experimento config perfil n rep extra...
    local salida="$1" exp="$2" cfg="$3" per="$4" n="$5" rep="$6"; shift 6
    if [ -f "$salida/${exp}_${cfg}_${per}_n${n}_r${rep}/metricas.json" ]; then
        echo "Ya terminada, se omite: $salida ${exp}_${cfg}_${per}_n${n}_r${rep}" | tee -a "$REG"; return
    fi
    echo "=== $(date '+%F %T') $salida $exp $cfg $per n=$n rep=$rep $*" | tee -a "$REG"
    python3 ejecutar.py --experimento "$exp" --config "$cfg" --perfil "$per" --n "$n" --rep "$rep" \
        --salida "$salida" "$@" >> "$REG" 2>&1 \
        || echo "ERROR en $salida ${exp}_${cfg}_${per}_n${n}_r${rep}" | tee -a "$REG"
}

for etapa in "${ETAPAS[@]}"; do
  case "$etapa" in
    a)
      for rep in 1 2 3 4 5; do for mb in 1 5; do for cfg in c2 c3; do for per in P1 P2; do for n in 10 30; do
        corrida "resultados_sens/e1_${mb}mb" e1 "$cfg" "$per" "$n" "$rep" --modelo-mb "$mb" --espera-max 2400
      done; done; done; done; done ;;
    b)
      for rep in 1 2 3 4 5; do for tope in 15 30; do for cfg in c2 c3; do
        corrida "resultados_sens/e2_tope${tope}" e2 "$cfg" P1 30 "$rep" --tope-reintento "$tope"
      done; done; done ;;
  esac
done
echo "Fin $(date '+%F %T')" | tee -a "$REG"
grep -c "^ERROR" "$REG" | sed 's/^/Errores: /' | tee -a "$REG"
