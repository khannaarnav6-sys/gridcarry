"""Offline battery dispatch experiment on NYISO zonal energy prices."""
from __future__ import annotations
import argparse
import csv
import json
from dataclasses import dataclass, asdict
from datetime import date, timedelta
from pathlib import Path
import numpy as np
from ingest import load

STRATEGIES = ("fixed clock", "day-ahead signal", "risk-adjusted signal", "hindsight")
PERIODS = {"2025": (date(2025, 1, 1), date(2025, 12, 31)),
           "2026 H1": (date(2026, 1, 1), date(2026, 6, 30))}
EPS = 1e-9


@dataclass(frozen=True)
class Battery:
    capacity_mwh: float = 4.0  # internal energy
    power_mw: float = 1.0      # each direction at grid interconnection
    roundtrip: float = 0.90
    wear_per_export_mwh: float = 10.0
    step_mwh: float = 0.05


class Dispatch:
    def __init__(self, b):
        if not (0 < b.roundtrip <= 1 and b.step_mwh > 0 and b.power_mw > 0 and
                b.capacity_mwh > 0 and b.wear_per_export_mwh >= 0):
            raise ValueError("Invalid battery configuration")
        n = round(b.capacity_mwh / b.step_mwh)
        if n == 0 or not np.isclose(n * b.step_mwh, b.capacity_mwh):
            raise ValueError("Energy capacity must be a positive integer number of steps")
        self.b = b
        self.level = np.arange(n + 1) * b.step_mwh
        delta = self.level[None, :] - self.level[:, None]
        eta = np.sqrt(b.roundtrip)
        self.buy = np.maximum(delta, 0) / eta
        self.sell = np.maximum(-delta, 0) * eta
        self.feasible = (self.buy <= b.power_mw + EPS) & (self.sell <= b.power_mw + EPS)

    def optimize(self, buy_price, sell_price=None):
        """Exact backward induction on the specified discrete state/action grid."""
        if sell_price is None:
            sell_price = buy_price
        buy_price, sell_price = [np.asarray(p, dtype=float) for p in (buy_price, sell_price)]
        if (buy_price.ndim != 1 or not buy_price.size or buy_price.shape != sell_price.shape or
                not np.isfinite([buy_price, sell_price]).all()):
            raise ValueError("Provide matching non-empty finite price vectors")
        n = len(buy_price)
        value = np.full(self.level.size, -np.inf)
        value[0] = 0.0
        decisions = np.empty((n, len(value)), dtype=np.int32)
        for t in range(n - 1, -1, -1):
            gross = self.sell * (sell_price[t] - self.b.wear_per_export_mwh) - self.buy * buy_price[t]
            q = np.where(self.feasible, gross + value[None, :], -np.inf)
            # Prefer to hold the same state if tied, rather than introduce pointless cycling.
            best = np.argmax(q, axis=1)
            best_val = np.max(q, axis=1)
            idx = np.arange(self.level.size)
            best = np.where(q[idx, idx] >= best_val, idx, best)
            decisions[t] = best
            value = best_val
        state = np.zeros(n + 1, dtype=np.int32)
        for t in range(n):
            state[t + 1] = decisions[t, state[t]]
        return self.actions(state)

    def actions(self, state):
        if state[0] != 0 or state[-1] != 0 or not np.all(self.feasible[state[:-1], state[1:]]):
            raise AssertionError("Schedule violates SoC or power limits")
        return self.buy[state[:-1], state[1:]], self.sell[state[:-1], state[1:]], self.level[state]

    def fixed(self):
        state = np.zeros(25, dtype=np.int32)
        max_charge = np.flatnonzero(self.feasible[0])[-1]
        for t in range(24):
            next_state = state[t]
            if 2 <= t < 6:
                next_state = min(len(self.level) - 1, next_state + max_charge)
            if 17 <= t < 21:
                next_state = np.flatnonzero(self.feasible[next_state])[0]
            state[t + 1] = next_state
        return self.actions(state)


def plan_day(day, da, history, model, *, risk_fraction=0.5):
    """The live-style branch has no argument for today's real-time prices."""
    latest = day - timedelta(days=2)
    first = day - timedelta(days=57)
    errors = [rt - ref for prior, (ref, rt) in history.items() if first <= prior <= latest]
    if len(errors) < 48:
        raise ValueError(f"{day}: inadequate trailing data")
    lower, center, upper = np.quantile(errors, [.25, .5, .75], axis=0)
    buy = da + center + risk_fraction * (upper - center)
    sell = da + center - risk_fraction * (center - lower)
    return {"fixed clock": model.fixed(), "day-ahead signal": model.optimize(da),
            "risk-adjusted signal": model.optimize(buy, sell)}


