# Diccionario — `tfg.multivehicle-sitl-dataset/1.0` (`multivehicle_v1/`)

Ejecuciones multivehículo (2 ArduCopter + 1 ArduRover) sobre **ArduPilot SITL** con la física nativa de ArduPilot,
en un contenedor sin red. Son autopilotos reales en simulación: **ningún dato procede de un vehículo físico**.
Construido por `tools/build_multivehicle_v1.py` a partir de los directorios de ejecución del coordinador
(solo lectura), con el SHA-256 de cada fuente en `manifest.json`.

Contenido a 7/12/2026: 21 ejecuciones, 63 ejecuciones de vehículo y 14 445 filas de telemetría, en 3 misiones
(grupos de separación). Se excluye una ejecución, `EXE-b92190fd22b7`, porque no tiene `run.json`: el coordinador
no la cerró.

## `executions.csv` (una fila por ejecución)

| Campo | Significado |
|---|---|
| `execution_id` | Identificador elegido por el operador antes de aprobar (`EXE-<12 hex>`) |
| `mission_id`, `split_group` | Misión ejecutada. **Separar entrenamiento y evaluación por `split_group`**, nunca por vehículo ni por ejecución: las ejecuciones de una misión comparten planes |
| `data_kind`, `backend` | `REAL_SITL`, `ARDUPILOT_SITL_NATIVE_ISOLATED` |
| `approval_mode` | `OPERATIONAL` cuando el operador aprobó cada vehículo |
| `started_utc`, `ended_utc`, `time_source` | Decisiones `RUN_START` y `RUN_END` del coordinador (UTC del anfitrión). Las ejecuciones anteriores al 28/11 no tienen esas decisiones: se usan la primera y la última decisión registradas, y `time_source` lo indica |
| `global_status` | `COMPLETED`, `FAILED` o `INCOMPLETE`, tal como lo registró el coordinador |
| `n_vehicles`, `vehicles_completed` | Vehículos de la ejecución y cuántos terminaron `COMPLETED` |
| `fault_injection` | Fallo inyectado a propósito (JSON; `{}` si no hay ninguno) |
| `commands_delivered`, `commands_refused` | Órdenes MAVLink entregadas y rechazadas por el adaptador |
| `root_failure_vehicles` | Vehículo(s) donde empezó el fallo |
| `annotation_validity`, `annotation_note` | Revisión posterior (`ANNOTATIONS.json`): `VALID`, `VALID_FAILURE`, `VALID_REFUSAL`, `INVALID`, `INVALID_SPEED`, `ADAPTER_BUG`, `EXPERIMENT`, `SUPERSEDED`; vacío = sin revisión. `run.json` no se edita nunca |
| `event_chain_head` | Hash de la cadena de eventos de la ejecución |

## `vehicle_runs.csv` (una fila por vehículo y ejecución)

Las métricas se copian de `run.json`, calculadas por el adaptador MAVLink. No se recalculan.

| Campo | Significado |
|---|---|
| `vehicle_class`, `sysid` | `ArduCopter` o `ArduRover`; MAVLink SYSID |
| `status`, `failure` | Estado final y motivo del fallo |
| `plan_sha256` | Hash del `.plan` aprobado y ejecutado |
| `path_m`, `duration_s` | Distancia recorrida y tiempo en misión (reloj del autopiloto) |
| `wall_duration_s` | Duración en el reloj del anfitrión, incluidas las esperas |
| `max_alt_m`, `max_speed_mps` | Altura relativa máxima y velocidad máxima observadas |
| `speed_limit_mps`, `speed_compliance` | Límite del plan y comprobación del adaptador |
| `waypoints_planned`, `waypoints_reached`, `max_waypoint_error_m` | Puntos de paso del plan, alcanzados (dentro de la tolerancia) y mayor distancia mínima a un punto |
| `final_mode`, `final_armed` | Modo y armado al terminar (custom mode de ArduPilot) |
| `telemetry_rows`, `telemetry_file` | Filas del CSV de telemetría |

## `telemetry/<execution_id>/<vehicle_id>.csv`

Traza tal como se grabó (MAVLink `GLOBAL_POSITION_INT` + `HEARTBEAT`, unos 5 Hz).

| Campo | Unidad |
|---|---|
| `t` | s desde el inicio del registro de la ejecución, reloj común a sus vehículos |
| `lat`, `lon` | grados WGS84 del mundo SITL (CMAC, Canberra) |
| `alt` | m relativos al home |
| `speed` | m/s, módulo horizontal |
| `mode`, `armed` | custom mode de ArduPilot, armado |
| `x`, `y` | m este y norte respecto al origen de la misión |

## Límites

- Todo es simulación. Las posiciones no tienen ruido de GPS real ni viento salvo el que modele SITL.
- Hay 3 misiones y 13 de las ejecuciones son de la misma, así que no es representativo de misiones variadas.
- Las ejecuciones fallidas son sobre todo fallos del adaptador o de configuración durante el desarrollo (véanse
  las anotaciones), no fallos del vuelo.
