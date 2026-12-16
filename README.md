# Offline-first cloud–edge–terminal architecture: code, testbed and data

Code, testbed and experimental data for the article *"An offline-first cloud–edge–terminal architecture for synchronisation and model distribution in
low-connectivity schools"*
(F.-E. Suárez-Carvajal, J. M. Ortiz de Lazcano Lobato, R. Benítez Rochel and J.-G. Maradey-Lazaro;
Universidad Autónoma de Bucaramanga and Universidad de Málaga; to be submitted to *Computer Communications*).

The code comments and some file names are in Spanish (*Nube* = Cloud, *Borde* = Edge, *Terminal* = terminal).

## What is here

| Path | Content |
|---|---|
| `src/` | The three nodes (`nube.py`, `borde.py`, `terminal.py`), the local queue with synchronisation states (`colas.py`), model publication, verification and rollback (`modelos.py`), HTTP/MQTT transport (`red.py`), learner profile and recommendation (`adaptacion.py`), prerequisite graph (`grafo.py`) and metrics M1–M6 (`metricas.py`). |
| `red/` | Gateway scripts: `tc netem` profiles P1–P3, outage injection, Mosquitto configuration. |
| `docker-compose.yml`, `Dockerfile` | Testbed: cloud, edge, broker, gateway and N terminals on a LAN and a WAN network. |
| `ejecutar.py`, `correr_corridas.sh`, `correr_todo.sh` | Run one experiment run, a whole experiment (E1–E3), or the full campaign. |
| `e4_escenarios.py` | Fault-injection scenarios S1–S9 (E4). |
| `e5/` | Learner-model benchmark on OULAD: DKT, SAKT (PyTorch, CPU) and HDC, with INT8 quantisation (E5). |
| `e6_grafo.py` | Prerequisite-graph scalability test (E6). |
| `resumir.py`, `recalcular_m4.py`, `analysis/analisis_articulo.py` | Summary statistics, success criteria, corrected recovery metric M4, and the exact Mann–Whitney tests and Cliff's delta reported in the article. |
| `tests/` | 43 unit tests (`python3 -m unittest discover -s tests`). |
| `results/` | Per-run metrics and summaries of the campaign used in the article (code version `df769fd`). |

## Results in this repository

`results/` contains the processed results of the campaign reported in the article (30 Nov – 1 Dec 2026):

- `E1_distribucion_modelo/`, `E2_sesion_con_cortes/`, `E3_corte_largo/`: per-run metrics (`metricas_por_corrida.csv`),
  per-condition statistics and, for E2/E3, the corrected recovery time M4 per outage.
- `E4_escenarios_falla/`, `E5_seleccion_modelo/` (including the INT8 models), `E6_grafo_prerrequisitos/`.
- `resumen_global/`: success criteria and the summary table; `analysis/`: statistical tests.
- `registros/`: environment record, netem configuration, unit-test output and the full campaign log.

CSV files use `;` as separator. Files produced by `resumir.py` use a decimal comma.

The **raw data** (per-run SQLite databases of cloud, edge and terminals, per-terminal event logs and gateway
counters; about 1.2 GB) are distributed as a release asset of this repository:
`resultados_4931V64_20261201_1201.tar.gz`.

A **sensitivity campaign** (code `0708ac5`, 1-2 Dec 2026, 100 runs; `correr_sensibilidad.sh`) varied the artefact
size in E1 (1 and 5 MiB) and the retry cap in E2 (15 and 30 s, set with `--tope-reintento` / `TOPE_REINTENTO_S`).
Its processed results are in `results/sensitivity/` and its raw data, without the random artefact copies, in
release `v1.1-sens-0708ac5`. Analysis: `analysis/analisis_sensibilidad.py`.

The column `M4_recuperacion_s_DEFINICION_ANTIGUA` in E2/E3 is the original recovery metric (last event
received minus end of the last outage). It measures remaining session length and is **not** used in the article.
The article uses `M4_corregida_*.csv` (see `recalcular_m4.py`).

## Commit identifiers

The history of this repository was rewritten on 16 Dec 2026. Commit messages were edited and an internal
setup note for preparing the second computer, not used by the code, was removed from the early commits. No
source code, script or result changed. The raw data, the logs and the article cite the original identifiers,
which correspond to these commits:

| Original | Current | Role |
|---|---|---|
| `7a43dbc` | `a8e60aa` | Code of the discarded first campaign; E5 and E6 |
| `df769fd` | `dfc244f` | Code of the main campaign (E1–E4) |
| `0708ac5` | `184a087` | Code of the sensitivity campaign (same tree, `647c063f3c200b9357c29c26ca9877a01258db2e`) |

Releases `v1.0-df769fd` and `v1.1-sens-0708ac5` keep their names and hold the raw data of each campaign.

## Reproducing the experiments

Requirements: Linux (or WSL2) with Docker Engine and Compose, `tc netem` support in the kernel, about 16 GB of RAM,
and Python 3.10+. Do not run the testbed from a synchronised folder (OneDrive, Dropbox): SQLite and the link
emulation may fail there.

```bash
bash preparar.sh          # checks the environment and builds the images
bash piloto.sh            # short pilot of E1 and E2
INHIBIDO=1 bash correr_todo.sh e1 e2 e3 e4 resumen   # full campaign (about 24 h on the reference host)
python3 recalcular_m4.py resultados resumen
python3 analysis/analisis_articulo.py <campaign folder> <output folder>
```

E5 needs the OULAD dataset (Kuzilek et al., *Scientific Data* 4:170171, 2017; UCI repository,
doi:10.24432/C5KK69), which is not redistributed here. Place its CSV files in `datos/oulad/`.

## Licence

Code: MIT (see `LICENSE`). Data in `results/` and in the release asset: CC BY 4.0. Please cite the article
when reusing them.
