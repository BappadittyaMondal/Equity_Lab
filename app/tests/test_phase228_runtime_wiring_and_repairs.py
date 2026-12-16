"""Phase 228 Regression Tests: Horizon/QACE Fail-Closed Truthfulness,
Short-Term Prediction, Geopolitics, Comparison, LLM NLU Noise Rejection,
and Production Wiring of Phase 227/Queue 18 Helpers.
"""

from app.core.config import settings
from app.models.schemas import ComparisonRequest, QueryRequest
from app.services.comparison import compare_stocks
from app.services.decision_brain.horizon_adaptive_engine import HorizonAdaptiveEngine
from app.services.forensic.concall_earnings_triage import ConcallEarningsTriage
from app.services.ingestion.financial_ingester import FinancialIngester
from app.services.llm import process_llm_query
from app.services.research.custom_screener import CustomScreenerEngine, FIELD_MAP
from app.services.research.deadliest_combo_pipeline import evaluate_value_safety_and_entity_shields
from app.services.research.finder_state_machines import run_five_tier_finder_scan
from app.services.research.geopolitical_engine import evaluate_geopolitical_risk
from app.services.research.intent_adaptive_engine import QueryAdaptiveConstraintEngine
from app.services.research.multimodal_chart_reconciliation import MultimodalChartReconciliationEngine
from app.services.strategies.forensic_engine import evaluate_listed_subsidiary_sotp_and_cci
from app.services.strategies.short_term_prediction_engine import ShortTermPredictionEngine


def test_phase228_horizon_adaptive_complete_map_and_fail_closed():
    assert len(HorizonAdaptiveEngine.HORIZON_MAP) >= 28
    for arch in (
        "MACRO_GEOPOLITICAL",
        "SMART_SUPERSTAR_INVESTOR",
        "NEWS_VOLUME_CATALYST",
        "RE_RATING",
        "RAAMDEO_QGLP",
        "LAMBA_BALANCE_SHEET",
        "SUSHIL_KEDIA_CYCLE",
        "BHANSHALI_CASH",
        "KELA_MACRO",
        "PRASHANT_JAIN_CONTRARIAN",
        "NAREN_CYCLE",
    ):
        assert arch in HorizonAdaptiveEngine.HORIZON_MAP
    assert HorizonAdaptiveEngine.HORIZON_MAP["VALUE_BUYING"] == "TURNAROUND_1_3Y"

    for archetype in ("MULTIBAGGER", "TURNAROUND", "SWING_3D"):
        res = HorizonAdaptiveEngine.evaluate_horizon_evidence("TEST.NS", archetype, {})
        assert res["status"] == "REJECTED_EVIDENCE_BREACH"
        assert res["evidence_score"] == 0.0


def test_phase228_qace_alias_normalization_and_missing_evidence_caution():
    for intent in ("SWING_10D", "POSITIONAL_30D", "MACRO_GEOPOLITICAL"):
        res = QueryAdaptiveConstraintEngine.evaluate_adaptive_constraints(intent, {})
        assert res["confidence_cap"] == 87.5
        assert len(res["warnings"]) >= 1

    sip_res = QueryAdaptiveConstraintEngine.evaluate_adaptive_constraints(
        "SIP_COMPOUNDER",
        {
            "roce_3yr": 22.0,
            "roe_3yr": 20.0,
            "cfo_last_year": 120.0,
            "net_profit_last_year": 100.0,
            "debt_to_equity": 0.1,
            "pledged_pct": 0.0,
            "revenue_cagr_3y": 15.0,
        },
    )
    assert sip_res["passed"] is True
    assert FIELD_MAP["average return on capital employed 10years"] == "roce_10yr"
    assert FIELD_MAP["average return on equity 10years"] == "roe_10yr"
    assert CustomScreenerEngine._eval_single_clause({"roce_10yr": 18.0}, "Average return on capital employed 10Years > 15") is True


