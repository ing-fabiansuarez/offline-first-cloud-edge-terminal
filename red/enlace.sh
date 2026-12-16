#!/bin/sh
# Control de red. Latencia y pérdida se reparten entre las dos direcciones del enlace.
#   sh red/enlace.sh P1|P2|P3    aplica un perfil al enlace externo (en la compuerta)
#   sh red/enlace.sh cortar      corta el enlace externo (en la compuerta)
#   sh red/enlace.sh contar      imprime los bytes acumulados del enlace externo (en la compuerta)
#   sh red/enlace.sh borde_lan   aplica el perfil de red local (en el Borde)
#   sh red/enlace.sh cortar_lan  corta la red local (en el Borde)
set -e

interfaz() { set -- $(ip -o -4 addr show to "$1"); echo "$2"; }

aplicar() { # velocidad_mbit retardo_ms perdida_%
    for d in "$LAN" "$WAN"; do
        tc qdisc replace dev "$d" root netem delay "$2"ms loss "$3"% rate "$1"mbit limit 5000
    done
}

case "$1" in
    P1|P2|P3|cortar|contar)
        LAN=$(interfaz 10.10.0.0/24)
        WAN=$(interfaz 10.20.0.0/24)
        ;;
esac

case "$1" in
    P1) aplicar 2 40 0.25 ;;
    P2) aplicar 5 40 0.25 ;;
    P3) aplicar 2 300 0.5 ;;
    cortar)
        for d in "$LAN" "$WAN"; do tc qdisc replace dev "$d" root netem loss 100%; done
        ;;
    contar)
        echo $(( $(cat /sys/class/net/"$WAN"/statistics/rx_bytes) + $(cat /sys/class/net/"$WAN"/statistics/tx_bytes) ))
        ;;
    borde_lan)
        tc qdisc replace dev "$(interfaz 10.10.0.0/24)" root netem delay 5ms rate 50mbit limit 5000
        ;;
    cortar_lan)
        tc qdisc replace dev "$(interfaz 10.10.0.0/24)" root netem loss 100%
        ;;
    *)
        echo "Uso: $0 P1|P2|P3|cortar|contar|borde_lan|cortar_lan" >&2
        exit 2
        ;;
esac
