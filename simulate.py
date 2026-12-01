"""Monte Carlo stress test of the hedging rules.

What this file does
-------------------
Runs every strategy across thousands of simulated price futures. Each future starts from
the real 1 April 2024 prices and the inherited positions.

Why it was added
----------------
The backtest is one price path, so a rule can look good just because of the order events
happened in. Simulating many futures shows what each rule does to the average cost and,
more importantly, to the bad outcomes. This is what the margin vs value choice rests on.

How it stays honest
-------------------
run_paths() is a fast copy of hedging.run() that handles all futures at once.
validate() checks it reproduces hedging.run() to the cent on the real price history, so
the simulation is only trusted if it matches the main model.

Price models (all start from the actual 1 April 2024 forward prices)
-------------------------------------------------------------------
- gbm:       random walk with no trend (today's forward is the best guess of the future
             price). Volatility and correlation are measured from the workbook prices.
             This is the main model.
- bootstrap: the real W25 daily moves from 2024-25, reshuffled in 10-day blocks so the
             big-move spells are kept, trend removed and scaled to each season's volatility.
- meanrev:   prices pulled back towards the 1 April 2024 level (half-life 6 months). This
             is the world where "buy cheap, wait when dear" pays, so it is the fair test
             for the value version.
During delivery the same process continues and its average is the day-ahead settlement.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from hedging import SEASONS, TARGET_RATIO, first_trading_day, load_data, make_rule1, make_rule2, round_lot, \
    run, season_summary, standard_sizing

HEDGE_SEASONS = [s for s in SEASONS if s.purchase_months]  # W24, S25, W25 (S24 has nothing left to buy)
# Same rule settings as the backtest.
R1 = dict(window=60, scale=0.10, fmin=0.5, fmax=1.5, min_obs=20)
R2 = dict(lo=0.70, hi=0.90, window=250, min_obs=20)

# Every strategy compared in the deck. Rule 1 changes timing; rule 2 changes the target.
STRATEGIES = {
    "Standard ladder": dict(rule1=False, rule2=None),
    "Rule 1 only": dict(rule1=True, rule2=None),
    "Rule 2 margin only": dict(rule1=False, rule2="margin"),
    "Rule 2 value only": dict(rule1=False, rule2="value"),
    "Rule 1 + Rule 2 margin": dict(rule1=True, rule2="margin"),
    "Rule 1 + Rule 2 value": dict(rule1=True, rule2="value"),
}


# ------------------------------------------------------------------ calendar
def season_calendars(fwd: pd.DataFrame) -> dict:
    """Trading dates before delivery for each season, with the position of each purchase
    month's first trading day (the purchase date) and of the day after its last trading
    day (used by the month-average price check)."""
    cal = {}
    for s in HEDGE_SEASONS:
        series = fwd[s.name].dropna()
        idx = [series.index.get_loc(first_trading_day(series, m)) for m in s.purchase_months]
        ends = [int(np.flatnonzero((series.index >= m) & (series.index < m + pd.offsets.MonthBegin(1)))[-1]) + 1
                for m in s.purchase_months]
        cal[s.name] = dict(dates=series.index, trade_idx=idx, month_end_idx=ends)
    return cal


# ------------------------------------------------------------- strategy core
def run_paths(paths: dict, settle: dict, cal: dict, rule1: bool, rule2: str | None,
              r1: dict = R1, r2: dict = R2, lot: float | None = None,
              price_basis: str = "first_day") -> dict:
    """The same logic as hedging.run(), applied to N simulated futures at once.

    paths[season]:  (N, T) forward prices on that season's trading dates before delivery
    settle[season]: (N,) average day-ahead price over the delivery period
    lot:            None = unrounded (main results); 1,000 = whole lots, as in run()
    price_basis:    "first_day" (main results) or "month_avg", as in run()
    returns {season: dict(hedged, wap, pnl)} with one value per future; pnl in EUR
    """
    if price_basis not in ("first_day", "month_avg"):
        raise ValueError(price_basis)
    res = {}
    for s in HEDGE_SEASONS:
        P = paths[s.name]
        n_paths = P.shape[0]
        vol = np.full(n_paths, s.inherited_volume, dtype=float)
        cost = vol * s.inherited_wap
        idx = cal[s.name]["trade_idx"]
        ends = cal[s.name]["month_end_idx"]
        for k, t in enumerate(idx):
            remaining = len(idx) - k
            hist = P[:, :t]                       # prices before the purchase date only (no hindsight)
            target = np.full(n_paths, TARGET_RATIO * s.exposure)
            if rule2:                              # rule 2: target from the 250-day price rank
                w = hist[:, -r2["window"]:]
                if w.shape[1] >= r2["min_obs"]:
                    last = w[:, -1:]
                    rank = (w[:, :-1] < last).mean(1) + 0.5 * (w[:, :-1] == last).mean(1)
                    ratio = (r2["lo"] + (r2["hi"] - r2["lo"]) * rank if rule2 == "margin"
                             else r2["hi"] - (r2["hi"] - r2["lo"]) * rank)
                    target = ratio * s.exposure
            if lot:
                target = round_lot(target, lot)
            gap = np.maximum(target - vol, 0.0)
            if remaining <= 1:
                clip = gap                         # deadline: buy whatever is left
            else:
                base = gap / remaining
                if rule1:                          # rule 1: scale the purchase by price vs 60-day average
                    h = hist[:, -r1["window"]:]
                    if h.shape[1] < r1["min_obs"]:
                        mult = 1.0
                    else:
                        d = hist[:, -1] / h.mean(1) - 1
                        mult = np.clip(1 - 0.5 * d / r1["scale"], r1["fmin"], r1["fmax"])
                    clip = np.minimum(base * mult, gap)
                else:
                    clip = base
            if lot:
                clip = np.minimum(round_lot(clip, lot), gap)
            vol = vol + clip
            if price_basis == "first_day":
                cost = cost + clip * P[:, t]
            else:                                  # same decision, bought evenly over the month
                cost = cost + clip * P[:, t:ends[k]].mean(1)
        wap = cost / vol
        pnl = vol * s.days * (settle[s.name] - wap) / 100
        res[s.name] = dict(hedged=vol, wap=wap, pnl=pnl)
    return res


def validate(fwd: pd.DataFrame, out: pd.Series, lot: float | None = None,
             price_basis: str = "first_day") -> pd.DataFrame:
    """Run the fast copy on the real price history and compare it with hedging.run().

    Every strategy and season should match to the cent. The tests and the sensitivity
    script both call this before trusting any simulation.
    """
    cal = season_calendars(fwd)
    paths = {s.name: fwd[s.name].dropna().values[None, :] for s in HEDGE_SEASONS}
    settle = {s.name: np.array([out[(out.index >= s.start) & (out.index <= s.end)].mean()])
              for s in HEDGE_SEASONS}
    rows = []
    for name, spec in STRATEGIES.items():
        fast = run_paths(paths, settle, cal, **spec, lot=lot, price_basis=price_basis)
        sizing = make_rule1(**R1, mode="sliding") if spec["rule1"] else standard_sizing
        target_fn = make_rule2(spec["rule2"], **R2) if spec["rule2"] else None
        eng = season_summary(run(fwd, out, sizing=sizing, target_fn=target_fn, lot=lot,
                                 price_basis=price_basis), out).set_index("season")
        for s in HEDGE_SEASONS:
            rows.append(dict(strategy=name, season=s.name,
                             engine_pnl=eng.loc[s.name, "realised_hedge_pnl_eur"],
                             fast_pnl=float(fast[s.name]["pnl"][0]),
                             engine_wap=eng.loc[s.name, "final_wap"], fast_wap=float(fast[s.name]["wap"][0])))
    v = pd.DataFrame(rows)
    v["pnl_diff"] = v.fast_pnl - v.engine_pnl
    v["wap_diff"] = v.fast_wap - v.engine_wap
    return v


# --------------------------------------------------------------- price models
def master_calendar(fwd: pd.DataFrame) -> pd.DatetimeIndex:
    """Real forward trading dates, then weekdays to the end of W25 delivery."""
    extra = pd.bdate_range(fwd.index.max() + pd.Timedelta(days=1), "2026-03-31")
    return fwd.index.union(extra)


def estimate_params(fwd: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Daily volatility of each season and the correlation between seasons, from the workbook."""
    r = np.log(fwd[[s.name for s in HEDGE_SEASONS]]).diff()
    vol = r.std().values                         # daily
    corr = r.corr().values
    return vol, corr


