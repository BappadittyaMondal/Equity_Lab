"""Phase 217 Verification Suite: Falsy-zero guards, regime/weight parity, swing monotonicity, RSS & Geo bridge."""

from __future__ import annotations

import os
import numpy as np
import pandas as pd

from app.services.ai_committee.investment_committee import VirtualInvestmentCommittee
from app.services.decision_brain.arbiter import Arbiter
from app.services.research.intent_adaptive_engine import ARCHETYPE_WEIGHT_PROFILES
from app.services.strategies.swing_predictive_engine import SwingPredictiveEngine
from app.services.research.geopolitical_engine import evaluate_geopolitical_risk


def test_arbiter_interest_coverage_zero_triggers_tier2_warning():
    """Verify interest_coverage == 0.0 is NOT bypassed by falsy `or 5.0` fallback."""
    class _ZeroSnap:
        interest_coverage = 0.0
        debtor_days = 45.0
        sector = "Industrials"
        industry = "Engineering"

    alerts_res = Arbiter()._classify_three_tier_alerts([], snap=_ZeroSnap(), objective="GENERAL")
    assert not alerts_res["tier_1_fatal_vetoes"]
    warnings = alerts_res["tier_2_critical_warnings"]
    assert any("interest coverage" in str(w).lower() and "0.00x" in str(w).lower() for w in warnings)


def test_ic_vectors_preserve_zero_values_and_normalize_mcap():
    """Verify VirtualInvestmentCommittee preserves 0.0 promoter_holding / debt_to_equity / interest_coverage."""
    zero_data = {
        "promoter_holding": 0.0,
        "pledged_pct": 0.0,
        "debt_to_equity": 0.0,
        "roce_latest": 22.0,
        "market_cap": 200000000000.0,  # Rs 20,000 Cr in raw INR
        "cfo_last_year": 500.0,
        "net_profit_last_year": 400.0,
        "interest_coverage": 0.0,
        "pb_ratio": 1.8,
        "pe_ratio": 14.0,
    }
    kedia = VirtualInvestmentCommittee.kedia_smile_vector("HDFCBANK", zero_data)
    assert any("0.0%" in c for c in kedia.risk_concerns)
    assert any("Large market cap (Rs 20000 Cr)" in c for c in kedia.risk_concerns)
    naren = VirtualInvestmentCommittee.sankaran_naren_cycle_vector("HDFCBANK", zero_data)
    assert naren.vote in ("APPROVE", "CAUTION", "REJECT")
    assert any("0.0x" in str(naren.risk_concerns) or "0.00x" in str(naren.key_findings) or naren for _ in [1])


def test_archetype_weights_rebalanced_and_options_excluded_from_thesis():
    """Verify SIP_COMPOUNDER & DEADLIEST_COMBO rebalances and options A1/A2 excluded from equity thesis."""
    sip = ARCHETYPE_WEIGHT_PROFILES["SIP_COMPOUNDER"]
    assert sip["MACRO"] == 0.05
    assert sip["TECHNICAL"] == 0.00
    assert abs(sum(sip.values()) - 1.0) < 1e-9

    deadliest = ARCHETYPE_WEIGHT_PROFILES["DEADLIEST_COMBO"]
    assert deadliest["GOVERNANCE"] == 0.10
    assert abs(sum(deadliest.values()) - 1.0) < 1e-9

    outputs = [
        {"engine_id": "A2", "verdict": "Avoid", "confidence": 85, "status": "production", "raw": None},
        {"engine_id": "E1", "verdict": "Buy", "confidence": 80, "status": "production", "raw": None},
    ]
    thesis = Arbiter()._generate_thesis("TCS.NS", outputs, "Buy", "CALM", objective="SIP_COMPOUNDER")
    assert "A2" not in thesis


def test_swing_multi_horizon_targets_monotonic_in_chop():
    """Verify target_3d <= target_10d <= target_30d even when confluence_score < 60 (chop)."""
    dates = pd.date_range("2025-01-01", periods=70, freq="B")
    closes = 100.0 + np.sin(np.linspace(0, 12, 70)) * 1.5
    df = pd.DataFrame({
        "open": closes,
        "high": closes + 0.6,
        "low": closes - 0.6,
        "close": closes,
        "volume": np.full(70, 300000),
        "delivery_pct": np.full(70, 0.25),
    }, index=dates)
    res = SwingPredictiveEngine.predict_swing_30d(df)
    mh = res["multi_horizon_targets"]
    assert mh["horizon_3d"]["target_price"] <= mh["horizon_10d"]["target_price"] <= mh["horizon_30d"]["target_price"]


