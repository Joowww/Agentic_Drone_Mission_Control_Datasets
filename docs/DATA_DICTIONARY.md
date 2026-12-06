# Diccionario de campos — `tfg.mission-telemetry-dataset/0.1` (piloto)

Todo lo normalizado sale de `pilot/raw/` mediante `tools/import_pilot.py`. Los valores ausentes son `null` y llevan un motivo; nunca se rellenan con cero.

## Unidades

Todo se cita literal de los originales; no se convierte ni se redondea.

| Campo | Unidad / referencia |
| --- | --- |
| `latitude`, `longitude` | Grados WGS84, tal como los entrega ArduPilot SITL (`/ap/vN/geopose/filtered`, eventos del ejecutor). Precisión float32: pasos de ~1 m |
| `altitude_amsl_m` | Nombre que usa el ejecutor. Es `GeoPose.altitude` de `geopose/filtered`, que AP_DDS rellena con la altitud **absoluta de ArduPilot** (`loc.alt`, de cm a m). ROS define ese campo como altura sobre el elipsoide WGS84, y AP_DDS (`755258db`) marca la suposición como `TODO`. Tómese como altitud absoluta de ArduPilot en la referencia de la **simulación** (origen del mundo SITL: 584 m), **no** como altura elipsoidal verificada |
| `altitude_m` (planificado) | Metros relativos al home. El home efectivo lo fija ArduPilot al armar (`MissionDefinition`) |
| `horizontal_error_m`, `altitude_error_m` | Metros, **calculados por el ejecutor** del proyecto con su propio modelo; aquí se copian sin recalcular |

## Relojes

No se sincronizan entre sí: en estos registros no existe ninguna correspondencia acreditada entre ellos.

| Campo | Reloj |
| --- | --- |
| `time.host_utc_start`, `time.host_utc_end` | UTC del anfitrión que ejecutaba el ejecutor. Es el inicio y el fin de la llamada de lectura u orden, no el instante en que el autopiloto produjo el valor |
| `time.elapsed_wall_seconds` | Duración de la llamada, medida por el ejecutor. El informe declara el reloj `HOST_UTC_AND_MONOTONIC` |
| `time.ros_header_stamp` | `header.stamp` del mensaje ROS, extraído del texto `raw_output` (`ros_header_stamp_source` indica de dónde). Cuando el lanzamiento está registrado, usa `use_sim_time`. **No hay correspondencia acreditada con UTC** |
| `timing_host_utc.*` (por vehículo) | `started_at`, `execution_started_at`, `execution_finished_at` y `finished_at` del informe, en UTC del anfitrión. **Ojo:** en una secuencia, el `started_at` del segundo vehículo es la creación del run al admitir la secuencia (H2: 12:51:18), así que incluye la espera al primero; no sirve para calcular su duración (§«Duraciones») |
| Eventos del ejecutor | **Sin hora**: `time: null` y `time_missing_reason` |

## Clases de dato (`data_class`)

| Clase | Archivo | Qué es | Qué no es |
| --- | --- | --- | --- |
| `MEASURED_OBSERVATION` | `samples.jsonl` | Lectura del autopiloto simulado por el ejecutor: `position`, `status` (armed, mode, flying, external_control, failsafe_active) o `ekf_global_origin` | Una telemetría continua: son lecturas dispersas hechas mientras se esperaba cada paso |
| `COMMAND_SENT` | `commands.jsonl` | Orden enviada por el ejecutor (modo, armado, despegue, `cmd_gps_pose`, regreso, aterrizaje), con sus parámetros, `confirmed`, `effects` y `return_code` | Una prueba de que el vehículo la cumplió |
| `EXECUTOR_EVENT` | `events.jsonl` | Paso del ejecutor. Separa `judgment` (success/reached), `measured_by_executor` (posición final y altitud), `computed_by_executor` (errores) y `commanded_or_target` (altitud objetivo) | Una medición independiente |
| `PLANNED_TARGET` | `planned.jsonl` | Home y waypoints de la misión tal como se declararon (`mission.json`) | Coordenadas en el mundo SITL: el ejecutor sitúa los offsets sobre la posición de lanzamiento simulada |
| Métricas (`vehicles[].metrics`) | `execution.json` | Cálculos del importador, cada uno con su `method`, su `coverage` y su `missing_reason` | Un rendimiento medido fuera de esas ejecuciones |

## Campos comunes de los registros JSONL

