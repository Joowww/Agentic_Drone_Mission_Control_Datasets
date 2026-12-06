"""Pilot checks (standard library unittest): validity, rebuild from raw, re-import and tamper detection.

    python -m unittest discover -s tests -v
The re-import test needs the source repository next to this one (../Agentic_Drone_Mission_Control); it is skipped
otherwise. Everything else uses only this repository.
"""
import filecmp
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import import_pilot  # noqa: E402
import validate_pilot  # noqa: E402

PILOT = ROOT / "pilot"
SOURCE = ROOT.parent / "Agentic_Drone_Mission_Control"


def same_tree(a: Path, b: Path, sub: str) -> list[str]:
    left = sorted(p.relative_to(a / sub).as_posix() for p in (a / sub).rglob("*") if p.is_file())
    right = sorted(p.relative_to(b / sub).as_posix() for p in (b / sub).rglob("*") if p.is_file())
    if left != right:
        return [f"file lists differ under {sub}"]
    return [f"{sub}/{n}" for n in left if not filecmp.cmp(a / sub / n, b / sub / n, shallow=False)]


class PilotTest(unittest.TestCase):
    def test_pilot_is_valid(self):
        self.assertEqual(validate_pilot.validate(PILOT), [])

    def test_rebuild_from_raw_only_is_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "rebuilt"
            import_pilot.main(["normalize", "--pilot", str(PILOT), "--out", str(out)])
            for sub in ("normalized", "reports", "provenance"):
                self.assertEqual(same_tree(PILOT, out, sub), [], sub)

    @unittest.skipUnless(SOURCE.is_dir(), "source repository not present")
    def test_reimport_from_source_is_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "pilot"
            import_pilot.import_pilot(SOURCE, out)
            for sub in ("raw", "normalized", "reports", "provenance"):
                self.assertEqual(same_tree(PILOT, out, sub), [], sub)
            self.assertEqual((PILOT / "SHA256SUMS").read_bytes(), (out / "SHA256SUMS").read_bytes())

    def test_tampered_copy_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "pilot"
            shutil.copytree(PILOT, copy)
            report = next((copy / "raw").rglob("report.json"))
            report.write_bytes(b" " + report.read_bytes())  # still valid JSON, different bytes
            problems = validate_pilot.validate(copy)
            self.assertTrue(any("SHA256SUMS" in p for p in problems) and any("inventory" in p for p in problems))


if __name__ == "__main__":
    unittest.main()
