"""Step 5: write the tidy tables the Power BI dashboard reads.

What this file does
-------------------
Runs the three strategies shown on the dashboard (margin protection, value and the
standard ladder) and writes one CSV per table to powerbi/data/:

  Strategy, Season, Months, As at  small lookup tables used for slicers and relationships
  Positions                        one row per strategy, season and month: cover, target,
                                   WAP, market price, MtM and realised P&L
  Trades                           one row per purchase month: what the rules saw, what the
                                   model said to buy, what was booked and the shadow ladder
  Prices, Outturn                  daily forward and day-ahead prices
  Price checks                     weekdays with no forward price, and whether each is a
                                   known exchange closure
  Simulation                       the Monte Carlo summary from run_rule2.py

Why it was added
----------------
The dashboard replays the hedge month by month, as the desk would have seen it. Keeping
the numbers in Python and the visuals in Power BI means the dashboard can never disagree
with the model or the presentation.

Run with: python export_powerbi.py   (after run_rule2.py, which writes the simulation summary)
"""
from pathlib import Path

import numpy as np
import pandas as pd

from hedging import REPORT_MONTHS, SEASONS, TARGET_RATIO, load_data, make_rule1, make_rule2, run, \
    standard_sizing

ROOT = Path(__file__).parent
OUT = ROOT / "powerbi" / "data"
OUT.mkdir(parents=True, exist_ok=True)

R1 = dict(window=60, scale=0.10, fmin=0.5, fmax=1.5, mode="sliding")
R2 = dict(lo=0.70, hi=0.90, window=250, min_obs=20)

MARGIN, VALUE, LADDER = "Margin protection (chosen)", "Value (tested)", "Standard ladder"
STRATEGIES = {
    MARGIN: dict(sizing=make_rule1(**R1), target_fn=make_rule2("margin", **R2), band=(R2["lo"], R2["hi"]),
                 order=1, about="Rule 1 + rule 2 margin: more cover when prices are high"),
    VALUE: dict(sizing=make_rule1(**R1), target_fn=make_rule2("value", **R2), band=(R2["lo"], R2["hi"]),
                order=2, about="Rule 1 + rule 2 value: more cover when prices are low"),
    LADDER: dict(sizing=standard_sizing, target_fn=None, band=(TARGET_RATIO, TARGET_RATIO),
                 order=3, about="Catch-up ladder to 80%, the benchmark"),
}

# Weekdays the exchange is closed, so no forward price is expected.
KNOWN_CLOSURES = {"2024-12-25": "Christmas Day", "2024-12-26": "Boxing Day",
                  "2025-01-01": "New Year's Day", "2025-04-18": "Good Friday"}


def label(m):
    return m.strftime("%b %Y")


fwd, out = load_data(ROOT / "data" / "Hedging-Exercise-Oct-2026.xlsx")
res = {k: run(fwd, out, sizing=v["sizing"], target_fn=v["target_fn"]) for k, v in STRATEGIES.items()}
ladder = res[LADDER].set_index(["season", "month"])

# ------------------------------------------------------------------ lookup tables
pd.DataFrame([{"Strategy": k, "Strategy order": v["order"], "Description": v["about"]}
              for k, v in STRATEGIES.items()]).to_csv(OUT / "Strategy.csv", index=False)

pd.DataFrame([{"Season": s.name, "Season order": i + 1, "Delivery start": s.start.date(), "Delivery end": s.end.date(),
               "Exposure th/d": s.exposure, "Delivery days": s.days, "Inherited th/d": s.inherited_volume,
               "Inherited WAP c/th": s.inherited_wap, "Purchases left on 1 Apr 2024": len(s.purchase_months)}
              for i, s in enumerate(SEASONS)]).to_csv(OUT / "Season.csv", index=False)

months = pd.DataFrame({"Month": REPORT_MONTHS.date, "Month label": [label(m) for m in REPORT_MONTHS],
                       "Month number": range(1, len(REPORT_MONTHS) + 1)})
months.to_csv(OUT / "Months.csv", index=False)
# Same months again, kept unconnected, so the "as at" slicer can cut every page off at one month.
months.to_csv(OUT / "As at.csv", index=False)

# ------------------------------------------------------------------ positions
rows = []
for k, r in res.items():
    lo, hi = STRATEGIES[k]["band"]
    r = r.copy()
    # Rule 2 only sets a target in purchase months, so carry it forward. Before the first
    # purchase (April 2024) and for the fixed-target ladder the target is the 80% policy.
    if "target_pct" in r:
        r["target_pct"] = r.groupby("season")["target_pct"].ffill()
    else:
        r["target_pct"] = np.nan
    r["target_pct"] = r["target_pct"].fillna(TARGET_RATIO)
    for _, x in r.iterrows():
        rows.append({
            "Strategy": k, "Season": x.season, "Month": x.month.date(),
            "Exposure th/d": x.exposure, "Hedged th/d": x.hedged, "Open th/d": x.exposure - x.hedged,
            "Hedge %": x.hedge_pct, "Target %": x.target_pct, "Band low %": lo, "Band high %": hi,
            "Shadow ladder hedge %": ladder.loc[(x.season, x.month), "hedge_pct"],
            "Bought th/d": x.bought, "WAP c/th": x.wap, "Market c/th": x.market,
            "Market basis": "Forward" if x.basis == "forward" else "Outturn",
            "Market minus WAP c/th": x.gap_c_th, "MtM days": x.mtm_days, "MtM EUR": x.mtm_eur,
            "Realised P&L EUR": x.mtm_eur if x.basis == "outturn" else 0.0,
        })
