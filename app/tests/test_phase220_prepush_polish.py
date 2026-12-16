"""Phase 220 Pre-Push Polish & Cross-Module Harmonization Regression Tests."""

from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient


BASE_DIR = Path(__file__).resolve().parents[2]


def test_conviction_panel_uses_exact_schema_fields_and_unverified_styling():
    js_path = BASE_DIR / "frontend_deploy" / "js" / "conviction_panel.js"
    code = js_path.read_text(encoding="utf-8")

    # Must map real ExecutiveDecisionCard schema keys
    assert "execCard.primary_horizon" in code
    assert "execCard.top_conviction_drivers" in code
    assert "execCard.execution_guardrails" in code
    # Must reflect UNVERIFIED in amber rather than defaulting blindly to green VERIFIED
    assert "governance_status" in code
    assert "'UNVERIFIED' ? 'text-yellow-400" in code
    # Must expose new canonical strategy mandates in UI objective selector
    for opt in ("MICRO_MULTIBAGGER", "PRE_FLY", "DEADLIEST_COMBO", "MACRO_GEOPOLITICAL", "NEWS_VOLUME_CATALYST", "SMART_SUPERSTAR_INVESTOR"):
        assert opt in code, f"Missing strategy option '{opt}' in conviction_panel.js"


def test_arbiter_extracts_e18_skips_idle_pattern_avoids_and_filters_options():
    from app.services.decision_brain.arbiter import Arbiter, _resolve_ml_horizon

    assert _resolve_ml_horizon("SWING_3D") == "3D"
    assert _resolve_ml_horizon("SWING_10D") == "10D"
    assert _resolve_ml_horizon("POSITIONAL_30D") == "30D"
    assert _resolve_ml_horizon("PRE_FLY") == "30D"
    assert _resolve_ml_horizon("SIP_COMPOUNDER") == "1Y"
    assert _resolve_ml_horizon("MULTIBAGGER") == "1Y"

    arb = Arbiter()
    sample_outputs = [
        {"engine_id": "E18", "verdict": "Buy", "confidence": 80, "score_0_100": 75.0, "status": "production"},
        {"engine_id": "B7", "verdict": "Buy", "confidence": 80, "score_0_100": 85.0, "status": "production"},
        # Idle pattern detectors returning low Avoid without forensic red flags must not crush active technicals
        {"engine_id": "B5", "verdict": "Avoid", "confidence": 80, "score_0_100": 35.0, "status": "production"},
        {"engine_id": "B8", "verdict": "Avoid", "confidence": 80, "score_0_100": 35.0, "status": "production"},
        {"engine_id": "D15", "verdict": "Avoid", "confidence": 80, "score_0_100": 30.0, "status": "production"},
    ]
    score, cats = arb._compute_weighted_score(sample_outputs, objective="SWING_10D")
    assert "TECHNICAL" in cats
    assert cats["TECHNICAL"] == 64.0  # mean(75*0.8, 85*0.8) without idle B5/B8/D15 0.25x drag
    assert score == 64.0


def test_arbiter_passes_resolved_horizon_to_ml_predictor(monkeypatch):
    from app.services.decision_brain.arbiter import Arbiter
    from app.services.ml import baseline_model

    captured = {}

    def fake_prob_details(symbol, composite_score, data_backed=False, extra_features=None, horizon=None):
        captured["horizon"] = horizon
        return {"outperformance_probability": 0.61, "ml_status": "trained", "sample_count": 50, "is_fallback": False}

    monkeypatch.setattr(baseline_model, "predict_outperformance_prob_details", fake_prob_details)
    monkeypatch.setenv("OFFLINE_TEST_MODE", "true")

    class StubSnap:
        symbol = "TEST_HOR"
        data_confidence_score = 0.85
        consensus_price = 250.0

    arb = Arbiter()
    monkeypatch.setattr(arb.synthesizer, "synthesize", lambda *a, **k: StubSnap())
    monkeypatch.setattr(
        arb,
        "_collect_engine_outputs",
        lambda *a, **k: [
            {"engine_id": "E18", "verdict": "Buy", "confidence": 85, "score_0_100": 78.0, "status": "production"},
            {"engine_id": "B7", "verdict": "Buy", "confidence": 85, "score_0_100": 82.0, "status": "production"},
            {"engine_id": "A1", "verdict": "Buy", "confidence": 85, "score_0_100": None, "status": "production"},
        ],
    )
    monkeypatch.setattr(arb, "_apply_governance_veto", lambda *a, **k: False)
    monkeypatch.setattr(arb, "_persist", lambda *a, **k: 1)
    monkeypatch.setattr(arb, "_log_to_prediction_ledger", lambda *a, **k: None)

    call = arb.arbitrate("TEST_HOR", objective="SWING_10D")
    assert captured["horizon"] == "10D"
    assert "A1" not in call.contributing_engines
    assert all("A1" not in s for s in (call.supporting_evidence or []))


