# Cómo incorporar las siguientes misiones

## 1. Con los registros que ya existen (sin instrumentación nueva)

1. **Añadir la ejecución a `sources/pilot_sources.json`**, o a una selección nueva:
   - `execution_id`, `kind`, `family_id` y `vehicle_runs` (informe y misión de cada vehículo);
   - la lista de `files`, cada uno con su `pinned_by`.
2. **Usar solo entregas cerradas y selladas:** un `SHA256SUMS` o un manifiesto que contenga el sha256. El importador rechaza lo que no esté fijado.
3. **Importar a un directorio nuevo y validar:**
   - `python tools/import_pilot.py import --source-root … --out <nuevo>`;
   - después, `python tools/validate_pilot.py <nuevo>`.

**Candidatas identificadas:**

| Ejecución | Fuente sellada | Familia / grupo | Nota |
| --- | --- | --- | --- |
| `7162bce5` (drone_02/v2, PASSED, 18/10) | `simulation/ros2_gazebo/results/simulated_vehicle_v2_2026_10_18` (manifest.json) | `simulation_navigation_2026_10_18` | Misma misión (`simulation_navigation_drone02`) que `1b69dfc7`, en ERROR en `seq-c6eeb645`. **Debe ir al mismo grupo** |
| Ejecuciones SITL futuras (secuencias del coordinador) | El directorio de evidencia de cada una | Por misión o escenario | El formato desde el 24/10 ya incluye lecturas con hora y órdenes con parámetros |

**No incorporar como misiones:**
- `0844c190` y `d7717942`: BLOCKED antes de ejecutar.
- Las capturas pasivas `rover_*` de Codex: son diagnósticos, no movimiento.
- Las carpetas `gui_control_*`, `two_drones_progress_*` y `profile_two_drones_*`: no contienen informes del ejecutor y parecen diagnósticos de lifecycle, GUI o readiness. **Hay que revisarlas** antes de descartarlas del todo.
- Los paquetes `.plan` y las importaciones en QGC: son planes, no ejecuciones.

## 2. Instrumentación que falta

El detalle por señal (fuente, estado actual, carencia, entrada en el esquema, fase, frecuencia y volumen) está en [`TELEMETRY_HANDOFF.md`](TELEMETRY_HANDOFF.md). Ese documento sustituye a la tabla que había aquí; está preparado y no implementado.

## 3. Separación futura entre entrenamiento y evaluación

- **Cortar siempre por `split_group`.** Nunca por registro, ni por vehículo, ni por run dentro de una ejecución común.
- **Grupos actuales:**
  - `agri_demo_001` (`seq-6628bc51`);
  - `simulation_navigation_2026_10_18` (`seq-c6eeb645`, más el futuro `7162bce5`);
  - `prueba_hermes_001` (`run-d4519cab` FAILED y `run-f5f55084` PASSED: **la misma misión**, sha `2366d5a2…`, repetida);
  - `circuito_relativo_nuevo_001` (`run-4bb6a20e`).
- **Sesión SITL compartida:** las ejecuciones del mismo día (17/10 y 18/10) pueden haber compartido sesión. Esa sesión no está identificada en los informes; hasta que lo esté (§2), conviene agrupar también por fecha.
- **Volumen:** con 5 ejecuciones y 4 grupos, el piloto **no** basta para entrenar ni para medir mejoras de predicción. Sirve para fijar el formato y la procedencia.
