#!/usr/bin/env bash
# Revisa el equipo y deja todo listo para las corridas. No lanza ningún experimento.
# Uso (en Linux o en Ubuntu de WSL2, con esta carpeta copiada a un disco local, no en OneDrive):
#     bash preparar.sh
# Escribe registros/entorno.txt y termina con un resumen de lo que está bien y lo que falta.
set -u
cd "$(dirname "$0")"
mkdir -p registros datos
INFORME=registros/entorno.txt
ok=0; fallas=0
bien() { echo "  [OK]    $*"; ok=$((ok+1)); }
mal()  { echo "  [FALTA] $*"; fallas=$((fallas+1)); }

echo "== 1. Ubicación"
case "$(pwd)" in
    *OneDrive*|/mnt/*) mal "la carpeta está en $(pwd). Cópiala a un disco de Linux, por ejemplo ~/corridas_nbt (ver INICIO_OTRO_EQUIPO.md)";;
    *) bien "carpeta local: $(pwd)";;
esac

echo "== 2. Programas"
for p in docker python3 git tar; do command -v "$p" >/dev/null && bien "$p" || mal "$p no está instalado"; done
docker compose version >/dev/null 2>&1 && bien "docker compose" || mal "docker compose (plugin) no está instalado"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null && bien "Python $(python3 -V 2>&1)" || mal "se necesita Python 3.10 o superior"
docker info >/dev/null 2>&1 && bien "el servicio de Docker responde" || mal "Docker no responde (¿está iniciado? ¿el usuario está en el grupo docker?)"

echo "== 3. Recursos"
RAM_GB=$(awk '/MemTotal/ {printf "%.1f", $2/1048576}' /proc/meminfo)
DISCO_GB=$(df -BG --output=avail . | tail -1 | tr -dc 0-9)
echo "  CPU: $(nproc) núcleos; RAM visible: ${RAM_GB} GB; disco libre: ${DISCO_GB} GB"
awk "BEGIN {exit !($RAM_GB >= 7.5)}" && bien "RAM suficiente para 30 Terminales (>= 8 GB visibles)" || mal "menos de 8 GB visibles para Linux: en WSL2 súbelo en .wslconfig (ver la guía)"
[ "${DISCO_GB:-0}" -ge 30 ] && bien "disco libre >= 30 GB" || mal "menos de 30 GB libres"

echo "== 4. Imágenes"
if docker compose build >/dev/null 2>registros/build.log; then bien "imagen evaluacion-arquitectura"; else mal "falló docker compose build (ver registros/build.log)"; fi
docker pull -q eclipse-mosquitto:2 >/dev/null 2>&1 && bien "imagen eclipse-mosquitto:2" || mal "no se pudo descargar eclipse-mosquitto:2"
if docker build -q -f e5/Dockerfile -t evaluacion-e5 . >/dev/null 2>registros/build_e5.log; then bien "imagen evaluacion-e5 (PyTorch CPU)"; else mal "falló la imagen de E5 (ver registros/build_e5.log)"; fi

echo "== 5. Control de red (tc netem), indispensable para los perfiles P1-P3"
if docker run --rm --cap-add NET_ADMIN evaluacion-arquitectura sh -c \
    'tc qdisc add dev eth0 root netem delay 40ms loss 0.25% rate 2mbit limit 5000 && tc qdisc show dev eth0' \
    >registros/netem.txt 2>&1; then
    bien "netem funciona: $(grep -o 'netem.*' registros/netem.txt | head -1)"
else
    mal "netem NO funciona en este kernel (ver registros/netem.txt). Sin esto no se pueden emular los perfiles."
fi

echo "== 6. Pruebas del código"
python3 -m unittest discover -s tests >registros/pruebas.txt 2>&1 && bien "pruebas automáticas ($(grep -o 'Ran [0-9]* tests' registros/pruebas.txt))" || mal "fallan pruebas (ver registros/pruebas.txt)"
if docker run --rm evaluacion-e5 python e5/e5_benchmark.py --rapido --reps 1 --salida /tmp/e5 \
    >registros/e5_rapido.txt 2>&1; then bien "E5 corre de punta a punta con datos inventados (no son resultados)"; else mal "E5 falla en la prueba rápida (ver registros/e5_rapido.txt)"; fi
python3 e6_grafo.py --solo-local --consultas 20 --salida "/tmp/e6_prueba_$$" >registros/e6_rapido.txt 2>&1 && bien "E6 local corre" || mal "E6 local falla (ver registros/e6_rapido.txt)"
rm -rf "/tmp/e6_prueba_$$"

echo "== 7. Datos de OULAD para E5"
if [ -f datos/oulad/studentAssessment.csv ]; then bien "datos/oulad/studentAssessment.csv"
else mal "falta OULAD: descarga anonymisedData.zip desde https://analyse.kmi.open.ac.uk/open_dataset y descomprímelo en datos/oulad/"; fi

echo "== 8. Código congelado"
if [ ! -d .git ]; then
    git init -q && git add -A && git -c user.name="corridas" -c user.email="corridas@localhost" commit -qm "Código congelado para las corridas" \
        && bien "repositorio git creado; cada corrida anotará la versión $(git rev-parse --short HEAD)" || mal "no se pudo crear el repositorio git"
else
    [ -z "$(git status --porcelain -- src red e5 ./*.py ./*.sh docker-compose.yml Dockerfile)" ] && bien "código sin cambios desde la versión $(git rev-parse --short HEAD)" \
        || mal "hay cambios sin registrar en el código: haz commit antes de correr"
fi

{
    echo "Entorno registrado el $(date '+%F %T %z')"
    echo "--- sistema"; uname -a; head -4 /etc/os-release 2>/dev/null
    echo "--- cpu"; lscpu 2>/dev/null | grep -E 'Model name|^CPU\(s\)|Thread|Core|Socket'
    echo "--- memoria"; free -h; echo "--- disco"; df -h .
    echo "--- docker"; docker version --format 'cliente {{.Client.Version}} / servidor {{.Server.Version}}' 2>&1
    docker compose version 2>&1
    echo "--- imágenes"; docker image inspect --format '{{index .RepoTags 0}} {{.Id}}' evaluacion-arquitectura evaluacion-e5 eclipse-mosquitto:2 2>&1
    echo "--- python en las imágenes"
    docker run --rm evaluacion-arquitectura sh -c 'python -V; pip freeze' 2>&1
    docker run --rm evaluacion-e5 sh -c 'python -V; pip freeze' 2>&1
    echo "--- código"; git rev-parse HEAD 2>/dev/null || echo sin_git
    echo "--- netem"; cat registros/netem.txt 2>/dev/null
} >"$INFORME" 2>&1

echo
echo "Resultado: $ok bien, $fallas por resolver. Entorno guardado en $INFORME"
[ "$fallas" -eq 0 ] && echo "Siguiente paso: bash piloto.sh" || echo "Resuelve lo marcado [FALTA] y vuelve a ejecutar bash preparar.sh"
exit "$fallas"
