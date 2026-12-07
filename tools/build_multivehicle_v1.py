"""Build ``multivehicle_v1/``: every multi-vehicle ArduPilot SITL execution, linked to its mission and outcome.

    python3 tools/build_multivehicle_v1.py OUT_DIR RUNS_DIR [RUNS_DIR ...] --annotations ANNOTATIONS.json [...]

Sources are read-only run directories written by the coordinator of Agentic_Drone_Mission_Control
(``<mission_id>__<execution_id>/run.json`` + ``<vehicle>.trace.jsonl``). Nothing is recalculated that the run already
reports: per-vehicle metrics are copied from ``run.json``; the telemetry CSV is the trace as recorded (MAVLink
GLOBAL_POSITION_INT + HEARTBEAT, ~5 Hz). Every source file is listed with its SHA-256 in ``manifest.json``.
A run directory without ``run.json`` is listed as excluded with the reason, never silently dropped.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

SCHEMA = "tfg.multivehicle-sitl-dataset/1.0"
TELEMETRY_FIELDS = ["t", "lat", "lon", "alt", "speed", "mode", "armed", "x", "y"]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def first(decisions, kind):
    return next((d["at"] for d in decisions if d.get("decision") == kind), None)


def build(out: Path, run_roots: list[Path], annotation_files: list[Path]) -> dict:
    annotations = {}
    for f in annotation_files:
        annotations.update(json.loads(f.read_text()).get("runs") or {})
    out.mkdir(parents=True, exist_ok=True)
    (out / "telemetry").mkdir(exist_ok=True)
    executions, vehicles, sources, excluded, seen = [], [], [], [], set()
    for root in run_roots:
        for d in sorted(p for p in root.iterdir() if p.is_dir() and "__EXE-" in p.name):
            mission_id, execution_id = d.name.split("__")
            if execution_id in seen:
                excluded.append({"execution_id": execution_id, "source": d.name, "reason": "DUPLICATE_OF_EARLIER_SOURCE"})
                continue
            if not (d / "run.json").is_file():
                excluded.append({"execution_id": execution_id, "source": d.name,
                                 "reason": "NO_RUN_JSON: the coordinator did not close the run (no outcome recorded)"})
                continue
            seen.add(execution_id)
            run = json.loads((d / "run.json").read_text())
            sources.append({"path": f"{d.name}/run.json", "sha256": sha(d / "run.json")})
            dec = run.get("decisions") or []
            ann = annotations.get(execution_id) or {}
            executions.append({
                "execution_id": execution_id, "mission_id": mission_id, "split_group": mission_id,
                "data_kind": run.get("data_kind"), "backend": run.get("execution_backend"),
                "approval_mode": next((x.get("approval_mode") for x in dec if x.get("decision") == "RUN_START"), None),
                "started_utc": first(dec, "RUN_START") or (dec[0]["at"] if dec else None),
                "ended_utc": first(dec, "RUN_END") or (dec[-1]["at"] if dec else None),
                "time_source": "RUN_START/RUN_END" if first(dec, "RUN_START") else "FIRST/LAST_DECISION (older runs: no RUN_START)",
                "global_status": run.get("global"), "n_vehicles": len(run.get("vehicles") or {}),
                "vehicles_completed": sum(1 for v in (run.get("vehicles") or {}).values() if v.get("status") == "COMPLETED"),
                "fault_injection": json.dumps(run.get("fault_injection") or {}, sort_keys=True),
                "commands_delivered": run.get("commands_delivered"),
                "commands_refused": len(run.get("commands_refused") or []),
                "root_failure_vehicles": ",".join(run.get("root_failure_vehicles") or []),
                "annotation_validity": ann.get("validity"), "annotation_note": ann.get("note"),
                "event_chain_head": (run.get("event_integrity") or {}).get("head")})
            for vid, v in sorted((run.get("vehicles") or {}).items()):
                res, b = v.get("result") or {}, v.get("binding") or {}
                steps = res.get("steps") or []
                wps = [s for s in steps if s.get("kind") == "WAYPOINT"]
                limits = [s["speed_limit_mps"] for s in steps if s.get("speed_limit_mps") is not None]
                trace = d / f"{vid}.trace.jsonl"
                n = 0
                if trace.is_file():
                    sources.append({"path": f"{d.name}/{trace.name}", "sha256": sha(trace)})
                    tdir = out / "telemetry" / execution_id
                    tdir.mkdir(exist_ok=True)
                    with (tdir / f"{vid}.csv").open("w", newline="") as fh:
                        w = csv.DictWriter(fh, TELEMETRY_FIELDS, extrasaction="ignore")
                        w.writeheader()
                        for line in trace.read_text().splitlines():
                            if line.strip():
                                w.writerow(json.loads(line))
                                n += 1
                vehicles.append({
                    "execution_id": execution_id, "vehicle_id": vid, "vehicle_class": b.get("vehicle_class"),
                    "sysid": b.get("sysid"), "status": v.get("status"), "failure": res.get("failure"),
                    "plan_sha256": v.get("plan_sha256"), "path_m": res.get("path_m"), "duration_s": res.get("duration_s"),
                    "wall_duration_s": v.get("wall_duration_s"), "max_alt_m": res.get("max_alt_m"),
                    "max_speed_mps": res.get("max_speed_mps"), "speed_limit_mps": max(limits) if limits else None,
                    "speed_compliance": res.get("speed_compliance"),
                    "waypoints_planned": len(wps), "waypoints_reached": sum(1 for s in wps if s.get("reached")),
                    "max_waypoint_error_m": max((s["closest_m"] for s in wps if s.get("closest_m") is not None), default=None),
                    "final_mode": res.get("final_mode"), "final_armed": res.get("final_armed"),
                    "telemetry_rows": n, "telemetry_file": f"telemetry/{execution_id}/{vid}.csv" if n else None})
    for name, rows in (("executions.csv", executions), ("vehicle_runs.csv", vehicles)):
        with (out / name).open("w", newline="") as fh:
            w = csv.DictWriter(fh, list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    manifest = {"schema": SCHEMA, "executions": len(executions), "vehicle_runs": len(vehicles),
                "telemetry_rows": sum(v["telemetry_rows"] for v in vehicles), "excluded": excluded,
                "annotation_sources": [{"path": f.name, "sha256": sha(f)} for f in annotation_files],
                "sources": sources,
                "outputs": {str(p.relative_to(out)): sha(p) for p in sorted(out.rglob("*")) if p.is_file()
                            and p.name != "manifest.json"},
                "data_kind_note": "REAL_SITL = real ArduPilot autopilots in software-in-the-loop simulation; no "
                                  "physical vehicle. Split by split_group (mission), never by vehicle or run."}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    return manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--annotations", nargs="*", type=Path, default=[])
    a = ap.parse_args(argv)
    m = build(a.out, a.runs, a.annotations)
    print(json.dumps({k: m[k] for k in ("schema", "executions", "vehicle_runs", "telemetry_rows")} |
                     {"excluded": len(m["excluded"])}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
