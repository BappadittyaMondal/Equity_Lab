"""Phase 221 Verification Suite: Cross-Cap Market Regime Breadth, Zero-Default Unit Economics,
Insurance P/EV, GST/Sin-Tax & Multi-Leg RPT News Taxonomy, CNY/INR Geo Bridge & Corporate Actions Ingestion.
"""

from __future__ import annotations

import json
import numpy as np
import pandas as pd
from pathlib import Path
from unittest.mock import patch


def test_phase221_market_regime_cross_cap_breadth_divergence():
    """R1..R6 preserved while Nifty-up vs Smallcap-bleed sets breadth_divergence_flag & R2_BULL_VOLATILE."""
    from app.services.research.market_regime import classify_market_regime

    idx = pd.date_range("2026-06-01", periods=100, freq="B")
    # Nifty steady uptrend (+12% over 100d, +6% over last 20d)
    nifty_close = pd.Series(np.linspace(23000.0, 25800.0, 100), index=idx)
    nifty_df = pd.DataFrame({"Close": nifty_close})

    # Smallcap drifting sharply down over last 25 bars (-14% spread vs Nifty)
    sc_vals = np.concatenate([
        np.linspace(18000.0, 19000.0, 75),
        np.linspace(19000.0, 16200.0, 25),
    ])
    sc_close = pd.Series(sc_vals, index=idx)

    with patch("app.services.research.market_regime.get_history", return_value=nifty_df):
        res = classify_market_regime("^NSEI", smallcap_close=sc_close)

    assert res.regime_code in (
        "R1_BULL_TREND", "R2_BULL_VOLATILE", "R3_SIDEWAYS_RANGE",
        "R4_BEAR_TREND", "R5_PANIC_STRESS", "R6_RECOVERY_TRANSITION",
    )
    assert res.regime_code == "R2_BULL_VOLATILE"
    assert res.breadth_divergence_flag is True
    assert res.smallcap_nifty_spread_pct is not None and res.smallcap_nifty_spread_pct <= -8.0
    assert res.breadth_pct_above_50dma <= 40.0


def test_phase221_unit_economics_zero_default_and_insurance_pev():
    """Unit Economics must score strictly observed metrics without fabricating defaults & support Insurance P/EV."""
    from app.services.strategies.unit_economics import evaluate_unit_economics

    # Partial FINANCIALS input -> no fabricated credit_growth / credit_cost / casa_ratio
    res_fin = evaluate_unit_economics(
        "HDFCBANK",
        sector="FINANCIALS",
        operational_data={"net_interest_margin_pct": 4.2},
    )
    assert res_fin["status"] == "ASSESSED"
    assert res_fin["unit_economics_score"] > 50.0
    assert "credit_growth_pct" not in res_fin["metrics"]
    assert "casa_ratio_pct" not in res_fin["metrics"]
    assert res_fin["metrics"]["nim_pct"] == 4.2

    # Unrecognized/empty metrics on real ticker -> fail-closed None
    res_empty = evaluate_unit_economics(
        "REALCO",
        sector="MANUFACTURING",
        operational_data={"unrelated_key": 10.0},
    )
    assert res_empty["status"] == "data_insufficient"
    assert res_empty["unit_economics_score"] is None

    # Insurance P/EV valuation override calculation from cmp + embedded_value_per_share
    res_ins = evaluate_unit_economics(
        "LICI",
        sector="LIFE_INSURANCE",
        operational_data={
            "cmp": 850.0,
            "embedded_value_per_share": 500.0,
            "vnb_margin_pct": 18.0,
            "solvency_ratio": 2.0,
        },
    )
    assert res_ins["status"] == "ASSESSED"
    assert res_ins["metrics"]["price_to_ev"] == 1.7
    assert any("Embedded Value" in ev for ev in res_ins["evidence"])


def test_phase221_news_taxonomy_rpt_and_sin_tax_lag():
    """Verify MULTI_LEG_RPT_RESTRUCTURING and SIN_TAX_PASSTHROUGH_LAG classification without disturbing core 6 classes."""
    from app.services.research.daily_news_engine import classify_catalyst_class

    assert classify_catalyst_class("NTPC awards Rs 13500 Cr EPC contract") == "SOVEREIGN_ORDER_WIN"
    assert classify_catalyst_class("Tata Steel scrapped asset sale after proxy advisor concern") == "MULTI_LEG_RPT_RESTRUCTURING"
    assert classify_catalyst_class("40% GST sin tax hike compresses ITC operating margin during MRP pass-through") == "SIN_TAX_PASSTHROUGH_LAG"


def test_phase221_geo_snapshot_cny_inr_and_rbi_tightening_bridge():
    """Verify updated geo_sectors_snapshot.json preserves domestic quarantine and tracks CNY/INR & RBI tightening."""
    snap_path = Path("data/dynamic_knowledge/geo_sectors_snapshot.json")
    assert snap_path.is_file()
    data = json.loads(snap_path.read_text(encoding="utf-8"))
    regimes = data.get("regimes", {})
    assert "CNY_INR_EXPORT_COMPETITIVENESS" in regimes
    assert regimes["CNY_INR_EXPORT_COMPETITIVENESS"]["requires_export_exposure"] is True
    assert "RBI_DEC2026_TIGHTENING_CYCLE" in regimes
    assert regimes["RBI_DEC2026_TIGHTENING_CYCLE"]["q2_fy27_real_gdp_pct"] == 7.9
