"""multivehicle_v1 checks (standard library unittest): integrity, consistency, split groups and rebuild.

    python3 -m unittest tests.test_multivehicle_v1 -v
The rebuild test needs the source runs next to this repository; it is skipped otherwise.
"""
import csv
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_multivehicle_v1 as b  # noqa: E402

DS = ROOT / "multivehicle_v1"
SRC = ROOT.parent / "Agentic_Drone_Mission_Control" / "evaluation" / "multivehicle_sitl_runs"
DEMO = Path.home() / "tfg-multivehicle-demo-runs" / "runs"


def rows(name):
    return list(csv.DictReader((DS / name).open()))


class MultivehicleV1(unittest.TestCase):
    def test_outputs_match_the_manifest(self):
        m = json.loads((DS / "manifest.json").read_text())
        for rel, digest in m["outputs"].items():
            self.assertEqual(hashlib.sha256((DS / rel).read_bytes()).hexdigest(), digest, rel)

    def test_every_vehicle_run_belongs_to_one_execution_and_has_its_telemetry(self):
        ex = {r["execution_id"]: r for r in rows("executions.csv")}
        vr = rows("vehicle_runs.csv")
        self.assertEqual(len(vr), sum(int(r["n_vehicles"]) for r in ex.values()))
        for v in vr:
            self.assertIn(v["execution_id"], ex)
            if v["telemetry_file"]:
                with (DS / v["telemetry_file"]).open() as fh:
                    self.assertEqual(sum(1 for _ in fh) - 1, int(v["telemetry_rows"]))

    def test_split_group_is_the_mission_and_all_data_is_sitl(self):
        for r in rows("executions.csv"):
            self.assertEqual(r["split_group"], r["mission_id"])
            self.assertEqual(r["data_kind"], "REAL_SITL")

    def test_completed_counts_agree_with_vehicle_statuses(self):
        vr = rows("vehicle_runs.csv")
        for r in rows("executions.csv"):
            done = sum(1 for v in vr if v["execution_id"] == r["execution_id"] and v["status"] == "COMPLETED")
            self.assertEqual(done, int(r["vehicles_completed"]))

    def test_no_local_paths_leak(self):
        for p in DS.rglob("*.json"):
            self.assertNotIn("/home/", p.read_text(), p)

    @unittest.skipUnless(SRC.is_dir() and DEMO.is_dir(), "source runs not available")
    def test_rebuild_is_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = b.build(Path(tmp) / "v1", [SRC / "runs", DEMO], [SRC / "ANNOTATIONS.json"])
            self.assertEqual(m["outputs"], json.loads((DS / "manifest.json").read_text())["outputs"])


if __name__ == "__main__":
    unittest.main()
