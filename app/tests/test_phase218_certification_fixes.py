"""Phase 218 Pre-Push Certification Regression Tests."""
import pytest


def test_governance_quality_unknown_pledge_schema():
    """Step 1: Unobserved pledge risk must return 'UNKNOWN' (never invalid 'UNVERIFIED')."""
    from app.services.strategies.governance_quality import evaluate_governance_quality

    res = evaluate_governance_quality("NONEXISTENT_XYZ_999")
    assert res.promoter_pledge_risk == "UNKNOWN"


def test_mivs_objective_aware_gating():
    """Step 1: MIVS relaxes TURNAROUND/SWING_3D/BANK structural gates and avoids false Exhausting E1 cap."""
    from app.services.decision_brain.mivs_engine import MIVSEngine

    engine = MIVSEngine()
    outputs_distressed = [
        {"strategy_id": "E1", "results": {"stage": "Bottoming", "roic": 2.0, "debt_to_equity": 2.5}},
        {"strategy_id": "C11", "results": {"altman_z": 1.1, "beneish_m_score": -2.4}},
    ]

    res_turn = engine.compute_mivs("TATAMOTORS", outputs_distressed, objective="TURNAROUND")
    assert res_turn.passed_hard_gates is True
    assert res_turn.gate_reasons == []

    outputs_swing = [
        {"strategy_id": "E1", "results": {"stage": "Exhausting", "momentum": "Weak", "roic": 2.0}},
        {"strategy_id": "C11", "results": {"altman_z": 1.1, "beneish_m_score": -2.4}},
    ]
    res_swing = engine.compute_mivs("TCS", outputs_swing, objective="SWING_3D")
    assert res_swing.passed_hard_gates is True

    outputs_bank = [{"strategy_id": "C11", "results": {"debt_to_equity": 6.5, "altman_z": 1.0, "roic": 2.5}}]
    res_bank = engine.compute_mivs("HDFCBANK", outputs_bank, sector="BANKING", objective="GENERAL")
    assert res_bank.passed_hard_gates is True

    outputs_e1 = [
        {"strategy_id": "E1", "results": {"stage": "Exhausting", "roic": 18.0}},
        {"strategy_id": "C11", "results": {"altman_z": 3.5, "debt_to_equity": 0.1}},
    ]
    res_e1 = engine.compute_mivs("SLOWGROWER", outputs_e1, objective="GENERAL")
    assert res_e1.passed_hard_gates is True


def test_security_master_migrated_ticker_aliases():
    """Step 2: HBLPOWER -> HBLENGINE.NS and SHILCHAR -> SHILCTECH.NS route cleanly."""
    from app.services.research.security_master import SecurityMaster

    sm = SecurityMaster()
    assert sm.get_provider_ticker("HBLPOWER", "yfinance") == "HBLENGINE.NS"
    assert sm.get_provider_ticker("SHILCHAR", "yfinance") == "SHILCTECH.NS"


def test_intent_adaptive_swing_caution_cap_and_nlu_routes():
    """Step 3: Circuit band <=5% vetoes, ADX<18 / RSI<30 warn + cap, and CAGR/GEO/NEWS route."""
    from app.services.research.intent_adaptive_engine import (
        ARCHETYPE_WEIGHT_PROFILES,
        QueryAdaptiveConstraintEngine,
    )

    assert QueryAdaptiveConstraintEngine.detect_query_intent("best 3y CAGR wealth creators") == "MULTIBAGGER"
    assert QueryAdaptiveConstraintEngine.detect_query_intent("geopolitical tariff shock on IT") == "MACRO_GEOPOLITICAL"
    assert QueryAdaptiveConstraintEngine.detect_query_intent("latest news and volume shockers") == "NEWS_VOLUME_CATALYST"
    assert QueryAdaptiveConstraintEngine.normalize_intent_alias("TECHNICAL") == "SWING_POSITIONAL"
    assert QueryAdaptiveConstraintEngine.normalize_intent_alias("GEO") == "MACRO_GEOPOLITICAL"
    assert QueryAdaptiveConstraintEngine.normalize_intent_alias("NEWS") == "NEWS_VOLUME_CATALYST"

    for profile_key in ("MACRO_GEOPOLITICAL", "NEWS_VOLUME_CATALYST"):
        assert pytest.approx(sum(ARCHETYPE_WEIGHT_PROFILES[profile_key].values()), abs=1e-6) == 1.0

    macro_res = QueryAdaptiveConstraintEngine.evaluate_adaptive_constraints(
        "MACRO_GEOPOLITICAL", {"debt_to_equity": 1.6}
    )
    assert macro_res["passed"] is True and len(macro_res["warnings"]) == 1

    news_res = QueryAdaptiveConstraintEngine.evaluate_adaptive_constraints(
        "NEWS_VOLUME_CATALYST", {"adtv_cr": 1.2}
    )
    assert news_res["passed"] is True and len(news_res["warnings"]) == 1

    # Circuit band <= 5% -> OBJECTIVE_BLOCK veto + 100% sizing haircut
    veto_res = QueryAdaptiveConstraintEngine.evaluate_adaptive_constraints(
        "SWING_3D", {"circuit_band_pct": 5.0, "circuit_headroom": 4.0, "volume_z_score": 2.5}
    )
    assert veto_res["passed"] is False
    assert veto_res["recommended_sizing_haircut_pct"] == 100.0
    assert any("5.0%" in v for v in veto_res["vetoes"])

    # Weak trend ADX < 18 + Oversold RSI < 30 -> CAUTION warnings + confidence cap + sizing haircut
    chop_res = QueryAdaptiveConstraintEngine.evaluate_adaptive_constraints(
        "SWING_10D", {"adx": 14.0, "rsi": 25.0}
    )
    assert chop_res["passed"] is True
    assert len(chop_res["warnings"]) >= 2
    assert chop_res["confidence_cap"] is not None and chop_res["confidence_cap"] < 100.0
    assert chop_res["recommended_sizing_haircut_pct"] > 0.0


