import unittest

from family_slowdown import study_rows


class FamilySlowdownTest(unittest.TestCase):
    def test_per_family_ratios_trim_each_seed_and_count_copies(self):
        families = [str(i) for i in range(9)] + ["pressure-copy2/0"]
        times = {family: 10 * (i + 1) for i, family in enumerate(families)}
        births = {42: {f: i * 1_000_000 for i, f in enumerate(families)},
                  43: {f: (i + 5) % 10 * 1_000_000 for i, f in enumerate(families)}}
        refs = {"published": {str(i): 10 * (i + 1) for i in range(9)}}
        rows = study_rows({(seed, "fcfs"): times for seed in births}, births, refs)
        ix = {(r["seed"], r["population"]): r for r in rows}
        full = ix["pooled", "all"]
        self.assertEqual(full["family_observations"], 20)
        self.assertEqual(full["mean_published_slowdown"], 1.9)
        self.assertEqual(full["median_published_slowdown"], 1)
        self.assertEqual(full["p99_published_slowdown"], 10)
        self.assertEqual(full["batch_s"], (109 + 104) / 2)
        trimmed = ix["pooled", "middle_by_arrival"]
        self.assertEqual(trimmed["family_observations"], 16)
        self.assertEqual(trimmed["mean_published_slowdown"], 25 / 16)
        self.assertEqual(trimmed["batch_s"], "")
        self.assertEqual(ix[42, "middle_by_arrival"]["mean_published_slowdown"], 1)
        self.assertEqual(ix[43, "middle_by_arrival"]["mean_published_slowdown"], 17 / 8)
