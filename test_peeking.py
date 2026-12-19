"""Checks for the separate, synthetic repeated-looks demonstration."""
import itertools
import json
from math import comb, fsum, prod
import unittest

import peeking as pk


class RepeatedLooks(unittest.TestCase):
    def test_boundary_is_least_valid_integer(self):
        for n in (1, 4, 10, 100):
            for looks in pk.PLANS:
                d = pk.boundary(n, looks)
                def tail(k):
                    return sum(comb(2*n, i) for i in range(2*n+1) if abs(i-n) >= k)
                self.assertLessEqual(tail(d) * 20 * looks, 4**n)
                self.assertGreater(tail(d-1) * 20 * looks, 4**n)
        self.assertEqual(pk.boundary(1), 2)

    def test_invalid_settings(self):
        for args in [(0, 1), (1, 0), (-1, 1), (100001, 2), (1000, 2**32)]:
            trials, seed = args
            if not seed:
                self.assertRaises(ValueError, pk.boundary, trials, seed)
            else:
                self.assertRaises(ValueError, pk.simulate, trials, seed)
        self.assertRaises(ValueError, pk.schedule, 3, True)
        self.assertRaises(ValueError, pk.increment, 0, .5)
        self.assertRaises(ValueError, pk.increment, 10, 1)

    def test_schedules_are_nested_in_batch_grid(self):
        for m in pk.PLANS:
            raw, adjusted = pk.schedule(m, False), pk.schedule(m, True)
            self.assertEqual([s for s, _ in raw], list(range(pk.STEPS//m, pk.STEPS+1, pk.STEPS//m)))
            self.assertEqual(raw[-1], pk.schedule(1, False)[0])
            for (i, a), (j, b) in zip(raw, adjusted):
                self.assertEqual(i, j)
                self.assertLessEqual(a, b)

    def test_crossing_is_two_sided_and_only_at_scheduled_steps(self):
        plan = [(2, 7), (4, 9)]
        self.assertEqual(pk.crossing([8, -7, 2, 10], plan), 2)
        self.assertEqual(pk.crossing([-8, 6, 0, 9], plan), 4)
        self.assertIsNone(pk.crossing([8, 6, 12, -8], plan))

    def test_random_stream_is_local_and_repeatable(self):
        a = list(pk.sample_paths(4, 17, .52))
        b = list(pk.sample_paths(4, 18, .52))
        self.assertNotEqual(a, b)
        self.assertEqual(a, list(pk.sample_paths(4, 17, .52)))
        for path in a:
            self.assertEqual(len(path), pk.STEPS)
            self.assertTrue(all(abs(v-u) <= pk.BATCH for u, v in zip([0]+path, path)))

    def test_increment_mean_and_mass(self):
        for q in (.5, .52):
            pmf = pk.increment(pk.BATCH, q)
            self.assertAlmostEqual(fsum(pmf), 1)
            self.assertAlmostEqual(fsum((i-pk.BATCH)*p for i, p in enumerate(pmf)), pk.BATCH*(2*q-1))
            self.assertEqual(pk.cdf(pmf)[-1], 1)

    def test_recursive_absorption_matches_enumerating_individual_outcomes(self):
        # Each pair is (A success, B success). No pmf or sampling routines in the oracle.
        plan = [(1, 2), (2, 2), (4, 2)]
        for q in (.5, .52):
            expected = [0., 0., 0.]
            for bits in itertools.product((0, 1), repeat=8):
                probability = prod(q if v == i % 2 else 1-q for i, v in enumerate(bits))
                for j, (s, threshold) in enumerate(plan):
                    if abs(sum(bits[1:2*s:2])-sum(bits[:2*s:2])) >= threshold:
                        expected[j] += probability
                        break
            for a, b in zip(expected, pk.propagate(plan, pk.increment(1, q))):
                self.assertAlmostEqual(a, b, places=13)

    def test_wilson_endpoints(self):
        self.assertEqual(pk.interval(0, 20)[0], 0)
        self.assertEqual(pk.interval(20, 20)[1], 1)
        self.assertEqual(pk.interval(5, 10), [.23659309, .76340691])

    def test_summarize_charges_full_cost_for_non_hits(self):
        paths = [[0]*20, [-1]+[0]*19, [0]*19+[100], [1]+[0]*18+[100]]
        stats = pk.summarize(paths, [(1, 1), (20, 2)], pk.increment(1, .5))
        self.assertEqual(stats["first_hits"], [2, 1])
        self.assertEqual(stats["lost_at_fixed_end"], 1)
        self.assertEqual(stats["mean_per_arm"], 1050)


class SavedReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((pk.HERE / "peeking.json").read_text(encoding="utf-8"))

    def test_one_look_matches_fixed(self):
        for case in ("null", "effect"):
            row = self.data[case]["rows"][0]
            self.assertEqual(row["raw"], self.data[case]["fixed"])
            self.assertEqual(row["adjusted"], row["raw"])

    def test_replay_and_error_control(self):
        for case in ("null", "effect"):
            fixed = self.data[case]["fixed"]["rejection_count"]
            for row in self.data[case]["rows"]:
                raw, adj = row["raw"], row["adjusted"]
                self.assertEqual(raw["rejection_count"]-fixed, raw["lost_at_fixed_end"])
                self.assertGreaterEqual(raw["rejection_count"], adj["rejection_count"])
                if case == "null":
                    self.assertLessEqual(adj["rejection_probability"], .05)
                for method in (raw, adj):
                    self.assertEqual(sum(method["first_hits"]), method["rejection_count"])
                    self.assertAlmostEqual(fsum(method["first_probabilities"]), method["rejection_probability"], places=8)

    def test_html_uses_saved_data(self):
        self.assertEqual(pk.render(self.data), (pk.HERE / "peeking.html").read_text(encoding="utf-8"))
        self.assertNotIn("__EXPERIMENT__", pk.render(self.data))
        self.assertNotIn("</script><script>", pk.render({"tag": "</script><script>"}))


if __name__ == "__main__":
    unittest.main()
