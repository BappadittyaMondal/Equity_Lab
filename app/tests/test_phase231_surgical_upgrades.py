"""Phase 231 Surgical Upgrades Regression Suite.

Covers:
  1. CostModel delivery STT (0.1% buy + 0.1% sell = 0.2% RT), intraday STT (0.025% sell only),
     and post-Budget-2024 net_cagr_after_churn_and_tax().
  2. geo_sectors_snapshot.json live Dec 2026 refresh preserving existing regime keys.
  3. VideoIntelligenceEngine.detect_epistemic_anomalies() positive + rebuttal-safe negative tests,
     >5x description-vs-spoken magnitude drift, and primary circular extraction.
  4. SectorBreadthEngine squat/false-breakout ratio & theme-cluster leader support helpers.
  5. concall_nlp.detect_qualitative_drift_signals() adjective drift, timeline shift, interview delta.
  6. moat_engine.evaluate_chokepoint_and_capacity_reality() MIDWESTLTD-style capacity caveat.
"""

import json
from pathlib import Path

from app.services.backtesting.cost_model import CostModel, STCG_RATE_EQ, LTCG_RATE_EQ, TradeSpec
from app.services.research.sector_breadth_engine import SectorBreadthEngine
from app.services.research.video_intelligence_engine import VideoIntelligenceEngine
from app.services.strategies.concall_nlp import detect_qualitative_drift_signals, evaluate_concall_nlp
from app.services.strategies.moat_engine import evaluate_chokepoint_and_capacity_reality


def test_cost_model_delivery_and_churn_tax():
    cm = CostModel()
    bd = cm.compute(TradeSpec(trade_value=100_000.0, is_delivery=True))
    assert abs(bd.stt_buy - 100.0) < 1e-6
    assert abs(bd.stt_sell - 100.0) < 1e-6
    assert STCG_RATE_EQ == 0.20
    assert LTCG_RATE_EQ == 0.125

    res = cm.net_cagr_after_churn_and_tax(gross_cagr_pct=42.0, turns_per_yr=48.0, extra_impact_pct=0.10, is_short_term=True)
    assert res["high_churn_warning"] is True
    assert res["annual_friction_drag_pct"] > 20.0
    assert res["post_tax_net_pct"] < res["pre_tax_net_pct"] < 42.0

    lt = cm.net_cagr_after_churn_and_tax(gross_cagr_pct=18.0, turns_per_yr=1.0, is_short_term=False)
    assert lt["high_churn_warning"] is False
    assert lt["tax_rate_applied"] == 0.125


def test_geo_sectors_snapshot_refresh_preserves_existing_keys():
    snap_path = Path("data/dynamic_knowledge/geo_sectors_snapshot.json")
    snap = json.loads(snap_path.read_text(encoding="utf-8"))
    regimes = snap["regimes"]
    assert regimes["MARITIME_GULF_BULLION"]["brent_current_usd"] == 90.02
    assert regimes["MARITIME_GULF_BULLION"]["gold_silver_ratio"] == 86.03
    assert regimes["RBI_MACRO_PRUDENTIAL_FEMA"]["rbi_short_forward_book_usd_bn"] == 239.2
    assert regimes["RBI_DEC2026_TIGHTENING_CYCLE"]["repo_rate_pct"] == 6.0
    assert regimes["US_SECTION_301_TARIFFS"]["ev_excluded"] is True
    assert regimes["RBI_DEC2026_TIGHTENING_CYCLE"]["el_nino_cpi_risk"] is True


def test_video_epistemic_anomalies_and_rebuttal_safety():
    # Positive: offshore CFD referral CTA
    bad = VideoIntelligenceEngine.detect_epistemic_anomalies(
        title="Free Zoom trading class!",
        description="Register on https://my.fortressfx.com/r/abc using promo code TEST",
    )
    assert bad["fema_offshore_cta_detected"] is True
    assert bad["hard_quarantine"] is True

    # Negative (rebuttal-safe): warning/audit mentioning offshore brokers must NOT quarantine
    rebuttal = VideoIntelligenceEngine.detect_epistemic_anomalies(
        title="Audit of unregulated offshore brokers",
        description="Warning: avoid fortressfx.com and exness; FEMA red flag. Baba Vanga claims debunked.",
    )
    assert rebuttal["fema_offshore_cta_detected"] is False
    assert rebuttal["prophecy_clickbait_detected"] is False
    assert rebuttal["rebuttal_context_exempted"] is True

    # Positive: AI-TTS stage-direction leak + stacked A/B title bullets + >5x drift + primary circular
    leak = VideoIntelligenceEngine.detect_epistemic_anomalies(
        title="Massive deal!",
        description="* Title Variant One Here!\n* Title Variant Two Here!\n* Title Variant Three Here!\nRBI/2026-27/331 MUFG stake ₹39,618 Cr",
        transcript_text="चैप्टर थ्री स्लो इमोशनल बिल्ड अप विद बैकग्राउंड टोन. MUFG invested ₹400 crore.",
    )
    assert leak["ai_tts_stage_leak_detected"] is True
    assert leak["ai_brief_ab_title_leak_detected"] is True
    assert leak["desc_vs_spoken_magnitude_drift_5x"] is True
    assert "RBI/2026-27/331" in leak["primary_circular_citations"]

    tier = VideoIntelligenceEngine.classify_source_epistemic_tier(
        title="Trade XAUUSD free Zoom",
        description="Join https://legionfunding.com promo code BLOW",
    )
    assert tier["epistemic_weight"] == 0.0
    assert tier["fear_funnel_quarantine_flag"] is True


