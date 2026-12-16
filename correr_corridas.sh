#!/bin/sh
# Lanza todas las corridas de un experimento. Al repetirlo omite las terminadas (las que tienen
# metricas.json) y vuelve a hacer las interrumpidas, cuya carpeta incompleta se guarda en _interrumpidas.
# Uso: sh correr_corridas.sh e1|e2|e3 [tamano_modelo_mb]
# Con MODELO_ARCHIVO=<ruta>, E1 distribuye ese archivo (el modelo elegido en E5) en vez de uno aleatorio.
EXP="$1"
MB="${2:-10}"
SALIDA="${SALIDA:-resultados}"
EXTRA=""
[ -n "$MODELO_ARCHIVO" ] && EXTRA="--modelo-archivo $MODELO_ARCHIVO"

corrida() { # experimento config perfil n rep
    if [ -f "$SALIDA/$1_$2_$3_n$4_r$5/metricas.json" ]; then
        echo "Ya terminada, se omite: $1_$2_$3_n$4_r$5"
        return
    fi
    echo "=== $(date '+%F %T') $1 $2 $3 n=$4 rep=$5"
    python3 ejecutar.py --experimento "$1" --config "$2" --perfil "$3" --n "$4" --rep "$5" --modelo-mb "$MB" $EXTRA --salida "$SALIDA" \
        || echo "ERROR en $1_$2_$3_n$4_r$5: revisar antes de continuar"
}

case "$EXP" in
    e1)
        for rep in 1 2 3 4 5 6 7 8 9 10; do
            for config in c2 c3; do
                for perfil in P1 P2 P3; do
                    for n in 10 30; do
                        corrida e1 "$config" "$perfil" "$n" "$rep"
                    done
                done
            done
        done
        ;;
    e2)
        for rep in 1 2 3 4 5; do
            for config in c1 c2 c3; do
                for perfil in P1 P2 P3; do
                    corrida e2 "$config" "$perfil" 30 "$rep"
                done
            done
        done
        ;;
    e3)
        for rep in 1 2 3; do
            for config in c2 c3; do
                corrida e3 "$config" P1 30 "$rep"
            done
        done
        ;;
    *)
        echo "Uso: sh correr_corridas.sh e1|e2|e3 [tamano_modelo_mb]" >&2
        exit 2
        ;;
esac
