import csv
import io
import json
import math
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path

import liftcheck as lc


def balanced(n=200):
    return [lc.Exposure(f"{arm}-{i}", arm, "support", int(i % 2 == 0), 0, 75, 48)
            for arm in "AB" for i in range(n)]


class InferenceTests(unittest.TestCase):
    def test_wilson_reference(self):
        lo, hi = lc.wilson(50, 100)
        self.assertAlmostEqual(lo, 0.40383153)
        self.assertAlmostEqual(hi, 0.59616847)

    def test_zero_events_still_have_uncertainty(self):
        a, b, lo, hi = lc.proportions(0, 100, 0, 100)
        self.assertEqual((a, b), (0, 0))
        self.assertAlmostEqual(lo, -0.0369935)
        self.assertAlmostEqual(hi, -lo)

    def test_swap_reverses_interval_for_unequal_arms(self):
        a, b, lo, hi = lc.proportions(7, 75, 1, 28)
        rb, ra, rlo, rhi = lc.proportions(1, 28, 7, 75)
        self.assertEqual((a, b), (ra, rb))
        self.assertAlmostEqual(hi, -rlo)
        self.assertAlmostEqual(lo, -rhi)

    def test_cost_fen_to_yuan_and_unpooled_variance(self):
        x, y = balanced(1)
        a, b, lo, hi = lc.costs([x, replace(x, cost_fen=275)], [y, y])
        self.assertEqual((a, b), (1.75, 0.75))
        self.assertAlmostEqual(lo, -1 - lc.Z)
        self.assertAlmostEqual(hi, -1 + lc.Z)

    def test_srm(self):
        self.assertEqual(lc.srm_pvalue(500, 500), 1)
        self.assertAlmostEqual(lc.srm_pvalue(45, 55), 0.317310508)
        self.assertLess(lc.srm_pvalue(400, 600), 0.001)

    def test_threshold_contact_requires_review(self):
        for spec in lc.METRICS:
            if spec.limit is not None:
                self.assertEqual(lc.grade(spec, spec.limit, spec.limit + 0.1), "uncertain")
                self.assertEqual(lc.grade(spec, spec.limit - 0.1, spec.limit), "uncertain")


    def test_roundoff_on_both_sides_of_every_limit(self):
        for spec in lc.METRICS:
            if spec.limit is None:
                continue
            for edge in (math.nextafter(spec.limit, -math.inf), spec.limit,
                         math.nextafter(spec.limit, math.inf)):
                with self.subTest(metric=spec.key, edge=edge):
                    self.assertEqual(lc.grade(spec, edge, edge), "uncertain")
                    self.assertEqual(lc.grade(spec, edge, edge + 0.1), "uncertain")
                    self.assertEqual(lc.grade(spec, edge - 0.1, edge), "uncertain")


class ExperimentTests(unittest.TestCase):
    def test_invalid_rows_fail_closed(self):
        rows = balanced()
        for edit in [dict(closed=0, reopened=1), dict(closed=2), dict(reopened=-1),
                     dict(cost_fen=-10), dict(hours_observed=47), dict(arm="C"),
                     dict(user_id="B-100"), dict(segment="bad\nsegment")]:
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                lc.analyze([replace(rows[0], **edit), *rows[1:]])

    def test_maturity_is_not_an_outcome_filter(self):
        rows = balanced()
        rows[0] = replace(rows[0], closed=0, hours_observed=47)
        with self.assertRaisesRegex(ValueError, "48"):
            lc.analyze(rows)

    def test_sample_floor_and_minimum_data(self):
        with self.assertRaises(ValueError):
            lc.analyze(balanced(1))
        self.assertEqual(lc.analyze(balanced(199))["decision"], "HOLD")
        self.assertEqual(lc.analyze(balanced(200))["decision"], "HOLD")

    def test_sparse_segment_stays_in_denominator(self):
        rows = balanced()
        rows[0] = replace(rows[0], segment="tiny")
        report = lc.analyze(rows)
        self.assertEqual(report["omitted_segments"], ["tiny"])
        self.assertEqual(report["n_a"], 200)
        self.assertEqual(report["segments"][0]["n_a"], 199)

    def test_accounting_identity_and_orientation(self):
        report = lc.analyze(lc.simulate("early"))
        self.assertEqual(report["decision"], "BLOCK")
        durable, closed, reopen, cost = report["metrics"]
        self.assertEqual([m["status"] for m in report["metrics"]],
                         ["pass", "info", "fail", "pass"])
        self.assertLess(cost["delta"], 0)
        for column in ("a", "b", "delta"):
            self.assertAlmostEqual(closed[column] - reopen[column], durable[column])
        for group in report["segments"]:
            self.assertTrue(all(m["status"] == "info" for m in group["metrics"]))

    def test_srm_overrides_positive_metrics(self):
        report = lc.analyze(lc.simulate("skew"))
        self.assertEqual(report["decision"], "INVALID")
        self.assertEqual(report["metrics"][0]["status"], "pass")

    def test_knowledge_release_passes(self):
        self.assertEqual(lc.analyze(lc.simulate("knowledge"))["decision"], "SHIP")

    def test_repeated_simulation_is_identical(self):
        self.assertEqual(list(lc.simulate("early", 25)), list(lc.simulate("early", 25)))


class FileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.raw = self.root / "sample.csv"

    def test_strict_csv_schema(self):
        header = ",".join(lc.FIELDS)
        for value in [header + ",extra", header + ",arm", header + "\nx,A,sales,1,0,1.2,48",
                      header + "\nx,A,sales,1,0,10", header + "\n,A,sales,1,0,20,48"]:
            self.raw.write_text(value, encoding="utf-8")
            with self.assertRaises(ValueError):
                list(lc.read_csv(self.raw))

    def test_output_does_not_contain_user_ids_or_inject_markup(self):
        segment = "</script><script>bad()</script>"
        rows = [replace(r, segment=segment) for r in balanced(5)]
        rows[0] = replace(rows[0], user_id="hidden-123")
        report = lc.analyze(rows)
        html = lc.render([report])
        self.assertNotIn(segment, html)
        self.assertNotIn("hidden-123", html)
        self.assertNotIn("__REPORTS__", html)
        self.assertNotIn("hidden-123", json.dumps(report))

    def test_cli_gate_and_artifact_consistency(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(lc.main(["demo", "--out", str(self.root)]), 0)
            many = json.loads((self.root / "report.json").read_text(encoding="utf-8"))
            for code, expected, demo in zip(lc.SCENARIOS, [1, 0, 1], many):
                path = self.root / f"{code}.csv"
                out = self.root / code
                status = lc.main(["analyze", str(path), "--check", "--out", str(out)])
                self.assertEqual(status, expected)
                report, = json.loads((out / "report.json").read_text(encoding="utf-8"))
                self.assertEqual(report["metrics"], demo["metrics"])
                with (out / "metrics.csv").open(encoding="utf-8", newline="") as handle:
                    rows = list(csv.DictReader(handle))
                self.assertEqual(len(rows), 4)
                self.assertEqual(rows[0]["decision"], demo["decision"])
                self.assertEqual(float(rows[0]["delta"]), demo["metrics"][0]["delta"])

    def test_fixed_price_gate_through_csv_and_cli(self):
        out = self.root / "decision"
        for price_a, price_b, expected in ((20, 24, "SHIP"), (20, 25, "HOLD"),
                                            (20, 26, "BLOCK"), (9999999995, 10**10, "HOLD")):
            with self.subTest(prices=(price_a, price_b)), redirect_stdout(io.StringIO()):
                rows = (lc.Exposure(f"{arm}-{i}", arm, "support", int(i < closed), 0, price, 48)
                        for arm, closed, price in (("A", 500, price_a), ("B", 700, price_b))
                        for i in range(1000))
                lc.save_csv(self.raw, rows)
                status = lc.main(["analyze", str(self.raw), "--check", "--out", str(out)])
                report, = json.loads((out / "report.json").read_text(encoding="utf-8"))
                self.assertEqual(status, int(expected != "SHIP"))
                self.assertEqual(report["decision"], expected)
                cost = report["metrics"][-1]
                for key in ("delta", "lo", "hi"):
                    self.assertEqual(cost[key], (price_b - price_a) / 100)
                if expected == "HOLD":
                    self.assertEqual(cost["status"], "uncertain")

    def test_no_overwrite_of_input(self):
        path = self.root / "metrics.csv"
        lc.save_csv(path, balanced())
        before = path.read_bytes()
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            lc.main(["analyze", str(path), "--out", str(self.root)])
        self.assertEqual(error.exception.code, 2)
        self.assertEqual(before, path.read_bytes())


if __name__ == "__main__":
    unittest.main()
