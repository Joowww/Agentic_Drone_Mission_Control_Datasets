# Agentic Drone Mission Control — Datasets

Dataset de telemetría de misiones ejecutadas, enlazada con la misión que se ejecutó y con su resultado. Este primer **piloto** importa de forma reproducible registros que ya existían en el proyecto [Agentic_Drone_Mission_Control](https://github.com/Joowww/Agentic_Drone_Mission_Control). Ese repositorio es **solo una fuente de lectura**: no se modificó.

**Estado:** piloto local, sin publicar y **sin licencia elegida**. No se ha entrenado ningún modelo y no se afirma ninguna mejora de predicción.

## Contenido

5 ejecuciones y 7 ejecuciones de vehículo, todas en **SITL** (ArduPilot y Gazebo, simulación). Ninguna es de un vehículo físico ni es sintética.

| `execution_id` | Tipo | Vehículos (run) | Resultado | Grupo de separación |
| --- | --- | --- | --- | --- |
| `seq-6628bc51…` (24/10) | Secuencia | drone_01 `2f7db1f6`, drone_02 `febf7c4f` | PASSED / PASSED | `agri_demo_001` |
| `seq-c6eeb645…` (18/10) | Secuencia | drone_01 `467f7ec6`, drone_02 `1b69dfc7` | PASSED / **ERROR** (`FlightControlError`, rc 124, «outcome unknown») | `simulation_navigation_2026_10_18` |
| `run-d4519cab…` (17/10) | Individual | drone_01 | **FAILED** (WP3 no alcanzado en 180 s; WP1 y WP2 sí) | `prueba_hermes_001` |
| `run-f5f55084…` (17/10) | Individual | drone_01 | PASSED, **la misma misión** que `d4519cab` | `prueba_hermes_001` |
| `run-4bb6a20e…` (18/10) | Individual | drone_01 | PASSED, 5 WP | `circuito_relativo_nuevo_001` |

Los dos drones de una secuencia son **una sola ejecución** con dos vehículos asociados, no dos experimentos independientes.

**Señales** (`pilot/reports/signals.md`):

| Run | Lecturas de posición con hora | Lecturas de estado con hora | Órdenes con parámetros | Eventos del ejecutor (sin hora) | Objetivos planificados |
| --- | --- | --- | --- | --- | --- |
| 2f7db1f6 | 20 | 32 | 7 | 12 | 3 |
| febf7c4f | 18 | 30 | 7 | 12 | 3 |
| 467f7ec6 | 0 | 0 | 0 | 14 | 4 |
| 1b69dfc7 | 0 | 0 | 0 | 0 | 4 |
| d4519cab | 0 | 0 | 0 | 9 | 4 |
| f5f55084 | 0 | 0 | 0 | 14 | 4 |
| 4bb6a20e | 0 | 0 | 0 | 18 | 6 |

- **Solo H2 (`seq-6628bc51`)** tiene lecturas con hora y órdenes con parámetros. Las ejecuciones del 17 y 18/10 usan un formato de informe anterior, que solo guarda eventos sin hora.
- **Ausentes en todas:** velocidad, batería, serie continua, versión de ArduPilot y vehículo físico.
- **Actitud en H2:** la extrae la revisión 0.2 (`pilot_v0_2/`), como cuaternión publicado y sin ángulos de Euler. El piloto 0.1 no la extrae.
- **Configuración:** `run-d4519cab` incluye la configuración de su log de lanzamiento SITL (`use_sim_time`, reloj sintético, sysid y parámetros por defecto), con su número de línea.

**Tamaño:** `pilot/` ocupa 1,4 MB en 75 archivos: copias originales de 0,9 MB (44 archivos, 657 KB de datos) y normalizado más procedencia y resúmenes de unos 0,4 MB.

## Versión 1.0 multivehículo (`multivehicle_v1/`, 7/12/2026)

21 ejecuciones multivehículo (2 drones + 1 rover) en **ArduPilot SITL** con aprobación del operador: 63 ejecuciones
de vehículo, 14 445 filas de telemetría MAVLink y 3 misiones (grupos de separación). Las ejecuciones son del 26/11
al 7/12. Cada ejecución está enlazada con su misión, su resultado y su revisión. Diccionario:
`docs/DATA_DICTIONARY_MULTIVEHICLE_V1.md`.

```bash
python3 tools/build_multivehicle_v1.py multivehicle_v1 ../Agentic_Drone_Mission_Control/evaluation/multivehicle_sitl_runs/runs ~/tfg-multivehicle-demo-runs/runs --annotations ../Agentic_Drone_Mission_Control/evaluation/multivehicle_sitl_runs/ANNOTATIONS.json
python3 -m unittest tests.test_multivehicle_v1 -v
```

## Estructura

```
sources/pilot_sources.json   selección: fuentes, roles, sha256 y manifiesto sellado que fija cada archivo
tools/import_pilot.py        importador offline reproducible (import | normalize)
tools/validate_pilot.py      validador
tools/example_query.py       consulta de ejemplo
tests/test_pilot.py          validez, reconstrucción desde raw, reimportación y manipulación
docs/DATA_DICTIONARY.md      diccionario de campos, unidades, relojes y clases de dato
docs/NEXT_MISSIONS.md        siguientes misiones y grupos de separación
docs/TELEMETRY_HANDOFF.md    traspaso: qué registrar en las próximas misiones (señal, fuente, carencia, esquema, frecuencia)
pilot/raw/                   copias SIN MODIFICAR de los originales (ruta = la del proyecto bajo simulation/ros2_gazebo/results/)
pilot/normalized/<execution_id>/execution.json   metadatos (JSON)
pilot/normalized/<execution_id>/{samples,commands,events,planned}.jsonl   registros (JSONL)
pilot/normalized/executions.jsonl                índice
pilot/provenance/{pilot_sources.json,inventory.json}   procedencia: ruta relativa, sha256, rol, manifiesto que lo fija
pilot/reports/signals.{json,md}                  señales disponibles y ausentes por ejecución
pilot/SHA256SUMS                                 todos los archivos de pilot/
pilot_v0_2_1/                corrección 0.2.1 (vigente): el intervalo `flying` pasa a ser una estimación condicionada (valor null) y se precisa la nota de relojes; todo lo demás es idéntico a 0.2
pilot_v0_2/                  revisión 0.2 (conservada): referencia pilot/raw (sin copiar) y añade cabecera ROS, orientación, avisos de la CLI, respuestas y duraciones
tools/build_v0_2.py, tools/validate_v0_2.py, tools/example_query_v0_2.py, tests/test_v0_2.py
```

Cada registro normalizado lleva `source.raw_path`, `source.pointer` (JSON Pointer o `line:N`), `source.original_path` (relativa al proyecto) y `source.original_sha256`. El piloto se lee sin el repositorio principal y sin rutas personales.

## Comandos

Desde la raíz de este repositorio, con Python 3.10 o posterior y sin dependencias:

```bash
python3 tools/validate_pilot.py pilot
python3 -m unittest discover -s tests -v
python3 tools/example_query.py pilot
python3 tools/import_pilot.py normalize --pilot pilot --out /tmp/rebuilt
python3 tools/import_pilot.py import --source-root ../Agentic_Drone_Mission_Control --out /tmp/reimport
python3 tools/validate_v0_2.py pilot_v0_2
python3 tools/validate_v0_2.py pilot_v0_2_1
python3 -m unittest tests.test_v0_2 -v
python3 tools/example_query_v0_2.py pilot_v0_2
```

La revisión 0.2 se reconstruye con `python3 tools/build_v0_2.py --pilot pilot --out <nuevo>`, y el resultado es idéntico byte a byte. Sus campos y duraciones están en `docs/DATA_DICTIONARY.md` §«Revisión 0.2».

- El cuarto comando reconstruye lo normalizado **solo** desde `raw/`, y debe dar lo mismo byte a byte.
- El quinto reimporta desde el proyecto: comprueba cada hash y su manifiesto sellado, y debe dar lo mismo byte a byte.
- Ningún comando sobrescribe un directorio existente.

**Consulta de ejemplo** (`tools/example_query.py`):

```
execution     split_group                      vehicle   status  duration_s  exec_max_err_m  position_reads
seq-6628bc51  agri_demo_001                    drone_01  PASSED       253.8            0.21              20
seq-6628bc51  agri_demo_001                    drone_02  PASSED       240.7            0.85              18
seq-c6eeb645  simulation_navigation_2026_10_18 drone_01  PASSED       235.1            0.23               0
seq-c6eeb645  simulation_navigation_2026_10_18 drone_02  ERROR         18.6            null               0
run-d4519cab  prueba_hermes_001                drone_01  FAILED       395.8            0.51               0
run-f5f55084  prueba_hermes_001                drone_01  PASSED       227.3            0.48               0
run-4bb6a20e  circuito_relativo_nuevo_001      drone_01  PASSED       471.3            0.56               0
```

## Limitaciones

- **Simulación:** todo es SITL. No hay datos de vehículos físicos ni se etiqueta ninguna ejecución como física.
- **Telemetría dispersa:** las lecturas son las que hizo el ejecutor mientras esperaba cada etapa, con huecos de hasta unos 80 s. No es una serie continua. La longitud de recorrido calculada es una **cota inferior**.
- **Errores:** los del ejecutor (`horizontal_error_m`, `altitude_error_m`) se copian, no se recalculan. Son juicios del ejecutor del proyecto, con sus tolerancias.
- **Relojes:** hay tres (UTC del anfitrión, duración monotónica y `header.stamp` de ROS). En estos registros no existe ninguna correspondencia acreditada entre ROS y UTC, así que **no se sincronizan**. Eso no significa que sincronizarlos sea imposible en general. Los eventos no tienen hora.
- **Coordenadas planificadas:** las de `planned.jsonl` son las declaradas en la misión. El ejecutor coloca los offsets sobre la posición de lanzamiento simulada, así que no están en el mismo lugar que las lecturas.
- **Versiones:** la de ArduPilot y la de la imagen no constan en estos registros.
- **Petición original:** el prompt o la conversación de planificación no se copia. Cada vehículo conserva el enlace a su artefacto de planificación (ids y hashes).
- **Tamaño:** 5 ejecuciones y 4 grupos no permiten entrenar ni evaluar. El piloto fija el formato y la procedencia.

## Pendiente antes de publicar

- **Licencia del dataset** (sin elegir).
- **Revisión de las copias originales en `pilot/raw/`:**
  - 17 contienen rutas absolutas del equipo de origen (`/home/joelm/…`);
  - los planes de secuencia incluyen la declaración de autorización del operador, con su nombre;
  - el log de lanzamiento SITL contiene salida de ArduPilot y ROS.
  - Hay que decidir si se publican tal cual, se excluyen o se publica una versión redactada (que sería un derivado, no el original).
- **Permiso y condiciones:** las fuentes son evidencias del proyecto, incluidas entregas cerradas de Codex. Hay que confirmar que se pueden publicar.
- **Datos de terceros:** no hay datasets externos ni material de terceros copiado aparte del texto de log mencionado.
- **Versionado:** primer commit y etiqueta del piloto (no hechos).
