# GridCarry

**What is a 4-hour battery worth without hindsight?** GridCarry models a 1 MW / 4 MWh
battery that buys energy when cheap and exports it later. The battery is simulated;
the prices come from the New York Independent System Operator (NYISO). The research
question is not whether hindsight makes money. It is how much of that margin a
strategy can retain when it has to choose its hours before delivery.

![Cumulative simulated NYC battery margin and downside comparison](results/gridcarry.svg)

## Findings

| NYC strategy | 2025 margin (363 days) | 2026 H1 margin (180 days) | Loss days in 2025 |
| --- | ---: | ---: | ---: |
| Fixed clock | $44,092 | $13,106 | 91 |
| Published day-ahead signal | $58,554 | $23,922 | 68 |
| Risk-adjusted signal | $56,496 | $20,727 | 41 |
| Perfect hindsight | $84,303 | $41,000 | 0 |

- **The gap is real in this model.** In 2025 NYC, hindsight inflated the day-ahead
  signal result by **44%**. The uplift was **71%** in 2026 H1. That is not an estimate
  of how much any live strategy would make.
- **The published signal beat the fixed schedule** in both periods in NYC and
  the Capital zone. In 2025 NYC the paired improvement was $39.84/day (95%
  moving-block bootstrap interval: $22.38 to $62.21).
- **Less downside came at a price.** The risk adjustment cut NYC's 2025 loss days
  from 68 to 41 and reduced the average loss on the worst 5% of days from $74 to
  $46. It also reduced 2025 simulated margin by about $2,058. It did not increase
  total margin in either zone or period in the base case.
- **The asset assumptions matter.** In 2025 NYC, day-ahead-signal margin fell to
  $46.6k at 80% vs. 90% round-trip efficiency, and to $40.9k at $25 vs. $10/MWh
  modeled wear. A coarser dispatch grid changed the base $58.6k to $57.8k.

These are simulated energy-only margins after modeled wear, **not net income,
actual fills, guaranteed arbitrage, or a valuation after fixed and capital costs**.

## How the experiment works

All strategies are marked against the **same realized hourly real-time** zonal price.
There are no day-ahead trades in the simulation. Day-ahead prices are an input
to the scheduling decision, not an execution price. NYISO's cleared day-ahead
prices are published on the prior day, after its day-ahead bidding cutoff.
The experiment assumes an hourly price-taker with no impact or dispatch priority.

1. **Fixed clock:** Charge as fast as the model allows from 02:00 through 05:00
   local time and discharge from 17:00 through 20:00.
2. **Day-ahead signal:** By using the published day-ahead price curve as a proxy
   for real-time prices, optimize charge and discharge times before delivery.
3. **Risk-adjusted signal:** Learn hourly real-time minus day-ahead residuals
   from the preceding 56 calendar days ending at D−2. Add the median residual
   to the signal, then increase the buy price and lower the sale price by half
   the respective interquartile distance. This is a fixed robust-style heuristic,
   not a calibrated confidence interval or a fitted VaR model.
4. **Perfect hindsight:** Feed the exact same optimizer the realized real-time
   curve. It is an unattainable upper bound under the same daily constraint
   and discrete decision grid, not an upper bound on all storage economics.

For each hour, the optimizer performs backward induction across 0.05 MWh state
steps. It caps grid imports and exports at 1 MW, with symmetric charge/discharge
efficiencies of sqrt(0.90). One transition is either charge, discharge or idle.
Each day starts and ends empty to avoid gifting inventory and to isolate
intraday timing. This excludes overnight carry. Dollar margin is real-time
price × net grid exports, less a modeled $10/MWh of discharge wear. Actual
wear is non-linear and varies with hardware and dispatch.

Archived prices can be corrected after original publication; exact price
vintages and publication timestamps were not archived here. The causal strategies
do not use later delivery-day outcomes, but this is not an as-published audit.
The four non-24-hour days were explicitly excluded before joining; three are
in the evaluated window. There was no hyperparameter search or optimization
against a benchmark result, but these are retrospective calendar splits, not a
live prospective validation. Bootstrap intervals describe paired historical
daily deltas using seven-observation blocks, not forward confidence in P&L.
Zonal prices are proxies for actual asset-specific pricing; nodal differences,
network losses beyond the modeled efficiency, bids, clearing, market fees,
taxes, ancillary revenue, uptime, and capital costs are out of scope.

## Reproduce

With Python 3.11+:

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python gridcarry.py --download --stress
python -m unittest -v
python plot.py
```

The downloader pins SHA-256 for 40 NYISO archives from November 2024 through
June 2026. A corrected or repacked upstream archive fails closed instead of
silently changing the result. The repo includes derived results, not raw NYISO
ZIPs. Data test skips until the archives are present. Outputs: daily strategy
results in `results/daily.csv`, paired comparisons and sensitivities in
`results/summary.json`, and the figure in `results/gridcarry.svg`.

**Interview line:** “I built a battery dispatch optimizer on 543 NYISO delivery
days per zone. In NYC, knowing every price in advance inflated 2025 simulated
margin by 44%. I also quantified what it cost to trade less aggressively on
days with wider price uncertainty.”

## Sources

- NYISO [Day-Ahead Zonal LBMP (P-2A)](https://mis.nyiso.com/public/P-2Alist.htm)
  and [Integrated Real-Time Zonal LBMP (P-4A)](https://mis.nyiso.com/public/P-4Alist.htm).
- NYISO [Energy Marketplace](https://www.nyiso.com/documents/20142/41887799/Energy-Marketplace.pdf/1c5c7fd0-cfe7-3ad7-990b-572305b72f90):
  the market timeline and the distinct day-ahead and real-time markets.
- EIA [utility-scale battery use for price arbitrage](https://www.eia.gov/TodayinEnergy/detail.php?id=66164).
