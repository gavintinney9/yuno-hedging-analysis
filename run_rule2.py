"""Step 3 of the analysis: rule 2 (margin protection vs value), on top of rule 1.

What this file does
-------------------
1. Backtests all six strategies on the real prices.
2. Writes the optimised hedge in the workbook layout (and the value version alongside).
3. Logs every purchase: what both rules saw and what was bought.
4. Builds the major events table (summer 2024 rally, winter 2024-25 spike, 2025 fall,
   March 2026 Hormuz closure).
5. Tests rule 2 across other bands and look-back windows.
6. Runs 10,000 simulated futures for each price model (see simulate.py).
7. Draws the hedge path and simulated outcome charts.

Why it was added
----------------
Rule 1 only changes timing. Rule 2 decides how much cover to hold. The margin protection
version was chosen before running the rule 2 backtest, because the purpose of a hedge is
price protection. The value version is run alongside so the choice can be tested.

Run with: python run_rule2.py   (takes about 15 seconds; outputs go to outputs/)
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd

import simulate as sim
from hedging import SEASONS, load_data, make_rule1, make_rule2, run, season_summary, standard_sizing, \
    to_sheet_layout

ROOT = Path(__file__).parent
OUT = ROOT / "outputs"
OUT.mkdir(exist_ok=True)

R1 = dict(window=60, scale=0.10, fmin=0.5, fmax=1.5, mode="sliding")
R2 = dict(lo=0.70, hi=0.90, window=250, min_obs=20)
N_PATHS, SEED = 10_000, 2024   # fixed seed so the simulated futures are the same every run

fwd, out = load_data(ROOT / "data" / "Hedging-Exercise-Oct-2026.xlsx")
# The six strategies: standard ladder, each rule alone, and both rules together.
SPEC = {
    "Standard ladder": dict(sizing=standard_sizing, target_fn=None),
    "Rule 1 only": dict(sizing=make_rule1(**R1), target_fn=None),
    "Rule 2 margin only": dict(sizing=standard_sizing, target_fn=make_rule2("margin", **R2)),
    "Rule 2 value only": dict(sizing=standard_sizing, target_fn=make_rule2("value", **R2)),
    "Rule 1 + Rule 2 margin": dict(sizing=make_rule1(**R1), target_fn=make_rule2("margin", **R2)),
    "Rule 1 + Rule 2 value": dict(sizing=make_rule1(**R1), target_fn=make_rule2("value", **R2)),
}
CHOSEN, ALT = "Rule 1 + Rule 2 margin", "Rule 1 + Rule 2 value"
res = {k: run(fwd, out, **v) for k, v in SPEC.items()}
summ = {k: season_summary(v, out).set_index("season") for k, v in res.items()}
base = summ["Standard ladder"]

# ------------------------------------------------------------ 1. backtest table
# Final cover, WAP, hedge P&L and saving against the standard ladder, per season and in total.
rows = []
for k, s in summ.items():
    for sn in s.index:
        rows.append({"strategy": k, "season": sn, "final_hedged_th_d": s.loc[sn, "final_hedged"],
                     "final_hedge_pct": s.loc[sn, "final_pct"] * 100, "final_wap_c_th": s.loc[sn, "final_wap"],
                     "delivered_avg_outturn_c_th": s.loc[sn, "delivery_avg_outturn"],
                     "realised_hedge_pnl_eur": s.loc[sn, "realised_hedge_pnl_eur"],
                     "saving_vs_standard_eur": s.loc[sn, "realised_hedge_pnl_eur"] - base.loc[sn, "realised_hedge_pnl_eur"],
                     "all_in_cost_c_th": s.loc[sn, "all_in_cost_c_th"]})
    rows.append({"strategy": k, "season": "Total", "realised_hedge_pnl_eur": s.realised_hedge_pnl_eur.sum(),
                 "saving_vs_standard_eur": s.realised_hedge_pnl_eur.sum() - base.realised_hedge_pnl_eur.sum()})
bt = pd.DataFrame(rows)
bt.to_csv(OUT / "strategy_comparison_backtest.csv", index=False)

# ------------------------------------------------- 2. sheet layouts (unrounded)
# Left unrounded on purpose; decimal places are set in the workbook itself.
to_sheet_layout(res[CHOSEN]).to_csv(OUT / "optimised_hedge_sheet_layout.csv", index=False)
to_sheet_layout(res[ALT]).to_csv(OUT / "alternative_value_sheet_layout.csv", index=False)

# -------------------------------------------------------- 3. purchase decisions
# One row per purchase month, so every trade can be explained and checked by hand.
c = res[CHOSEN]
dec = c[c.buy_date.notna()].copy()
std_r = res["Standard ladder"].set_index(["season", "month"])
alt_r = res[ALT].set_index(["season", "month"])
key = list(zip(dec.season, dec.month))
left = {(sn.name, m): len(sn.purchase_months) - i for sn in SEASONS for i, m in enumerate(sn.purchase_months)}
dec["purchases_left"] = [left[k] for k in zip(dec.season, dec.month)]
dec["hedged_before"] = dec.hedged - dec.bought
dec["gap_before"] = (dec.target - dec.hedged_before).clip(lower=0)
dec["note"] = np.select(
    [dec.multiplier.isna() & (dec.bought > 0), dec.gap_before <= 0],
    ["Final month: buy up to the target (deadline)", "Already at or above target: no purchase (never sell)"], "")
dec = dec.assign(
    month=dec.month.dt.strftime("%b %Y"), buy_date=dec.buy_date.dt.strftime("%d/%m/%Y"),
    rank_pct=dec["rank"] * 100, target_pct=dec.target_pct * 100, deviation_pct=dec.deviation * 100,
    hedge_pct=dec.hedge_pct * 100,
    std_hedge_pct=[std_r.loc[k, "hedge_pct"] * 100 for k in key], std_wap=[std_r.loc[k, "wap"] for k in key],
    alt_target_pct=[alt_r.loc[k, "target_pct"] * 100 for k in key],
    alt_bought=[alt_r.loc[k, "bought"] for k in key],
    alt_hedge_pct=[alt_r.loc[k, "hedge_pct"] * 100 for k in key], alt_wap=[alt_r.loc[k, "wap"] for k in key])
cols = {
    "season": "Season", "month": "Month", "buy_date": "Trade date",
    "signal_price": "Signal price: last close before trade (c/th)",
    "rank_obs": "Rule 2: marks in look-back window",
    "rank_pct": "Rule 2: price rank in look-back window (0 = cheapest, 100 = dearest)",
    "target_pct": "Rule 2 target hedge (% of exposure)", "target": "Rule 2 target volume (th/d)",
    "hedged_before": "Hedged before trade (th/d)", "gap_before": "Gap to target (th/d)",
    "purchases_left": "Purchases left incl. this one",
    "trailing_avg": "Rule 1: 60-day average (c/th)", "deviation_pct": "Rule 1: price vs average (%)",
    "multiplier": "Rule 1 multiplier", "base_clip": "Base clip = gap / months left (th/d)",
    "bought": "Clip bought (th/d)", "buy_price": "Trade price (c/th)", "hedged": "Hedged after trade (th/d)",
    "hedge_pct": "Hedge % after trade", "wap": "WAP after trade (c/th)",
    "std_hedge_pct": "Standard ladder hedge %", "std_wap": "Standard ladder WAP (c/th)",
    "alt_target_pct": "Value version target %", "alt_bought": "Value version clip (th/d)",
    "alt_hedge_pct": "Value version hedge %", "alt_wap": "Value version WAP (c/th)", "note": "Note"}
dec[list(cols)].rename(columns=cols).round(3).to_csv(OUT / "optimised_hedge_purchase_decisions.csv", index=False)

# ------------------------------------------------------------ 4. event table
# What each strategy bought during each major event, and the hedge payout in March 2026.
def bought_between(r, season, a, b):
    """Volume bought for a season between two months, and its average price."""
    a, b = pd.Timestamp(a), pd.Timestamp(b)
    x = r[(r.season == season) & (r.month >= a) & (r.month <= b) & (r.bought > 0)]
    v = x.bought.sum()
    return v, (x.bought * x.buy_price).sum() / v if v else np.nan

ev = []
for k in ["Standard ladder", CHOSEN, ALT]:
    r = res[k]
    v1, p1 = bought_between(r, "W24", "2024-05-01", "2024-09-01")
    v2, p2 = bought_between(r, "S25", "2024-12-01", "2025-03-01")
    v3, p3 = bought_between(r, "W25", "2025-04-01", "2025-09-01")
    m26 = r[(r.season == "W25") & (r.month == pd.Timestamp("2026-03-01"))].iloc[0]
    ev.append({"strategy": k,
               "summer24_rally_W24_bought_th_d": v1, "summer24_rally_W24_avg_price": p1,
               "W24_final_pct": summ[k].loc["W24", "final_pct"] * 100,
               "winter_spike_S25_bought_dec24_mar25_th_d": v2, "winter_spike_S25_avg_price": p2,
               "S25_final_pct": summ[k].loc["S25", "final_pct"] * 100,
               "fall_2025_W25_bought_apr_sep25_th_d": v3, "fall_2025_W25_avg_price": p3,
               "W25_final_pct": summ[k].loc["W25", "final_pct"] * 100,
               "hormuz_mar26_W25_open_th_d": 150_000 - m26.hedged, "hormuz_mar26_W25_hedge_payout_eur": m26.mtm_eur})
pd.DataFrame(ev).to_csv(OUT / "event_impact.csv", index=False)

# --------------------------------------------------- 5. rule 2 sensitivity grid
# Other bands (75-85%, 65-95%) and look-backs (125 days, all history), with and without rule 1,
# on both the backtest and the simulated futures. Checks the choice isn't down to one setting.
dates, X = sim.simulate_log_paths(fwd, N_PATHS, "gbm", SEED)
paths, settle = sim.paths_from_sim(fwd, dates, X)
cal = sim.season_calendars(fwd)
spot = sum(s.exposure * s.days * settle[s.name] / 100 for s in sim.HEDGE_SEASONS)
std_cost = spot - sum(r["pnl"] for r in sim.run_paths(paths, settle, cal, rule1=False, rule2=None).values())


def worst5(cost):
    """Average extra cost in the worst 5% of futures, against the standard ladder's worst 5%."""
    return cost[cost >= np.quantile(cost, 0.95)].mean() - std_cost[std_cost >= np.quantile(std_cost, 0.95)].mean()


