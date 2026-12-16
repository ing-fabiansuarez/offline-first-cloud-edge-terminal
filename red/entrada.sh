#!/bin/sh
# Prepara la red del contenedor y arranca el proceso del nodo.
set -e
[ -n "$RUTA_VIA" ] && ip route replace "$RUTA_DESTINO" via "$RUTA_VIA"
[ -n "$LAN_LIMITE" ] && sh red/enlace.sh borde_lan
exec "$@"