def simulate_log_paths(fwd: pd.DataFrame, n: int, model: str, seed: int,
                       half_life_years: float = 0.5, block: int = 10) -> tuple[pd.DatetimeIndex, np.ndarray]:
    """Simulate N futures. Returns (dates, X), with X the log prices, shape (seasons, N, dates).

    A fixed seed makes every run give the same futures, so results can be reproduced.
    """
    rng = np.random.default_rng(seed)
    dates = master_calendar(fwd)
    steps = len(dates) - 1
    vol, corr = estimate_params(fwd)
    x0 = np.log(fwd[[s.name for s in HEDGE_SEASONS]].iloc[0].values)
    k = len(HEDGE_SEASONS)

    if model in ("gbm", "meanrev"):
        L = np.linalg.cholesky(corr)
        z = rng.standard_normal((n, steps, k)) @ L.T          # random moves, correlated across seasons
        shocks = z * vol                                       # daily log shocks
    elif model == "bootstrap":
        r = np.log(fwd["W25"].dropna()).diff().dropna().values
        std = (r - r.mean()) / r.std()                         # real moves, trend removed
        n_blocks = int(np.ceil(steps / block))
        starts = rng.integers(0, len(std), size=(n, n_blocks))
        pos = (starts[:, :, None] + np.arange(block)[None, None, :]) % len(std)
        common = std[pos].reshape(n, -1)[:, :steps]
        # same move for every season, scaled to its own volatility, with a small adjustment
        # that keeps each season's expected price flat (no built-in trend)
        adj = np.log(np.mean(np.exp(std[:, None] * vol[None, :]), axis=0))
        shocks = common[:, :, None] * vol[None, None, :] - adj[None, None, :]
    else:
        raise ValueError(model)

    X = np.empty((k, n, steps + 1))
    X[:, :, 0] = x0[:, None]
    if model == "meanrev":
        kappa = np.log(2) / (half_life_years * 252)            # per trading day
        mu = x0 - (vol ** 2) / (4 * kappa)                     # long-run level is about the start price
        for t in range(steps):
            X[:, :, t + 1] = X[:, :, t] + kappa * (mu[:, None] - X[:, :, t]) + shocks[:, t, :].T
    else:
        drift = -0.5 * vol ** 2 if model == "gbm" else np.zeros(k)  # keeps E[price] constant
        X[:, :, 1:] = x0[:, None, None] + np.cumsum(shocks.transpose(2, 0, 1) + drift[:, None, None], axis=2)
    return dates, X


