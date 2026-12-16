"""Phase 227 Regression Tests: Cross-File Conflict Resolution, Quantum Rebalance Guards,
90D ML Fallback Bounds, Turnaround CFO-None Fail-Closed & Unified Five-Tier Orchestrator.
"""

from pathlib import Path
from app.services.ml.baseline_model import predict_outperformance_prob_details
from app.services.research.intent_adaptive_engine import QueryAdaptiveConstraintEngine
from app.services.decision_brain.horizon_adaptive_engine import HorizonAdaptiveEngine
from app.services.turnaround.feature_engine import extract_turnaround_features
from app.services.turnaround.turnaround_model import predict_turnaround_probabilities
from app.services.turnaround.lifecycle import evaluate_lifecycle_state
from app.services.market_data import validate_cross_source_price
from app.services.research.security_master import SecurityMaster
from app.services.research.daily_news_engine import (
    classify_catalyst_class,
    pair_corporate_disruption_resolution,
    evaluate_consortium_tenure_order,
    evaluate_deferred_open_offer,
)
from app.services.forensic.concall_earnings_triage import ConcallEarningsTriage
from app.services.strategies.forensic_engine import compute_indas103_tangible_adjustments
from app.services.strategies.shareholding_pattern import evaluate_widely_held_governance, reconcile_post_quarter_mps
from app.services.strategies.short_term_prediction_engine import ShortTermPredictionEngine
from app.services.research.five_tier_scanner import FiveTierScannerOrchestrator
from app.services.research.report_archiver import resolve_report_subfolder
from app.services.research.deadliest_combo_pipeline import _check_hard_gates, calculate_continuous_q_bounds


def test_phase227_ml_90d_fallback_damping_and_geo_routing():
    d90 = predict_outperformance_prob_details("TCS", 75.0, horizon="90D")
    d1y = predict_outperformance_prob_details("TCS", 75.0, horizon="1Y")
    assert d90["is_fallback"] is True
    assert d90["outperformance_probability"] <= 0.60
    assert d90["outperformance_probability"] < d1y["outperformance_probability"]
    assert QueryAdaptiveConstraintEngine.detect_query_intent(
        "Middle East war oil shock impact on ONGC and paint stocks"
    ) == "MACRO_GEOPOLITICAL"
    assert SecurityMaster.get_provider_ticker("^NSEI", "yfinance") == "^NSEI"


def test_phase227_turnaround_cfo_none_and_arbiter_raw_cfo_parity():
    feats = extract_turnaround_features([
        {"period_end": "2025-03-31", "revenue_inr": 900.0, "opm_pct": 10.0, "pat_inr": 20.0},
        {"period_end": "2025-06-30", "revenue_inr": 950.0, "opm_pct": 13.0, "pat_inr": 35.0},
    ])
    assert feats["has_cfo"] is False
    assert feats["cfo_to_pat"] is None
    assert evaluate_lifecycle_state(feats)["cfo_observed"] is False
    assert predict_turnaround_probabilities(feats)["status"] == "data_insufficient"

    adp_pass = QueryAdaptiveConstraintEngine.evaluate_adaptive_constraints(
        "TURNAROUND",
        {"cfo_pat_ratio": -2.5, "cfo_last_year": 50.0, "net_profit_last_year": -20.0, "interest_coverage": 3.0, "pledged_pct": 0.0, "cash_and_equivalents": 100.0},
    )
    assert adp_pass["passed"] is True


def test_phase227_horizon_vcp_fail_closed_and_deadliest_debt_guard():
    res_unobs = HorizonAdaptiveEngine.evaluate_horizon_evidence("TEST", "SWING_10D", {"adtv_cr": 8.0, "circuit_band_pct": 20.0, "asm_stage": "CLEAN", "esm_stage": "CLEAN"})
    assert res_unobs["evidence_score"] < 65.0
    assert any("VCP base tightness unobserved" in t for t in res_unobs["tightened_parameters"])

    q_obs, _, _, _ = calculate_continuous_q_bounds({"cfo_pat": 1.0, "pledged_pct": 0.0, "debt_to_equity": 0.0})
    q_missing, _, _, _ = calculate_continuous_q_bounds({"cfo_pat": 1.0, "pledged_pct": 0.0})
    assert q_obs > q_missing

    sast_dq = _check_hard_gates({"market_cap": 3000.0, "sast_reg31_live_pledge": True})
    assert sast_dq is not None and "SAST Reg 31" in sast_dq