grid = []
for mode in ["margin", "value"]:
    for lo, hi in [(0.75, 0.85), (0.70, 0.90), (0.65, 0.95)]:
        for win in [125, 250, 1000]:
            for use_r1 in [True, False]:
                kw = dict(lo=lo, hi=hi, window=win, min_obs=20)
                rr = season_summary(run(fwd, out, sizing=make_rule1(**R1) if use_r1 else standard_sizing,
                                        target_fn=make_rule2(mode, **kw)), out).set_index("season")
                d = rr.realised_hedge_pnl_eur - base.realised_hedge_pnl_eur
                mc = sim.run_paths(paths, settle, cal, rule1=use_r1, rule2=mode, r2=kw)
                cost = spot - sum(r["pnl"] for r in mc.values())
                grid.append({"rule2_mode": mode, "with_rule1": use_r1, "band": f"{round(lo*100)}-{round(hi*100)}%",
                             "lookback_days": "all available" if win == 1000 else win,
                             "backtest_saving_W24_eur": d["W24"], "backtest_saving_S25_eur": d["S25"],
                             "backtest_saving_W25_eur": d["W25"], "backtest_saving_total_eur": d.sum(),
                             "sim_avg_saving_eur": -(cost - std_cost).mean(),
                             "sim_worst5pct_extra_cost_eur": worst5(cost),
                             "sim_chance_over_1m_worse": ((cost - std_cost) > 1e6).mean()})