| Campo | Significado |
| --- | --- |
| `record_id` | `<execution_id>/<archivo>/<n>`, estable entre importaciones |
| `execution_id` | Ejecución común: `seq-<sequence_id>` para una secuencia de varios vehículos, `run-<run_id>` para una ejecución individual |
| `run_id`, `vehicle_id` | Ejecución del vehículo dentro de la ejecución común, y vehículo lógico (`drone_01`, `drone_02`) |
| `data_domain` | `SIMULATION_SITL` en todo el piloto. Los dominios `PHYSICAL` y `SYNTHETIC_TEST_DOUBLE` están reservados y no se usan |
| `source.raw_path` | Copia original dentro de `pilot/` |
| `source.pointer` | JSON Pointer (RFC 6901) dentro del original, o `line:N` en un log |
| `source.original_path` | Ruta relativa en el repositorio del proyecto (`Agentic_Drone_Mission_Control`) |
| `source.original_sha256` | sha256 del archivo original, el mismo que el de la copia |

## `execution.json`

| Campo | Significado |
| --- | --- |
| `execution_kind` | `PREFLIGHT_SEQUENCE` o `SINGLE_PREFLIGHT_RUN` |
| `physical_vehicle`, `synthetic_test_double` | `false` en todo el piloto |
| `family_id`, `split_group` | Familia de misiones relacionadas. Una separación entre entrenamiento y evaluación debe cortar por `split_group`, nunca por registros ni por vehículo |
| `vehicles[]` | Ver la tabla siguiente |
| `request_and_plan` | `sequence_plan`: id, clave, origen y alcance de la autorización (`OPERATOR_DECLARED_VIA_AGENT`, no autenticada) e hijos. `originating_request`: `null` con motivo, porque la conversación o el prompt no se copia |
| `versions_and_config` | Ver más abajo |
| `clocks`, `units`, `absent_signals` | Textos de referencia de esta versión del esquema |

**Campos de `vehicles[]`:**
- `run_id`, `vehicle_id` y `simulated_interface`: interfaz SITL `v1`/`v2`; puede ser `null` en informes antiguos.
- `physical_vehicle`.
- `mission_id`, `mission_sha256_in_report`, `mission_file_sha256` y `mission_file_matches_report`.
- `plan_artifact`: enlace al artefacto de planificación (finalización o borrador, con sus hashes).
- `outcome`: `status`, `stage`, `reasons`, `executor_status`, `executor_error`, `waypoints_completed`, `analysis_passed`, `analysis_checks` y `tolerances`.
- `timing_host_utc`.
- `positions_recorded_by_executor`: `simulation_origin`, `launch_position` y `final_position`.
- `coverage`: recuentos y `operation_log` (presencia, total, omitidas y reloj).
- `metrics`: ver más abajo.
- `sources`.

**`versions_and_config`:**
- `ardupilot_version`: `null`, con su motivo.
- `simulation_profile`: de las operaciones de lifecycle o del readiness, si están.
- `lifecycle_operations`.
- `sitl_launch_log`: campos del log de lanzamiento, cada uno con su línea, y su `association`.

## Duraciones: qué tramo describe cada una

| Duración | Qué tramo describe | Dónde está en el piloto 0.1 |
| --- | --- | --- |
| **Fase de ejecución de un vehículo** | El nodo `execute` de **ese** run: de `execution_started_at` (inicio del nodo; en H2, la primera lectura llega unos 6 s después y la orden GUIDED unos 15 s después) a `execution_finished_at` (fin del nodo: la lectura que confirma el aterrizaje, el fallo o la excepción). Excluye `snapshot`, `validate` y `check_readiness` (unos 8 s antes) y `analyze` y `write_report` | `vehicles[].metrics.execution_duration_s`. **Es individual de cada vehículo** |
| **Ejecución completa** (secuencia) | De la creación o inicio de la secuencia a su fin; incluye los dos vehículos, uno tras otro, la preparación de cada uno y la espera entre ellos | **No calculada** en 0.1. Se puede obtener de `operation.json` de la secuencia (H2: `started_at` 12:51:20 → `finished_at` 12:59:51) |
| **Ejecución individual** (`run-…`) | Coincide con la fase de su único vehículo | `vehicles[0].metrics.execution_duration_s` |
| **Fases** (despegue, cada espera de waypoint, regreso, aterrizaje) | Tramos dentro de la fase de ejecución | **No calculadas**. En el formato del 24/10 se pueden derivar de las horas de las operaciones por `stage`. En los formatos anteriores no: los eventos no tienen hora |

