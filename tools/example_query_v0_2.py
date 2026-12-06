"""Example query over pilot revision 0.2 (standard library only; reads only pilot_v0_2/normalized).

    python tools/example_query_v0_2.py [pilot_v0_2]

1. Duration breakdown per vehicle run (host UTC): queued, preparation, execute node, run total; null = not
   supported by the original timestamps (the reason is printed).
2. For H2 drone_02: position reads with the ROS header stamp and the published orientation quaternion, side by side
   with the host UTC of the read. The two clocks are listed separately, never converted into each other.
"""
import json
import sys
from pathlib import Path

revision = Path(sys.argv[1] if len(sys.argv) > 1 else "pilot_v0_2")
fmt = lambda iv: "null" if iv["value_s"] is None else f"{iv['value_s']:.1f}"  # noqa: E731
print("execution    run      vehicle   queued_s  prep_s  execute_s  run_s   sequence_total_s")
reasons = set()
for line in (revision / "normalized" / "executions.jsonl").read_text().splitlines():
    eid = json.loads(line)["execution_id"]
    d = json.loads((revision / "normalized" / eid / "execution.json").read_text())["durations"]
    seq = d["sequence"]["admission_to_finish"] if d["sequence"] else None
    for v in d["vehicles"]:
        iv = v["intervals"]
        print(f"{eid[:12]} {v['run_id'][:8]} {v['vehicle_id']:9} {fmt(iv['queued_before_run']):>8} {fmt(iv['preparation']):>7} "
              f"{fmt(iv['execute_node']):>10} {fmt(iv['run_total']):>6}   {'n/a (single run)' if seq is None else fmt(seq)}")
        reasons |= {f"{k}: {x['missing_reason']}" for k, x in iv.items() if isinstance(x, dict) and x.get("value_s", 0) is None}
    if seq is not None and seq["value_s"] is None:
        reasons.add(f"sequence_total ({eid[:12]}): {seq['missing_reason']}")
print("\nnull because:")
for r in sorted(reasons):
    print("  -", r)

print("\nH2 drone_02: first 4 position reads (host UTC of the read | ROS header.stamp | quaternion x,y,z,w as published)")
samples = [json.loads(l) for l in (revision / "normalized" / "seq-6628bc51-e232-45f5-901e-f5fdeb05c6f4" / "samples.jsonl").read_text().splitlines()]
positions = sorted((s for s in samples if s["vehicle_id"] == "drone_02" and s["signal"] == "position"), key=lambda s: s["time"]["host_utc_start"])
for s in positions[:4]:
    st, q = s["ros_header"]["stamp"], s["orientation"]
    print(f"  {s['time']['host_utc_start'][11:23]} | {st['sec']}.{st['nanosec']:09d} | "
          f"{q['x']:.6f}, {q['y']:.6f}, {q['z']:.6f}, {q['w']:.6f}")
