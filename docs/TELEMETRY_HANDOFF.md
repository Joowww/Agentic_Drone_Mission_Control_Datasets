# Traspaso: qué registrar en las próximas misiones (preparado el 30/10/2026; no implementado)

**Destinatarios:** quien mantenga el ejecutor y el lifecycle del proyecto, es decir Codex, que lleva ejecutor, control y lifecycle.

**Alcance:** este documento no modifica ni instrumenta nada. Las propuestas reutilizan el registro actual (`tools/execution_diagnostics.py`, `tools/ros2_flight_control.py`, el informe del preflight y las operaciones de lifecycle). Cualquier cambio se coordina con Codex y se prueba con su propia autorización. No se diseña un sistema paralelo.

## 1. Qué registra hoy el proyecto (revisión offline)

| Mecanismo | Qué guarda | Límites medidos o leídos |
| --- | --- | --- |
| `OperationTrace` (`tools/execution_diagnostics.py`), dentro de `executor_result.operation_diagnostics` del informe, **desde el formato del 24/10** | Cada lectura u orden: operación, fase, endpoint, parámetros, `confirmed`, `effects`, `return_code` y `started/finished_at_utc`. En `transport.output`, el **texto completo** de la respuesta de `ros2`; en H2, 60 de 60 sin truncar | Retención: las 16 primeras operaciones más las 96 últimas. `omitted_operations` cuenta las perdidas. Reloj: `HOST_UTC_AND_MONOTONIC` |
| Lecturas (`tools/ros2_flight_control.py`) | `geopose/filtered`, `status` y `gps_global_origin/filtered` | Cada lectura es un `docker exec … ros2 topic echo --once`. En H2, cada llamada tardó una mediana de **2,9 s** (máx. 8,6 s) y la separación entre lecturas fue de **4,6 s** de mediana (máx. 13 s). El ejecutor espera 2,0 s entre sondeos (`POLL_INTERVAL_SECONDS`) |
| Eventos del ejecutor (`executor_result.events`) | Pasos y juicios: alcanzado, errores y posición final | **Sin hora** |
| Informe del run | `run_id`, misión y hash, vehículo, interfaz, transiciones (`snapshot` → `write_report`, con hora), análisis y resultado | — |
| Secuencia (`preflight_sequences/<id>/plan.json`, `operation.json`) | Hijos, orden, autorización declarada, `started_at`/`finished_at` de la secuencia | — |
| Lifecycle (`operation.json`) | Perfil, GUI, inicio y fin de la sesión SITL | No guarda la versión de ArduPilot, el ID de la imagen ni el commit del proyecto |
| Informes anteriores al 24/10 | Solo eventos sin hora y transiciones | Sin registro de operaciones: no se puede recuperar |

**Tópicos que AP_DDS publica,** según el árbol de ArduPilot registrado en `755258db` (`libraries/AP_DDS/AP_DDS_Topic_Table.h` y `AP_DDS_Client.cpp`). El periodo es el mínimo configurado en compilación; **la frecuencia efectiva en SITL no se ha medido**.

| Tópico | Periodo mínimo | Notas |
| --- | --- | --- |
| `geopose/filtered` | 33 ms | — |
| `pose/filtered` | 33 ms | — |
| `twist/filtered` | 33 ms | — |
| `status` | 100 ms | — |
| `battery` | 1000 ms | — |
| `gps_global_origin/filtered` | 1000 ms | — |
| `time` | 10 ms | — |
| `clock` | 10 ms | — |
| `navsat` | Por instancia GPS | — |
| `imu/experimental/data` | 5 ms | Solo si está activado lo experimental |

## 2. Señales: fuente, estado, carencia y entrada en el esquema

Para cada señal se indica si es **imprescindible para el primer conjunto de análisis** (I) o si **puede incorporarse después** (D).

