"""Tests for the hedging model.

Why these tests exist
---------------------
- Hand-checked numbers: the model must match figures worked out by hand in the workbook.
- Rule behaviour: each rule must do what the presentation says it does.
- No hindsight: a purchase decision must not change if the price on or after the
  purchase day changes.
- Simulator: the fast Monte Carlo copy must match the main model to the cent.
- Headline results: if a change to the code moves a number in the presentation, a test fails.

Run with: python -m pytest
The workbook must be in data/ (see data/README.md). Tests that need it are skipped if not.
"""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import simulate as sim
from hedging import (SEASONS, load_data, make_rule1, make_rule2, percentile_rank, round_lot, run,
                     season_summary, to_sheet_layout)

WORKBOOK = Path(__file__).resolve().parents[1] / "data" / "Hedging-Exercise-Oct-2026.xlsx"
needs_workbook = pytest.mark.skipif(not WORKBOOK.exists(), reason="workbook not in data/")

# Same settings as the main results.
R1 = dict(window=60, scale=0.10, fmin=0.5, fmax=1.5, mode="sliding")
R2 = dict(lo=0.70, hi=0.90, window=250, min_obs=20)
OPEN = ["W24", "S25", "W25"]  # seasons still being hedged on 1 April 2024


@pytest.fixture(scope="module")
def data():
    return load_data(WORKBOOK)


def chosen(fwd, out, **kw):
    """Rule 1 + rule 2 margin protection, the chosen strategy."""
    return run(fwd, out, sizing=make_rule1(**R1), target_fn=make_rule2("margin", **R2), **kw)


def value(fwd, out, **kw):
    """Rule 1 + rule 2 value, the tested alternative."""
    return run(fwd, out, sizing=make_rule1(**R1), target_fn=make_rule2("value", **R2), **kw)


def total_pnl(res, out):
    return season_summary(res, out).realised_hedge_pnl_eur.sum()


# ----------------------------------------------------------------- small helpers (no workbook)
def test_percentile_rank_ends_and_ties():
    assert percentile_rank([1, 2, 3, 0]) == 0.0      # cheapest in the window
    assert percentile_rank([1, 2, 3, 4]) == 1.0      # dearest in the window
    assert percentile_rank([1, 2, 2]) == 0.75        # a tie counts half


def test_round_lot_rounds_halves_up():
    assert round_lot(2_500, 1_000) == 3_000
    assert round_lot(2_499.9999999, 1_000) == 3_000  # float noise doesn't flip it down
    assert round_lot(2_400, 1_000) == 2_000


def test_rule1_multiplier_is_capped_between_half_and_one_and_a_half():
    sizing = make_rule1(**R1)
    flat = pd.Series([100.0] * 59)
    # 30% below the average would give more than 1.5x, so it is capped at 1.5x.
    amount, info = sizing(gap=1_200, remaining=12, history=pd.concat([flat, pd.Series([70.0])]))
    assert info["multiplier"] == 1.5 and amount == pytest.approx(150)
    # 30% above the average is capped at 0.5x.
    amount, info = sizing(gap=1_200, remaining=12, history=pd.concat([flat, pd.Series([130.0])]))
    assert info["multiplier"] == 0.5 and amount == pytest.approx(50)


def test_rule1_final_month_buys_the_whole_gap():
    amount, _ = make_rule1(**R1)(gap=7_000, remaining=1, history=pd.Series([100.0] * 60))
    assert amount == 7_000


def test_rule2_margin_and_value_move_in_opposite_directions():
    season = SEASONS[1]
    dear = pd.Series(np.arange(1.0, 252.0))          # latest price is the dearest
    margin_target, _ = make_rule2("margin", **R2)(season, dear, 5)
    value_target, _ = make_rule2("value", **R2)(season, dear, 5)
    assert margin_target == pytest.approx(0.90 * season.exposure)
    assert value_target == pytest.approx(0.70 * season.exposure)


