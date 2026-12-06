"""Build pilot revision 0.2 from pilot 0.1's raw copies, without copying or changing them (standard library only).

    python tools/build_v0_2.py --pilot pilot --out pilot_v0_2

Adds, only where the originals contain it (report format of 24/10/2026 onwards):
  * ROS header stamp and frame_id of every read, parsed from the executor's `transport.output` text;
  * the geopose orientation quaternion exactly as published (no Euler conversion);
  * ROS CLI notices printed before a message (e.g. "A message was lost!!!");
  * executor operation responses: service request/response, or the echo of a topic publication (which has no reply);
  * a duration breakdown in which every interval names the timestamps that support it, or is null with a reason.
Every extracted value carries the JSON pointer of the text field and the line number inside that text.
ROS stamps and host UTC are kept as separate clock domains; nothing is synchronized or inferred.
Raw files are referenced as pilot/raw/... and verified by sha256 against pilot 0.1's inventory.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import import_pilot as v01  # noqa: E402  (pilot 0.1 normalizer, reused unchanged)

SCHEMA = "tfg.mission-telemetry-dataset/0.2"
SCHEMAS = {"0.2": SCHEMA, "0.2.1": "tfg.mission-telemetry-dataset/0.2.1"}
CLOCK_NOTE = ("No accredited correspondence between ROS header stamps and host UTC exists in these records. The "
              "different advance of the two clocks between reads is an observation of these records; it does not show "
              "that synchronization is impossible in general, and its cause is not attributed here.")
FLYING_HYPOTHESES = [
    "H1: each read's 'flying' value describes the vehicle at some instant inside that read's host-UTC window "
    "[host_utc_start, host_utc_end]. NOT accredited: the instant the autopilot produced the message is unknown and "
    "its ROS header stamp has no accredited correspondence with host UTC.",
    "H2: the flag did not change between consecutive reads that returned the same value (unobserved gaps up to "
    "max_unobserved_gap_s).",
    "H3: there is one continuous flying episode (consistent with the single false->true and true->false transitions "
    "observed, but only under H2).",
    "H4: 'flying' is the field of ardupilot_msgs/Status as published; it is the autopilot's own flag, not a measured "
    "motion or airborne duration.",
]
ORIENTATION = {
    "representation": "unit quaternion, fields x, y, z, w of geometry_msgs/Quaternion inside "
                      "geographic_msgs/GeoPoseStamped (ROS)",
    "convention": "as published by AP_DDS at ArduPilot 755258db (AP_DDS_Client.cpp, update_topic GeoPoseStamped): "
                  "AHRS quaternion converted from NED to ENU following ROS REP 103; header.frame_id is reported "
                  "separately. Kept as published: no Euler angles are derived here (the axis order and the "
                  "intrinsic/extrinsic convention would have to be fixed first)",
}
RESPONSE_KINDS = {"service": "SERVICE_RESPONSE", "topic": "TOPIC_PUBLICATION_ECHO"}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def resolve(document, pointer: str):
    if pointer == "":
        return document
    for token in pointer.lstrip("/").split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        document = document[int(token)] if isinstance(document, list) else document[token]
    return document


def scalar(text: str):
    text = text.strip()
    if text in ("true", "false"):
        return text == "true"
    if text == "''":
        return ""
    if text == "[]":
        return []
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if re.fullmatch(r"-?(\d+\.\d*|\.\d+|\d+)(e[-+]?\d+)?", text, re.I):
        return float(text)
    return text


def parse_echo(text: str) -> dict:
    """`ros2 topic echo` YAML subset -> {"fields": {dotted: (value, line)}, "notices": [(line, text)]}.
    Line numbers are 1-based inside the text. Parsing stops at the first '---' after the message."""
    fields, notices, stack, started = {}, [], [], False
    for n, line in enumerate(text.splitlines(), start=1):
        if not started:
            if line == "header:" or re.match(r"^[a-z_]+:", line):
                started = True
            else:
                notices.append((n, line))
                continue
        if line.strip() == "---":
            break
        match = re.match(r"^( *)([A-Za-z_][A-Za-z0-9_]*):(?: (.*))?$", line)
        if not match:
            continue
        indent, key, value = len(match.group(1)), match.group(2), match.group(3)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        path = ".".join([k for _, k in stack] + [key])
        if value is None or value == "":
            stack.append((indent, key))
        else:
            fields[path] = (scalar(value), n)
    return {"fields": fields, "notices": notices}


def lost_message_notice(notices):
    text = "\n".join(t for _, t in notices)
    if "message was lost" not in text:
        return None
    total = re.search(r"total count:\s*(\d+)", text)
    change = re.search(r"total count change:\s*(\d+)", text)
    return {"total_count": int(total.group(1)) if total else None,
            "total_count_change": int(change.group(1)) if change else None,
            "meaning": "printed by the ros2 CLI subscriber before the message; a CLI-side notice, "
                       "not an autopilot or executor measurement"}


def parse_call(text: str, word: str):
    match = re.search(rf"([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*)\.(srv|msg)\.([A-Za-z0-9]+)_{word}\((.*)\)\s*$", text, re.M)
    if not match:
        return None
    fields = {}
    for part in re.findall(r"([a-z_]+)=([^,()]+)", match.group(4)):
        value = part[1].strip()
        fields[part[0]] = True if value == "True" else False if value == "False" else scalar(value)
    line = text[:match.start()].count("\n") + 1
    return {"type": f"{match.group(1)}/{match.group(2)}/{match.group(3)}", "fields": fields, "line": line}


def ts(document, pointer, raw_path, original, digest):
    try:
        value = resolve(document, pointer) if document is not None else None
    except (KeyError, IndexError):
        value = None  # the timestamp is absent from the original: reported as unknown, never filled in
    return {"value": value, "source": {"raw_path": raw_path, "pointer": pointer, "original_path": original,
                                       "original_sha256": digest}} if value else None


def seconds(a, b):
    if not a or not b:
        return None
    return round(datetime.fromisoformat(b["value"]).timestamp() - datetime.fromisoformat(a["value"]).timestamp(), 6)


def interval(start, end, meaning, missing):
    value = seconds(start, end)
    return {"value_s": value, "from": None if start is None else start["value"], "to": None if end is None else end["value"],
            "meaning": meaning, "missing_reason": None if value is not None else missing,
            "clock": "host_utc"}


def enrich_sample(sample, op, text_pointer):
    text = (op.get("transport") or {}).get("output")
    if not isinstance(text, str):
        sample.update(ros_header=None, ros_header_missing_reason="no transport.output text in this operation record",
                      cli_notice=None)
        return
    parsed = parse_echo(text)
    f = parsed["fields"]
    def at(*paths):
        return {p.split(".")[-1]: f[p][0] for p in paths if p in f}, {p: f[p][1] for p in paths if p in f}
    header, header_lines = at("header.stamp.sec", "header.stamp.nanosec", "header.frame_id")
    sample["ros_header"] = None if not header else {
        "stamp": {"sec": header.get("sec"), "nanosec": header.get("nanosec")}, "frame_id": header.get("frame_id"),
        "clock_domain": "ROS message header.stamp (not host UTC; no correspondence recorded)",
        "provenance": {"text_pointer": text_pointer, "lines": header_lines}}
    if not header:
        sample["ros_header_missing_reason"] = "the text holds no header"
    notice = lost_message_notice(parsed["notices"])
    sample["cli_notice"] = None if notice is None else {**notice, "provenance": {"text_pointer": text_pointer,
                                                                                "lines": [n for n, _ in parsed["notices"]]}}
    if sample["signal"] == "position":
        q, lines = at("pose.orientation.x", "pose.orientation.y", "pose.orientation.z", "pose.orientation.w")
        sample["orientation"] = None if len(q) != 4 else {**ORIENTATION, "x": q["x"], "y": q["y"], "z": q["z"], "w": q["w"],
                                                          "provenance": {"text_pointer": text_pointer, "lines": lines}}
        if len(q) != 4:
            sample["orientation_missing_reason"] = "the geopose text holds no complete orientation"
        pos, _ = at("pose.position.latitude", "pose.position.longitude", "pose.position.altitude")
        values = sample.get("values") or {}
        sample["text_matches_executor_values"] = (pos.get("latitude") == values.get("latitude")
                                                  and pos.get("longitude") == values.get("longitude")
                                                  and pos.get("altitude") == values.get("altitude_amsl_m"))


def enrich_command(command, op, text_pointer, kind):
    text = (op.get("transport") or {}).get("output")
    if not isinstance(text, str) or not text.strip():
        command["response"] = None
        command["response_missing_reason"] = "no transport.output text in this operation record"
        return
    response = {"kind": RESPONSE_KINDS.get(kind, "UNKNOWN"), "text_pointer": text_pointer}
    if kind == "service":
        request, reply = parse_call(text, "Request"), parse_call(text, "Response")
        response.update(request=request, reply=reply,
                        reply_missing_reason=None if reply else "no *_Response line in the text")
    else:
        echo = re.search(r"^publishing #(\d+): ([A-Za-z0-9_.]+)\(", text, re.M)
        response.update(published_count=int(echo.group(1)) if echo else None,
                        published_type=echo.group(2) if echo else None,
                        line=text[:echo.start()].count("\n") + 1 if echo else None,
                        subscription_wait_lines=len(re.findall(r"Waiting for at least 1 matching subscription", text)),
                        note="a topic publication has no reply: this is the CLI echo of what was sent, not a response")
    command["response"] = response


def _read_ref(sample, index, eid):
    return None if sample is None else {
        "record_id": f"{eid}/samples/{index}", "flying": sample["values"]["flying"],
        "host_utc_start": sample["time"]["host_utc_start"], "host_utc_end": sample["time"]["host_utc_end"],
        "ros_header_stamp": (sample.get("ros_header") or {}).get("stamp")}


def _flying_conditional(run_samples, all_samples, eid, no_log):
    """0.2.1: the conservative ends of the reads, under explicit hypotheses; never presented as a measured value."""
    status = sorted((s for s in run_samples if s["signal"] == "status" and s["values"]),
                    key=lambda s: s["time"]["host_utc_start"])
    base = {"status": "UNKNOWN", "value_s": None, "conditional_range_s": None, "hypotheses": FLYING_HYPOTHESES,
            "clock": "host_utc start/end of the executor's status reads; ROS header stamps are listed, not used",
            "note": "the autopilot's 'flying' flag as sampled by the executor; not a measured motion duration"}
    flying = [s for s in status if s["values"].get("flying") is True]
    if not status or not flying:
        return {**base, "value_missing_reason": no_log if not status else "no status read reported flying=true"}
    first, last = flying[0], flying[-1]
    inside = [s for s in status if first["time"]["host_utc_start"] <= s["time"]["host_utc_start"] <= last["time"]["host_utc_start"]]
    before = [s for s in status if s["time"]["host_utc_start"] < first["time"]["host_utc_start"]]
    after = [s for s in status if s["time"]["host_utc_start"] > last["time"]["host_utc_start"]]
    b, a = (before[-1] if before else None), (after[0] if after else None)
    window = [s for s in status if (b or first)["time"]["host_utc_start"] <= s["time"]["host_utc_start"] <= (a or last)["time"]["host_utc_start"]]
    gaps = [seconds({"value": x["time"]["host_utc_end"]}, {"value": y["time"]["host_utc_start"]}) for x, y in zip(window, window[1:])]
    contiguous = all(s["values"].get("flying") is True for s in inside)
    lower = seconds({"value": first["time"]["host_utc_end"]}, {"value": last["time"]["host_utc_start"]})
    upper = None if not (b and a) else seconds({"value": b["time"]["host_utc_start"]}, {"value": a["time"]["host_utc_end"]})
    ref = lambda s: _read_ref(s, all_samples.index(s), eid) if s is not None else None  # noqa: E731
    return {**base,
            "status": "CONDITIONAL_ESTIMATE" if contiguous and b and a else "UNKNOWN",
            "value_missing_reason": "not determinable from these records; only the conditional range below holds, and "
                                    "only under H1-H4" if contiguous and b and a else
                                    "the reads do not show one contiguous flying episode bracketed by flying=false reads",
            "conditional_range_s": None if not (contiguous and b and a) else {
                "lower": lower, "lower_method": "host_utc_start of the last flying=true read minus host_utc_end of the "
                                                "first flying=true read (the shortest span consistent with H1-H3)",
                "upper": upper, "upper_method": "host_utc_end of the first flying=false read after minus host_utc_start "
                                                "of the last flying=false read before (the longest span consistent with H1-H3)"},
            "supporting_reads": {"last_false_before": ref(b), "first_true": ref(first), "last_true": ref(last),
                                 "first_false_after": ref(a)},
            "observed_pattern": {"status_reads_in_window": len(window), "flying_true_reads": len(flying),
                                 "contiguous_true": contiguous, "max_unobserved_gap_s": max(gaps) if gaps else None}}


def build(pilot: Path, out: Path, revision: str = "0.2") -> None:
    staging = out.with_name(out.name + ".partial")
    try:
        _build(pilot, out, staging, revision)
    except BaseException:
        import shutil
        shutil.rmtree(staging, ignore_errors=True)
        raise


def _build(pilot: Path, out: Path, staging: Path, revision: str) -> None:
    schema = SCHEMAS[revision]
    if out.exists():
        raise SystemExit(f"refused: {out} exists")
    root = pilot.resolve().parent
    prefix = pilot.resolve().relative_to(root).as_posix()
    selection = json.loads((pilot / "provenance" / "pilot_sources.json").read_text(encoding="utf-8"))
    inventory = {i["raw_path"]: i for i in json.loads((pilot / "provenance" / "inventory.json").read_text(encoding="utf-8"))}
    references, index, coverage = [], [], []
    if staging.exists():
        raise SystemExit(f"refused: {staging} exists")
    for execution in selection["executions"]:
        eid = execution["execution_id"]
        files = {}
        for item in execution["files"]:
            rel = v01.raw_rel(item["path"], eid)
            data = (pilot / rel).read_bytes()
            if sha256(data) != item["sha256"] or inventory[rel]["sha256"] != item["sha256"]:
                raise SystemExit(f"refused: {rel} differs from pilot 0.1's inventory")
            files[item["path"]] = {"raw_path": rel, "sha256": item["sha256"], "bytes": data}
            references.append({"execution_id": eid, "raw_path": f"{prefix}/{rel}", "original_path": item["path"],
                               "role": item["role"], "sha256": item["sha256"], "copied": False,
                               "note": "referenced from pilot 0.1 (immutable); not copied"})
        base = {"execution_id": eid, "data_domain": v01.DOMAIN}
        vehicles, records = [], {"samples": [], "commands": [], "events": [], "planned": []}
        for run in execution["vehicle_runs"]:
            vehicle, rows = v01._vehicle_run(run, files, eid, base)
            report = json.loads(files[run["report"]]["bytes"])
            for sample in rows["samples"]:
                op = resolve(report, sample["source"]["pointer"])
                enrich_sample(sample, op, sample["source"]["pointer"] + "/transport/output")
            for command in rows["commands"]:
                op = resolve(report, command["source"]["pointer"])
                enrich_command(command, op, command["source"]["pointer"] + "/transport/output", op.get("endpoint_kind"))
            vehicles.append((run, vehicle, report))
            for key in records:
                records[key].extend(rows[key])
        for rows in records.values():
            for row in rows:
                row["source"]["raw_path"] = f"{prefix}/{row['source']['raw_path']}"
        # ---- durations ------------------------------------------------------------------------------------------
        seq_doc = seq_src = None
        op_path = next((f["path"] for f in execution["files"] if f["role"] == "operation_record"
                        and "sequence" in f["path"]), None)
        if op_path:
            seq_doc = json.loads(files[op_path]["bytes"])
            seq_src = (f"{prefix}/{files[op_path]['raw_path']}", op_path, files[op_path]["sha256"])
        T = lambda doc, ptr, src: ts(doc, ptr, *src) if doc is not None else None  # noqa: E731
        sequence = None
        if seq_doc is not None:
            admitted, started, finished = (T(seq_doc, "/created_at", seq_src), T(seq_doc, "/started_at", seq_src),
                                           T(seq_doc, "/finished_at", seq_src))
            sequence = {"admitted_at": admitted, "started_at": started, "finished_at": finished,
                        "job_state": seq_doc.get("job_state"), "result_status": seq_doc.get("result_status"),
                        "admission_to_finish": interval(admitted, finished, "whole sequence: admission (record creation) "
                                                        "to coordinator finish; includes every vehicle's run and waits",
                                                        f"no finished_at: sequence job_state {seq_doc.get('job_state')} "
                                                        "(the coordinator did not record an end)"),
                        "start_to_finish": interval(started, finished, "coordinator start to coordinator finish",
                                                    f"no finished_at: sequence job_state {seq_doc.get('job_state')}")}
        duration_vehicles = []
        for run, vehicle, report in vehicles:
            rsrc = (f"{prefix}/{files[run['report']]['raw_path']}", run["report"], files[run["report"]]["sha256"])
            job_path = next((f["path"] for f in execution["files"] if f["role"] == "run_job"
                             and f["path"].rsplit("/", 2)[-2] in (run["run_id"], f"child_1_{run['run_id'][:8]}",
                                                                   f"child_2_{run['run_id'][:8]}")), None)
            job = json.loads(files[job_path]["bytes"]) if job_path else None
            jsrc = (f"{prefix}/{files[job_path]['raw_path']}", job_path, files[job_path]["sha256"]) if job_path else None
            transitions = {t["node"]: (i, t) for i, t in enumerate(report.get("transitions") or [])}
            def node(name, edge):
                if name not in transitions:
                    return None
                i, t = transitions[name]
                return T(report, f"/transitions/{i}/{edge}", rsrc)
            job_created, job_started, job_finished = (T(job, "/created_at", jsrc), T(job, "/started_at", jsrc),
                                                      T(job, "/finished_at", jsrc)) if job else (None, None, None)
            snapshot, execute_start, execute_end = node("snapshot", "started_at"), node("execute", "started_at"), node("execute", "finished_at")
            report_end = node("write_report", "finished_at")
            commands = [c for c in records["commands"] if c["run_id"] == run["run_id"]]
            first_cmd = None
            if commands:
                c = min(commands, key=lambda c: c["time"]["host_utc_start"])
                first_cmd = {"value": c["time"]["host_utc_start"], "source": {**c["source"], "pointer": c["source"]["pointer"] + "/started_at_utc"}}
            status = sorted((s for s in records["samples"] if s["run_id"] == run["run_id"] and s["signal"] == "status" and s["values"]),
                            key=lambda s: s["time"]["host_utc_start"])
            flying = [s for s in status if s["values"].get("flying") is True]
            stamp = lambda s, edge: {"value": s["time"][f"host_utc_{edge}"], "source": {**s["source"], "pointer": s["source"]["pointer"] + ("/started_at_utc" if edge == "start" else "/finished_at_utc")}}  # noqa: E731
            before = [s for s in status if flying and s["time"]["host_utc_start"] < flying[0]["time"]["host_utc_start"]]
            after = [s for s in status if flying and s["time"]["host_utc_start"] > flying[-1]["time"]["host_utc_start"]]
            no_log = "no operation log in this report format (before 24/10/2026): no per-operation timestamps"
            in_seq = seq_doc is not None
            wait_from = (sequence or {}).get("started_at") if in_seq else job_created
            duration_vehicles.append({
                "run_id": run["run_id"], "vehicle_id": vehicle["vehicle_id"],
                "timestamps": {"run_created_at": job_created, "run_started_at": job_started, "run_finished_at": job_finished,
                               "snapshot_started_at": snapshot, "execute_started_at": execute_start,
                               "execute_finished_at": execute_end, "report_written_at": report_end,
                               "first_command_sent_at": first_cmd},
                "intervals": {
                    "queued_before_run": interval(wait_from, job_started,
                                                  "from sequence start to this vehicle's run start (includes earlier vehicles' "
                                                  "runs in the sequence)" if in_seq else "from run record creation to run start",
                                                  "no run job record (job.json) for this run" if not job else "a timestamp is absent"),
                    "preparation": interval(snapshot, execute_start, "snapshot, validate, check_readiness and compatibility "
                                            "before the execute node", "no transitions for snapshot/execute"),
                    "execute_node": interval(execute_start, execute_end, "the executor's execute node of this vehicle "
                                             "(reads, commands and waits until landing, failure or exception); not motion time",
                                             "no execute transition"),
                    "execute_before_first_command": interval(execute_start, first_cmd, "inside execute: before the first "
                                                             "control command (initial reads)", no_log if not commands else "a timestamp is absent"),
                    "first_command_to_execute_end": interval(first_cmd, execute_end, "inside execute: from the first control "
                                                             "command to the end of the node; includes waits for each stage; not "
                                                             "motion time", no_log if not commands else "a timestamp is absent"),
                    "after_execute": interval(execute_end, job_finished or report_end, "analysis, report and run bookkeeping after "
                                              "execute", "no end-of-run timestamp"),
                    "run_total": interval(job_started, job_finished, "this vehicle's run from worker start to worker finish",
                                          "no run job record (job.json) for this run" if not job else "a timestamp is absent"),
                    "flying_flag_observed": _flying_conditional(
                        [r for r in records["samples"] if r["run_id"] == run["run_id"]], records["samples"], eid, no_log)
                    if revision != "0.2" else {
                        "lower_bound": interval(stamp(flying[0], "start") if flying else None, stamp(flying[-1], "end") if flying else None,
                                                "from the first to the last status read reporting flying=true (sampled; the "
                                                "vehicle was flying at least this long)", no_log if not status else "no status read reported flying=true"),
                        "upper_bound": interval(stamp(before[-1], "end") if before else None, stamp(after[0], "start") if after else None,
                                                "between the bracketing status reads that reported flying=false",
                                                no_log if not status else "no bracketing flying=false reads"),
                        "note": "the autopilot's 'flying' flag as sampled by the executor; not a measured motion duration"},
                }})
        out_doc = {"schema": schema, "execution_id": eid, "builds_on": "pilot 0.1 (raw copies referenced, not copied)",
                   "durations": {"clock": "host_utc of the executor/coordinator host; no ROS/simulation time used",
                                 "sequence": sequence,
                                 "sequence_missing_reason": None if in_seq else "single run: there is no sequence record",
                                 "vehicles": duration_vehicles},
                   "orientation_convention": ORIENTATION}
        target = staging / "normalized" / eid
        target.mkdir(parents=True)
        base_record = json.loads(json.dumps({"vehicles": [v for _, v, _ in vehicles]}))
        for v in base_record["vehicles"]:
            for key in ("report", "mission"):
                v["sources"][key]["raw_path"] = f"{prefix}/{v['sources'][key]['raw_path']}"
        out_doc["vehicles"] = base_record["vehicles"]
        for key in ("execution_kind", "family_id"):
            out_doc[key] = execution["kind"] if key == "execution_kind" else execution["family_id"]
        out_doc.update(data_domain=v01.DOMAIN, physical_vehicle=False, synthetic_test_double=False,
                       split_group=execution["family_id"], clocks=v01.CLOCKS, units=v01.UNITS)
        (target / "execution.json").write_text(json.dumps(out_doc, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
        for key, rows in records.items():
            for n, row in enumerate(rows):
                row["record_id"] = f"{eid}/{key}/{n}"
            (target / f"{key}.jsonl").write_text("".join(v01.dump(r) + "\n" for r in rows), encoding="utf-8")
        if revision != "0.2":
            out_doc["corrects"] = {"revision": "0.2", "kept_unchanged_at": "pilot_v0_2/",
                                   "what": "durations.vehicles[].intervals.flying_flag_observed: the 0.2 bounds used the "
                                           "outer ends of the true reads and the inner ends of the false reads, so they "
                                           "were not conservative and read as accredited; 0.2.1 gives a conditional "
                                           "estimate with explicit hypotheses and value_s null"}
            out_doc["durations"]["clock_note"] = CLOCK_NOTE
            (target / "execution.json").write_text(json.dumps(out_doc, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
        index.append({"execution_id": eid, "family_id": execution["family_id"], "schema": schema})
        for run, vehicle, _ in vehicles:
            mine = lambda key: [r for r in records[key] if r["run_id"] == run["run_id"]]  # noqa: E731
            samples, commands = mine("samples"), mine("commands")
            coverage.append({"execution_id": eid, "run_id": run["run_id"], "vehicle_id": vehicle["vehicle_id"],
                             "reads": len(samples), "reads_with_ros_header": sum(1 for s in samples if s.get("ros_header")),
                             "position_reads_with_orientation": sum(1 for s in samples if s.get("orientation")),
                             "reads_with_cli_lost_message_notice": sum(1 for s in samples if s.get("cli_notice")),
                             "commands": len(commands),
                             "commands_with_service_reply": sum(1 for c in commands if (c.get("response") or {}).get("reply")),
                             "commands_with_publication_echo": sum(1 for c in commands if (c.get("response") or {}).get("published_count")),
                             "format": "operation log present" if samples or commands else
                                       "report format before 24/10/2026: no operation log, nothing to extract"})
    (staging / "provenance").mkdir(parents=True)
    (staging / "provenance" / "raw_references.json").write_text(json.dumps(references, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (staging / "normalized" / "executions.jsonl").write_text("".join(v01.dump(r) + "\n" for r in index), encoding="utf-8")
    (staging / "reports").mkdir()
    (staging / "reports" / "coverage_v0_2.json").write_text(json.dumps(coverage, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    sums = sorted(p for p in staging.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
    (staging / "SHA256SUMS").write_text("".join(f"{sha256(p.read_bytes())}  {p.relative_to(staging).as_posix()}\n" for p in sums), encoding="utf-8")
    staging.rename(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pilot", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--revision", choices=sorted(SCHEMAS), default="0.2",
                        help="0.2 reproduces the sealed revision; 0.2.1 is its traceable correction (flying interval)")
    args = parser.parse_args(argv)
    build(args.pilot, args.out, args.revision)
    print(f"done: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