def test_deadliest_combo_unknown_pledge_neutral_not_perfect():
    """Step 3: Missing pledged_pct gets neutral tp=0.50 (Q=0.85) instead of free 1.00 credit."""
    from app.services.research.deadliest_combo_pipeline import calculate_continuous_q_bounds

    q_clean, qmin_clean, qmax_clean, state_clean = calculate_continuous_q_bounds(
        {"cfo_pat": 1.0, "pledged_pct": 0.0, "debt_to_equity": 0.0}
    )
    q_unk, qmin_unk, qmax_unk, state_unk = calculate_continuous_q_bounds(
        {"cfo_pat": 1.0, "pledged_pct": None, "debt_to_equity": 0.0}
    )
    assert state_clean == "OBSERVED" and q_clean == pytest.approx(1.00, abs=1e-4)
    assert state_unk == "OBSERVED" and q_unk == pytest.approx(0.85, abs=1e-4)
    assert qmin_unk <= q_unk <= qmax_unk
    assert q_unk < q_clean


def test_arbiter_swing_10d_horizon_and_e2_bleed_fix():
    """Step 2: SWING_10D gets '1-3 Weeks' horizon and E2 Avoid does not crush GENERAL weighting."""
    from app.services.decision_brain.arbiter import Arbiter

    arb = Arbiter()
    call_10d = arb.arbitrate("TCS", objective="SWING_10D")
    assert call_10d.catalyst_timing == "1-3 Weeks"
    score_e2, _ = arb._compute_weighted_score(
        [
            {"engine_id": "E2", "status": "ok", "verdict": "Avoid", "score_0_100": 30.0, "confidence": 100.0},
            {"engine_id": "E1", "status": "ok", "verdict": "Strong Buy", "score_0_100": 85.0, "confidence": 100.0},
        ],
        objective="GENERAL",
    )
    assert score_e2 > 55.0

    # Contradictions must never invert a Buy consensus via zero-weight or neutral >=45 Avoids
    contras_macro = arb._detect_contradictions(
        [
            {"engine_id": "E22", "status": "production", "verdict": "Buy", "score_0_100": 90.0},
            {"engine_id": "C11", "status": "production", "verdict": "Buy", "score_0_100": 78.0},
            {"engine_id": "B4", "status": "production", "verdict": "Avoid", "score_0_100": 70.0},
            {"engine_id": "E5", "status": "production", "verdict": "Avoid", "score_0_100": 55.0},
            {"engine_id": "E2", "status": "production", "verdict": "Avoid", "score_0_100": 25.0},
            {"engine_id": "C14", "status": "production", "verdict": "Avoid", "score_0_100": 40.0},
        ],
        objective="MACRO_GEOPOLITICAL",
    )
    assert contras_macro == []

    dpa = call_10d.decision_manifest.get("dynamic_parameter_adjustments", {})
    assert "warnings" in dpa and "recommended_sizing_haircut_pct" in dpa


def test_geopolitical_defence_spelling_and_industry_parity():
    """Step 3: Both 'DEFENCE' and Yahoo 'Industrials'/'Aerospace & Defense' map to DEFENSE tailwind."""
    from app.services.research.geopolitical_engine import evaluate_geopolitical_risk

    res_spelled = evaluate_geopolitical_risk(
        "HAL", sector="DEFENCE", geographic_split={"domestic": 0.90, "row": 0.10}
    )
    assert res_spelled["sector"] == "DEFENSE"
    assert res_spelled["overlay_type"] == "TAILWIND_PREMIUM"
    assert res_spelled["overlay_pct"] > 0.0

    res_live = evaluate_geopolitical_risk("HAL", geographic_split={"domestic": 0.90, "row": 0.10})
    assert res_live["sector"] == "DEFENSE"
    assert res_live["overlay_type"] == "TAILWIND_PREMIUM"