def test_phase228_short_term_chart_geo_comparison_and_llm_noise_guard(monkeypatch):
    sp = ShortTermPredictionEngine.evaluate_short_term_prediction("TCS.NS")
    kl = sp["key_levels"]
    assert kl["major_floor"] <= kl["immediate_support"]
    assert kl["target_2"] >= kl["target_1"] >= sp["current_price"]
    assert "news_spike_backtest" in sp

    rc = MultimodalChartReconciliationEngine.reconcile_chart_features(
        "TCS.NS", {"visual_price": 3200.0, "visual_breakout_level": 2800.0}
    )
    assert rc["status"] == "SUCCESS"
    assert rc.get("numerical_close", 0.0) > 0.0

    geo = evaluate_geopolitical_risk("ONGC.NS", sector="ENERGY")
    assert geo["sector"] == "OIL_GAS"
    assert geo["effective_overlay_pct"] < 0.0

    cres = compare_stocks(ComparisonRequest(symbols=["TCS.NS", "INFY.NS"]))
    assert all(cres.score_breakdown[s]["max_drawdown_penalty"] is not None for s in cres.symbols)
    assert cres.intent_conditioned_ranking["winner"] in cres.symbols

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "your_placeholder_key")
    llm_res = process_llm_query(
        QueryRequest(query="Iran war crude Brent $84.5 impact on Indian equities", mode="Quick")
    )
    first_line = next((line for line in llm_res.reply.splitlines() if line.strip()), "")
    assert "^NSEI" in first_line
    assert "84.NS" not in llm_res.reply
    assert "IRAN" not in first_line


def test_phase228_wired_pipeline_concall_forensic_and_fiscal_helpers():
    fscan = run_five_tier_finder_scan(
        "PRE_FLY",
        [
            {
                "symbol": "TEST.NS",
                "market_cap_cr": 1200.0,
                "daily_rsi": 52.0,
                "weekly_rsi": 58.0,
                "atr_10": 10.0,
                "atr_40": 16.0,
                "vol_5d": 80.0,
                "vol_20d": 120.0,
            }
        ],
    )
    assert "T2_1000_5000CR" in fscan["tiers"]
    assert fscan["rows"][0]["strategy_eval"]["passed"] is True

    ce = ConcallEarningsTriage.audit_earnings_reaction(
        "TCS",
        12.0,
        25.0,
        10.0,
        full_year_guidance_yoy_pct=25.0,
        h1_actual_yoy_pct=5.0,
        standalone_pat_growth_yoy_pct=-6.0,
    )
    assert ce["h2_runrate_audit"]["execution_cliff_risk"] is True
    assert ce["consol_vs_standalone_audit"]["sa_minus_consol_pct"] == -18.0

    vs = evaluate_value_safety_and_entity_shields(
        0.8, 0.7, pe_ratio=20.0, cfo_pat=1.0, fundamentals={"nclt_403_1000_amalgamation": True}
    )
    assert vs["entity_disqualifier"] is not None
    assert vs["triple_engine_040_030_030_score"] > 0.0

    sotp = evaluate_listed_subsidiary_sotp_and_cci(
        parent_mcap_cr=1000.0,
        parent_shares_cr=10.0,
        listed_sub_mcap_cr=800.0,
        parent_stake_pct=50.0,
        net_cash_cr=100.0,
        cci_horizontal_overlap=True,
    )
    assert sotp["sotp_and_cash_per_share"] == 50.0
    assert sotp["cci_antitrust_overlap_risk"] == "ELEVATED_HORIZONTAL_OVERLAP"

    assert hasattr(FinancialIngester, "_infer_fiscal_year_end")

    from app.services.strategies.shareholding_pattern import evaluate_shareholding_pattern
    sh = evaluate_shareholding_pattern(
        "TEST.NS",
        {"promoter_holding_pct": 76.55, "post_quarter_block_sale_pct": 1.55, "fii_holding_pct": 10.0, "dii_holding_pct": 5.0},
    )
    assert sh["post_quarter_mps_reconciliation"]["mps_compliant_75pct"] is True
