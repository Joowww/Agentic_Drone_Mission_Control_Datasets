"""Example query over the pilot (standard library only, reads only pilot/normalized).

    python tools/example_query.py [pilot]

1. One row per vehicle run: execution, split group, vehicle, outcome, duration, executor's maximum horizontal error
   and how many timestamped position reads support it.
2. For runs that have timestamped position reads: altitude (AMSL) over host UTC, without mixing it with ROS stamps.
"""
import json
import sys
from pathlib import Path

pilot = Path(sys.argv[1] if len(sys.argv) > 1 else "pilot")
fmt = lambda v, d=2: "null" if v is None else (f"{v:.{d}f}" if isinstance(v, float) else str(v))  # noqa: E731
print("execution     split_group                      vehicle   status  duration_s  exec_max_err_m  position_reads")
for line in (pilot / "normalized" / "executions.jsonl").read_text().splitlines():
    eid = json.loads(line)["execution_id"]
    execution = json.loads((pilot / "normalized" / eid / "execution.json").read_text())
    for v in execution["vehicles"]:
        m = v["metrics"]
        print(f"{eid[:12]:13} {execution['split_group']:32} {v['vehicle_id']:9} {v['outcome']['status']:7} "
              f"{fmt(m['execution_duration_s']['value'], 1):>10}  {fmt(m['executor_max_horizontal_error_m']['value']):>14}  "
              f"{v['coverage']['position_reads']:>14}")
print()
for line in (pilot / "normalized" / "executions.jsonl").read_text().splitlines():
    eid = json.loads(line)["execution_id"]
    rows = [json.loads(l) for l in (pilot / "normalized" / eid / "samples.jsonl").read_text().splitlines()]
    positions = [r for r in rows if r["signal"] == "position" and r["values"]]
    for vehicle in sorted({r["vehicle_id"] for r in positions}):
        series = sorted((r["time"]["host_utc_start"], r["values"]["altitude_amsl_m"]) for r in positions if r["vehicle_id"] == vehicle)
        print(f"{eid[:12]} {vehicle}: {len(series)} position reads, altitude AMSL from {min(a for _, a in series):.2f} to "
              f"{max(a for _, a in series):.2f} m between {series[0][0][11:19]} and {series[-1][0][11:19]} UTC (host clock)")
