"""Mutation tests for the read-only audit of published demo data."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from audit import audit, main


class DemoAuditTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for file in ("early.csv", "knowledge.csv", "skew.csv", "metrics.csv", "report.json", "review.json"):
            shutil.copyfile(Path(__file__).resolve().with_name(file), self.root / file)

    def mutate(self, file, change):
        path = self.root / file
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_passing_audit_is_not_release_approval(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["--directory", str(self.root), "--json"]), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result["audit"], "PASS")
        self.assertEqual(result["scenarios"]["knowledge"], {"experiment": "SHIP", "release": "BLOCK"})

    def test_missing_input(self):
        (self.root / "skew.csv").unlink()
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["--directory", str(self.root), "--json"]), 1)
        self.assertEqual(json.loads(output.getvalue())["audit"], "FAIL")

    def test_csv_duplicate_user(self):
        path = self.root / "early.csv"
        lines = path.read_text(encoding="utf-8").splitlines()
        lines[2] = lines[1]
        path.write_text("\n".join(lines), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "user/segment"):
            audit(self.root)

    def test_confidence_interval(self):
        self.mutate("report.json", lambda obj: obj[0]["metrics"][0].update(lo=0))
        with self.assertRaisesRegex(ValueError, "durable.lo"):
            audit(self.root)

    def test_csv_drift(self):
        path = self.root / "metrics.csv"
        rows = path.read_text(encoding="utf-8").splitlines()
        fields = rows[1].split(",")
        fields[6] = "nan"
        rows[1] = ",".join(fields)
        path.write_text("\n".join(rows), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "metrics.csv early.durable.delta"):
            audit(self.root)

    def test_small_p_not_rounded_to_zero(self):
        self.mutate("report.json", lambda obj: obj[2].update(srm_p=0))
        with self.assertRaisesRegex(ValueError, "skew.srm_p"):
            audit(self.root)

    def test_lost_issue(self):
        self.mutate("review.json", lambda obj: obj["checks"]["tooltrace"]["reasons"].pop())
        with self.assertRaisesRegex(ValueError, "tooltrace"):
            audit(self.root)

    def test_duplicated_gap(self):
        def repeat_gap(obj):
            reasons = obj["checks"]["packetledger"]["reasons"]
            gaps = [r for r in reasons if r["code"] == "SEQUENCE_GAP"]
            gaps[1]["detail"] = gaps[0]["detail"]
        self.mutate("review.json", repeat_gap)
        with self.assertRaisesRegex(ValueError, "gap IDs"):
            audit(self.root)

    def test_unjustified_release(self):
        self.mutate("review.json", lambda obj: obj["experiments"][1].update(release="SHIP"))
        with self.assertRaisesRegex(ValueError, "review.json"):
            audit(self.root)


if __name__ == "__main__":
    unittest.main()
