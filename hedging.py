"""Core hedging model for the Yuno Energy NBP gas hedging exercise.

What this file does
-------------------
Loads the workbook prices and steps through every season month by month, buying hedges
by a sizing rule and working out the position, weighted average price (WAP) and
mark-to-market (MtM) after each month. Every other script builds on this one.

Why it is written this way
--------------------------
One engine runs every strategy (standard ladder, rule 1, rule 2 and their mixes), so the
comparisons are like for like: only the rule changes, never the plumbing.

Conventions (agreed during the exercise and listed in the presentation notes)
-----------------------------------------------------------------------------
- It is 1 April 2024. The April 2024 positions are inherited and taken as given.
- One purchase a month from May 2024, on the first trading day, at that day's season
  forward price. Purchases are made OTC, because they are smaller than the ICE screen
  minimum of 5,000 th/d.
- Each row is the position after that month's purchase.
- Hedging finishes in the month before delivery (September for winters, March for summers).
- Standard ladder = catch-up purchases: (target - inherited) / purchases remaining, so every
  season lands exactly on 80% in the month before delivery.
- MtM = (market - WAP) / 100 x volume x days, in EUR (c/th treated as euro cents).
    before delivery: market = month-average forward price for that season, days = season days
    during delivery: market = month-average outturn (all calendar days), days = month days
- The optimised rules only see prices up to the trading day BEFORE each purchase, so no
  rule can use the price it is about to trade at (no hindsight).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

# Policy target and the reporting window used in the workbook.
TARGET_RATIO = 0.80
FIRST_PURCHASE_MONTH = pd.Timestamp("2024-05-01")
REPORT_MONTHS = pd.date_range("2024-04-01", "2026-03-01", freq="MS")


@dataclass(frozen=True)
class Season:
    """One delivery season and its starting (inherited) position from the workbook."""
    name: str
    column: str
    start: pd.Timestamp
    end: pd.Timestamp
    exposure: float
    inherited_volume: float
    inherited_wap: float

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def last_purchase_month(self) -> pd.Timestamp:
        # Hedging completes in the month before delivery starts.
        return self.start - pd.offsets.MonthBegin(1)

    @property
    def purchase_months(self) -> list[pd.Timestamp]:
        # S24 is already delivering on 1 April 2024, so it has no purchases left.
        if self.last_purchase_month < FIRST_PURCHASE_MONTH:
            return []
        return list(pd.date_range(FIRST_PURCHASE_MONTH, self.last_purchase_month, freq="MS"))


# Exposure and inherited positions as given in the workbook (th/d and c/th).
SEASONS = [
    Season("S24", "Summer 2024 (c/th)", pd.Timestamp("2024-04-01"), pd.Timestamp("2024-09-30"), 100_000, 80_000, 156.0),
    Season("W24", "Winter 2024 (c/th)", pd.Timestamp("2024-10-01"), pd.Timestamp("2025-03-31"), 150_000, 108_000, 139.0),
    Season("S25", "Summer 2025 (c/th)", pd.Timestamp("2025-04-01"), pd.Timestamp("2025-09-30"), 100_000, 39_000, 101.0),
    Season("W25", "Winter 2025 (c/th)", pd.Timestamp("2025-10-01"), pd.Timestamp("2026-03-31"), 150_000, 9_000, 106.0),
]


# --------------------------------------------------------------------------- data
def load_data(path: str | Path) -> tuple[pd.DataFrame, pd.Series]:
    """Read the workbook. Returns (daily forward prices by season, daily outturn price).

    Empty trailing rows are dropped and the outturn is cut at 31 March 2026, where the
    exercise ends.
    """
    fwd = pd.read_excel(path, sheet_name="NBP Forwards")
    fwd = fwd.dropna(subset=["Trade Date"]).set_index("Trade Date").sort_index()
    fwd.index = pd.to_datetime(fwd.index)
    fwd = fwd.rename(columns={s.column: s.name for s in SEASONS})[[s.name for s in SEASONS]]
    fwd = fwd.dropna(how="all")

    out = pd.read_excel(path, sheet_name="NBP Outturn").dropna(subset=["Date"])
    out = out.set_index(pd.to_datetime(out["Date"]))["Price (c/th)"].sort_index()
    out = out[out.index <= pd.Timestamp("2026-03-31")]  # exercise scope ends Mar 2026
    return fwd, out


def month_avg(series: pd.Series, month: pd.Timestamp) -> float:
    """Average of a daily price series over one calendar month (used for MtM)."""
    s = series.dropna()
    s = s[(s.index >= month) & (s.index < month + pd.offsets.MonthBegin(1))]
    return float(s.mean()) if len(s) else np.nan


def first_trading_day(series: pd.Series, month: pd.Timestamp) -> pd.Timestamp:
    """First date in the month with a price, which is the purchase date."""
    s = series.dropna()
    s = s[(s.index >= month) & (s.index < month + pd.offsets.MonthBegin(1))]
    return s.index[0]


def round_lot(x, lot: float):
    """Round to the nearest whole lot, halves rounded up (2,500 -> 3,000 for 1,000 lots).

    Only used by the whole-lots check. Works on single numbers and numpy arrays. The tiny
    extra stops float noise such as 2,499.9999999 from rounding the wrong way.
    """
    return np.floor(np.asarray(x, dtype=float) / lot + 0.5 + 1e-9) * lot


# ----------------------------------------------------------------- sizing rules
# A sizing rule decides how much to buy this month, given the gap to target and the
# number of purchases left. Each returns (amount, info) where info is logged per trade.

def standard_sizing(gap: float, remaining: int, history: pd.Series, **_) -> tuple[float, dict]:
    """Standard (catch-up) ladder: an equal share of the remaining gap each month."""
    return gap / remaining, {"multiplier": 1.0}


def make_rule1(window: int = 60, scale: float = 0.10, fmin: float = 0.5, fmax: float = 1.5,
               min_obs: int = 20, mode: str = "sliding"):
    """Rule 1: buy more when the price is below its recent average, less when above.

    Why: it changes the timing of purchases (not the total), so the hedge is built more
    cheaply on average without ending anywhere other than the target.

    base purchase = remaining gap / purchases remaining (recalculated every month)
    signal d      = last close before the purchase / trailing 60-day average - 1
    sliding:        multiplier = 1 - 0.5 x d / scale, kept between 0.5 and 1.5
                    (10% below average -> 1.5x, 10% above -> 0.5x)
    bands:          10% or more below -> 1.5x, 10% or more above -> 0.5x, else 1.0x
                    (tested in the sensitivity grid, not used in the main results)
    The final purchase month always buys whatever is left, so the target is always met.
    """
    def sizing(gap: float, remaining: int, history: pd.Series, **_) -> tuple[float, dict]:
        info = {"signal_price": np.nan, "trailing_avg": np.nan, "deviation": np.nan, "multiplier": np.nan}
        if remaining <= 1:
            # Deadline month: buy the full remaining gap. The signal is logged for reference only.
            info["multiplier"] = np.nan
            if len(history):
                info["signal_price"] = float(history.iloc[-1])
                info["trailing_avg"] = float(history.iloc[-window:].mean())
                info["deviation"] = info["signal_price"] / info["trailing_avg"] - 1
            return gap, info
        base = gap / remaining
        h = history.iloc[-window:]
        if len(h) < min_obs:
            mult = 1.0  # not enough price history yet for a fair average
        else:
            p, avg = float(history.iloc[-1]), float(h.mean())
            d = p / avg - 1
            info.update(signal_price=p, trailing_avg=avg, deviation=d)
            if mode == "sliding":
                mult = float(np.clip(1 - 0.5 * d / scale, fmin, fmax))
            elif mode == "bands":
                mult = fmax if d <= -scale else (fmin if d >= scale else 1.0)
            else:
                raise ValueError(mode)
        info["multiplier"] = mult
        # Never buy more than the gap, so a big multiplier can't overshoot the target.
        return min(base * mult, gap), info

    return sizing


def percentile_rank(window: pd.Series | np.ndarray) -> float:
    """Where the latest price sits among the earlier prices in the window.

    0 = the latest price is the cheapest in the window, 1 = the dearest (ties count half).
    """
    w = np.asarray(window, dtype=float)
    p, others = w[-1], w[:-1]
    return float((others < p).mean() + 0.5 * (others == p).mean())


def make_rule2(mode: str = "margin", lo: float = 0.70, hi: float = 0.90, window: int = 250,
               min_obs: int = 20):
    """Rule 2: move the target cover between 70% and 90%, depending on how high prices are.

    Why: rule 1 only changes timing. Rule 2 decides how much cover to hold, recalculated
    every month, and rule 1 then sizes each purchase towards that target.

    rank   = percentile of the last close before the purchase within that season's past
             250 trading days of prices (all available if fewer)
    margin = 70% + 20% x rank   (dearer -> more cover, protects margin; the chosen version)
    value  = 90% - 20% x rank   (cheaper -> more cover, a bet that prices revert; tested)
    Fewer than 20 prices -> 80% (no signal yet). Hedges are never sold, so a falling target
    just pauses buying.
    """
    if mode not in ("margin", "value"):
        raise ValueError(mode)

    def target_fn(season: Season, history: pd.Series, remaining: int) -> tuple[float, dict]:
        w = history.iloc[-window:]
        if len(w) < min_obs:
            return TARGET_RATIO * season.exposure, {"rank": np.nan, "rank_obs": len(w),
                                                    "target_pct": TARGET_RATIO}
        rank = percentile_rank(w.values)
        ratio = lo + (hi - lo) * rank if mode == "margin" else hi - (hi - lo) * rank
        return ratio * season.exposure, {"rank": rank, "rank_obs": len(w), "target_pct": ratio}

    return target_fn


# ------------------------------------------------------------------- engine
def run(fwd: pd.DataFrame, out: pd.Series, sizing=standard_sizing, target_fn=None,
        signal_lag: int = 1, lot: float | None = None, price_basis: str = "first_day") -> pd.DataFrame:
    """Step every season through every reporting month and return one row per season-month.

    sizing:      how much to buy each month (standard_sizing or make_rule1(...))
    target_fn:   the target cover; None = 80% of exposure, or make_rule2(...)
    signal_lag:  1 = the rules see prices up to the day before the purchase (no hindsight)
    lot:         None (main results) keeps the unrounded volumes. 1,000 rounds each target
                 and purchase to whole ICE lots, halves up (whole-lots check). The next
                 purchase is sized on the actual rounded position, as a desk would.
    price_basis: "first_day" (main results) buys at the first trading day's price.
                 "month_avg" makes the same decision but prices the purchase at the
                 month-average forward, as if spread evenly over the month (month-average
                 check). Volumes are identical; only the price paid changes.
    """
    if price_basis not in ("first_day", "month_avg"):
        raise ValueError(price_basis)
    rows = []
    for s in SEASONS:
        series = fwd[s.name].dropna()
        vol, cost = s.inherited_volume, s.inherited_volume * s.inherited_wap
        pmonths = s.purchase_months
        std_clip = (TARGET_RATIO * s.exposure - s.inherited_volume) / len(pmonths) if pmonths else 0.0
        for m in REPORT_MONTHS:
            if m > s.end:
                break
            rec = {"season": s.name, "month": m, "exposure": s.exposure, "buy_date": pd.NaT,
                   "buy_price": np.nan, "bought": 0.0, "std_clip": np.nan, "target": np.nan}

            # 1. Purchase month: work out the target, the gap and how much to buy.
            if m in pmonths:
                k = pmonths.index(m)
                remaining = len(pmonths) - k
                t = first_trading_day(series, m)
                history = series[series.index < t] if signal_lag else series[series.index <= t]
                target, tinfo = TARGET_RATIO * s.exposure, {}
                if target_fn:
                    target = target_fn(s, history, remaining)
                    if isinstance(target, tuple):
                        target, tinfo = target
                if lot:
                    target = float(round_lot(target, lot))
                gap = max(target - vol, 0.0)  # never sell: a gap below zero means buy nothing
                bought, info = sizing(gap, remaining, history)
                model_clip = bought
                if lot:
                    bought = min(float(round_lot(bought, lot)), gap)
                info = {**tinfo, **info}
                price = float(series.loc[t]) if price_basis == "first_day" else month_avg(series, m)
                vol += bought
                cost += bought * price
                rec.update(buy_date=t, buy_price=price, bought=bought, model_clip=model_clip,
                           std_clip=std_clip, base_clip=gap / remaining, target=target, **info)

            # 2. Every month: value the position against the market (forward, then outturn).
            wap = cost / vol
            if m < s.start:
                market, days, basis = month_avg(series, m), s.days, "forward"
            else:
                market, days, basis = month_avg(out, m), m.days_in_month, "outturn"
            rec.update(hedged=vol, hedge_pct=vol / s.exposure, wap=wap, market=market,
                       basis=basis, gap_c_th=market - wap, mtm_days=days,
                       mtm_eur=(market - wap) / 100 * vol * days)
            rows.append(rec)
    return pd.DataFrame(rows)


def season_summary(res: pd.DataFrame, out: pd.Series) -> pd.DataFrame:
    """Final position and realised result for each season.

    realised hedge P&L = sum of the delivery-month MtMs (what the swaps pay or cost
                         against the day-ahead price)
    all-in cost        = full exposure bought at day-ahead, minus the hedge P&L, per therm
    Exposure is the same in every strategy, so comparing hedge P&L is the same as comparing
    the total cost of supplying customers.
    """
    rows = []
    for s in SEASONS:
        r = res[res.season == s.name]
        deliv = r[r.basis == "outturn"]
        spot = out[(out.index >= s.start) & (out.index <= s.end)]
        spot_cost = s.exposure * spot.sum() / 100
        pnl = deliv.mtm_eur.sum()
        rows.append({
            "season": s.name,
            "final_hedged": r.hedged.iloc[-1],
            "final_pct": r.hedge_pct.iloc[-1],
            "final_wap": r.wap.iloc[-1],
            "delivery_avg_outturn": spot.mean(),
            "realised_hedge_pnl_eur": pnl,
            "all_in_cost_c_th": (spot_cost - pnl) * 100 / (s.exposure * s.days),
        })
    return pd.DataFrame(rows)


def to_sheet_layout(res: pd.DataFrame) -> pd.DataFrame:
    """Wide table in the same layout as the workbook (columns B:R), for pasting in."""
    wide = pd.DataFrame({"Reporting Month": REPORT_MONTHS})
    for s in SEASONS:
        r = res[res.season == s.name].set_index("month")
        wide[f"{s.name} Exposure (th/d)"] = wide["Reporting Month"].map(r.exposure).astype("Int64")
        wide[f"{s.name} Hedge Volume (th/d)"] = wide["Reporting Month"].map(r.hedged)
        wide[f"{s.name} Hedge WAP (c/th)"] = wide["Reporting Month"].map(r.wap)
        wide[f"{s.name} Hedge MtM (EUR)"] = wide["Reporting Month"].map(r.mtm_eur)
    wide["Reporting Month"] = wide["Reporting Month"].dt.strftime("%d/%m/%Y")
    return wide
