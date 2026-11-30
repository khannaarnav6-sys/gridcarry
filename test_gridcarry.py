from datetime import date, timedelta
from itertools import product
from pathlib import Path
import unittest
import numpy as np
from gridcarry import Battery, Dispatch, score, plan_day, block_ci
from ingest import load

DATA = Path("data")


class DispatchTests(unittest.TestCase):
    def test_manual_two_hour_cycle(self):
        b = Battery(capacity_mwh=.9, step_mwh=.1, roundtrip=.81, wear_per_export_mwh=5)
        run = Dispatch(b).optimize([20, 80])
        self.assertAlmostEqual(run[0][0], 1)
        self.assertAlmostEqual(run[1][1], .81)
        self.assertAlmostEqual(score(run, [20, 80], 5)["net"], .81 * 75 - 20)

    def test_small_problem_matches_exhaustive_enumeration(self):
        b = Battery(capacity_mwh=2, step_mwh=1, roundtrip=1, wear_per_export_mwh=3)
        m = Dispatch(b)
        prices = [-15, -20, 50, 70, -30, 22]
        out = score(m.optimize(prices), prices, 3)["net"]
        candidates = [score(m.actions(np.array((0, *x, 0))), prices, 3)["net"]
                      for x in product(range(3), repeat=5)
                      if all(abs(i-j) <= 1 for i,j in zip((0,*x),(*x,0)))]
        self.assertAlmostEqual(out, max(candidates))

    def test_negative_price_has_no_simultaneous_charging_and_export(self):
        b = Battery()
        m = Dispatch(b)
        a = m.optimize([-400, -300, 25, 100, 90, 80])
        self.assertTrue(np.all(a[0] * a[1] == 0))
        self.assertTrue(np.all(a[0] <= 1 + 1e-9))
        self.assertTrue(np.all(a[1] <= 1 + 1e-9))
        self.assertEqual((a[2][0], a[2][-1]), (0, 0))
        self.assertLessEqual(a[2].max(), 4)

    def test_empty_clock_plan_and_energy_conservation(self):
        b = Battery()
        for p in (Dispatch(b).fixed(), Dispatch(b).optimize(np.sin(np.arange(24)) * 30)):
            self.assertAlmostEqual(p[1].sum(), b.roundtrip * p[0].sum())
            self.assertEqual(p[2][0], p[2][-1])

    def test_no_spread_no_profit(self):
        m = Dispatch(Battery())
        result = m.optimize(np.repeat(50, 24))
        self.assertAlmostEqual(result[0].sum(), 0)
        self.assertAlmostEqual(result[1].sum(), 0)

    def test_mutating_unavailable_prices_cannot_change_causal_plans(self):
        day = date(2025, 7, 1)
        da = 55 + 35 * np.cos(np.arange(24) / 3)
        history = {day-timedelta(days=i): (da, da + i/10) for i in range(60)}
        model = Dispatch(Battery())
        a = plan_day(day, da, history, model)
        for offset in (-1, 0, 1):
            history[day+timedelta(days=offset)] = (np.zeros(24), np.repeat(10_000, 24))
        b = plan_day(day, da, history, model)
        for key in a:
            for x, y in zip(a[key], b[key]):
                np.testing.assert_array_equal(x, y)

    def test_paired_interval_is_reproducible(self):
        self.assertEqual(block_ci(np.repeat(4.5, 21)), [4.5, 4.5])

    def test_invalid_roundtrip_is_rejected(self):
        with self.assertRaises(ValueError):
            Dispatch(Battery(roundtrip=1.1))


@unittest.skipUnless(len(list(DATA.glob("*.zip"))) == 40, "requires official pinned archives")
class SourceTests(unittest.TestCase):
    def test_official_archive_counts_and_daylight_saving(self):
        series, excluded = load(DATA)
        self.assertEqual({k: len(v) for k, v in series.items()}, {"N.Y.C.":603, "CAPITL":603})
        self.assertEqual([e["date"] for e in excluded],
                         ["2024-11-03", "2025-03-09", "2025-11-02", "2026-03-08"])
        self.assertEqual(series["N.Y.C."][date(2025, 1, 1)][0][0], 37.11)


if __name__ == "__main__":
    unittest.main()