def test_sector_breadth_squat_and_theme_cluster_helpers():
    top_events = [
        {"close": 95.0, "base_high": 110.0, "base_low": 100.0},
        {"close": 98.0, "base_high": 110.0, "base_low": 100.0},
        {"close": 105.0, "base_high": 110.0, "base_low": 100.0},
        {"close": 115.0, "base_high": 110.0, "base_low": 100.0},
    ]
    res = SectorBreadthEngine.compute_squat_vs_false_breakout_ratio(top_events)
    assert res["false_breakout_count"] == 2
    assert res["squat_count"] == 1
    assert res["regime_warning"] == "MARKET_TOP_FALSE_BREAKOUT_RISK"

    cluster = SectorBreadthEngine.check_theme_cluster_leader_support([
        {"symbol": "AAA", "rs_rating": 88, "above_200dma": True, "avg_turnover_cr": 25, "mcap_cr": 2500},
        {"symbol": "BBB", "rs_rating": 82, "above_200dma": True, "avg_turnover_cr": 15, "mcap_cr": 1200},
        {"symbol": "CCC", "rs_rating": 55, "above_200dma": False, "avg_turnover_cr": 20, "mcap_cr": 3000},
    ])
    assert cluster["theme_cluster_confirmed"] is True
    assert cluster["qualifying_symbols"] == ["AAA", "BBB"]


def test_concall_drift_and_moat_capacity_helpers():
    d = detect_qualitative_drift_signals(
        transcript_text="Demand remains tepid, muted, and cautious; target moved to FY29.",
        prev_transcript_text="Demand was robust, strong, and accelerating; target set for FY27.",
        interview_text="Demand is robust, strong, and record breaking!",
    )
    assert d["adjective_drift"] == "SOFTENING_TONE"
    assert d["timeline_shift"] == "TIMELINE_PUSH_OUT_CAUTION"
    assert d["interview_vs_concall_divergence"] is True

    nlp_out = evaluate_concall_nlp("TCS", nlp_inputs={"tone_shift_direction": "NEUTRAL", "guidance_specificity_score": 60.0})
    assert "qualitative_drift_signals" in nlp_out

    m = evaluate_chokepoint_and_capacity_reality(
        is_midstream_chokepoint=True,
        has_standard_lockin=True,
        phase1_capacity_tpa=500.0,
        domestic_demand_tpa=9000.0,
        cost_gap_vs_import_pct=35.0,
    )
    assert m["advisory_moat_bonus"] == 10.0
    assert m["demand_coverage_pct"] < 10.0
    assert m["catalyst_reality_flag"] == "EARLY_PHASE_HEADLINE_CAUTION"


def test_phase232_end_to_end_production_wiring():
    import numpy as np
    import pandas as pd
    from app.services.strategies.moat_engine import evaluate_moat_score
    from app.services.strategies.swing_predictive_engine import SwingPredictiveEngine

    # 1. video_intelligence_engine forwards transcript_text separately for >5x drift check
    tier = VideoIntelligenceEngine.classify_source_epistemic_tier(
        title="Deal recap",
        description="MUFG Shriram Finance stake ₹39,618 Cr",
        transcript_text="MUFG invested ₹400 crore in Shriram Finance.",
    )
    assert tier["epistemic_anomalies"]["desc_vs_spoken_magnitude_drift_5x"] is True

    # 2. moat_engine attaches chokepoint_capacity_reality non-breakingly
    moat = evaluate_moat_score(
        "MIDWESTLTD",
        inputs={"pricing_power": 3, "switching_costs": 3, "brand_moat": 3, "network_effects": 2, "cost_advantage": 3, "regulatory_barriers": 4},
        chokepoint_inputs={"is_midstream_chokepoint": True, "phase1_capacity_tpa": 500.0, "domestic_demand_tpa": 9000.0, "cost_gap_vs_import_pct": 35.0},
    )
    assert moat["chokepoint_capacity_reality"]["catalyst_reality_flag"] == "EARLY_PHASE_HEADLINE_CAUTION"
    assert moat["moat_score"] is not None

    # 3. sector_breadth_engine attaches squat/false-BO & theme_cluster non-breakingly
    from app.services.research.sector_breadth_engine import SectorConstituent
    snap = SectorBreadthEngine.compute_sector_breadth_from_constituents(
        [SectorConstituent(symbol="AAA", sector="IT", current_price=120.0, dma_50=100.0, dma_200=90.0, volume=1200, volume_avg=1000)]
    )
    align = SectorBreadthEngine.evaluate_stock_sector_alignment(
        "AAA", "IT", snap,
        breakout_events=[{"close": 95.0, "base_high": 110.0, "base_low": 100.0}],
        cluster_constituents=[{"symbol": "AAA", "rs_rating": 85, "above_200dma": True, "avg_turnover_cr": 20, "mcap_cr": 5000}],
    )
    assert align["squat_false_breakout"]["false_breakout_count"] == 1
    assert align["theme_cluster_support"]["status"] == "ISOLATED_OUTLIER_CAUTION"

    # 4. swing_predictive_engine attaches net_expectancy_after_cost_and_tax non-breakingly
    idx = pd.date_range("2026-01-01", periods=90, freq="B")
    close = np.linspace(100.0, 125.0, 90)
    df = pd.DataFrame({
        "open": close - 0.5, "high": close + 1.5, "low": close - 1.5,
        "close": close, "volume": np.full(90, 500_000.0),
    }, index=idx)
    swing = SwingPredictiveEngine.predict_swing_30d(df)
    assert "net_expectancy_after_cost_and_tax" in swing
    assert swing["net_expectancy_after_cost_and_tax"]["round_trip_cost_pct"] > 0.35

