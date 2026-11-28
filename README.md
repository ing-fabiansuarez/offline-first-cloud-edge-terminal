# Código base de la evaluación

Montaje de los experimentos E1, E2 y E3 del protocolo de evaluación: Nube, Borde y Terminales en contenedores, con un enlace externo limitado.

## Estado

| Parte | Estado |
|---|---|
| Colas, deduplicación, modelos y reversión, perfil y recomendación, respaldo sin Borde, escenarios de fallo y métricas | Probado con las pruebas automáticas |
| HTTPS, MQTT real, contenedores y control de red | **Sin probar:** hacer primero el piloto |
| E4 en emulación | Falta. Los escenarios existen como pruebas, sin enlace limitado |
| E5 (benchmarking) y E6 (grafo) | Falta. Dependen de los modelos y del grafo |

## Archivos

- `src/colas.py`: cola local con los estados de sincronización.
- `src/adaptacion.py`: perfil calculado a partir de eventos y regla mínima de recomendación.
- `src/red.py`: HTTP, MQTT y registro de mediciones.
- `src/modelos.py`: publicación, descarga reanudable, verificación y reversión.
- `src/nube.py`, `src/borde.py`, `src/terminal.py`: los tres nodos.
- `src/metricas.py`: cálculo de M1 a M6.
- `red/`: control de red y configuración del broker.
- `ejecutar.py`: ejecuta una corrida de E1, E2 o E3.
- `correr_corridas.sh`: lanza todas las corridas de un experimento y retoma las que falten.
- `resumir.py`: une los resultados de E1 a E3 en la tabla final y revisa los criterios de éxito.
- `Guia_ejecucion_Sofia_v2.docx`: guía paso a paso, con explicación del código y diagramas.
- `tests/`: pruebas automáticas.

## Pruebas de la lógica

Solo necesitan Python 3.10 o superior, sin instalar nada más:

```bash
python3 -m unittest discover -s tests -v
```

## Requisitos para el montaje

- Docker con Compose, en Linux nativo o en una máquina virtual con Linux, con al menos 16 GB de RAM.
- `tc netem` disponible en el kernel. Si se usa Docker Desktop o WSL2, compruébalo antes.
- **No ejecutar dentro de OneDrive:** copia esta carpeta a un disco local de Linux. Las bases SQLite y el enlace limitado pueden fallar en carpetas sincronizadas.

## Configuración

- `RESPALDO_DIRECTO=1`: permite que un Terminal en C3 use la Nube si el Borde no responde. Debe quedar desactivado en E1 a E3.
- El grafo se publica como `grafo.json` en `nube_modelos`. Si no existe, los nodos siguen funcionando sin recomendación.

## Piloto

Construye la imagen y haz una corrida corta de cada tipo:

```bash
docker compose build
python3 ejecutar.py --experimento e1 --config c3 --perfil P1 --n 3 --rep 0 --salida piloto
python3 ejecutar.py --experimento e1 --config c2 --perfil P1 --n 3 --rep 0 --salida piloto
python3 ejecutar.py --experimento e2 --config c3 --perfil P1 --n 3 --rep 0 --salida piloto
```

Compara M1 con el modelo de referencia, sin sobrecarga, para un modelo de 10 MB (`S = 80 Mb`) y `N = 3`:

- C2: `N × S / B = 120 s` a 2 Mbps.
- C3: `S / B + N × S / 50 = 44,8 s`.

Si la diferencia es grande, revisa primero el montaje. Estas cifras no son resultados.

Revisa también que `M5_perdidos` y `M6_duplicados` sean 0 en C3.

## Corridas

Cada corrida se guarda en `resultados/<nombre>/` con las medidas, las bases de datos y `metricas.json`. Una corrida terminada, es decir con `metricas.json`, no se sobrescribe. Si una corrida se interrumpe, al repetirla su carpeta incompleta pasa a `resultados/_interrumpidas/` y empieza de nuevo. Repórtala como corrida descartada, con su motivo. Antes de las corridas finales, congela el código y publica la versión usada.

```bash
python3 ejecutar.py --experimento e1 --config c3 --perfil P1 --n 30 --rep 1 --modelo-mb 10
```

Para E1, usa `--modelo-mb` con el tamaño real del modelo elegido en E5.

## Tabla final

Cuando terminen las corridas, o para ver cómo van:

```bash
python3 resumir.py
```

Muestra cuántas corridas van, cuáles hay que revisar y cuántos criterios se cumplen. Crea dos archivos en `resumen/`:

- `tabla_resultados.csv`: mediana, cuartiles, rango intercuartílico e intervalo de confianza del 95 % de cada métrica por condición.
- `criterios.csv`: integridad de datos, función local y beneficio del Borde de la Tabla 6 del protocolo.

No cubre E4, E5 ni E6, y las conclusiones sobre las hipótesis las redacta quien analiza. Las gráficas se hacen a partir de `tabla_resultados.csv`.

## Ampliación del 25/11/2026: campaña completa en un equipo propio

Para repetir la campaña E1 a E6 una corrida a la vez y con el modelo real, sigue `INICIO_OTRO_EQUIPO.md`:

- `preparar.sh`: revisa el equipo (Docker, netem, RAM), construye las imágenes, corre las pruebas y congela el código en git.
- `piloto.sh`: el piloto de esta guía.
- `correr_todo.sh`: E5 → E6 → E1 (con `--modelo-archivo` = modelo elegido en E5) → E2 → E3 → E4 → `resumir.py`. Se puede retomar.
- `e5/`: DKT, SAKT (PyTorch CPU) y HDC sobre OULAD, con la regla de selección fijada antes de correr.
- `e6_grafo.py` y `src/grafo.py`: validación y consultas del grafo en el equipo y en el Borde.
- `e4_escenarios.py`: los nueve escenarios de fallo en el montaje real, con 10 Terminales.

El estado de la tabla anterior sigue igual hasta que `preparar.sh` y `piloto.sh` pasen en el equipo de corridas.