pd.DataFrame(grid).to_csv(OUT / "rule2_sensitivity.csv", index=False)

# ------------------------------------------------------------- 6. Monte Carlo
# Three price models, plus slower mean reversion (1 and 2 year half-lives) as a check.
mc_rows, detail = [], {}
for model, label in [("gbm", "Random walk (no trend)"), ("bootstrap", "Real 2024-25 daily moves, reshuffled"),
                     ("meanrev", "Mean-reverting, half-life 6 months")]:
    costs, move = sim.run_model_detail(fwd, N_PATHS, model, SEED)
    detail[model] = (costs, move)
    b = costs["Standard ladder"]
    for k in costs:
        d = costs[k] - b
        mc_rows.append({"price_model": label, "strategy": k, "avg_saving_vs_standard_eur": -d.mean(),
                        "median_saving_vs_standard_eur": -d.median(),
                        "share_of_futures_cheaper_than_standard": (d < -1e-6).mean(),
                        "worst5pct_extra_cost_vs_standard_eur": costs[k][costs[k] >= costs[k].quantile(0.95)].mean()
                        - b[b >= b.quantile(0.95)].mean(),
                        "one_in_20_extra_cost_vs_standard_eur": d.quantile(0.95),
                        "chance_over_1m_worse_than_standard": (d > 1e6).mean(),
                        "cost_sd_eur": costs[k].std()})
