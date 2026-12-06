"""Validate pilot revision 0.2 against the raw copies it references (standard library only).

    python tools/validate_v0_2.py pilot_v0_2

Checks: SHA256SUMS of the revision; every referenced raw file exists in pilot 0.1 with the recorded sha256; every
record's source resolves; every extracted field (ROS header, orientation, CLI notice, service request/reply,
publication echo) is re-read at its recorded line of the original text; every duration timestamp resolves to its
original value and every interval equals the difference of its endpoints, or is null with a reason; runs without
an operation log carry no samples/commands. Exit 0 when valid.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_v0_2 import parse_call, parse_echo, resolve  # noqa: E402


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def line_value(text: str, line: int, key: str):
    from build_v0_2 import scalar
    match = re.match(rf"^ *{re.escape(key)}: (.*)$", text.splitlines()[line - 1])
    return scalar(match.group(1)) if match else "<no such key on that line>"


def validate(revision: Path) -> list[str]:
    root = revision.resolve().parent
    problems = []
    sums = {}
    for line in (revision / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        sums[name] = digest
        if not (revision / name).is_file() or sha256((revision / name).read_bytes()) != digest:
            problems.append(f"SHA256SUMS: altered or missing {name}")
    listed = {p.relative_to(revision).as_posix() for p in revision.rglob("*") if p.is_file()} - {"SHA256SUMS"}
    problems += [f"SHA256SUMS: unlisted {n}" for n in sorted(listed - set(sums))]
    refs = {}
    for ref in json.loads((revision / "provenance" / "raw_references.json").read_text(encoding="utf-8")):
        path = root / ref["raw_path"]
        if not path.is_file() or sha256(path.read_bytes()) != ref["sha256"]:
            problems.append(f"raw reference {ref['raw_path']} missing or altered")
        refs[ref["raw_path"]] = ref["sha256"]
    cache = {}

    def load(raw_path):
        if raw_path not in cache:
            cache[raw_path] = json.loads((root / raw_path).read_bytes())
        return cache[raw_path]

    def check_ts(where, stamp):
        if stamp is None:
            return
        src = stamp["source"]
        if refs.get(src["raw_path"]) != src["original_sha256"]:
            problems.append(f"{where}: timestamp source not referenced")
            return
        try:
            if resolve(load(src["raw_path"]), src["pointer"]) != stamp["value"]:
                problems.append(f"{where}: timestamp differs from its original")
        except (KeyError, IndexError):
            problems.append(f"{where}: timestamp pointer does not resolve")

    def check_interval(where, iv):
        if iv["value_s"] is None:
            if not iv.get("missing_reason"):
                problems.append(f"{where}: null without missing_reason")
            return
        recomputed = round(datetime.fromisoformat(iv["to"]).timestamp() - datetime.fromisoformat(iv["from"]).timestamp(), 6)
        if recomputed != iv["value_s"] or iv.get("missing_reason"):
            problems.append(f"{where}: interval {iv['value_s']} != {recomputed}")

    def check_flying_conditional(where, block, run_id, samples_by_id):
        """0.2.1: never a value; the range must follow from the supporting reads under H1-H4."""
        if block["value_s"] is not None or not block.get("value_missing_reason") or not block.get("hypotheses"):
            problems.append(f"{where}: must be null with a reason and hypotheses")
        if block["status"] != "CONDITIONAL_ESTIMATE":
            if block["conditional_range_s"] is not None:
                problems.append(f"{where}: UNKNOWN with a range")
            return
        reads = block["supporting_reads"]
        for name, ref in reads.items():
            row = samples_by_id.get(ref["record_id"])
            if (row is None or row["run_id"] != run_id or row["values"]["flying"] != ref["flying"]
                    or row["time"]["host_utc_start"] != ref["host_utc_start"] or row["time"]["host_utc_end"] != ref["host_utc_end"]):
                problems.append(f"{where}: supporting read {name} differs from samples.jsonl")
                return
        t = lambda value: datetime.fromisoformat(value).timestamp()  # noqa: E731
        if not (reads["last_false_before"]["flying"] is False and reads["first_true"]["flying"] is True
                and reads["last_true"]["flying"] is True and reads["first_false_after"]["flying"] is False):
            problems.append(f"{where}: supporting reads do not bracket a flying episode")
        status = sorted((r for r in samples_by_id.values() if r["run_id"] == run_id and r["signal"] == "status" and r["values"]),
                        key=lambda r: r["time"]["host_utc_start"])
        inside = [r for r in status if reads["first_true"]["host_utc_start"] <= r["time"]["host_utc_start"] <= reads["last_true"]["host_utc_start"]]
        if not all(r["values"]["flying"] is True for r in inside) or block["observed_pattern"]["contiguous_true"] is not True:
            problems.append(f"{where}: flying=true reads are not contiguous")
        rng = block["conditional_range_s"]
        lower = round(t(reads["last_true"]["host_utc_start"]) - t(reads["first_true"]["host_utc_end"]), 6)
        upper = round(t(reads["first_false_after"]["host_utc_end"]) - t(reads["last_false_before"]["host_utc_start"]), 6)
        if (rng["lower"], rng["upper"]) != (lower, upper) or lower > upper:
            problems.append(f"{where}: range {rng['lower']}-{rng['upper']} != {lower}-{upper}")

    for summary in (revision / "normalized" / "executions.jsonl").read_text(encoding="utf-8").splitlines():
        eid = json.loads(summary)["execution_id"]
        base = revision / "normalized" / eid
        execution = json.loads((base / "execution.json").read_text(encoding="utf-8"))
        if execution["data_domain"] != "SIMULATION_SITL" or execution["physical_vehicle"] is not False:
            problems.append(f"{eid}: domain")
        durations = execution["durations"]
        sequence = durations["sequence"]
        if sequence is None and not durations["sequence_missing_reason"]:
            problems.append(f"{eid}: sequence null without reason")
        if sequence:
            for key in ("admitted_at", "started_at", "finished_at"):
                check_ts(f"{eid}/sequence/{key}", sequence[key])
            check_interval(f"{eid}/sequence/admission_to_finish", sequence["admission_to_finish"])
            check_interval(f"{eid}/sequence/start_to_finish", sequence["start_to_finish"])
        samples_by_id = {}
        for line in (base / "samples.jsonl").read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            samples_by_id[row["record_id"]] = row
        for vehicle in durations["vehicles"]:
            where = f"{eid}/{vehicle['run_id'][:8]}"
            for key, stamp in vehicle["timestamps"].items():
                check_ts(f"{where}/{key}", stamp)
            for key, iv in vehicle["intervals"].items():
                if key == "flying_flag_observed" and "conditional_range_s" in iv:
                    check_flying_conditional(f"{where}/flying", iv, vehicle["run_id"], samples_by_id)
                elif key == "flying_flag_observed":
                    check_interval(f"{where}/flying/lower", iv["lower_bound"])
                    check_interval(f"{where}/flying/upper", iv["upper_bound"])
                    lo, up = iv["lower_bound"]["value_s"], iv["upper_bound"]["value_s"]
                    if lo is not None and up is not None and lo > up:
                        problems.append(f"{where}: flying lower bound above upper bound")
                else:
                    check_interval(f"{where}/{key}", iv)
        runs = {v["run_id"] for v in execution["vehicles"]}
        for name in ("samples", "commands", "events", "planned"):
            for n, line in enumerate((base / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()):
                record = json.loads(line)
                where = f"{eid}/{name}/{n}"
                src = record["source"]
                if record["run_id"] not in runs or refs.get(src["raw_path"]) != src["original_sha256"]:
                    problems.append(f"{where}: run or source not referenced")
                    continue
                original = resolve(load(src["raw_path"]), src["pointer"])
                if name == "samples":
                    expected = {k: v for k, v in (original.get("observation") or {}).items() if k != "raw_output"} or None
                    if record["values"] != expected:
                        problems.append(f"{where}: values differ")
                    text = original["transport"]["output"]
                    header = record.get("ros_header")
                    if header:
                        for path, line_no in header["provenance"]["lines"].items():
                            key = path.split(".")[-1]
                            got = header["stamp"][key] if key in ("sec", "nanosec") else header["frame_id"]
                            if line_value(text, line_no, key) != got:
                                problems.append(f"{where}: header {path} differs at line {line_no}")
                    orientation = record.get("orientation")
                    if orientation:
                        for path, line_no in orientation["provenance"]["lines"].items():
                            key = path.split(".")[-1]
                            if line_value(text, line_no, key) != orientation[key]:
                                problems.append(f"{where}: orientation {key} differs at line {line_no}")
                        if record.get("text_matches_executor_values") is not True:
                            problems.append(f"{where}: text position differs from the executor's values")
                    notice = record.get("cli_notice")
                    if notice and "message was lost" not in "\n".join(text.splitlines()[i - 1] for i in notice["provenance"]["lines"]):
                        problems.append(f"{where}: CLI notice not found at its lines")
                    if not notice and parse_echo(text)["notices"] and "message was lost" in text.split("header:")[0]:
                        problems.append(f"{where}: CLI notice present in the text but not extracted")
                elif name == "commands":
                    response = record.get("response")
                    text = original["transport"]["output"]
                    if response is None:
                        if not record.get("response_missing_reason"):
                            problems.append(f"{where}: null response without reason")
                    elif response["kind"] == "SERVICE_RESPONSE":
                        if response["request"] != parse_call(text, "Request") or response["reply"] != parse_call(text, "Response"):
                            problems.append(f"{where}: service request/reply differs from the text")
                    elif response["kind"] == "TOPIC_PUBLICATION_ECHO":
                        line_text = text.splitlines()[response["line"] - 1] if response["line"] else ""
                        if not line_text.startswith(f"publishing #{response['published_count']}: {response['published_type']}("):
                            problems.append(f"{where}: publication echo differs at its line")
        coverage_runs = [c for c in json.loads((revision / "reports" / "coverage_v0_2.json").read_text(encoding="utf-8"))
                         if c["execution_id"] == eid]
        for c in coverage_runs:
            if c["format"].startswith("report format before") and (c["reads"] or c["commands"]):
                problems.append(f"{eid}/{c['run_id'][:8]}: old format but samples/commands present")
    return problems


def main(argv=None) -> int:
    revision = Path((argv or sys.argv[1:] or ["pilot_v0_2"])[0])
    problems = validate(revision)
    for p in problems:
        print("PROBLEM", p)
    print("VALID" if not problems else f"INVALID ({len(problems)} problems)")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
