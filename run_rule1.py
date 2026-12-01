"""Step 1 and 2 of the analysis: the standard ladder, then rule 1 on its own.

What this file does
-------------------
- Runs the standard (catch-up) ladder and writes it in the workbook layout.
- Runs rule 1 (buy more below the 60-day average, less above) and logs every purchase.
- Compares the two season by season.
- Tests rule 1 across a grid of settings, to check the result isn't down to one lucky choice.
- Draws the rule 1 vs standard ladder chart.

Why it was added
----------------
The standard ladder is the benchmark everything else is measured against. Rule 1 was built
and checked first, before rule 2 existed.

Run with: python run_rule1.py   (outputs go to outputs/)
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from hedging import SEASONS, load_data, make_rule1, run, season_summary, to_sheet_layout

ROOT = Path(__file__).parent
OUT = ROOT / "outputs"
OUT.mkdir(exist_ok=True)

# Rule 1 settings used in the main results.
RULE1 = dict(window=60, scale=0.10, fmin=0.5, fmax=1.5, mode="sliding")

fwd, out = load_data(ROOT / "data" / "Hedging-Exercise-Oct-2026.xlsx")
std = run(fwd, out)
r1 = run(fwd, out, sizing=make_rule1(**RULE1))

# ------------------------------------------------------------------ CSVs
# Workbook layouts, for pasting into the standard ladder and optimised sheets.
to_sheet_layout(std).to_csv(OUT / "standard_ladder_sheet_layout.csv", index=False)
to_sheet_layout(r1).to_csv(OUT / "optimised_rule1_sheet_layout.csv", index=False)

# Purchase log: what rule 1 saw and did each month, next to the standard ladder.
dec = r1[r1.bought > 0].merge(
    std[std.bought > 0][["season", "month", "hedged", "wap"]].rename(
        columns={"hedged": "std_hedged", "wap": "std_wap"}),
    on=["season", "month"])
dec = dec.assign(
    month=dec.month.dt.strftime("%b %Y"),
    buy_date=dec.buy_date.dt.strftime("%d/%m/%Y"),
    deviation_pct=dec.deviation * 100,
    hedge_pct=dec.hedge_pct * 100,
    std_hedge_pct=dec.std_hedged / dec.exposure * 100,
    note=np.where(dec.multiplier.isna(), "Final month: buy remaining gap (deadline)", ""),
)[["season", "month", "buy_date", "signal_price", "trailing_avg", "deviation_pct", "multiplier",
   "std_clip", "base_clip", "bought", "buy_price", "hedged", "hedge_pct", "std_hedge_pct", "wap", "std_wap", "note"]]
dec.columns = ["Season", "Month", "Trade date", "Signal price: last close before trade (c/th)",
               "60-day trailing average (c/th)", "Gap vs average (%)", "Clip multiplier",
               "Standard clip (th/d)", "Rule 1 base clip: remaining gap / months left (th/d)",
               "Rule 1 clip = base x multiplier (th/d)", "Trade price (c/th)",
               "Rule 1 hedged after trade (th/d)", "Rule 1 hedge %", "Standard hedge %",
               "Rule 1 WAP (c/th)", "Standard WAP (c/th)", "Note"]
dec.round(3).to_csv(OUT / "optimised_rule1_purchase_decisions.csv", index=False)

# Season-by-season result, rule 1 against the standard ladder.
summ = season_summary(std, out).merge(season_summary(r1, out), on="season", suffixes=("_standard", "_rule1"))
summ["improvement_eur"] = summ.realised_hedge_pnl_eur_rule1 - summ.realised_hedge_pnl_eur_standard
summ.round(3).to_csv(OUT / "rule1_vs_standard_summary.csv", index=False)

# Sensitivity grid: rule 1 with other look-back windows, scales and band versions.
# Why: one setting doing well could be luck, so check the result holds nearby.
base = season_summary(std, out).set_index("season").realised_hedge_pnl_eur
grid = []
for mode in ["sliding", "bands"]:
    for w in [20, 40, 60, 90, 120]:
        for sc in [0.05, 0.10, 0.20]:
            s1 = season_summary(run(fwd, out, sizing=make_rule1(w, sc, mode=mode)), out)
            d = s1.set_index("season").realised_hedge_pnl_eur - base
            grid.append({"mode": mode, "window_days": w, "full_scale_gap": sc, **d.to_dict(), "total": d.sum()})
g = pd.DataFrame(grid)
money = ["S24", "W24", "S25", "W25", "total"]
g[money] = g[money].round(0)
g.to_csv(OUT / "rule1_sensitivity.csv", index=False)

# ------------------------------------------------------------------ chart
# Top row: price, 60-day average and purchase dates. Bottom row: purchase sizes.
plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False})
fig, axes = plt.subplots(2, 2, figsize=(13, 7.6), gridspec_kw={"height_ratios": [1.25, 1]}, sharex="col")
C_PRICE, C_AVG, C_STD, C_R1 = "#1f4e79", "#e08a00", "#b9c2cc", "#1b8a5a"

for j, name in enumerate(["S25", "W25"]):
    s = next(x for x in SEASONS if x.name == name)
    series = fwd[name].dropna()
    series = series[series.index < s.start]
    ma = series.rolling(60, min_periods=20).mean()
    a = axes[0, j]
    a.plot(series.index, series.values, color=C_PRICE, lw=1.4, label=f"{name} forward (daily mark)")
    a.plot(ma.index, ma.values, color=C_AVG, lw=1.4, ls="--", label="60-day trailing average")
    b1 = r1[(r1.season == name) & (r1.bought > 0)]
    a.scatter(b1.buy_date, b1.buy_price, color=C_R1, s=28, zorder=3, label="Trade dates")
    fs = summ.set_index("season").loc[name]
    a.set_title(f"{name}: final WAP {fs.final_wap_standard:.2f} (standard) vs "
                f"{fs.final_wap_rule1:.2f} c/th (rule 1)", loc="left", fontsize=11, fontweight="bold")
    a.set_ylabel("c/th")
    a.legend(loc="upper left", frameon=False, fontsize=9)
    a.grid(axis="y", alpha=0.25)

    b = axes[1, j]
    bs = std[(std.season == name) & (std.bought > 0)]
    x = mdates.date2num(bs.month.values)
    b.bar(x - 6, bs.bought.values, width=11, color=C_STD, label="Standard clip")
    b.bar(x + 6, b1.bought.values, width=11, color=C_R1, label="Rule 1 clip")
    b.set_ylabel("Clip size (th/d)")
    b.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    b.legend(loc="upper left", frameon=False, fontsize=9)
    b.grid(axis="y", alpha=0.25)
    b.set_ylim(0, max(b1.bought.max(), bs.bought.max()) * 1.18)
    last = b1.iloc[-1]
    if name == "S25":
        b.annotate("Final month buys\nthe remaining gap", xy=(mdates.date2num(last.month) + 6, last.bought),
                   xytext=(mdates.date2num(last.month) - 95, last.bought * 1.02), fontsize=9, color="#333333",
                   ha="right", va="center", arrowprops=dict(arrowstyle="->", color="#555555", lw=0.9))
    b.xaxis.set_major_locator(mdates.MonthLocator(interval=2))
    b.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))

fig.suptitle("Rule 1: smaller clips when the forward is above its 60-day average, larger when below",
             x=0.01, ha="left", fontsize=13, fontweight="bold")
fig.text(0.01, 0.005, "Source: Yuno hedging exercise workbook (NBP Forwards). Signal uses the last close before each "
         "trade; clips scaled 0.5x to 1.5x; final month buys the remaining gap.", fontsize=8.5, color="#555555")
fig.tight_layout(rect=[0, 0.03, 1, 0.95])
fig.savefig(OUT / "rule1_vs_standard_clips.png", dpi=170)
print("done")
print(summ[["season", "final_wap_standard", "final_wap_rule1", "realised_hedge_pnl_eur_standard",
            "realised_hedge_pnl_eur_rule1", "improvement_eur"]].round(2).to_string())