for hl in [1.0, 2.0]:
    costs = sim.run_model(fwd, N_PATHS, "meanrev", SEED, half_life_years=hl)
    b = costs["Standard ladder"]
    for k in costs:
        mc_rows.append({"price_model": f"Mean-reverting, half-life {hl:g} year{'s' if hl > 1 else ''}", "strategy": k,
                        "avg_saving_vs_standard_eur": -(costs[k] - b).mean()})
pd.DataFrame(mc_rows).to_csv(OUT / "monte_carlo_summary.csv", index=False)

# ------------------------------------------------------------------ 7. charts
plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
                     "font.family": "DejaVu Sans"})
C_PRICE, C_STD, C_M, C_V, C_R1 = "#1f4e79", "#9aa5b1", "#1b8a5a", "#d9822b", "#5b7db1"

def eur_k(x):
    return f"{'+' if x >= 0 else '−'}€{abs(x)/1e3:,.0f}k"


# chart A: what each version did in the real history
fig, axes = plt.subplots(2, 3, figsize=(16, 8.6), gridspec_kw={"height_ratios": [1, 1.15]}, sharex="col")
for j, s in enumerate(sim.HEDGE_SEASONS):
    ser = fwd[s.name].dropna()
    deliv = summ[CHOSEN].loc[s.name, "delivery_avg_outturn"]
    a = axes[0, j]
    a.plot(ser.index, ser.values, color=C_PRICE, lw=1.3)
    tr = res[CHOSEN][(res[CHOSEN].season == s.name) & res[CHOSEN].buy_date.notna()]
    a.scatter(tr.buy_date, tr.buy_price, color=C_PRICE, s=16, zorder=3, label="Monthly trade dates")
    a.axhline(deliv, color="#b03a2e", ls=":", lw=1.4, label=f"Delivered average {deliv:.1f} c/th")
    a.set_title(f"{s.name} forward price (c/th)", loc="left", fontsize=11, fontweight="bold")
    a.legend(loc="upper left", frameon=False, fontsize=8.5)
    a.grid(axis="y", alpha=0.25)
    lo_, hi_ = min(ser.min(), deliv), max(ser.max(), deliv)
    a.set_ylim(lo_ - 6, hi_ + (hi_ - lo_) * 0.35)

    b = axes[1, j]
    b.axhspan(70, 90, color="#eef3ee", zorder=0)
    b.text(0.01, 0.92, "Rule 2 band 70–90%", transform=b.transAxes, ha="left", fontsize=8, color="#5f7f5f")
    for k, col, lab, lw in [("Standard ladder", C_STD, "Standard ladder", 2.0), (ALT, C_V, "Value (alternative)", 2.0),
                            (CHOSEN, C_M, "Margin protection (chosen)", 2.4)]:
        r = res[k][(res[k].season == s.name) & (res[k].month < s.start)]
        xs = list(r.month) + [s.start]
        ys = list(r.hedge_pct * 100) + [r.hedge_pct.iloc[-1] * 100]
        b.step(xs, ys, where="post", color=col, lw=lw, label=lab)
    finals = sorted([(summ[k].loc[s.name, "final_pct"] * 100, col) for k, col in
                     [("Standard ladder", C_STD), (ALT, C_V), (CHOSEN, C_M)]])
    ypos = [finals[0][0]]
    for v, _ in finals[1:]:
        ypos.append(max(v, ypos[-1] + 4.5))           # keep end labels from overlapping
    for (v, col), yp in zip(finals, ypos):
        b.annotate(f"{v:.1f}%", xy=(s.start, v), xytext=(s.start + pd.Timedelta(days=4), yp), va="center",
                   fontsize=8.5, color=col, fontweight="bold")
    sm = summ[CHOSEN].loc[s.name, "realised_hedge_pnl_eur"] - base.loc[s.name, "realised_hedge_pnl_eur"]
    sv = summ[ALT].loc[s.name, "realised_hedge_pnl_eur"] - base.loc[s.name, "realised_hedge_pnl_eur"]
    b.set_title(f"{s.name} hedge (% of exposure)", loc="left", fontsize=11, fontweight="bold")
    b.text(0.99, 0.30, f"Result vs standard ladder\nMargin {eur_k(sm)}\nValue {eur_k(sv)}",
           transform=b.transAxes, ha="right", va="center", fontsize=8.8, color="#333333",
           bbox=dict(boxstyle="round,pad=0.35", fc="white", ec="#cccccc"))
    b.set_ylim(0, 100)
    b.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    b.grid(axis="y", alpha=0.25)
    b.set_xlim(pd.Timestamp("2024-03-20"), s.start + pd.Timedelta(days=45))
    span = (s.start - pd.Timestamp("2024-04-01")).days / 30.4
    b.xaxis.set_major_locator(mdates.MonthLocator(interval=1 if span <= 7 else (2 if span <= 13 else 3)))
    b.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    if j == 0:
        b.legend(loc="lower left", frameon=False, fontsize=8.5, bbox_to_anchor=(0.0, 0.07))
