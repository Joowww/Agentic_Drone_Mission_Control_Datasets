"""Validate a pilot directory produced by tools/import_pilot.py (standard library only).

    python tools/validate_pilot.py pilot

Checks: SHA256SUMS (every file listed and equal, nothing unlisted); inventory hashes; every normalized record resolves
to its raw file and pointer and carries the same values; schema rules (SITL domain, never physical, explicit nulls
with reasons, vehicles linked to their records). Exit 0 when valid, 1 otherwise; problems are printed.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REQUIRED = {"MEASURED_OBSERVATION": ("signal", "values", "time", "source"),
            "COMMAND_SENT": ("operation", "parameters", "time", "source"),
            "EXECUTOR_EVENT": ("event", "index", "time", "time_missing_reason", "source"),
            "PLANNED_TARGET": ("target_id", "latitude", "longitude", "altitude_m", "altitude_reference", "source")}
FILES = {"samples": "MEASURED_OBSERVATION", "commands": "COMMAND_SENT", "events": "EXECUTOR_EVENT", "planned": "PLANNED_TARGET"}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def resolve(document, ptr: str):
    if ptr == "":
        return document
    for token in ptr.lstrip("/").split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        document = document[int(token)] if isinstance(document, list) else document[token]
    return document


def validate(pilot: Path) -> list[str]:
    problems = []
    sums = {}
    for line in (pilot / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        sums[name] = digest
        if not (pilot / name).is_file() or sha256((pilot / name).read_bytes()) != digest:
            problems.append(f"SHA256SUMS: altered or missing {name}")
    listed = {p.relative_to(pilot).as_posix() for p in pilot.rglob("*") if p.is_file()} - {"SHA256SUMS"}
    problems += [f"SHA256SUMS: unlisted {n}" for n in sorted(listed - set(sums))]
    inventory = json.loads((pilot / "provenance" / "inventory.json").read_text(encoding="utf-8"))
    raw_hash = {}
    for item in inventory:
        path = pilot / item["raw_path"]
        if not path.is_file() or sha256(path.read_bytes()) != item["sha256"]:
            problems.append(f"inventory: {item['raw_path']} differs from its recorded sha256")
        raw_hash[item["raw_path"]] = item["sha256"]
    cache = {}

    def load(raw_path):
        if raw_path not in cache:
            cache[raw_path] = json.loads((pilot / raw_path).read_bytes())
        return cache[raw_path]

    executions = [json.loads(l) for l in (pilot / "normalized" / "executions.jsonl").read_text(encoding="utf-8").splitlines()]
    for summary in executions:
        eid = summary["execution_id"]
        base = pilot / "normalized" / eid
        execution = json.loads((base / "execution.json").read_text(encoding="utf-8"))
        if execution["data_domain"] != "SIMULATION_SITL" or execution["physical_vehicle"] is not False:
            problems.append(f"{eid}: domain must be SIMULATION_SITL and never physical")
        runs = {v["run_id"] for v in execution["vehicles"]}
        if len(runs) != len(execution["vehicles"]):
            problems.append(f"{eid}: duplicate vehicle runs")
        for vehicle in execution["vehicles"]:
            if vehicle["physical_vehicle"] is not False:
                problems.append(f"{eid}/{vehicle['run_id']}: physical_vehicle must be false")
            for name, metric in vehicle["metrics"].items():
                if metric["value"] is None and not metric.get("missing_reason"):
                    problems.append(f"{eid}/{vehicle['run_id']}: metric {name} is null without missing_reason")
                if metric["value"] is not None and metric.get("missing_reason"):
                    problems.append(f"{eid}/{vehicle['run_id']}: metric {name} has a value and a missing_reason")
            for key in ("report", "mission"):
                src = vehicle["sources"][key]
                if raw_hash.get(src["raw_path"]) != src["original_sha256"]:
                    problems.append(f"{eid}/{vehicle['run_id']}: {key} source not in the inventory")
        for name, data_class in FILES.items():
            for n, line in enumerate((base / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()):
                record = json.loads(line)
                where = f"{eid}/{name}/{n}"
                if record.get("record_id") != where:
                    problems.append(f"{where}: record_id {record.get('record_id')}")
                if record.get("data_class") != data_class or record.get("data_domain") != "SIMULATION_SITL":
                    problems.append(f"{where}: data_class/data_domain")
                missing = [k for k in REQUIRED[data_class] if k not in record]
                if missing:
                    problems.append(f"{where}: missing keys {missing}")
                    continue
                if record["run_id"] not in runs:
                    problems.append(f"{where}: run {record['run_id']} is not a vehicle of the execution")
                src = record["source"]
                if raw_hash.get(src["raw_path"]) != src["original_sha256"]:
                    problems.append(f"{where}: source file not in the inventory")
                    continue
                try:
                    original = resolve(load(src["raw_path"]), src["pointer"])
                except (KeyError, IndexError, ValueError) as exc:
                    problems.append(f"{where}: pointer {src['pointer']} does not resolve ({exc})")
                    continue
                if data_class == "MEASURED_OBSERVATION":
                    expected = {k: v for k, v in (original.get("observation") or {}).items() if k != "raw_output"} or None
                    if record["values"] != expected or record["time"]["host_utc_start"] != original.get("started_at_utc"):
                        problems.append(f"{where}: values or time differ from the original")
                    if record["values"] is None and not record.get("values_missing_reason"):
                        problems.append(f"{where}: null values without reason")
                elif data_class == "COMMAND_SENT":
                    if record["parameters"] != original.get("parameters") or record["operation"] != original.get("operation"):
                        problems.append(f"{where}: command differs from the original")
                elif data_class == "EXECUTOR_EVENT":
                    parts = {**(record["judgment"] or {}), **(record["measured_by_executor"] or {}),
                             **(record["computed_by_executor"] or {}), **(record["commanded_or_target"] or {})}
                    if record["event"] != original.get("event") or any(original.get(k) != v for k, v in parts.items()):
                        problems.append(f"{where}: event differs from the original")
                    if record["time"] is not None or not record["time_missing_reason"]:
                        problems.append(f"{where}: events have no time; it must be null with a reason")
                elif data_class == "PLANNED_TARGET":
                    if any(record[k] != original.get(k) for k in ("latitude", "longitude", "altitude_m")):
                        problems.append(f"{where}: planned target differs from the mission")
    return problems


def main(argv=None) -> int:
    pilot = Path((argv or sys.argv[1:] or ["pilot"])[0])
    problems = validate(pilot)
    for p in problems:
        print("PROBLEM", p)
    print("VALID" if not problems else f"INVALID ({len(problems)} problems)")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