**Cómo leerlas:**
- **En una secuencia, cada vehículo tiene su propia fase de ejecución:** en H2, 253,8 s para drone_01 y 240,7 s para drone_02, una después de la otra y sin solaparse. **No** se suman ni se atribuyen a la ejecución completa como si fueran de cada vehículo.
- **Un vehículo que falla** tiene como duración su fase hasta el fallo. `1b69dfc7`, en ERROR, da 18,6 s: el nodo `execute` duró hasta la excepción, y no hubo vuelo acreditado.
- **Las métricas de posición** (`sampled_horizontal_path_m`, `sampled_altitude_amsl_range_m`) se calculan sobre las lecturas de **ese** vehículo durante su fase. Su `span_s` es el tramo cubierto por lecturas, no la duración de la fase.

## Disponibilidad real de señales en los originales (corrección al texto `absent_signals` del piloto 0.1)

`absent_signals` de `execution.json` dice «attitude: not recorded». **Para los informes del 24/10 en adelante (H2) no es exacto:**
- **Está guardado en el original, sin extraer:** `transport.output` de cada lectura de `geopose/filtered` conserva el texto completo del mensaje, con `header.stamp`, `frame_id: base_link` y el **cuaternión de orientación**. AP_DDS lo convierte de NED a ENU según REP 103.
- **Lo que no hace el piloto 0.1:** no extrae ni el cuaternión ni el `header.stamp` de la posición (solo el de `status`), ni el texto de respuesta de las órdenes.
- **Se hará en la siguiente versión del importador,** sin cambiar los originales (ver `TELEMETRY_HANDOFF.md`).
- **Formatos anteriores al 24/10:** la actitud sí está ausente.
- **Velocidad y batería:** siguen ausentes en todos. No se leyeron, aunque AP_DDS publica `twist/filtered` y `battery`.

Los archivos generados del piloto no se modifican; esta corrección queda en el diccionario.

## Métricas del importador (`vehicles[].metrics`)

| Métrica | Método | Cobertura / límites |
| --- | --- | --- |
| `execution_duration_s` | `execution_finished_at − execution_started_at` (UTC del anfitrión) | Todas las ejecuciones con ambos instantes |
| `sampled_horizontal_path_m` | Suma de distancias rectas entre lecturas de posición consecutivas, ordenadas por `host_utc_start`. Modelo lineal local de 111 320 m/° con cos(lat), el mismo que `tools/simulation_mission_mapper.py` del proyecto | Solo ejecuciones con registro de operaciones. Es una **cota inferior** del recorrido, por las lecturas dispersas (`max_gap_s`) |
| `sampled_altitude_amsl_range_m` | Mínimo y máximo de `altitude_amsl_m` en las lecturas de posición | Igual que la anterior |
| `executor_max_horizontal_error_m` | Máximo del `horizontal_error_m` del ejecutor en sus eventos `*_REACHED`, **copiado sin recalcular** | Todas las ejecuciones con eventos alcanzados |

No se calcula consumo energético ni velocidad: no hay registros de esos datos, y una batería simulada necesitaría además un modelo validado. La actitud solo existe en el texto original de H2 y no se extrae en 0.1 (ver la sección anterior).

## Revisión 0.2 (`pilot_v0_2/`, `tfg.mission-telemetry-dataset/0.2`)

**Cómo se construye:** desde las copias de `pilot/raw/` (0.1), que **no** se copian ni se modifican. `provenance/raw_references.json` las referencia con su sha256 y `copied: false`. `pilot/` 0.1 sigue intacto. Los registros conservan todos los campos de 0.1; esto es lo que se añade.

### Campos nuevos en `samples.jsonl`

Solo en informes con registro de operaciones, es decir desde el 24/10 (H2).