fig.suptitle("Rule 2 in the real history: margin protection raised cover as prices climbed; value waited for them to fall",
             x=0.01, ha="left", fontsize=13.5, fontweight="bold")
fig.text(0.01, 0.008, "Source: Yuno hedging exercise workbook (NBP Forwards, NBP Outturn). Both versions include rule 1. "
         "Hedge % is the position after each first-trading-day purchase; result = realised hedge P&L in delivery vs the "
         "standard ladder.", fontsize=8.3, color="#555555")
fig.tight_layout(rect=[0, 0.025, 1, 0.955])
fig.savefig(OUT / "rule2_margin_vs_value_hedge_paths.png", dpi=170)
plt.close(fig)

# chart B: what 10,000 simulated futures say
costs, move = detail["gbm"]
b0 = costs["Standard ladder"]
fig, (L, R) = plt.subplots(1, 2, figsize=(15.5, 6.6), gridspec_kw={"width_ratios": [1.1, 1]})
bins = np.quantile(move, np.linspace(0, 1, 21))
mid = pd.cut(move, bins, include_lowest=True)
for k, col, lab, ls in [("Rule 1 only", C_R1, "Rule 1 only", "--"), (ALT, C_V, "Value (alternative)", "-"),
                        (CHOSEN, C_M, "Margin protection (chosen)", "-")]:
    d = (costs[k] - b0) / 1e6
    g = pd.DataFrame({"m": move, "d": d, "bin": mid}).groupby("bin", observed=True)
    x = g.m.median() * 100
    L.plot(x, g.d.mean(), color=col, lw=2.4 if k == CHOSEN else 2.0, ls=ls, label=lab, marker="o", ms=3.5)
    if k != "Rule 1 only":
        L.fill_between(x, g.d.quantile(0.1), g.d.quantile(0.9), color=col, alpha=0.13, lw=0)
L.axhline(0, color="#333333", lw=0.9)
L.text(72, 0.06, "Standard ladder", fontsize=8.5, color="#333333", va="bottom")
L.set_xlabel("Gas price change from 1 Apr 2024 to delivery (%)")
L.set_ylabel("Cost vs standard ladder (€m), above 0 = dearer")
L.set_title("Cost vs standard ladder, by how far prices moved", loc="left", fontsize=11.5, fontweight="bold")
L.xaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:+.0f}%"))
L.legend(loc="upper center", frameon=False, fontsize=9)
L.grid(alpha=0.25)
L.text(0.01, 0.02, "Lines: average of each 5% slice of futures. Shading: middle 80% of outcomes.",
       transform=L.transAxes, fontsize=8.3, color="#555555")

