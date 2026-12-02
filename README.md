# Yuno Energy NBP gas hedging analysis

The analysis behind my hedging exercise presentation. It builds the standard hedge ladder
from the exercise workbook, tests two optimised rules against it, stress tests them across
10,000 simulated price futures, and checks the conclusions still hold in whole lots and on
month-average prices.

All the code is Python. Every script runs from the workbook, and the tests check the model
against hand-worked numbers.

## Results in brief

Backtest on the real 2024 to 2026 prices, saving against the standard ladder (hedge P&L):

| Strategy | Saving vs standard ladder | Chance of costing over €1m more (simulated) | Extra cost in worst 5% of futures (simulated) |
|---|---|---|---|
| Standard ladder | Hedge P&L −€16.20m | | |
| Rule 1 only | +€159k | 4.4% | €1.53m |
| Rule 1 + rule 2 margin protection (chosen) | +€89k | 3.2% | €0.06m |
| Rule 1 + rule 2 value (tested) | +€290k | 17.0% | €2.67m |

The value version saved more in the backtest, but it carries a much worse chance of a large
loss. The purpose of a hedge is price protection, so margin protection was chosen. It was
chosen before running the rule 2 backtest.

## Approach

1. **Standard ladder.** One purchase a month on the first trading day. Each purchase is the
   remaining gap to 80% divided by the purchases left (catch-up), so every season lands
   exactly on 80% the month before delivery. The inherited April 2024 positions are taken
   as given.
2. **Rule 1: timing.** Buys more when the price is below its 60-day average and less when
   above (0.5x to 1.5x the normal purchase). The final month buys whatever is left.
3. **Rule 2: how much cover.** Ranks the last price against the past 250 trading days and
   moves the target between 70% and 90%.
   - Margin protection (chosen): more cover when prices are high, because fixed tariffs
     can't pass a rise on straight away.
   - Value (tested): more cover when prices are low, a bet that prices come back down.
4. **Simulation.** 10,000 futures from the real 1 April 2024 prices, using a random walk,
   reshuffled real 2024 to 2025 moves, and a mean-reverting model.
5. **Checks.** Whole lots (1,000 th/d), month-average purchase prices, and other rule
   settings.
6. **Dashboard.** A Power BI replay of the hedge month by month: position, value,
   discipline and alerts, for each strategy. See `powerbi/BUILD_GUIDE.md`.

No rule sees the price it trades at. Every decision uses prices up to the day before.

## What's in the repo

| File | What it does |
|---|---|
| `hedging.py` | Core model: loads the workbook, the sizing rules, the month-by-month engine, MtM and season results |
| `simulate.py` | Monte Carlo price models and a fast copy of the engine for 10,000 futures, checked against `hedging.py` |
| `run_rule1.py` | Standard ladder and rule 1: workbook layouts, purchase log, sensitivity grid, chart |
| `run_rule2.py` | Rule 2 margin vs value: backtest, purchase log, major events, sensitivity grid, simulations, charts |
| `run_sensitivities.py` | Whole-lots and month-average price checks |
| `export_powerbi.py` | Writes the tables the Power BI dashboard reads, to `powerbi/data/` |
| `tests/test_hedging.py` | Hand-checked numbers, rule behaviour, a no-hindsight test, simulator check, headline results |
| `outputs/` | Every CSV and chart the scripts produce |
| `powerbi/` | The Power BI file, its data, theme, build guide, a PDF export and page screenshots |
| `data/` | Where the exercise workbook goes (not included, see `data/README.md`) |

## How to run it

Tested on Python 3.14. Any recent Python 3 should work.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Put `Hedging-Exercise-Oct-2026.xlsx` in `data/`, then run the scripts in order:

```bash
python run_rule1.py          # standard ladder and rule 1
python run_rule2.py          # rule 2 margin vs value and the simulations (about 15 seconds)
python run_sensitivities.py  # whole lots and month-average checks
python export_powerbi.py     # tables for the Power BI dashboard
python -m pytest             # tests
```

Results go to `outputs/`, and the dashboard tables go to `powerbi/data/`. The simulations
use a fixed seed, so every run gives the same numbers.

## Dashboard

A Power BI dashboard built on the tables from `export_powerbi.py`. An as-at slider replays
the hedge month by month, so each page only shows what was known at that date, and the
strategy tiles switch between margin protection, value and the standard ladder.

| Page | What it shows |
|---|---|
| Position | Hedge % against target and band, WAP against market, and open volume, by season |
| Value | MtM and realised P&L by season, and the cumulative saving against the standard ladder |
| Discipline | Every purchase checked against the model, against a shadow standard ladder, and the trade log |
| Alerts | MtM past a limit, cover behind the ladder, cover outside its band, off-model trades and missing prices |

Alert limits default to €5m of MtM and 5 points of cover behind the ladder, and both can be
changed with sliders. At March 2026 margin protection shows 6 alerts, no off-model trades and
no missing prices.

The Power BI file is in `powerbi/`. Open it in Power BI Desktop and refresh to reload the
CSVs from `powerbi/data/`. If the repo is in a different folder, update the file paths first
(Transform data > Data source settings). `powerbi/yuno_hedging_dashboard.pdf` is a PDF export of all four
pages, and `powerbi/BUILD_GUIDE.md` explains how it was built step by step.

![Position page](powerbi/screenshots/1_position.png)
![Value page](powerbi/screenshots/2_value.png)
![Discipline page](powerbi/screenshots/3_discipline.png)
![Alerts page](powerbi/screenshots/4_alerts.png)

## Conventions

- It is 1 April 2024. Purchases run from May 2024 and finish the month before delivery.
- Purchases are made OTC under an ISDA, because they are below the ICE screen minimum of
  5,000 th/d.
- MtM = (market − WAP) / 100 × volume × days, in euro. Before delivery the market is the
  month-average forward. During delivery it is the month-average outturn.
- Volumes are left unrounded, as the exercise's own ladder uses fractional amounts.
  The whole-lots check shows rounding doesn't change the conclusions.
