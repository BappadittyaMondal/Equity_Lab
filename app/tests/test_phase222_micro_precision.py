"""Phase 222 Precision Hardening Verification Suite.

Covers surgical cross-engine repairs:
1. E7 Expectation Gap None-safety when C9 implied_growth_rate_pct is None.
2. E8 Unit Economics automatic sector resolution, INFRA_CAP_GOODS normalization, zero op_growth aliasing, and strict bank/IT/insurance guard.
3. Geopolitical engine sector normalization (TCS IT_SERVICES, HDFCBANK FINANCIALS) + bounded numeric snapshot overlay while preserving domestic HAL quarantine.
4. Daily news self-learning pairing for MULTI_LEG_RPT_RESTRUCTURING & SIN_TAX_PASSTHROUGH_LAG.
5. Micro-multibagger market_cap_cr enforcement, /multibagger-screener finder_type veto, /sip-policy pledge alignment, and NLQuantCompiler numeric inequalities.
6. MultiHorizonMatrixEngine DB sector resolution (no 'Equity / Special Situations' fallback) & compare_panel.js metrics_data binding.
"""

from pathlib import Path
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient


def test_phase222_e7_handles_none_implied_growth():
    from app.services.strategies.expectation_gap import run_expectation_gap_engine

    mock_c9 = MagicMock()
    mock_c9.metrics = {"implied_growth_rate_pct": None}

    with patch("app.services.strategies.expectation_gap.get_quote", return_value={"price": 100.0, "pe_ratio": 20.0}), \
         patch("app.services.strategies.expectation_gap.run_reverse_dcf_c9", return_value=mock_c9):
        res = run_expectation_gap_engine("TRENT")

    assert res.data_insufficient is True
    assert res.gap_classification == "DATA_INSUFFICIENT"


def test_phase222_e8_sector_resolution_and_no_op_growth_aliasing():
    from app.services.strategies.unit_economics import evaluate_unit_economics

    res_hdfc = evaluate_unit_economics("HDFCBANK")
    assert res_hdfc["canonical_sector"] == "FINANCIALS"
    assert res_hdfc["status"] == "data_insufficient"
    assert res_hdfc["unit_economics_score"] is None

    res_tcs = evaluate_unit_economics("TCS")
    assert res_tcs["canonical_sector"] == "IT_SERVICES"
    assert res_tcs["status"] == "data_insufficient"

    res_cap = evaluate_unit_economics("TEST_CAP", sector="Capital Goods")
    assert res_cap["canonical_sector"] == "INFRA_CAP_GOODS"
    assert res_cap["status"] == "ASSESSED_SYNTHETIC_BENCHMARK"

    res_real = evaluate_unit_economics("REALTYCO", sector="Real Estate", operational_data={"presales_growth_pct": 18.0})
    assert res_real["canonical_sector"] == "REAL_ESTATE"
    assert res_real["status"] == "ASSESSED"


def test_phase222_geopolitical_sector_parity_and_numeric_snapshot():
    from app.services.research.geopolitical_engine import evaluate_geopolitical_risk

    res_tcs = evaluate_geopolitical_risk("TCS", sector="IT_SERVICES")
    assert res_tcs["geo_knowledge_bridge"]["domestic_quarantined"] is False
    assert any("DPDP" in m for m in res_tcs["geo_knowledge_bridge"]["matched_regimes"])
    assert res_tcs["effective_overlay_pct"] < res_tcs["overlay_pct"]

    res_hal = evaluate_geopolitical_risk("HAL", sector="CAPITAL_GOODS", geographic_split={"domestic": 0.92, "row": 0.08})
    assert res_hal["conviction_penalty_pct"] == 0.0
    assert res_hal["geo_knowledge_bridge"]["domestic_quarantined"] is True


def test_phase222_news_self_learning_and_nlq_numeric_filters(tmp_path):
    from app.services.research.daily_news_engine import feed_news_to_self_learning
    from app.services.research.self_learning_engine import SelfLearningEngine
    from app.services.query.nl_quant_compiler import NLQuantCompiler

    sl_engine = SelfLearningEngine(registry_file=str(tmp_path / "learned_rules_test.json"))
    learned = feed_news_to_self_learning([
        {"title": "Company scrapped asset sale after proxy advisor concern", "catalyst_class": "MULTI_LEG_RPT_RESTRUCTURING"},
        {"title": "40% GST sin tax hike compresses margin during MRP pass-through", "catalyst_class": "SIN_TAX_PASSTHROUGH_LAG"},
    ], self_learning_engine=sl_engine)
    ids = {rec.get("entity_id") for rec in learned}
    assert "MULTI_LEG_RPT_GOVERNANCE_SCRUTINY" in ids
    assert "INDIRECT_TAX_MRP_PASSTHROUGH_LAG" in ids

    filters = NLQuantCompiler.compile_natural_language_query("under 50 cr debt < 0.1 IT stocks roce > 25 pe < 20")["compiled_filters"]
    assert filters["max_market_cap_cr"] == 50.0
    assert filters["max_debt_to_equity"] == 0.1
    assert filters["min_roce_3yr"] == 25.0
    assert filters["max_pe"] == 20.0
    assert filters["target_sectors"] == ["IT"]


def test_phase222_micro_cap_screener_sip_and_ui_sync():
    from app.main import app
    from app.services.research.intent_adaptive_engine import QueryAdaptiveConstraintEngine
    from app.services.research.multi_horizon_matrix_engine import MultiHorizonMatrixEngine

    iac = QueryAdaptiveConstraintEngine.evaluate_adaptive_constraints(
        "MICRO_MULTIBAGGER",
        {"market_cap_cr": 1800000.0, "roce": 25.0, "cfo_pat": 1.0, "debt_to_equity": 0.1},
    )
    assert iac["status"] == "REJECTED_INTENT_VETO"
    assert iac["recommended_sizing_haircut_pct"] == 100.0

    client = TestClient(app)
    with patch("app.services.data_ingestion.screener_connector.ScreenerCloudConnector.get_company_fundamentals", return_value={"market_cap": 1800000.0, "roce_latest": 9.1, "debt_to_equity": 0.43, "pledged_pct": 0.45}):
        r_mic = client.get("/api/v1/research/multibagger-screener?symbol=RELIANCE&finder_type=MICRO_MULTIBAGGER").json()
        assert r_mic["conviction_category"] == "AVOID_OR_HIGH_RISK"
        assert r_mic["component_scores"]["requested_filters"]["passed"] is False

        r_sip = client.get("/api/v1/research/sip-policy/TCS").json()
        assert r_sip["policy_action"] == "SIP_VETO_PROMOTER_PLEDGE"
        assert r_sip["allocation_multiplier"] == 0.0

    mh = MultiHorizonMatrixEngine.calculate_single_symbol_matrix("TCS")
    assert mh.sector != "Equity / Special Situations"

    compare_js = Path("frontend_deploy/js/compare_panel.js").read_text(encoding="utf-8")
    assert "metrics_data" in compare_js
    assert "score_breakdown" in compare_js