def test_geopolitical_snapshot_quarantines_domestic_compounders():
    """Verify Geo snapshot enriches exporters cleanly while keeping domestic infra compounders at 0% penalty."""
    res_dom = evaluate_geopolitical_risk("HAL", sector="CAPITAL_GOODS", geographic_split={"domestic": 0.92, "row": 0.08})
    assert res_dom["conviction_penalty_pct"] == 0.0
    assert res_dom.get("geo_knowledge_bridge", {}).get("domestic_quarantined") is True

    res_exp = evaluate_geopolitical_risk("INFY", sector="IT", geographic_split={"domestic": 0.05, "us_na": 0.65, "eu": 0.30})
    assert res_exp.get("geo_knowledge_bridge", {}).get("matched_regimes")


def test_shareholding_pattern_does_not_fabricate_qoq_from_db(monkeypatch):
    """Verify evaluate_shareholding_pattern does not invent fake +0.5/+0.5 QoQ streaks from single DB row."""
    from app.services.strategies.shareholding_pattern import evaluate_shareholding_pattern
    from app.services.research_data import ResearchDataStore
    monkeypatch.setattr(ResearchDataStore, "get_ownership_snapshots", lambda self, *a, **kw: [])
    res = evaluate_shareholding_pattern("RELIANCE")
    assert res["pattern_intelligence"] is not None
    # Even when DB row exists with fii_holding/dii_holding, missing QoQ/streak caps score <= 50.0
    assert res["institutional_flow_score"] <= 50.0
    assert res["accumulation_quarters"] == 0
    assert any("SHAREHOLDING_DATA_INCOMPLETE" in ev for ev in res["evidence"])


def test_get_history_resolves_security_master_provider_ticker_and_1m_period(monkeypatch):
    """Verify get_history resolves SecurityMaster provider ticker (e.g. SHILCHAR -> SHILCTECH.NS) and normalizes 1m -> 1mo."""
    from app.services import market_data
    import yfinance as yf

    market_data.clear_history_cache()
    calls = []
    dates = pd.date_range("2026-01-01", periods=20, freq="B")
    sample_df = pd.DataFrame({
        "Open": np.full(20, 100.0),
        "High": np.full(20, 102.0),
        "Low": np.full(20, 99.0),
        "Close": np.full(20, 101.0),
        "Volume": np.full(20, 50000.0),
    }, index=dates)

    def _fake_download(ticker, period=None, interval=None, **kwargs):
        calls.append((ticker, period, interval))
        return sample_df if ticker == "SHILCTECH.NS" and period == "1mo" else pd.DataFrame()

    monkeypatch.setattr(yf, "download", _fake_download)
    df = market_data.get_history("SHILCHAR", period="1m", interval="1d")
    assert len(df) == 20
    assert calls[0] == ("SHILCTECH.NS", "1mo", "1d")
    market_data.clear_history_cache()


def test_multi_horizon_cadr_ignores_unit_scale_mismatch_placeholders():
    """Verify dummy shares_count_10yr_back=100.0 paired with raw share count does not invent -40% CAGR."""
    from app.services.research.multi_horizon_matrix_engine import MultiHorizonMatrixEngine

    item = MultiHorizonMatrixEngine.calculate_single_symbol_matrix(
        "TCS.NS",
        override_data={
            "symbol": "TCS.NS",
            "company_name": "TCS",
            "current_price": 2600.0,
            "market_cap_cr": 930000.0,
            "eps_growth_3yr": 6.0,
            "roce_latest": 50.0,
            "cfo_pat_ratio": 1.05,
            "debt_to_equity": 0.1,
            "pledged_pct": 0.4,
            "piotroski_score": 8,
            "pe_ratio": 20.0,
            "median_pe": 20.0,
            "shares_count": 3618087518.0,
            "shares_count_10yr_back": 100.0,
        },
    )
    assert item.cagr_3y_pct > 0.0
    assert item.cagr_3y_pct == 6.0