def score(actions, realized, wear):
    charge, discharge, _ = actions
    wear_cost = float(wear * discharge.sum())
    gross = float(np.dot(discharge - charge, realized))
    return {"net": gross - wear_cost, "gross": gross, "wear": wear_cost,
            "charged": float(charge.sum()), "discharged": float(discharge.sum())}


def evaluate(series, battery):
    series = {d: tuple(np.asarray(p) for p in curves) for d, curves in series.items()}
    model = Dispatch(battery)
    output = []
    for start, end in PERIODS.values():
        for day in sorted(d for d in series if start <= d <= end):
            da, rt = series[day]
            plans = plan_day(day, da, series, model)
            plans["hindsight"] = model.optimize(rt)
            for name, actions in plans.items():
                output.append({"date": day.isoformat(), "strategy": name,
                               **score(actions, rt, battery.wear_per_export_mwh)})
            if any(output[-1]["net"] < v["net"] - EPS for v in output[-4:-1]):
                raise AssertionError("A causal schedule exceeded the matched oracle")
    return output


def summary(daily):
    p = np.array([r["net"] for r in daily])
    tail_n = max(1, int(np.ceil(.05 * len(p))))
    c = np.r_[0., np.cumsum(p)]
    return {"days": len(p), "net": float(p.sum()), "average_day": float(p.mean()),
            "loss_days": int(np.sum(p < -EPS)), "worst_day": float(np.min(p)),
            "worst_5pct_mean": float(np.sort(p)[:tail_n].mean()),
            "max_drawdown": float(np.max(np.maximum.accumulate(c) - c)),
            "export_mwh": sum(r["discharged"] for r in daily)}


def block_ci(delta, *, seed=811, block=7, draws=3000):
    """Circular moving-block bootstrap of the paired average daily difference."""
    x = np.array(delta)
    if len(x) < block:
        raise ValueError("Insufficient data for block bootstrap")
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, len(x), size=(draws, int(np.ceil(len(x) / block)), 1))
    indices = ((starts + np.arange(block)) % len(x)).reshape(draws, -1)[:, :len(x)]
    return [float(v) for v in np.quantile(x[indices].mean(axis=1), [.025, .975])]


def summarize(rows):
    report = {}
    for label, (start, end) in PERIODS.items():
        groups = {name: [r for r in rows if r["strategy"] == name and
                         start.isoformat() <= r["date"] <= end.isoformat()] for name in STRATEGIES}
        pnls = {name: np.array([v["net"] for v in group]) for name, group in groups.items()}
        report[label] = {name: summary(group) for name, group in groups.items()}
        for challenger, base in [("day-ahead signal", "fixed clock"),
                                 ("risk-adjusted signal", "day-ahead signal"),
                                 ("hindsight", "day-ahead signal")]:
            diff = pnls[challenger] - pnls[base]
            report[label][f"{challenger} minus {base}"] = {
                "avg_daily_delta": float(diff.mean()), "paired_block_95pct": block_ci(diff)}
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=Path("data"))
    p.add_argument("--out", type=Path, default=Path("results"))
    p.add_argument("--download", action="store_true")
    p.add_argument("--stress", action="store_true", help="Also rerun alternate efficiency/wear and grid")
    a = p.parse_args()
    data, skipped = load(a.data, download=a.download)
    a.out.mkdir(parents=True, exist_ok=True)
    base = Battery()
    report = {"battery": asdict(base), "excluded_calendar_days": skipped, "zones": {}}
    all_rows = []
    for zone, series in data.items():
        rows = evaluate(series, base)
        report["zones"][zone] = summarize(rows)
        all_rows.extend({"zone": zone, **r} for r in rows)
    if a.stress:
        report["nyc_sensitivity"] = {}
        for cfg in (Battery(roundtrip=.80), Battery(wear_per_export_mwh=0),
                    Battery(wear_per_export_mwh=25), Battery(step_mwh=.1)):
            key = f"eff={cfg.roundtrip:.2f},wear={cfg.wear_per_export_mwh:g},step={cfg.step_mwh:g}"
            report["nyc_sensitivity"][key] = summarize(evaluate(data["N.Y.C."], cfg))
    (a.out / "summary.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    with (a.out / "daily.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(all_rows[0]))
        writer.writeheader()
        writer.writerows(all_rows)
    for zone, periods in report["zones"].items():
        for period, stats in periods.items():
            print(zone, period, *(f'{s}: {stats[s]["net"]:,.2f}' for s in STRATEGIES))


if __name__ == "__main__":
    main()