| Campo | Contenido | Procedencia |
| --- | --- | --- |
| `ros_header.stamp` (`sec`, `nanosec`), `ros_header.frame_id` | Cabecera del mensaje ROS, en todas las lecturas: posición, estado y origen | `provenance.text_pointer` (`…/transport/output`) y `provenance.lines` (línea, empezando en 1, dentro de ese texto) |
| `ros_header.clock_domain` | Dominio del reloj ROS. **No** es UTC del anfitrión y no hay correspondencia registrada | — |
| `orientation` (`x`, `y`, `z`, `w`) | Cuaternión de `geopose/filtered` **tal como se publica** | Puntero al texto y línea de cada componente |
| `orientation.representation`, `orientation.convention` | `geometry_msgs/Quaternion` dentro de `GeoPoseStamped`. AP_DDS (`755258db`) lo convierte del AHRS de NED a ENU según REP 103. **No se derivan ángulos de Euler**: habría que fijar antes el orden de ejes y si la convención es intrínseca o extrínseca | Código de AP_DDS citado |
| `text_matches_executor_values` | `true` si lat/lon/alt del texto coinciden exactamente con los valores que extrajo el ejecutor | — |
| `cli_notice` | Aviso que la CLI de ROS imprime antes del mensaje (p. ej. «A message was lost!!!», `total_count`). Es un aviso de la CLI, **no** una medición del autopiloto ni del ejecutor | Puntero y líneas |
| `*_missing_reason` | Motivo cuando el campo no puede extraerse | — |

### Campo nuevo en `commands.jsonl`: `response`

| `response.kind` | Contenido |
| --- | --- |
| `SERVICE_RESPONSE` | `request` y `reply` (tipo y campos) de las órdenes por servicio: modo, armado y despegue. Por ejemplo, `ModeSwitch_Response(status=True, curr_mode=4)` |
| `TOPIC_PUBLICATION_ECHO` | Las publicaciones (`cmd_gps_pose`) **no tienen respuesta**. Se guarda el eco de la CLI (`published_type`, `published_count`, `line`) y las líneas «Waiting for at least 1 matching subscription». No es una confirmación del vehículo |

### Duraciones (`execution.json` → `durations`; reloj: UTC del anfitrión)

Cada marca (`timestamps.*`, `sequence.*_at`) guarda su archivo y su puntero de origen. Cada intervalo guarda `from`, `to`, `meaning` y `missing_reason`.

| Intervalo | Desde → hasta | Fuente |
| --- | --- | --- |
| `sequence.admission_to_finish` | `created_at` → `finished_at` de la secuencia | `operation.json` de la secuencia |
| `sequence.start_to_finish` | `started_at` → `finished_at` de la secuencia | Igual |
| `queued_before_run` | Inicio de la secuencia → inicio del run del vehículo (en una secuencia **incluye los runs anteriores**). En un run individual: creación → inicio del job | `operation.json` y `job.json` |
| `preparation` | Inicio de `snapshot` → inicio de `execute` | `transitions` del informe |
| `execute_node` | Nodo `execute`: lecturas, órdenes y esperas hasta el aterrizaje, el fallo o la excepción. **No es tiempo de movimiento** | `transitions` |
| `execute_before_first_command` | Inicio de `execute` → primera orden | `transitions` y registro de operaciones |
| `first_command_to_execute_end` | Primera orden → fin de `execute`. Incluye las esperas de cada etapa; **no es tiempo de movimiento** | Igual |
| `after_execute` | Fin de `execute` → fin del run (o `write_report`) | `job.json` o `transitions` |
| `run_total` | Inicio → fin del job del vehículo | `job.json` |
| `flying_flag_observed` | **En 0.2:** `lower_bound` y `upper_bound` con extremos **no conservadores**, corregidos en 0.2.1 (ver más abajo). **En 0.2.1:** estimación condicionada sin valor | Lecturas de estado |

**Resultados por ejecución:**

| Ejecución | Qué se puede calcular | Qué queda desconocido, y por qué |
| --- | --- | --- |
| `seq-6628bc51` (H2) | Todo, incluido el total de la secuencia (512,7 s) | La duración del indicador `flying`: solo hay un rango condicionado (0.2.1) |
| `seq-c6eeb645` | Cola, preparación, `execute`, total de cada run | El **total de la secuencia**: `job_state` UNCONFIRMED y sin `finished_at` (el coordinador no registró el fin). El desglose dentro de `execute` y `flying`: no hay registro de operaciones |
| `run-4bb6a20e` | Cola, preparación, `execute`, total del run | El desglose dentro de `execute` y `flying` (sin registro de operaciones) |
| `run-d4519cab`, `run-f5f55084` | Preparación, `execute` y `after_execute` | Cola y total del run (no hay `job.json` en los originales conservados). El desglose dentro de `execute` y `flying` |