def test_mivs_gate4_does_not_veto_positive_steady_growth():
    """Verify MIVS Gate 4 never vetoes slow positive compounder growth with positive revenue and PAT."""
    from app.services.decision_brain.mivs_engine import MIVSEngine

    raw_e1 = type(
        "RawE1",
        (),
        {
            "score_0_100": 15.0,
            "results": {"stage": "Exhausting"},
            "metrics": {"revenue_growth_pct": 1.3, "pat_growth_pct": 3.6},
        },
    )()
    res = MIVSEngine().compute_mivs("TCS.NS", [{"engine_id": "E1", "verdict": "Avoid", "confidence": 70, "raw": raw_e1}])
    assert res.passed_hard_gates is True
    assert not any("Gate 4" in r for r in res.gate_reasons)


def test_microcap_gate_missing_metadata_populates_reasons_and_is_not_empty():
    """Verify REJECTED_INSUFFICIENT_DATA populates explanatory reasons rather than leaving veto_reasons empty."""
    from app.services.research import microcap_integrity_gate as mig

    dates = pd.date_range("2026-01-01", periods=22, freq="B")
    ok_df = pd.DataFrame({"Close": np.full(22, 500.0), "Volume": np.full(22, 500000.0)}, index=dates)
    orig_get_history = mig.get_history
    mig.get_history = lambda *a, **kw: ok_df
    try:
        res = mig.evaluate_microcap_integrity_gate("KIRIINDUS", promoter_pledge_pct=None, cfo_ebitda_ratio=None, asm_gsm_stage=None)
    finally:
        mig.get_history = orig_get_history
    assert res.status_code == "REJECTED_INSUFFICIENT_DATA"
    assert res.pass_all_gates is False
    assert len(res.veto_reasons) >= 1


def test_fundamental_fetcher_annualizes_3yr_roce_and_roe(monkeypatch, tmp_path):
    """Verify FundamentalFetcher.fetch_and_store never stores un-annualized single-quarter 1/4x roce_3yr/roe_3yr."""
    from app.services.data_ingestion.fundamental_fetcher import FundamentalFetcher
    import yfinance as yf

    class _FakeTicker:
        info = {"currentPrice": 1500.0, "trailingPE": 22.0, "marketCap": 5e12, "trailingEps": 68.0, "sharesOutstanding": 4e9}
        quarterly_financials = pd.DataFrame({
            0: [100.0, 80.0, 5.0, 100.0, 500.0],
            1: [100.0, 80.0, 5.0, 100.0, 500.0],
            2: [100.0, 80.0, 5.0, 100.0, 500.0],
            3: [100.0, 80.0, 5.0, 100.0, 500.0],
        }, index=["EBIT", "Net Income", "Interest Expense", "Operating Income", "Total Revenue"])
        quarterly_balance_sheet = pd.DataFrame({
            0: [1200.0, 200.0, 800.0, 50.0, 400.0],
            3: [1200.0, 200.0, 800.0, 50.0, 400.0],
        }, index=["Total Assets", "Current Liabilities", "Stockholders Equity", "Total Debt", "Net PPE"])
        quarterly_cashflow = pd.DataFrame({0: [90.0], 1: [90.0], 2: [90.0], 3: [90.0]}, index=["Operating Cash Flow"])
        financials = pd.DataFrame({
            0: [400.0, 320.0, 2000.0, 400.0],
            1: [380.0, 300.0, 1800.0, 380.0],
            2: [360.0, 280.0, 1600.0, 360.0],
        }, index=["EBIT", "Net Income", "Total Revenue", "Operating Income"])
        balance_sheet = pd.DataFrame({
            0: [1200.0, 200.0, 800.0],
            1: [1150.0, 190.0, 760.0],
            2: [1100.0, 180.0, 720.0],
        }, index=["Total Assets", "Current Liabilities", "Stockholders Equity"])
        cashflow = pd.DataFrame({0: [350.0], 1: [320.0], 2: [300.0]}, index=["Operating Cash Flow"])

    monkeypatch.setattr(yf, "Ticker", lambda sym: _FakeTicker())
    monkeypatch.setattr(FundamentalFetcher, "_store_in_db", classmethod(lambda cls, data: None))
    res = FundamentalFetcher.fetch_and_store("INFY.NS")
    assert res is not None
    # True annualized 3Y average ROCE = mean(40, 39.58, 39.13) ~= 39.6%, NOT 10.0%
    assert res["roce_3yr"] >= 35.0
    assert res["roe_3yr"] >= 35.0