| Señal | Fuente existente | ¿Se guarda hoy? | Qué falta | Entrada en el esquema actual | Fase |
| --- | --- | --- | --- | --- | --- |
| Identificadores de ejecución, misión y vehículo | Informe (`run_id`, `mission_identity`, `vehicle_selection`, `source_artifact`) y `plan.json` de la secuencia | Sí | Id de la **sesión SITL** (la operación lifecycle `start`) en cada informe. Sysid explícito (hoy solo implícito: v1 → 1) | `execution.json`: `execution_id`, `vehicles[]` y un campo nuevo `simulation_session` | I |
| Versiones y configuración | Log de lanzamiento (`ArduCopter V…`, parámetros por defecto, `use_sim_time`), imagen del contenedor, perfil del lifecycle | Solo el perfil. El log se conserva a veces (17/10) | Por sesión: la línea de versión de ArduPilot, el **ID de la imagen**, el commit del proyecto y los ficheros de parámetros, en la operación lifecycle `start` | `versions_and_config` (hoy, `ardupilot_version: null`) | I |
| Posición | `geopose/filtered` (lat/lon y altitud, `header.stamp`, `frame_id`) | Sí, desde el 24/10: los valores y el texto completo | Densidad. `header.stamp` está en el texto, pero el piloto 0.1 no lo extrae | `samples.jsonl`, `signal: position`. Añadir `ros_header_stamp` desde `transport.output` | I |
| Actitud | Cuaternión de `geopose/filtered` (convertido de NED a ENU, REP 103) | **Sí, en el texto** de `transport.output` desde el 24/10. El piloto 0.1 no lo extrae | Solo el cambio en el importador | `samples.jsonl`: `values.orientation_enu_quaternion`, con su `pointer` | I (sin coste de ejecución) |
| Velocidad | `twist/filtered`: velocidad lineal en ENU, convertida desde NED, aunque `frame_id` diga `base_link` | No | Leerla | `samples.jsonl`, `signal: velocity`, con su `frame` | D |
| Estado | `status`: armed, mode, flying, external_control, failsafe y `header.stamp` | Sí (valores y texto) | Nada para el primer conjunto | `samples.jsonl`, `signal: status` | I |
| Órdenes y respuestas | `OperationTrace`: parámetros, `confirmed`, `return_code` y respuesta del servicio en `transport.output` (p. ej. `ModeSwitch_Response(status=True, curr_mode=4)`) | Sí | El piloto 0.1 no extrae el texto de respuesta | `commands.jsonl`: añadir `response_text_pointer` | I |
| Batería y energía | `battery`: tensión, corriente (signo invertido según ROS), porcentaje y temperatura (NaN si falta) | No | Leerla **solo** como señal de SITL. Una batería simulada **no** permite afirmaciones de consumo sin un modelo validado | `samples.jsonl`, `signal: battery`, `data_domain: SIMULATION_SITL` y la nota `simulated_battery_model` | D |
| Tiempos y relojes | UTC y monotónico por operación; `header.stamp` en el texto; `time` y `clock` de AP_DDS | UTC y monotónico sí; `header.stamp` solo en el texto | **Correspondencia** entre el reloj ROS o de simulación y UTC: un par registrado al inicio de la sesión. Sin él, los relojes no se sincronizan | `time.*` y un campo nuevo `clock_correspondence` en `execution.json` | I para registrar el par; D para usarlo |
| Unidades y coordenadas | Grados WGS84; altitud absoluta de ArduPilot en el campo `GeoPose.altitude` (ROS lo define como altura elipsoidal; AP_DDS lo marca como suposición, `TODO`) | Implícito | Declararlo por sesión: `geopose` publica la altitud de ArduPilot y no se verifica la referencia elipsoidal | `units` y `frame` (corregido en el diccionario) | I |
| Pérdidas y cobertura | `omitted_operations`, lecturas `confirmed: false` | Sí | Para una serie periódica: recuento esperado frente a recibido por señal, y huecos | `vehicles[].coverage` | I |
| Resultado final | `status`, `analysis`, eventos y transiciones | Sí | Hora en cada evento | `vehicles[].outcome`; `events.jsonl` con `time.host_utc` | I |

## 3. Frecuencia y volumen (estimaciones; ninguna frecuencia está acreditada)

- **Mecanismo actual** (`docker exec` por lectura):
  - unas **0,2 lecturas/s por vehículo** en total, repartidas entre estado y posición, más o menos alternas;
  - unos **1,3 KB por operación** registrada (mediana en H2);
  - unos **130–140 KB por run** de unos 250 s.
  - Añadir lecturas de velocidad o batería con este mismo mecanismo **reduciría la densidad de la posición**, porque cada llamada cuesta unos 3 s. No se recomienda subir la frecuencia por esta vía.
- **Para el primer conjunto de análisis basta con el mecanismo actual,** más estas mejoras que no cuestan tiempo de ejecución:
  - extraer la actitud y `header.stamp` del texto ya guardado;
  - poner hora a los eventos;
  - registrar la sesión, las versiones y el par de relojes al arrancar.
- **Serie densa en una fase posterior:** solo con un suscriptor persistente, en lugar de un proceso por lectura.
  - El proyecto ya tiene un prototipo de observador pasivo `rclcpp` (`tools/rover_passive_rclcpp`, de Codex), pero limitado al rover y sin cableado operativo. Reutilizarlo o extenderlo es decisión de Codex.
  - **Orientativo:** 1 Hz de posición, actitud, velocidad y estado, más 1 Hz de batería, son unas 4 muestras/s por vehículo.
  - **Base del cálculo:** en H2, el texto ROS de cada mensaje mide unos 160 B (`status`) y 325 B (`geopose`), y cada línea normalizada del piloto mide unos 1,2 KB, porque lleva su procedencia completa.
  - **Original compacto:** unos **1–1,6 KB/s, es decir 0,25–0,4 MB por run** de 250 s.
  - **Forma normalizada actual:** unos **5 KB/s, es decir ~1,2 MB por run**. Puede reducirse si la procedencia común se declara una vez por archivo.
  - **A 5 Hz de posición y actitud:** unas 3–4 veces esas cifras.
  - **La frecuencia real alcanzable debe medirse** en un ensayo autorizado antes de fijarla. Los periodos de AP_DDS son solo cotas superiores configuradas.

## 4. Orden propuesto

| Fase | Qué | Quién | Impacto en ejecución |
| --- | --- | --- | --- |
| 0, **hecha (revisión 0.2)** | Actitud y `header.stamp` de `geopose`, avisos de la CLI y respuestas de las órdenes, extraídos de `transport.output`; duraciones separadas por tramo (`pilot_v0_2/`) | Claude, en el repositorio del dataset | Ninguno |
| 1 | Hora en cada evento; `simulation_session`; versiones, imagen y commit en lifecycle `start`; par de relojes al inicio | Codex (ejecutor y lifecycle) | Mínimo: una escritura por evento o por sesión |
| 2 | Serie periódica con un suscriptor persistente: posición, actitud, velocidad, estado y, en SITL, batería | Codex | Debe medirse en un ensayo |

Ninguna fase autoriza simulaciones, movimiento ni cambios en el entorno operativo. Se respetan las autorizaciones y compuertas existentes.