**Relojes:** en estos registros **no existe ninguna correspondencia acreditada** entre las marcas ROS (`header.stamp`) y la hora UTC del anfitrión, así que no se convierte una en otra. Entre lecturas consecutivas de H2 avanzan a ritmos distintos (p. ej. 14,7 s frente a 2,3 s). Es una observación de estos registros: **no demuestra que sincronizarlos sea imposible en general**, y su causa **no se atribuye** sin evidencia.

## Corrección 0.2.1 (`pilot_v0_2_1/`, `tfg.mission-telemetry-dataset/0.2.1`)

**Cómo se hace:** `pilot_v0_2/` se conserva sin cambios. La corrección se genera aparte, con `tools/build_v0_2.py --revision 0.2.1`, desde los mismos originales referenciados, y cada `execution.json` lleva `corrects` con lo que se corrige.

**Qué cambia respecto a 0.2,** comprobado por `tests/test_v0_2.py`:
- `durations.vehicles[].intervals.flying_flag_observed`;
- `durations.clock_note`;
- las etiquetas `schema` y `corrects`.

Las muestras, las órdenes, los eventos, los objetivos y el resto de las duraciones son idénticos byte a byte.

**Por qué:** en 0.2, `lower_bound` iba del **inicio** de la primera lectura `flying=true` al **fin** de la última (184,7 s en drone_02 de H2). `upper_bound` usaba los extremos **interiores** de las lecturas `flying=false` que lo rodean (191,4 s). Esos extremos dan el tramo máximo y el mínimo al revés de lo que puede garantizarse, y se presentaban como cotas sin las hipótesis que necesitan.

### `flying_flag_observed` en 0.2.1

| Campo | Contenido |
| --- | --- |
| `status` | `CONDITIONAL_ESTIMATE` si hay un único episodio contiguo de lecturas `true` rodeado por lecturas `false`; si no, `UNKNOWN` |
| `value_s` | **Siempre `null`**: la duración no se puede determinar con estos registros (`value_missing_reason`) |
| `conditional_range_s.lower` | `host_utc_start` de la última lectura `true` menos `host_utc_end` de la primera. Es el tramo más corto compatible con H1–H3 |
| `conditional_range_s.upper` | `host_utc_end` de la primera lectura `false` posterior menos `host_utc_start` de la última `false` anterior. Es el tramo más largo compatible con H1–H3 |
| `supporting_reads` | `record_id`, valor, `host_utc_start`/`end` y `ros_header_stamp` de las 4 lecturas que lo sustentan |
| `observed_pattern` | Lecturas en la ventana, lecturas `true`, `contiguous_true` y `max_unobserved_gap_s` |
| `clock` | Inicio y fin, en UTC del anfitrión, de las lecturas de estado del ejecutor. Las marcas ROS se listan pero **no se usan** |
| `hypotheses` | H1: cada valor describe el vehículo en algún instante de la ventana UTC de su lectura. **No acreditada:** se desconoce cuándo produjo el mensaje el autopiloto, y su marca ROS no tiene correspondencia con UTC. H2: el indicador no cambió entre lecturas iguales consecutivas. H3: hay un único episodio. H4: es el campo `flying` de `ardupilot_msgs/Status`, no una duración de movimiento medida |

### Lecturas que sustentan los rangos (H2, `samples.jsonl` de `seq-6628bc51…`)

| Vehículo | Última `false` antes | Primera `true` | Última `true` | Primera `false` después | Hueco máx. sin observar | Rango condicionado |
| --- | --- | --- | --- | --- | --- | --- |
| drone_01 | `samples/4`: 12:51:59.683–12:52:01.787 | `samples/6`: 12:52:05.899–12:52:10.612 | `samples/50`: 12:55:33.080–12:55:35.302 | `samples/51`: 12:55:37.302–12:55:39.803 | 7,27 s | **202,5–220,1 s** |
| drone_02 | `samples/57`: 12:56:28.772–12:56:32.496 | `samples/59`: 12:56:37.251–12:56:39.458 | `samples/99`: 12:59:38.155–12:59:41.918 | `samples/100`: 12:59:43.918–12:59:47.384 | 8,02 s | **178,7–198,6 s** |

- **Validez:** los rangos solo valen si se cumplen H1–H4. Como H1 no está acreditada, son **estimaciones condicionadas**, no cotas garantizadas, y la duración queda **desconocida** (`value_s: null`).
- **Patrón observado:** en cada vehículo hay una sola transición `false → true` y otra `true → false`, sin ningún `false` intermedio entre las lecturas `true`.
- **Formatos anteriores al 24/10:** `UNKNOWN`, porque no hay lecturas de estado.