def test_phase227_news_concall_indas103_sast_and_shared_orchestrator(tmp_path: Path):
    assert classify_catalyst_class("BEL consortium awaits LoA, not officially informed under Reg 30(11)") == "UNCONFIRMED_L1_OR_RUMOUR_PENDING_AWARD"
    assert classify_catalyst_class("Promoter block deal sell in Tips Music absorbed by SBI Mutual Fund and UTI Mutual Fund") == "PE_BLOCK_DII_ABSORBED"

    paired = pair_corporate_disruption_resolution([
        {"symbol": "BGWTATO", "event_family": "PLANT_DISRUPTION", "status": "OPEN"},
        {"symbol": "BGWTATO", "event_family": "PLANT_DISRUPTION", "status": "RESTARTED"},
    ])
    assert len(paired) == 1 and paired[0]["state"] == "RESOLVED_POSITIVE_REVERSAL"
    assert evaluate_consortium_tenure_order(15000.0, 20.0, 60.0)["annualized_revenue_runrate_cr"] == 600.0

    oo = evaluate_deferred_open_offer(6584.60, months_to_dps=18.0, offer_size_pct=26.0, eligible_non_promoter_float_pct=36.5)
    assert oo["accrued_dps_floor_inr"] == 7572.29

    tri = ConcallEarningsTriage.audit_earnings_reaction("LTTS", headline_pat_growth_yoy_pct=8.0, ebitda_margin_bps_change=-120.0, order_inflow_growth_yoy_pct=5.0, exceptional_items_detected=["SEZ land sale"])
    assert tri["classification"] == "ARTIFICIAL_ONE_OFF_PAT_INFLATION"
    assert ConcallEarningsTriage.evaluate_implied_h2_runrate(20.0, -25.0, 82.0)["execution_cliff_risk"] is True

    ind = compute_indas103_tangible_adjustments(ebit_cr=140.0, capital_employed_cr=800.0, goodwill_cr=400.0, acquired_intangibles_cr=150.0, ppa_amortization_cr=12.0, pat_cr=90.0, shares_cr=0.75, liquid_cash_cr=50.0, unquoted_subsidiary_investments_cr=648.0)
    assert ind["core_tangible_roic_pct"] > 70.0 and ind["true_liquid_net_cash_cr"] == 50.0

    assert evaluate_widely_held_governance(0.0, 44.0, pledge_pct=0.0, adtv_cr=15.0)["governance_path"] == "WIDELY_HELD_MII_EXCEPTION"
    assert reconcile_post_quarter_mps(76.55, [1.55])["mps_compliant_75pct"] is True

    px = validate_cross_source_price(285.25, 276.00, yahoo_last_trade_date="2026-12-11", latest_session_date="2026-12-15")
    assert px["effective_price"] == 276.00 and px["stale_session_override"] is True

    sf, _ = resolve_report_subfolder("smart money superstar scan")
    assert sf == "Smart_Suparstar_Investor_Selection"

    cones = ShortTermPredictionEngine.generate_conformal_prediction_cones(1000.0, 20.0, symbol="TCS.NS")
    assert "horizon_15d" in cones

    assert FiveTierScannerOrchestrator.assign_tier_with_hysteresis(995.0, avg_5d_mcap_cr=1010.0, prior_tier="T2_1000_5000CR") == "T2_1000_5000CR"
    assert FiveTierScannerOrchestrator.score_pre_fly_ignition(53.0, 58.0, 10.0, 16.0, 80.0, 120.0)["passed"] is True
    assert FiveTierScannerOrchestrator.score_pre_fly_ignition(66.0, 62.0, 10.0, 16.0, 80.0, 120.0)["passed"] is False
    assert FiveTierScannerOrchestrator.sanitize_xml_text("L&T Finance & Co") == "L&amp;T Finance &amp; Co"
