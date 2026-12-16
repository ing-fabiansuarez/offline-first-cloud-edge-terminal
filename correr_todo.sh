#!/usr/bin/env bash
# Campaña completa, una corrida a la vez (sin corridas simultáneas, para que no compitan por CPU y disco).
# Orden: E5 (elige el modelo) -> E6 -> E1 (distribuye el modelo elegido) -> E2 -> E3 -> E4 -> resumen.
# Se puede interrumpir: al volver a lanzarlo omite lo terminado y repite lo que quedó a medias.
#
# Uso:  bash correr_todo.sh                 todas las etapas
#       bash correr_todo.sh e1 e2           solo esas etapas
#       DESTINO="/mnt/c/Users/<usuario>/OneDrive - UNAB/.../02_Experimentos_y_datos/datos_crudos" bash correr_todo.sh
#           copia un .tar.gz de los resultados a esa carpeta al terminar cada etapa.
# Tiempo aproximado de máquina: E5 2-4 h, E6 15 min, E1 8 h, E2 22 h, E3 7 h, E4 1 h.
set -u
cd "$(dirname "$0")"
mkdir -p registros resultados
REG="registros/campana_$(date +%Y%m%d_%H%M%S).log"
ETAPAS=("$@")
[ ${#ETAPAS[@]} -eq 0 ] && ETAPAS=(e5 e6 e1 e2 e3 e4 resumen)

# Evita que Linux suspenda el equipo mientras corre (en WSL2 la suspensión la controla Windows: ver la guía).
if [ -z "${INHIBIDO:-}" ] && command -v systemd-inhibit >/dev/null && [ -d /run/systemd/system ]; then
    INHIBIDO=1 exec systemd-inhibit --what=sleep:idle --why="corridas Nube-Borde-Terminal" bash "$0" "$@"
fi

registro() { echo "[$(date '+%F %T')] $*" | tee -a "$REG"; }

empaquetar() {
    [ -z "${DESTINO:-}" ] && return
    local archivo="resultados_$(hostname)_$(date +%Y%m%d_%H%M).tar.gz"
    tar -czf "/tmp/$archivo" resultados resumen registros 2>/dev/null
    mkdir -p "$DESTINO" && cp "/tmp/$archivo" "$DESTINO/" && rm -f "/tmp/$archivo" \
        && registro "copia guardada en $DESTINO/$archivo" || registro "AVISO: no se pudo copiar a $DESTINO"
}

bash preparar.sh >/dev/null 2>&1 || { registro "preparar.sh encontró pendientes: ejecútalo y resuelve lo que marque"; exit 1; }
registro "inicio de la campaña; etapas: ${ETAPAS[*]}; código $(git rev-parse --short HEAD 2>/dev/null || echo sin_git)"

for etapa in "${ETAPAS[@]}"; do
    registro "=== etapa $etapa"
    case "$etapa" in
        e5)
            docker run --rm --cpus 4 --memory 8g \
                -v "$(pwd)/datos:/datos:ro" -v "$(pwd)/resultados:/resultados" \
                evaluacion-e5 python e5/e5_benchmark.py --oulad /datos/oulad --salida /resultados/e5 --hilos 4 2>&1 | tee -a "$REG"
            ;;
        e6)
            python3 e6_grafo.py $( [ -f e6/grafo_base.json ] && echo --grafo-base e6/grafo_base.json ) 2>&1 | tee -a "$REG"
            ;;
        e1)
            MODELO=$(ls resultados/e5/modelo_seleccionado.* 2>/dev/null | head -1)
            if [ -z "$MODELO" ]; then registro "E1 necesita el modelo de E5 (resultados/e5/modelo_seleccionado.*): corre antes la etapa e5"; exit 1; fi
            registro "E1 distribuye $MODELO ($(stat -c %s "$MODELO") bytes)"
            MODELO_ARCHIVO="$MODELO" sh correr_corridas.sh e1 2>&1 | tee -a "$REG"
            ;;
        e2|e3)
            sh correr_corridas.sh "$etapa" 2>&1 | tee -a "$REG"
            ;;
        e4)
            python3 e4_escenarios.py 2>&1 | tee -a "$REG"
            ;;
        resumen)
            python3 resumir.py 2>&1 | tee -a "$REG"
            ;;
        *)
            registro "etapa desconocida: $etapa"; exit 2;;
    esac
    empaquetar
done
registro "campaña terminada. Revisa resumen/, resultados/e4, resultados/e5 y resultados/e6"
