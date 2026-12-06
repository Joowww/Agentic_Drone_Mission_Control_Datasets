"""Revision 0.2 checks (standard library unittest).

    python -m unittest tests.test_v0_2 -v
"""
import filecmp
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_v0_2  # noqa: E402
import validate_pilot  # noqa: E402
import validate_v0_2  # noqa: E402

PILOT, REVISION = ROOT / "pilot", ROOT / "pilot_v0_2"
H2 = "seq-6628bc51-e232-45f5-901e-f5fdeb05c6f4"
OLD_FORMAT = ("seq-c6eeb645-17d2-4081-9afb-cecfd23af393", "run-d4519cab-ebd1-4359-b547-44be38294a6a",
              "run-f5f55084-5af6-4e58-ab1a-ce30a13832b3", "run-4bb6a20e-3aff-48ce-8b6f-e66e92a0e6a4")


def rows(execution, name):
    return [json.loads(l) for l in (REVISION / "normalized" / execution / f"{name}.jsonl").read_text().splitlines()]


class RevisionTest(unittest.TestCase):
    def test_revision_is_valid_and_pilot_0_1_untouched(self):
        self.assertEqual(validate_v0_2.validate(REVISION), [])
        self.assertEqual(validate_pilot.validate(PILOT), [])
        self.assertFalse((REVISION / "raw").exists())  # originals are referenced, not copied

    def test_rebuild_is_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            pilot_copy = Path(tmp) / "pilot"
            shutil.copytree(PILOT, pilot_copy)  # same relative name, so references read pilot/raw/...
            out = Path(tmp) / "pilot_v0_2"
            build_v0_2.build(pilot_copy, out)
            left = sorted(p.relative_to(REVISION).as_posix() for p in REVISION.rglob("*") if p.is_file())
            right = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
            self.assertEqual(left, right)
            self.assertEqual([n for n in left if not filecmp.cmp(REVISION / n, out / n, shallow=False)], [])

    def test_h2_fields_recovered_with_field_level_provenance(self):
        samples = rows(H2, "samples")
        positions = [s for s in samples if s["signal"] == "position"]
        self.assertEqual(len(positions), 38)
        self.assertTrue(all(s["orientation"] and s["ros_header"]["frame_id"] == "base_link" for s in positions))
        self.assertTrue(all(s["text_matches_executor_values"] for s in positions))
        q = positions[0]["orientation"]
        self.assertAlmostEqual(q["x"] ** 2 + q["y"] ** 2 + q["z"] ** 2 + q["w"] ** 2, 1.0, places=5)
        self.assertNotIn("roll", json.dumps(q))  # no Euler angles derived
        self.assertEqual(sum(1 for s in samples if s["cli_notice"]), 2)
        commands = rows(H2, "commands")
        replies = [c for c in commands if c["response"]["kind"] == "SERVICE_RESPONSE"]
        echoes = [c for c in commands if c["response"]["kind"] == "TOPIC_PUBLICATION_ECHO"]
        self.assertEqual((len(replies), len(echoes)), (8, 6))
        guided = next(c for c in replies if c["operation"] == "guided")
        self.assertEqual(guided["response"]["reply"]["fields"], {"status": True, "curr_mode": 4})

    def test_durations_separate_wait_from_execution(self):
        d = json.loads((REVISION / "normalized" / H2 / "execution.json").read_text())["durations"]
        second = d["vehicles"][1]["intervals"]
        self.assertGreater(second["queued_before_run"]["value_s"], 250)  # waited for drone_01's run
        self.assertLess(second["execute_node"]["value_s"], second["run_total"]["value_s"])
        self.assertIn("not motion time", second["execute_node"]["meaning"])
        self.assertIsNotNone(d["sequence"]["admission_to_finish"]["value_s"])

    def test_old_formats_stay_compatible_and_explicitly_unknown(self):
        for execution in OLD_FORMAT:
            self.assertEqual(rows(execution, "samples"), [])
            self.assertEqual(rows(execution, "commands"), [])
            d = json.loads((REVISION / "normalized" / execution / "execution.json").read_text())["durations"]
            for vehicle in d["vehicles"]:
                iv = vehicle["intervals"]
                self.assertIsNotNone(iv["execute_node"]["value_s"])
                self.assertIsNone(iv["first_command_to_execute_end"]["value_s"])
                self.assertIn("no operation log", iv["first_command_to_execute_end"]["missing_reason"])
        unconfirmed = json.loads((REVISION / "normalized" / OLD_FORMAT[0] / "execution.json").read_text())["durations"]["sequence"]
        self.assertIsNone(unconfirmed["admission_to_finish"]["value_s"])
        self.assertIn("UNCONFIRMED", unconfirmed["admission_to_finish"]["missing_reason"])

    def test_altered_extracted_value_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(PILOT, Path(tmp) / "pilot")
            copy = Path(tmp) / "pilot_v0_2"
            shutil.copytree(REVISION, copy)
            path = copy / "normalized" / H2 / "samples.jsonl"
            lines = path.read_text().splitlines()
            index = next(i for i, l in enumerate(lines) if '"orientation": {' in l)
            record = json.loads(lines[index])
            record["orientation"]["w"] = 1.0
            lines[index] = json.dumps(record, sort_keys=True, ensure_ascii=False)
            path.write_text("\n".join(lines) + "\n")
            problems = validate_v0_2.validate(copy)
            self.assertTrue(any("orientation w differs" in p for p in problems))



