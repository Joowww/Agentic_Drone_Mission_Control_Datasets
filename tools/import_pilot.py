"""Offline, reproducible import of the mission-telemetry pilot (standard library only).

    python tools/import_pilot.py import --source-root PATH/TO/Agentic_Drone_Mission_Control --out pilot
    python tools/import_pilot.py normalize --pilot pilot --out OTHER_DIR     (rebuild from pilot/raw only)

`import` verifies every selected source file (sources/pilot_sources.json) against its expected sha256 and against
the sealed manifest that pins it, copies it byte for byte to <out>/raw/, then runs `normalize`. `normalize` reads
ONLY <pilot>/raw and <pilot>/provenance/pilot_sources.json, so the dataset never depends on the source repository
or on personal paths. Output is deterministic: same input, same bytes. Existing output directories are refused.

Nothing is inferred to fill gaps: absent values are null and listed with a reason; distinct clocks are kept apart.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import sys
from pathlib import Path

DATASET_SCHEMA = "tfg.mission-telemetry-dataset/0.1"
RESULTS_PREFIX = "simulation/ros2_gazebo/results/"
SELECTION = Path(__file__).resolve().parents[1] / "sources" / "pilot_sources.json"
METERS_PER_DEGREE_LATITUDE = 111_320.0  # same local linear model as the project's tools/simulation_mission_mapper.py
DOMAIN = "SIMULATION_SITL"
CLOCKS = {
    "host_utc": "UTC wall clock of the host that ran the executor (report clock HOST_UTC_AND_MONOTONIC); "
                "start/end of the read or command call, not the instant the autopilot produced the value",
    "elapsed_wall_seconds": "duration of one call measured by the executor host (monotonic per the report clock label)",
    "ros_header_stamp": "header.stamp of the ROS message as printed by `ros2 topic echo`; the SITL launch uses "
                        "use_sim_time where recorded; NOT synchronized with host_utc (no accredited correspondence)",
}
UNITS = {"latitude": "deg (WGS84 as reported by ArduPilot SITL)", "longitude": "deg (WGS84 as reported by ArduPilot SITL)",
         "altitude_amsl_m": "m above mean sea level as reported by the simulated autopilot (simulation datum)",
         "altitude_m": "m relative to the mission home / effective home (MissionDefinition)",
         "horizontal_error_m": "m, computed by the executor", "altitude_error_m": "m, computed by the executor"}
ABSENT_SIGNALS = {
    "velocity": "not recorded by the executor (no speed was commanded or measured)",
    "attitude": "not recorded",
    "battery": "not recorded; a simulated battery would also need a validated model before any energy claim",
    "continuous_trajectory": "the executor stored sparse reads made while waiting for each step, not a continuous log",
    "ardupilot_version": "not stored in these execution records; project docs accredit V4.8.0-dev (755258db) only "
                         "for sessions of 20-26/10/2026",
    "physical_vehicle": "none: every run is ArduPilot SITL in Gazebo",
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def pointer(*parts) -> str:
    return "/" + "/".join(str(p).replace("~", "~0").replace("/", "~1") for p in parts)


def raw_rel(original: str, execution_id: str) -> str:
    if not original.startswith(RESULTS_PREFIX):
        raise ValueError(f"unexpected source location: {original}")
    return f"raw/{execution_id}/{original[len(RESULTS_PREFIX):]}"


# ------------------------------------------------------------------ import ---------------------------------------
def import_pilot(source_root: Path, out: Path) -> None:
    if out.exists():
        raise SystemExit(f"refused: {out} exists (nothing is overwritten)")
    selection = json.loads(SELECTION.read_text(encoding="utf-8"))
    staging = out.with_name(out.name + ".partial")
    if staging.exists():
        raise SystemExit(f"refused: {staging} exists")
    try:
        for execution in selection["executions"]:
            for item in execution["files"]:
                data = (source_root / item["path"]).read_bytes()
                if sha256(data) != item["sha256"]:
                    raise SystemExit(f"refused: {item['path']} does not match its selected sha256")
                pin = (source_root / item["pinned_by"]).read_bytes()
                if item["sha256"].encode() not in pin:
                    raise SystemExit(f"refused: {item['path']} is not pinned by {item['pinned_by']}")
                if item.get("pin_chain") and sha256(pin).encode() not in (source_root / item["pin_chain"]).read_bytes():
                    raise SystemExit(f"refused: {item['pinned_by']} is not pinned by {item['pin_chain']}")
                target = staging / raw_rel(item["path"], execution["execution_id"])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
        (staging / "provenance").mkdir(parents=True)
        shutil.copyfile(SELECTION, staging / "provenance" / "pilot_sources.json")
        normalize(staging, staging)
        staging.rename(out)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


# ------------------------------------------------------------------ normalize ------------------------------------
def _src(raw_path: str, ptr: str, original: str, digest: str) -> dict:
    return {"raw_path": raw_path, "pointer": ptr, "original_path": original, "original_sha256": digest}


def _header_stamp(text: str | None):
    match = re.search(r"stamp:\s*\n\s*sec:\s*(-?\d+)\s*\n\s*nanosec:\s*(\d+)", text or "")
    return {"sec": int(match.group(1)), "nanosec": int(match.group(2))} if match else None


def _utc_seconds(stamp: str | None):
    from datetime import datetime
    return None if not stamp else datetime.fromisoformat(stamp).timestamp()


def _horizontal_m(a: dict, b: dict) -> float:
    north = (b["latitude"] - a["latitude"]) * METERS_PER_DEGREE_LATITUDE
    east = (b["longitude"] - a["longitude"]) * METERS_PER_DEGREE_LATITUDE * math.cos(math.radians(a["latitude"]))
    return math.hypot(north, east)


EVENT_MEASURED = ("final_position", "altitude_amsl_m", "landed", "armed", "flying")
EVENT_COMPUTED = ("horizontal_error_m", "altitude_error_m")
EVENT_COMMANDED = ("altitude_m", "target_altitude_m")
EVENT_JUDGMENT = ("success", "reached")


def _vehicle_run(run: dict, files: dict, execution_id: str, base: dict) -> tuple[dict, dict]:
    report_raw, mission_raw = files[run["report"]], files[run["mission"]]
    report = json.loads(report_raw["bytes"])
    mission_bytes = mission_raw["bytes"]
    mission = json.loads(mission_bytes)
    er = report.get("executor_result") if isinstance(report.get("executor_result"), dict) else {}
    od = er.get("operation_diagnostics") if isinstance(er.get("operation_diagnostics"), dict) else {}
    run_id = report.get("run_id")
    vehicle_id = (report.get("mission_identity") or {}).get("vehicle_id") or (mission.get("vehicle") or {}).get("vehicle_id")
    interface = ((report.get("vehicle_selection") or {}).get("simulated_vehicle") or er.get("vehicle"))
    common = {**base, "run_id": run_id, "vehicle_id": vehicle_id}
    rsrc = lambda ptr: _src(report_raw["raw_path"], ptr, run["report"], report_raw["sha256"])  # noqa: E731
    msrc = lambda ptr: _src(mission_raw["raw_path"], ptr, run["mission"], mission_raw["sha256"])  # noqa: E731
    out = {"samples": [], "commands": [], "events": [], "planned": []}

    for part in ("initial", "recent"):
        for i, op in enumerate(od.get(part) or []):
            ptr = pointer("executor_result", "operation_diagnostics", part, i)
            time = {"host_utc_start": op.get("started_at_utc"), "host_utc_end": op.get("finished_at_utc"),
                    "elapsed_wall_seconds": op.get("elapsed_wall_seconds")}
            if op.get("effects") == "READ_ONLY":
                obs = op.get("observation")
                signal = {"read_position": "position", "read_status": "status", "read_origin": "ekf_global_origin"}.get(
                    op.get("operation"), op.get("operation"))
                values = None if not isinstance(obs, dict) else {k: v for k, v in obs.items() if k != "raw_output"}
                stamp = _header_stamp(obs.get("raw_output")) if isinstance(obs, dict) else None
                out["samples"].append({**common, "data_class": "MEASURED_OBSERVATION", "signal": signal,
                                       "endpoint": op.get("endpoint"), "confirmed": op.get("confirmed"),
                                       "values": values, "values_missing_reason": None if values is not None else
                                       "the read returned no observation",
                                       "time": {**time, "ros_header_stamp": stamp,
                                                "ros_header_stamp_source": None if stamp is None else
                                                f"{ptr}/observation/raw_output (parsed text)"},
                                       "frame": "WGS84 lat/lon; altitude AMSL (simulation datum)"
                                       if signal in ("position", "ekf_global_origin") else None,
                                       "source": rsrc(ptr)})
            else:
                out["commands"].append({**common, "data_class": "COMMAND_SENT", "operation": op.get("operation"),
                                        "stage": op.get("stage"), "endpoint": op.get("endpoint"),
                                        "parameters": op.get("parameters"), "attempted": op.get("attempted"),
                                        "confirmed": op.get("confirmed"), "effects": op.get("effects"),
                                        "return_code": op.get("return_code"), "time": time, "source": rsrc(ptr)})
    for i, event in enumerate(er.get("events") or []):
        pick = lambda keys: {k: event[k] for k in keys if k in event} or None  # noqa: E731
        out["events"].append({**common, "data_class": "EXECUTOR_EVENT", "index": i, "event": event.get("event"),
                              "waypoint_id": event.get("waypoint_id"), "judgment": pick(EVENT_JUDGMENT),
                              "measured_by_executor": pick(EVENT_MEASURED), "computed_by_executor": pick(EVENT_COMPUTED),
                              "commanded_or_target": pick(EVENT_COMMANDED), "time": None,
                              "time_missing_reason": "executor events carry no timestamp",
                              "source": rsrc(pointer("executor_result", "events", i))})
    route = mission.get("route") or {}
    if route.get("home"):
        out["planned"].append({**common, "data_class": "PLANNED_TARGET", "target_id": "HOME", "order": 0,
                               **{k: route["home"].get(k) for k in ("latitude", "longitude", "altitude_m")},
                               "altitude_reference": "mission home altitude field (MissionDefinition)",
                               "frame": "WGS84 lat/lon as declared in the mission (before the executor maps the "
                                        "offsets onto the simulated launch position)",
                               "source": msrc(pointer("route", "home"))})
    for i, w in enumerate(route.get("waypoints") or []):
        out["planned"].append({**common, "data_class": "PLANNED_TARGET", "target_id": w.get("waypoint_id"), "order": i + 1,
                               **{k: w.get(k) for k in ("latitude", "longitude", "altitude_m")},
                               "speed_kmh": w.get("speed_kmh"), "action": w.get("action"),
                               "altitude_reference": "relative to the effective home (MissionDefinition)",
                               "frame": "WGS84 lat/lon as declared in the mission (before the executor maps the "
                                        "offsets onto the simulated launch position)",
                               "source": msrc(pointer("route", "waypoints", i))})

    positions = sorted((s for s in out["samples"] if s["signal"] == "position" and s["values"]),
                       key=lambda s: s["time"]["host_utc_start"])
    times = [_utc_seconds(s["time"]["host_utc_start"]) for s in positions]
    path = sum(_horizontal_m(a["values"], b["values"]) for a, b in zip(positions, positions[1:])) if len(positions) > 1 else None
    alts = [s["values"]["altitude_amsl_m"] for s in positions if s["values"].get("altitude_amsl_m") is not None]
    started, finished = report.get("execution_started_at"), report.get("execution_finished_at")
    reached = [e for e in out["events"] if (e["computed_by_executor"] or {}).get("horizontal_error_m") is not None]
    metrics = {
        "execution_duration_s": {"value": None if not (started and finished) else round(_utc_seconds(finished) - _utc_seconds(started), 6),
                                 "method": "execution_finished_at - execution_started_at of the report (host_utc)",
                                 "missing_reason": None if started and finished else "a timestamp is absent"},
        "sampled_horizontal_path_m": {"value": None if path is None else round(path, 3),
                                      "method": "sum of straight distances between consecutive position reads ordered by "
                                                "host_utc_start; local linear model 111320 m/deg with cos(latitude); "
                                                "sparse reads: a lower bound of the flown path, not a trajectory",
                                      "coverage": {"position_reads": len(positions),
                                                   "span_s": None if len(times) < 2 else round(times[-1] - times[0], 3),
                                                   "max_gap_s": None if len(times) < 2 else round(max(b - a for a, b in zip(times, times[1:])), 3)},
                                      "missing_reason": None if path is not None else "fewer than two timestamped position reads"},
        "sampled_altitude_amsl_range_m": {"value": None if not alts else [min(alts), max(alts)],
                                          "method": "min/max of altitude_amsl_m over the position reads",
                                          "missing_reason": None if alts else "no timestamped position reads"},
        "executor_max_horizontal_error_m": {"value": None if not reached else max(e["computed_by_executor"]["horizontal_error_m"] for e in reached),
                                            "method": "maximum of horizontal_error_m computed by the executor over its *_REACHED events "
                                                      "(copied, not recomputed); executor tolerance applies",
                                            "missing_reason": None if reached else "no reached events with an error value"},
    }
    analysis = report.get("analysis") if isinstance(report.get("analysis"), dict) else {}
    vehicle = {
        "run_id": run_id, "vehicle_id": vehicle_id, "simulated_interface": interface,
        "physical_vehicle": False, "mission_id": (report.get("mission_identity") or {}).get("mission_id") or mission.get("mission_id"),
        "mission_sha256_in_report": report.get("mission_sha256"), "mission_file_sha256": sha256(mission_bytes),
        "mission_file_matches_report": report.get("mission_sha256") == sha256(mission_bytes),
        "plan_artifact": report.get("source_artifact"),
        "outcome": {"status": report.get("status"), "stage": report.get("stage"), "reasons": report.get("reasons"),
                    "executor_status": er.get("status"), "executor_error": er.get("error"),
                    "waypoints_completed": er.get("waypoints_completed"), "analysis_passed": analysis.get("passed"),
                    "analysis_checks": analysis.get("checks"), "tolerances": analysis.get("tolerances")},
        "timing_host_utc": {k: report.get(k) for k in ("started_at", "execution_started_at", "execution_finished_at", "finished_at")},
        "positions_recorded_by_executor": {k: er.get(k) for k in ("simulation_origin", "launch_position", "final_position")},
        "coverage": {"position_reads": sum(s["signal"] == "position" for s in out["samples"]),
                     "status_reads": sum(s["signal"] == "status" for s in out["samples"]),
                     "other_reads": sum(s["signal"] not in ("position", "status") for s in out["samples"]),
                     "commands_with_parameters": len(out["commands"]), "executor_events": len(out["events"]),
                     "planned_targets": len(out["planned"]),
                     "operation_log": {"present": bool(od), "total_operations": od.get("total_operations"),
                                       "omitted_operations": od.get("omitted_operations"), "clock": od.get("clock")}},
        "metrics": metrics,
        "sources": {"report": rsrc(""), "mission": msrc("")},
    }
    return vehicle, out


def _launch_config(raw: dict, original: str) -> dict:
    lines = raw["bytes"].decode("utf-8", errors="replace").splitlines()
    wanted = ("use_sim_time", "synthetic_clock", "speedup", "sysid", "command", "model", "defaults", "namespace")
    found = {}
    for n, line in enumerate(lines[:200], start=1):
        m = re.match(r"^([a-z_]+):\s+(.*)$", line)
        if m and m.group(1) in wanted and m.group(1) not in found:
            found[m.group(1)] = {"value": m.group(2).strip(), "source": _src(raw["raw_path"], f"line:{n}", original, raw["sha256"])}
    return {"association": "conserved as failed_wp3_simulation.log next to failed_wp3_report.json (same run) in "
                           "virtual_preflight_2026_10_17; the log carries no run_id, so the link is by that evidence, "
                           "not by an internal identifier", "fields": found}


def normalize(pilot: Path, out: Path) -> None:
    selection = json.loads((pilot / "provenance" / "pilot_sources.json").read_text(encoding="utf-8"))
    norm = out / "normalized"
    if norm.exists() or (out / "reports").exists():
        raise SystemExit(f"refused: {out} already holds normalized output")
    inventory, index, signals = [], [], []
    for execution in selection["executions"]:
        eid = execution["execution_id"]
        files = {}
        for item in execution["files"]:
            rel = raw_rel(item["path"], eid)
            data = (pilot / rel).read_bytes()
            if sha256(data) != item["sha256"]:
                raise SystemExit(f"refused: {rel} differs from the selected sha256")
            files[item["path"]] = {"raw_path": rel, "sha256": item["sha256"], "bytes": data}
            inventory.append({"execution_id": eid, "raw_path": rel, "original_path": item["path"], "role": item["role"],
                              "bytes": len(data), "sha256": item["sha256"], "pinned_by": item["pinned_by"],
                              "pin_chain": item.get("pin_chain"),
                              "pin_check": "sha256 present in the pinning manifest at import time"})
        base = {"execution_id": eid, "data_domain": DOMAIN}
        vehicles, records = [], {"samples": [], "commands": [], "events": [], "planned": []}
        for run in execution["vehicle_runs"]:
            vehicle, out_records = _vehicle_run(run, files, eid, base)
            vehicles.append(vehicle)
            for key in records:
                records[key].extend(out_records[key])
        config = {"ardupilot_version": None, "ardupilot_version_missing_reason": ABSENT_SIGNALS["ardupilot_version"]}
        profiles = set()
        for path in execution.get("lifecycle_ops") or []:
            op = json.loads(files[path]["bytes"])
            profiles.add(op.get("profile"))
            config.setdefault("lifecycle_operations", []).append(
                {"action": op.get("action"), "profile": op.get("profile"), "gui": op.get("gui"), "state": op.get("state"),
                 "started_at": op.get("started_at"), "finished_at": op.get("finished_at"),
                 "source": _src(files[path]["raw_path"], "", path, files[path]["sha256"])})
        for run in execution["vehicle_runs"]:
            readiness = (json.loads(files[run["report"]]["bytes"]).get("readiness") or {})
            if readiness.get("profile"):
                profiles.add(readiness["profile"])
        config["simulation_profile"] = sorted(p for p in profiles if p) or None
        if execution.get("launch_log"):
            config["sitl_launch_log"] = _launch_config(files[execution["launch_log"]], execution["launch_log"])
        plan = None
        if execution.get("sequence_plan"):
            p = execution["sequence_plan"]
            doc = json.loads(files[p]["bytes"])
            auth = doc.get("authorization") or {}
            plan = {"sequence_id": doc.get("sequence_id"), "request_key": doc.get("request_key"),
                    "authorization_source": auth.get("source"), "authorization_scope": auth.get("scope"),
                    "children": [{"index": c.get("index"), "run_id": c.get("run_id")} for c in doc.get("children") or []],
                    "source": _src(files[p]["raw_path"], "", p, files[p]["sha256"])}
        record = {
            "schema": DATASET_SCHEMA, "execution_id": eid, "execution_kind": execution["kind"],
            "data_domain": DOMAIN, "physical_vehicle": False, "synthetic_test_double": False,
            "family_id": execution["family_id"], "split_group": execution["family_id"],
            "vehicles": vehicles,
            "request_and_plan": {"sequence_plan": plan,
                                 "originating_request": None,
                                 "originating_request_missing_reason": "the planning conversation/prompt is not copied into "
                                 "the dataset; each vehicle keeps its plan_artifact link (finalization/draft ids and hashes)"},
            "versions_and_config": config, "clocks": CLOCKS, "units": UNITS, "absent_signals": ABSENT_SIGNALS,
        }
        target = norm / eid
        target.mkdir(parents=True)
        (target / "execution.json").write_text(json.dumps(record, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
        for key, rows in records.items():
            for n, row in enumerate(rows):
                row["record_id"] = f"{eid}/{key}/{n}"
            (target / f"{key}.jsonl").write_text("".join(dump(r) + "\n" for r in rows), encoding="utf-8")
        index.append({"execution_id": eid, "execution_kind": execution["kind"], "family_id": execution["family_id"],
                      "data_domain": DOMAIN, "vehicles": [{"run_id": v["run_id"], "vehicle_id": v["vehicle_id"],
                                                           "status": v["outcome"]["status"]} for v in vehicles]})
        for v in vehicles:
            c = v["coverage"]
            signals.append({"execution_id": eid, "run_id": v["run_id"], "vehicle_id": v["vehicle_id"], "status": v["outcome"]["status"],
                            "available": {"timestamped_position_reads": c["position_reads"], "timestamped_status_reads": c["status_reads"],
                                          "other_reads": c["other_reads"], "commands_with_parameters": c["commands_with_parameters"],
                                          "executor_events_untimed": c["executor_events"], "planned_targets": c["planned_targets"],
                                          "execution_start_end_host_utc": v["metrics"]["execution_duration_s"]["value"] is not None},
                            "absent": sorted(ABSENT_SIGNALS) + ([] if c["operation_log"]["present"] else
                                                                ["timestamped_reads_and_command_parameters (no operation log in this report format)"])})
    (out / "provenance").mkdir(exist_ok=True)
    (out / "provenance" / "inventory.json").write_text(json.dumps(inventory, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (norm / "executions.jsonl").write_text("".join(dump(r) + "\n" for r in index), encoding="utf-8")
    reports = out / "reports"
    reports.mkdir()
    (reports / "signals.json").write_text(json.dumps(signals, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    lines = ["# Señales disponibles y ausentes por ejecución (generado por tools/import_pilot.py)", "",
             "| Ejecución | Run | Vehículo | Estado | Lecturas de posición | Lecturas de estado | Órdenes con parámetros | Eventos (sin hora) | Objetivos planificados |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for s in signals:
        a = s["available"]
        lines.append(f"| {s['execution_id'][:12]} | {s['run_id'][:8]} | {s['vehicle_id']} | {s['status']} | {a['timestamped_position_reads']} | "
                     f"{a['timestamped_status_reads']} | {a['commands_with_parameters']} | {a['executor_events_untimed']} | {a['planned_targets']} |")
    lines += ["", "Ausentes en todas: " + ", ".join(sorted(ABSENT_SIGNALS)) + ".",
              "Sin registro de operaciones (formato de informe anterior al 24/10): sin lecturas con hora ni parámetros de órdenes; solo eventos sin hora."]
    (reports / "signals.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    sums = sorted(p for p in out.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
    (out / "SHA256SUMS").write_text("".join(f"{sha256(p.read_bytes())}  {p.relative_to(out).as_posix()}\n" for p in sums), encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    imp = sub.add_parser("import")
    imp.add_argument("--source-root", type=Path, required=True)
    imp.add_argument("--out", type=Path, required=True)
    nor = sub.add_parser("normalize")
    nor.add_argument("--pilot", type=Path, required=True)
    nor.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "import":
        import_pilot(args.source_root.resolve(), args.out)
    else:
        if args.out.exists():
            raise SystemExit(f"refused: {args.out} exists")
        args.out.mkdir(parents=True)
        (args.out / "provenance").mkdir()
        shutil.copyfile(args.pilot / "provenance" / "pilot_sources.json", args.out / "provenance" / "pilot_sources.json")
        normalize(args.pilot, args.out)
    print(f"done: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
