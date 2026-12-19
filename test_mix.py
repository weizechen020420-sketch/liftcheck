"""Independent arithmetic and failure cases for the SQLite case-mix report."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from liftcheck import Exposure
import mix


def sample(*cells):
    """Input tuples are arm, segment, users, durable, reopened, cost per user in fen."""
    result = []
    for arm, segment, n, durable, reopen, fen in cells:
        for i in range(n):
            result.append(Exposure(str(len(result)), arm, segment, int(i < durable+reopen),
                                   int(durable <= i < durable+reopen), fen, 48))
    return result


class MixTests(unittest.TestCase):
    def test_all_assigned_denominator_and_currency_units(self):
        stats = mix.analyze(sample(("A", "X", 200, 100, 40, 120), ("B", "X", 200, 120, 10, 100)))
        self.assertEqual(stats["bridge"], dict(within_resolved=100., mix_resolved=0.,
                                                within_reopened=-150., within_cny=-200.))
        self.assertEqual(stats["raw_resolved"], 100.)

    def test_pure_mix_shift(self):
        # Stable conditional rates. Only the share receiving simple tickets moves.
        stats = mix.analyze(sample(("A", "easy", 120, 120, 0, 0), ("A", "hard", 80, 0, 0, 0),
                                   ("B", "easy", 100, 100, 0, 0), ("B", "hard", 100, 0, 0, 0)))
        self.assertEqual(stats["raw_resolved"], -100.)
        self.assertEqual(stats["bridge"]["within_resolved"], 0.)
        self.assertEqual(stats["bridge"]["mix_resolved"], -100.)
        self.assertEqual(stats["flags"], [])

    def test_same_reference_mix_even_when_arm_sizes_differ(self):
        stats = mix.analyze(sample(("A", "X", 100, 0, 0, 0), ("A", "Y", 100, 0, 0, 0),
                                   ("B", "X", 132, 132, 0, 0), ("B", "Y", 88, 0, 0, 0)))
        self.assertEqual(stats["bridge"]["within_resolved"], 550.)
        self.assertEqual(stats["bridge"]["mix_resolved"], 50.)
        self.assertEqual(stats["raw_resolved"], 600.)

    def test_simpson_reversal_is_flagged(self):
        stats = mix.analyze(sample(("A", "X", 120, 108, 0, 0), ("A", "Y", 80, 8, 0, 0),
                                   ("B", "X", 100, 91, 0, 0), ("B", "Y", 100, 11, 0, 0)))
        self.assertEqual(stats["flags"], ["direction_reversal"])
        self.assertEqual(stats["raw_resolved"], -70.)
        self.assertEqual(stats["bridge"]["within_resolved"], 10.)
        self.assertEqual(stats["bridge"]["mix_resolved"], -80.)

    def test_balanced_overall_can_mask_segment_imbalance(self):
        stats = mix.analyze(sample(("A", "X", 180, 50, 0, 0), ("A", "Y", 20, 10, 0, 0),
                                   ("B", "X", 20, 10, 0, 0), ("B", "Y", 180, 50, 0, 0)))
        self.assertEqual(stats["flags"], ["segment_allocation"])
        self.assertIsNone(stats["bridge"])
        self.assertTrue(all(r["split_warning"] for r in stats["segments"]))

    def test_unmatched_segment_is_retained_and_estimates_held(self):
        stats = mix.analyze(sample(("A", "X", 200, 100, 0, 0),
                                   ("B", "X", 199, 100, 0, 0), ("B", "Y", 1, 1, 0, 0)))
        self.assertEqual(stats["flags"], ["missing_arm_in_segment"])
        self.assertIsNone(stats["bridge"])
        self.assertEqual(stats["segments"][1]["a_n"], 0)
        self.assertIsNone(stats["segments"][1]["a_durable"])
        self.assertIsNone(stats["segments"][0]["within_resolved"])

    def test_small_arm_withholds_the_bridge(self):
        stats = mix.analyze(sample(("A", "X", 199, 100, 0, 0), ("B", "X", 200, 100, 0, 0)))
        self.assertEqual(stats["flags"], ["small_arm"])
        self.assertIsNone(stats["bridge"])

    def test_duplicate_and_partial_outcomes_fail(self):
        rows = sample(("A", "X", 10, 0, 0, 0), ("B", "Y", 10, 0, 0, 0))
        for bad in (rows[0], Exposure("new", "A", "X", 0, 0, 10, 47),
                    Exposure("new", "A", "X", 0, 1, 10, 48)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                mix.analyze(rows + [bad])

    def test_unknown_segment_does_not_change_query_or_markdown(self):
        odd = "X | [bad](url)'; DROP TABLE exposures"
        rows = sample(("B", odd, 200, 150, 0, 0), ("A", odd, 200, 110, 0, 0))
        stats = mix.analyze(rows)
        self.assertEqual(stats, mix.analyze(reversed(rows)))
        self.assertNotIn(odd, mix.render({"input": stats}))
        self.assertEqual(stats["segments"][0]["segment"], odd)


class PublishedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = mix.build()

    def test_rebuild_and_allocation_gate(self):
        for name, content in mix.outputs(self.data).items():
            self.assertEqual((mix.ROOT / name).read_bytes(), content)
        self.assertEqual(self.data["skew"]["flags"], ["allocation", "segment_allocation"])
        self.assertIsNone(self.data["skew"]["bridge"])
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()), patch.object(mix, "build", return_value=self.data):
            self.assertEqual(mix.main(["--check"]), 0)
            self.assertEqual(mix.main(["--check", "--enforce"]), 1)

    def test_bridge_uses_correct_weights_and_reconciles(self):
        for name in ("early", "knowledge"):
            result = self.data[name]
            bridge = result["bridge"]
            self.assertAlmostEqual(result["raw_resolved"], bridge["within_resolved"]+bridge["mix_resolved"], places=5)
            self.assertAlmostEqual(sum(r["reference_share"] for r in result["segments"]), 1., places=5)
            self.assertEqual(result["largest_contributor"], "Payment issues")
        self.assertGreater(self.data["early"]["bridge"]["within_reopened"], 90)
        self.assertLess(self.data["knowledge"]["bridge"]["within_reopened"], 0)

    def test_check_rejects_stale_report_without_writing(self):
        with TemporaryDirectory() as folder, patch.object(mix, "ROOT", Path(folder)), \
                patch.object(mix, "build", return_value=self.data), redirect_stderr(StringIO()):
            for name, content in mix.outputs(self.data).items():
                (Path(folder) / name).write_bytes(content)
            saved = Path(folder) / "BRIEF.md"
            saved.write_bytes(b"stale")
            self.assertEqual(mix.main(["--check"]), 2)
            self.assertEqual(saved.read_bytes(), b"stale")

    def test_single_input_export_and_no_overwrite(self):
        with TemporaryDirectory() as folder, redirect_stderr(StringIO()):
            out = Path(folder) / "export"
            args = ["--input", str(mix.ROOT / "knowledge.csv"), "--out", str(out), "--enforce"]
            self.assertEqual(mix.main(args), 0)
            self.assertEqual(json.loads((out/"mix.json").read_bytes()), {"input": self.data["knowledge"]})
            self.assertEqual(mix.main(args), 2)