def run_model_detail(fwd: pd.DataFrame, n: int, model: str, seed: int, **kw) -> tuple[pd.DataFrame, pd.Series]:
    """Total cost in each future for every strategy, plus how far prices moved in that future.

    market move = change from the 1 April 2024 forward to the delivered average price,
    averaged over W24, S25 and W25 and weighted by the volume each season still had to buy.
    Used to chart cost against the size of the price move.
    """
    dates, X = simulate_log_paths(fwd, n, model, seed, **kw)
    paths, settle = paths_from_sim(fwd, dates, X)
    cal = season_calendars(fwd)
    spot_cost = sum(s.exposure * s.days * settle[s.name] / 100 for s in HEDGE_SEASONS)
    cols = {}
    for name, spec in STRATEGIES.items():
        res = run_paths(paths, settle, cal, **spec)
        cols[name] = spot_cost - sum(res[s.name]["pnl"] for s in HEDGE_SEASONS)
    w = {s.name: TARGET_RATIO * s.exposure - s.inherited_volume for s in HEDGE_SEASONS}
    move = sum(w[s.name] * (settle[s.name] / fwd[s.name].dropna().iloc[0] - 1) for s in HEDGE_SEASONS) / sum(w.values())
    return pd.DataFrame(cols), pd.Series(move, name="market_move")


def paths_from_sim(fwd: pd.DataFrame, dates: pd.DatetimeIndex, X: np.ndarray) -> tuple[dict, dict]:
    """Turn simulated log prices into the forward prices each rule sees and the delivery settlement."""
    paths, settle = {}, {}
    for i, s in enumerate(HEDGE_SEASONS):
        sd = fwd[s.name].dropna().index
        pos = dates.get_indexer(sd)
        paths[s.name] = np.exp(X[i][:, pos])
        dmask = (dates >= s.start) & (dates <= s.end)
        settle[s.name] = np.exp(X[i][:, dmask]).mean(1)
    return paths, settle


def run_model(fwd: pd.DataFrame, n: int, model: str, seed: int, **kw) -> pd.DataFrame:
    """Total cost of supplying W24+S25+W25 customers (EUR) for every strategy and path."""
    return run_model_detail(fwd, n, model, seed, **kw)[0]


def summarise(costs: pd.DataFrame) -> pd.DataFrame:
    """Average saving and bad-outcome measures for each strategy against the standard ladder."""
    base = costs["Standard ladder"]
    rows = []
    for name in costs:
        c, d = costs[name], costs[name] - base
        worst = c >= c.quantile(0.95)
        rows.append({
            "strategy": name,
            "avg_cost_vs_standard_eur": d.mean(),
            "share_of_paths_cheaper_than_standard": (d < -1e-6).mean(),
            "cost_sd_eur": c.std(),
            "p95_cost_vs_standard_p95_eur": c.quantile(0.95) - base.quantile(0.95),
            "worst5pct_avg_cost_vs_standard_eur": c[worst].mean() - base[base >= base.quantile(0.95)].mean(),
            "worst_path_saving_vs_standard_eur": d.min(),
            "worst_path_extra_cost_vs_standard_eur": d.max(),
        })
    return pd.DataFrame(rows)


if __name__ == "__main__":
    # Running this file on its own just prints the check against the main model.
    ROOT = Path(__file__).parent
    fwd, out = load_data(ROOT / "data" / "Hedging-Exercise-Oct-2026.xlsx")
    v = validate(fwd, out)
    print(v[["strategy", "season", "engine_pnl", "fast_pnl", "pnl_diff", "wap_diff"]].to_string())
    print("max abs pnl diff", v.pnl_diff.abs().max(), "max abs wap diff", v.wap_diff.abs().max())