CORRECTION = ROOT / "pilot_v0_2_1"


class CorrectionTest(unittest.TestCase):
    """0.2.1: traceable correction of the flying interval and the clock statement; 0.2 stays as it was."""

    def test_correction_is_valid_and_reproducible(self):
        self.assertEqual(validate_v0_2.validate(CORRECTION), [])
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(PILOT, Path(tmp) / "pilot")
            out = Path(tmp) / "pilot_v0_2_1"
            build_v0_2.build(Path(tmp) / "pilot", out, "0.2.1")
            names = sorted(p.relative_to(CORRECTION).as_posix() for p in CORRECTION.rglob("*") if p.is_file())
            self.assertEqual([n for n in names if not filecmp.cmp(CORRECTION / n, out / n, shallow=False)], [])

    def test_only_the_intended_fields_change(self):
        for jsonl in sorted((REVISION / "normalized").rglob("*.jsonl")):
            rel = jsonl.relative_to(REVISION)
            if rel.name == "executions.jsonl":
                continue
            self.assertTrue(filecmp.cmp(jsonl, CORRECTION / rel, shallow=False), rel)
        for old in sorted((REVISION / "normalized").glob("*/execution.json")):
            a = json.loads(old.read_text())
            b = json.loads((CORRECTION / old.relative_to(REVISION)).read_text())
            self.assertEqual(b["corrects"]["revision"], "0.2")
            self.assertIn("does not show", b["durations"]["clock_note"])
            for doc in (a, b):
                doc.pop("schema"), doc.pop("corrects", None), doc["durations"].pop("clock_note", None)
                for v in doc["durations"]["vehicles"]:
                    v["intervals"].pop("flying_flag_observed")
            self.assertEqual(a, b, old.parent.name)

    def test_flying_is_a_conditional_estimate_never_a_value(self):
        d = json.loads((CORRECTION / "normalized" / H2 / "execution.json").read_text())["durations"]
        for vehicle in d["vehicles"]:
            f = vehicle["intervals"]["flying_flag_observed"]
            self.assertEqual(f["status"], "CONDITIONAL_ESTIMATE")
            self.assertIsNone(f["value_s"])
            self.assertTrue(any(h.startswith("H1:") and "NOT accredited" in h for h in f["hypotheses"]))
            self.assertLess(f["conditional_range_s"]["lower"], f["conditional_range_s"]["upper"])
        drone_02 = d["vehicles"][1]["intervals"]["flying_flag_observed"]["conditional_range_s"]
        self.assertEqual((round(drone_02["lower"], 1), round(drone_02["upper"], 1)), (178.7, 198.6))
        old = json.loads((CORRECTION / "normalized" / OLD_FORMAT[0] / "execution.json").read_text())["durations"]
        self.assertTrue(all(v["intervals"]["flying_flag_observed"]["status"] == "UNKNOWN" for v in old["vehicles"]))


if __name__ == "__main__":
    unittest.main()