edges = np.arange(-4.0, 15.25, 0.25)
tail = {}
for k, col, lab in [(ALT, C_V, "Value (alternative)"), (CHOSEN, C_M, "Margin protection (chosen)")]:
    d = (costs[k] - b0) / 1e6
    R.hist(d, bins=edges, histtype="stepfilled", alpha=0.25, color=col)
    R.hist(d, bins=edges, histtype="step", lw=1.8, color=col, label=lab)
    tail[k] = dict(p95=np.quantile(d, 0.95), over1=(d > 1).mean(), worst=d.max())
    R.axvline(tail[k]["p95"], ymax=0.74, color=col, ls="--", lw=1.4)
R.set_yscale("log")
R.set_ylim(0.8, 6e4)
R.set_xlim(edges[0], edges[-1])
R.set_xlabel("Cost vs standard ladder (€m), above 0 = dearer")
R.set_ylabel("Number of simulated futures (log scale)")
R.set_title("Spread of outcomes across 10,000 futures", loc="left", fontsize=11.5, fontweight="bold")
R.grid(alpha=0.25)
R.legend(loc="upper left", frameon=False, fontsize=9)
m_, v_ = tail[CHOSEN], tail[ALT]
txt = (f"1-in-20 worst case (dashed): margin +€{m_['p95']:.2f}m, value +€{v_['p95']:.2f}m\n"
       f"Chance of costing over €1m more: margin {m_['over1']*100:.0f}%, value {v_['over1']*100:.0f}%\n"
       f"Worst of 10,000 futures: margin +€{m_['worst']:.1f}m, value +€{v_['worst']:.1f}m")
R.text(0.98, 0.97, txt, transform=R.transAxes, ha="right", va="top", fontsize=8.8, color="#333333",
       bbox=dict(boxstyle="round,pad=0.4", fc="white", ec="#cccccc"))
fig.suptitle("10,000 simulated futures: no rule saves money on average, but the value version has a much worse bad tail",
             x=0.01, ha="left", fontsize=13.5, fontweight="bold")
fig.text(0.01, 0.01, "Random walk with no trend; volatility (34–40% a year) and correlation (0.97) measured from the "
         "workbook's forward marks. Every path starts from the real 1 Apr 2024 prices and inherited hedges; same rules "
         "and settings as the backtest.", fontsize=8.3, color="#555555")
fig.tight_layout(rect=[0, 0.035, 1, 0.94])
fig.savefig(OUT / "simulated_outcomes_margin_vs_value.png", dpi=170)
plt.close(fig)

# Quiet vs big-move markets: where each strategy gains or loses against the ladder.
absm = move.abs()
regime = []
for k in ["Rule 1 only", "Rule 2 margin only", "Rule 2 value only", CHOSEN, ALT]:
    d = costs[k] - b0
    regime.append({"strategy": k,
                   "quietest_20pct_of_futures_extra_cost_eur": d[absm < absm.quantile(0.2)].mean(),
                   "biggest_20pct_moves_extra_cost_eur": d[absm > absm.quantile(0.8)].mean(),
                   "top_10pct_price_rises_extra_cost_eur": d[move > move.quantile(0.9)].mean(),
                   "top_10pct_price_falls_extra_cost_eur": d[move < move.quantile(0.1)].mean(),
                   "share_of_futures_cheaper_than_standard": (d < -1e-6).mean()})
pd.DataFrame(regime).to_csv(OUT / "monte_carlo_quiet_vs_big_moves.csv", index=False)

# ----------------------------------------------------------------- console
# Short summary printed when the script finishes.
pd.set_option("display.width", 220)
print(bt[bt.season == "Total"][["strategy", "saving_vs_standard_eur"]].round(0).to_string(index=False))
m = pd.DataFrame(mc_rows)
print(m[m.strategy.isin(["Standard ladder", "Rule 1 only", CHOSEN, ALT])].round(3).to_string(index=False))
print(pd.DataFrame(ev).round(2).T.to_string())