pd.DataFrame(rows).to_csv(OUT / "Positions.csv", index=False)

# ------------------------------------------------------------------ trades
rows = []
for k, r in res.items():
    t = r[r.buy_date.notna()]
    for _, x in t.iterrows():
        season = next(s for s in SEASONS if s.name == x.season)
        before = x.hedged - x.bought
        rows.append({
            "Strategy": k, "Season": x.season, "Month": x.month.date(), "Trade date": x.buy_date.date(),
            "Trade price c/th": x.buy_price,
            "Purchases left": len(season.purchase_months) - season.purchase_months.index(x.month),
            "Target %": x.get("target_pct", TARGET_RATIO) if pd.notna(x.get("target_pct", np.nan)) else TARGET_RATIO,
            "Hedged before th/d": before, "Gap to target th/d": max(x.target - before, 0.0),
            "Rule 1 price vs 60-day average %": x.get("deviation", np.nan),
            "Rule 1 multiplier": x.get("multiplier", np.nan),
            "Rule 2 price rank": x.get("rank", np.nan),
            # In the backtest the booked amount is the model amount. Live, it would come
            # from trade capture, and any difference shows up as an off-model alert.
            "Model th/d": x.model_clip, "Booked th/d": x.bought,
            "Shadow ladder th/d": ladder.loc[(x.season, x.month), "bought"],
            "Hedge % after": x.hedge_pct, "WAP after c/th": x.wap,
            "Note": ("Final month: buy up to the target" if x.month == season.purchase_months[-1]
                     else "Already at or above target: no purchase" if x.bought <= 0 else ""),
        })
pd.DataFrame(rows).to_csv(OUT / "Trades.csv", index=False)

# ------------------------------------------------------------------ prices
p = fwd[[s.name for s in SEASONS if s.purchase_months]].stack().rename("Forward c/th").reset_index()
p.columns = ["Date", "Season", "Forward c/th"]
p["Month"] = p.Date.dt.to_period("M").dt.start_time.dt.date
p["Date"] = p.Date.dt.date
p[["Date", "Month", "Season", "Forward c/th"]].to_csv(OUT / "Prices.csv", index=False)

o = out[out.index >= REPORT_MONTHS[0]].rename("Day-ahead c/th").reset_index()
o.columns = ["Date", "Day-ahead c/th"]
o["Month"] = o.Date.dt.to_period("M").dt.start_time.dt.date
o["Date"] = o.Date.dt.date
o[["Date", "Month", "Day-ahead c/th"]].to_csv(OUT / "Outturn.csv", index=False)

# Data check: every weekday between the first and last forward price should have a price.
gaps = pd.bdate_range(fwd.index.min(), fwd.index.max()).difference(fwd.index)
pd.DataFrame([{"Date": d.date(), "Month": d.to_period("M").start_time.date(),
               "Known closure": KNOWN_CLOSURES.get(d.strftime("%Y-%m-%d"), ""),
               "Explained": "Yes" if d.strftime("%Y-%m-%d") in KNOWN_CLOSURES else "No"}
              for d in gaps], columns=["Date", "Month", "Known closure", "Explained"]
             ).to_csv(OUT / "Price checks.csv", index=False)

# ------------------------------------------------------------------ simulation summary
mc = pd.read_csv(ROOT / "outputs" / "monte_carlo_summary.csv")
mc = mc[mc.price_model == "Random walk (no trend)"]
names = {"Rule 1 + Rule 2 margin": MARGIN, "Rule 1 + Rule 2 value": VALUE, "Rule 1 only": "Rule 1 only"}
mc = mc[mc.strategy.isin(names)].assign(Strategy=lambda d: d.strategy.map(names))
mc = mc.assign(order=mc.Strategy.map({MARGIN: 1, "Rule 1 only": 2, VALUE: 3})).sort_values("order")
pd.DataFrame({
    "Strategy": mc.Strategy, "Strategy order": mc.order,
    "Chance of costing over EUR 1m more": mc.chance_over_1m_worse_than_standard,
    "Worst 5% extra cost EUR": mc.worst5pct_extra_cost_vs_standard_eur,
    "1-in-20 extra cost EUR": mc.one_in_20_extra_cost_vs_standard_eur,
    "Average saving EUR": mc.avg_saving_vs_standard_eur,
    "Share of futures cheaper than ladder": mc.share_of_futures_cheaper_than_standard,
}).to_csv(OUT / "Simulation.csv", index=False)

print("wrote", sorted(f.name for f in OUT.glob("*.csv")))