def test_mivs_skips_data_insufficient_and_exempts_prefly_and_news():
    from app.services.decision_brain.mivs_engine import MIVSEngine

    class RawObj:
        def __init__(self, results=None):
            self.results = results or {}
            self.metrics = {}

    mivs = MIVSEngine()
    outputs = [
        {"engine_id": "E13", "verdict": "Avoid", "confidence": 80, "status": "data_insufficient", "score_0_100": None},
        {"engine_id": "E1", "verdict": "Buy", "confidence": 80, "status": "production", "score_0_100": 82.0, "raw": RawObj({"altman_z_score": 1.1, "roic_pct": 4.0})},
    ]
    res_prefly = mivs.compute_mivs("TESTPRE", outputs, objective="PRE_FLY")
    res_news = mivs.compute_mivs("TESTNEWS", outputs, objective="NEWS_VOLUME_CATALYST")
    assert res_prefly.passed_hard_gates is True
    assert res_news.passed_hard_gates is True
    assert "E13" not in res_prefly.dimension_scores["GROWTH_AND_RUNWAY"].details
    assert res_prefly.dimension_scores["FUNDAMENTAL_INFLECTION"].details["E1"] == 82.0


def test_map_rank_and_intent_adaptive_no_fake_mcap_and_aligned_swing():
    from app.services.research.map_rank_engine import rank_candidates, _MAP_WEIGHT_PROFILES
    from app.services.research.intent_adaptive_engine import QueryAdaptiveConstraintEngine

    # Short swing profiles suppress long-term geopolitical beta to 0.0 / 0.05
    assert _MAP_WEIGHT_PROFILES["SWING_3D"]["geo_moat"] == 0.00
    assert _MAP_WEIGHT_PROFILES["SWING_10D"]["geo_moat"] == 0.05

    empty_rank = rank_candidates(["MISSING_FUND_CO"], fundamentals_lookup={"MISSING_FUND_CO": {}})
    assert any("DATA_UNAVAILABLE" in rf for rf in empty_rank[0]["risk_flags"])

    # Unobserved market cap must not fabricate "MCap: Rs 1000 Cr verified"
    res_micro = QueryAdaptiveConstraintEngine.evaluate_adaptive_constraints(
        "MICRO_MULTIBAGGER", {"roce_latest": 25.0, "cfo_pat_ratio": 1.0}
    )
    assert not any("1000" in t for t in res_micro["tightened_parameters"])
    assert any("unobserved" in w.lower() for w in res_micro["warnings"])

    # Newly covered style profile enforces hard floor cleanly (not silent GENERAL)
    res_lamba = QueryAdaptiveConstraintEngine.evaluate_adaptive_constraints(
        "LAMBA_BALANCE_SHEET", {"interest_coverage": 1.5, "debt_to_equity": 0.8}
    )
    assert res_lamba["passed"] is False
    assert any("Interest coverage" in v for v in res_lamba["objective_blocks"])


def test_multibagger_screener_honors_filters_and_llm_intent(monkeypatch):
    from app.main import app
    from app.models.schemas import QueryRequest
    from app.services import llm

    client = TestClient(app)
    with patch("app.services.data_ingestion.screener_connector.ScreenerCloudConnector.get_company_fundamentals", return_value={"roce_latest": 8.0, "debt_to_equity": 1.2, "sales_growth_3yr": 4.0}):
        r = client.get("/api/v1/research/multibagger-screener?symbol=RELIANCE&min_roce=25&max_de=0.5&finder_type=sip")
        assert r.status_code == 200
        body = r.json()
        assert body["component_scores"]["finder_type"] == "SIP_COMPOUNDER"
        assert body["component_scores"]["requested_filters"]["passed"] is False
        assert body["conviction_category"] == "AVOID_OR_HIGH_RISK"
        assert any("min_roce>=25.0%" in k for k in body["key_risks"])

    # Deterministic query path includes intent weights
    monkeypatch.setattr(llm.settings, "GEMINI_API_KEY", "")
    q_resp = llm.process_llm_query(QueryRequest(query="Find 10 day swing breakout setup for TRENT", mode="Quick"))
    assert "SWING_10D" in q_resp.reply

    # Root docs no longer mention deleted CONSOLIDATED_9_FILE_SYSTEM
    for fname in (
        "EQUITY_LAB_BUNDLE_INSTRUCTIONS.md",
        "EQUITY_BRAIN_MASTER_PROMPT.md",
        "EQUITY_LAB_PROJECT_INSTRUCTION_PROMPT.md",
        "PROJECT_ARCHITECTURE_OVERVIEW.md",
    ):
        txt = (BASE_DIR / fname).read_text(encoding="utf-8")
        assert "CONSOLIDATED_9_FILE_SYSTEM" not in txt, f"Stale 9-file ref left in {fname}"