# ----------------------------------------------------------------- hand-checked numbers
@needs_workbook
def test_standard_ladder_w24_may_2024_matches_hand_check(data):
    fwd, out = data
    std = run(fwd, out)
    row = std[(std.season == "W24") & (std.month == pd.Timestamp("2024-05-01"))].iloc[0]
    assert row.bought == pytest.approx(2_400)        # (120,000 - 108,000) / 5 purchases
    assert row.wap == pytest.approx(138.225, abs=0.0005)
    assert row.mtm_eur == pytest.approx(-5_092_739, abs=1)


@needs_workbook
def test_fixed_target_strategies_end_on_80_percent(data):
    fwd, out = data
    for res in (run(fwd, out), run(fwd, out, sizing=make_rule1(**R1))):
        final = season_summary(res, out).set_index("season").final_pct
        assert np.allclose(final.loc[OPEN], 0.80)


@needs_workbook
def test_rule2_strategies_end_inside_the_70_to_90_band(data):
    fwd, out = data
    for res in (chosen(fwd, out), value(fwd, out)):
        final = season_summary(res, out).set_index("season").final_pct.loc[OPEN]
        assert ((final >= 0.70 - 1e-9) & (final <= 0.90 + 1e-9)).all()


@needs_workbook
def test_hedges_are_never_sold(data):
    fwd, out = data
    for res in (run(fwd, out), chosen(fwd, out), value(fwd, out)):
        assert (res.bought >= 0).all()


@needs_workbook
def test_no_blank_mtm_in_the_sheet_layout(data):
    fwd, out = data
    sheet = to_sheet_layout(chosen(fwd, out))
    for s in SEASONS:
        live = sheet[f"{s.name} Exposure (th/d)"].notna()
        assert sheet.loc[live, f"{s.name} Hedge MtM (EUR)"].notna().all(), s.name


# ----------------------------------------------------------------- no hindsight
@needs_workbook
def test_purchase_does_not_depend_on_prices_from_the_purchase_day_on(data):
    """Double every W25 price from one purchase day onwards. The amount bought that day
    must not change (only the price paid does), because the rules only see earlier prices."""
    fwd, out = data
    trade_day = pd.Timestamp("2025-06-02")
    shocked = fwd.copy()
    shocked.loc[shocked.index >= trade_day, "W25"] *= 2
    a, b = chosen(fwd, out), chosen(shocked, out)
    pick = (a.season == "W25") & (a.buy_date == trade_day)
    assert pick.sum() == 1
    assert a.loc[pick, "bought"].iloc[0] == pytest.approx(b.loc[pick, "bought"].iloc[0])
    assert a.loc[pick, "buy_price"].iloc[0] != pytest.approx(b.loc[pick, "buy_price"].iloc[0])


# ----------------------------------------------------------------- simulator
@needs_workbook
@pytest.mark.parametrize("lot, basis", [(None, "first_day"), (1_000, "first_day"), (None, "month_avg")])
def test_simulator_matches_main_model(data, lot, basis):
    fwd, out = data
    v = sim.validate(fwd, out, lot=lot, price_basis=basis)
    assert v.pnl_diff.abs().max() < 0.01
    assert v.wap_diff.abs().max() < 1e-9


# ----------------------------------------------------------------- headline results
@needs_workbook
def test_headline_results_in_the_presentation(data):
    fwd, out = data
    std = run(fwd, out)
    base = total_pnl(std, out)
    assert base == pytest.approx(-16.20e6, abs=0.005e6)                       # standard ladder hedge P&L
    assert total_pnl(run(fwd, out, sizing=make_rule1(**R1)), out) - base == pytest.approx(159e3, abs=0.5e3)
    assert total_pnl(chosen(fwd, out), out) - base == pytest.approx(89e3, abs=0.5e3)    # margin (chosen)
    assert total_pnl(value(fwd, out), out) - base == pytest.approx(290e3, abs=0.5e3)    # value (tested)


@needs_workbook
def test_final_cover_margin_vs_value(data):
    fwd, out = data
    m = season_summary(chosen(fwd, out), out).set_index("season").final_pct * 100
    v = season_summary(value(fwd, out), out).set_index("season").final_pct * 100
    assert m.loc[OPEN].round(1).tolist() == [88.5, 84.6, 70.6]
    assert v.loc[OPEN].round(1).tolist() == [73.5, 75.4, 89.9]
