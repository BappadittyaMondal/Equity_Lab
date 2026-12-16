"""Phase 224 Pre-Push Bug Fixes, Epistemic Video Quarantine, Alt-Data OEM Dispatches & Report Clarity Tests.

Verifies:
1. Arbiter `normalized` pledge fallback (zero silent NameError) & `score_0_100` BH-FDR calculation (`fdr_significant_engines > 0`).
2. `debate_engine.py` classifies `E5` under `VALUATION` while preserving `E17 -> GOVERNANCE` & `C13 -> FORENSIC`.
3. `MultiHorizonMatrixEngine` never places negative-CFO or high-debt companies (`cfo_pat < 0` or `de_ratio > 0.5`) in Bucket A Early Multibagger.
4. `RegimeEngine._fetch_vix()` rejects synthetic `1200.0` unknown-symbol mocks while `market_data` keeps unknown mock contract intact.
5. `QueryAdaptiveConstraintEngine.detect_query_intent()` respects negations and deterministic specificity tie-breaking.
6. `deadliest_combo_pipeline._check_hard_gates()` preserves `15,000 Cr` default while supporting explicit `max_mcap_cr=50000.0`.
7. `VideoIntelligenceEngine` ASR homophones (`CAS`, `Aegis Logistics`), single-speaker contradiction detector, ideological quarantine, conceptual megaproject check, and high-P/E Shorts guardrail.
8. `alternative_data.evaluate_monthly_oem_dispatches()`, `unit_economics.compute_market_share_velocity()` / Bank 26% cap, `SecurityMaster` / `SupplyChainGraphEngine` `AEROFLEX` mapping, `turnaround_engine.evaluate_asset_monetization_recovery()`, `geopolitical_engine.evaluate_chokepoint_ma_exposure()`, `SelfLearningEngine` CAS/GCC/PSU/Bank/Skid patterns, and `report_archiver.format_clean_pe_display()`.
"""

from unittest.mock import patch


def test_phase224_arbiter_pledge_fallback_and_fdr_score_0_100(monkeypatch):
    from app.services.decision_brain.arbiter import Arbiter
    from app.services.decision_brain.debate_engine import _get_engine_category

    assert _get_engine_category("E5") == "VALUATION"
    assert _get_engine_category("E17") == "GOVERNANCE"
    assert _get_engine_category("C13") == "FORENSIC"

    arb = Arbiter()
    outputs = [
        {"engine_id": "E1", "score_0_100": 92.0, "confidence": 95.0, "verdict": "Buy", "status": "production"},
        {"engine_id": "E7", "score_0_100": 90.0, "confidence": 95.0, "verdict": "Buy", "status": "production"},
        {"engine_id": "E15", "score_0_100": 88.0, "confidence": 90.0, "verdict": "Buy", "status": "production"},
        {"engine_id": "C10", "score_0_100": 89.0, "confidence": 90.0, "verdict": "Buy", "status": "production"},
        {"engine_id": "C11", "score_0_100": 87.0, "confidence": 90.0, "verdict": "Buy", "status": "production"},
    ]

    class MockSnap:
        symbol = "MOCKPLEDGE"
        company_name = "Mock Pledge Co"
        sector = "MANUFACTURING"
        archetype = "COMPOUNDER"
        data_confidence_score = 0.85
        consensus_price = 500.0
        adtv_30d_shares = 100000.0
        free_float_shares = 1000000.0
        market_cap_cr = 2500.0
        export_revenue_pct = 10.0

    with patch("app.services.data_ingestion.screener_connector.ScreenerCloudConnector.get_company_fundamentals", return_value={"pledged_pct": 0.0}) as mock_sc:
        monkeypatch.setattr(arb.synthesizer, "synthesize", lambda *a, **kw: MockSnap())
        monkeypatch.setattr(arb, "_collect_engine_outputs", lambda *a, **kw: outputs)
        monkeypatch.setattr(arb, "_apply_governance_veto", lambda *a, **kw: False)
        monkeypatch.setattr(arb, "_detect_contradictions", lambda *a, **kw: [])
        monkeypatch.setattr(arb, "_persist", lambda *a, **kw: 1)
        monkeypatch.setattr(arb, "_log_to_prediction_ledger", lambda *a, **kw: None)

        call = arb.arbitrate("MOCKPLEDGE")
        assert mock_sc.called
        assert call.decision_manifest["governance_pledge_status"] == "VERIFIED"

        rep = arb.generate_machine_readable_report("MOCKPLEDGE")
        fdr = rep.strategic_conviction["fdr_multi_testing_summary"]
        assert fdr["total_engines_tested"] == 5
        assert fdr["fdr_significant_engines"] > 0


def test_phase224_matrix_blocks_negative_cfo_from_bucket_a():
    from app.services.research.multi_horizon_matrix_engine import MultiHorizonMatrixEngine

    item = MultiHorizonMatrixEngine.calculate_single_symbol_matrix(
        "PRIMECABLE.BO",
        override_data={
            "symbol": "PRIMECABLE.BO",
            "company_name": "Prime Cable Industries Ltd.",
            "market_cap": 346.0,
            "current_price": 185.00,
            "eps_growth_3yr": 58.0,
            "roce_latest": 22.0,
            "cfo_pat_ratio": -0.65,
            "debt_to_equity": 0.85,
            "pledged_pct": 0.0,
            "piotroski_score": 6,
        },
    )
    assert "Bucket A" not in item.strategy_bucket
    assert item.strategy_bucket == "Bucket D: Turnaround & Recovery"
    assert "M0" in item.m_stage


def test_phase224_regime_engine_ignores_1200_unknown_mock_vix():
    from app.services.knowledge.regime_engine import RegimeEngine

    engine = RegimeEngine()
    fake_vix_quote = {"symbol": "^INDIAVIX", "price": 1200.0, "is_unknown_symbol_mock": True, "data_trust_tier": "SYNTHETIC_UNKNOWN"}
    with patch("app.services.knowledge.regime_engine.get_quote", return_value=fake_vix_quote):
        assert engine._fetch_vix() is None

    extreme_vix_quote = {"symbol": "^INDIAVIX", "price": 1200.0}
    with patch("app.services.knowledge.regime_engine.get_quote", return_value=extreme_vix_quote):
        assert engine._fetch_vix() is None


def test_phase224_intent_negation_tiebreak_and_llm_symbol_stop_words(monkeypatch):
    from app.services.research.intent_adaptive_engine import QueryAdaptiveConstraintEngine
    from app.services.llm import process_llm_query, settings
    from app.models.schemas import QueryRequest

    assert QueryAdaptiveConstraintEngine.detect_query_intent("not a 3d swing trade, find long-term sip compounder") == "SIP_COMPOUNDER"
    assert QueryAdaptiveConstraintEngine.detect_query_intent("compare best value vs multibagger") in ("PEER_COMPARE", "VALUE_BUYING")
    # Deterministic tie check: deadliest vs pre-fly both with 1 hit picks higher priority DEADLIEST_COMBO
    assert QueryAdaptiveConstraintEngine.detect_query_intent("deadliest score launchpad") == "DEADLIEST_COMBO"

    # Verify EBITDA / CAGR / SEBI / CAS are ignored as ticker candidates and macro query routes to ^NSEI
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    with patch("app.services.llm.build_research_context", return_value="MACRO CONTEXT") as mock_ctx, \
         patch("app.services.llm.get_quote", return_value={"price": 25921.20}):
        res = process_llm_query(QueryRequest(query="What is SEBI CAS and EBITDA outlook for India market today?"))
        assert res is not None
        assert mock_ctx.call_args[0][0] == "^NSEI"


def test_phase224_deadliest_combo_mcap_parameterization():
    from app.services.research.deadliest_combo_pipeline import _check_hard_gates

    large_tier5 = {"market_cap": 25000.0, "debt_to_equity": 0.1, "pledged_pct": 0.0, "roce": 25.0}
    assert _check_hard_gates(large_tier5) is not None
    assert _check_hard_gates(large_tier5, max_mcap_cr=50000.0) is None


def test_phase224_video_intelligence_epistemic_contradiction_asr_and_pe_guard():
    from app.services.research.video_intelligence_engine import VideoIntelligenceEngine

    # 1. ASR normalization
    asr_cas = VideoIntelligenceEngine.normalize_asr_transcript("SEBI ने 3:30 closing auction में कैश नियम बदले")
    assert "CAS" in asr_cas
    asr_aegis = VideoIntelligenceEngine.normalize_asr_transcript("एजिलिटी ने दुबई की कंपनी खरीदी")
    assert "Aegis Logistics" in asr_aegis

    # 2. Internal speaker self-contradiction
    contradict_text = (
        "IBM engineer gets 80% pay cut to ₹1L/month in India. "
        "Wait, Americans will pay in USD in India and you get 1 crore package salary in GCC!"
    )
    checks = VideoIntelligenceEngine.fact_check_claims(contradict_text, company_data={"pe_ratio": 20.0})
    assert any(c["topic"] == "INTERNAL_SELF_CONTRADICTION" and c["status"] == "DISCREPANCY_FLAGGED" for c in checks)

    # 3. Ideological noise quarantine
    tier_info = VideoIntelligenceEngine.classify_source_epistemic_tier(
        title="CIA regime change vs Popcorn Hindu deep state!",
        description="Donate via UPI and Paytm"
    )
    assert tier_info["ideological_contamination_flag"] is True
    assert tier_info["epistemic_weight"] == 0.0

    # 4. Conceptual megaproject & high-P/E extrapolation guard
    hype_checks = VideoIntelligenceEngine.fact_check_claims(
        "Aeroflex is guiding 50% growth on liquid cooling skids while underwater railway to Dubai begins.",
        company_data={"pe_ratio": 73.5, "roce": 18.9, "signed_epc_contracts": 0}
    )
    assert any(c["topic"] == "CONCEPT_VS_SIGNED_EPC" for c in hype_checks)
    assert any(c["topic"] == "VALUATION_EXTRAPOLATION_WARNING" for c in hype_checks)

    # 5. Innovation radar triggers
    radar = VideoIntelligenceEngine.evaluate_platform_innovation_radar(
        "Review PSU asset monetisation and the Banking Regulation Act 26% voting cap plus closing auction CAS rules and liquid cooling skid assembly."
    )
    assert radar["has_platform_improvement_idea"] is True
    assert radar["advisories_count"] >= 4


def test_phase224_oem_dispatches_aeroflex_psu_chokepoint_cas_and_clean_pe():
    from app.services.strategies.alternative_data import evaluate_monthly_oem_dispatches
    from app.services.strategies.unit_economics import compute_market_share_velocity, evaluate_unit_economics
    from app.services.research.security_master import SecurityMaster
    from app.services.research.supply_chain_graph import SupplyChainGraphEngine
    from app.services.turnaround.turnaround_engine import evaluate_asset_monetization_recovery
    from app.services.research.geopolitical_engine import evaluate_chokepoint_ma_exposure
    from app.services.research.self_learning_engine import SelfLearningEngine
    from app.services.research.report_archiver import format_clean_pe_display

    # 1. Monthly OEM dispatch share velocity & valuation divergence
    oem = evaluate_monthly_oem_dispatches(
        "TVSMOTOR",
        dispatch_series=[
            {"period": "2020-04", "market_share_pct": 13.0, "units": 200000},
            {"period": "2026-11", "market_share_pct": 18.0, "units": 410000},
        ],
        pe_ratio=53.9,
        roce_pct=17.4,
    )
    assert oem["share_delta_pct_pts"] == 5.0
    assert oem["valuation_sanity_flag"] == "EXPENSIVE_CONSENSUS_CAUTION"

    # 2. unit_economics market share velocity & bank 26% cap
    assert compute_market_share_velocity("TVSMOTOR")["status"] == "DATA_BLOCKED"
    msv = compute_market_share_velocity("TVSMOTOR", dispatch_history=[
        {"market_share_pct": 13.0}, {"market_share_pct": 15.5}, {"market_share_pct": 18.0}
    ])
    assert msv["status"] == "ASSESSED" and msv["market_share_velocity_pct"] == 5.0

    bank_ue = evaluate_unit_economics("RBLBANK", sector="FINANCIALS", operational_data={
        "net_interest_margin_pct": 4.2, "economic_ownership_pct": 60.0, "voting_cap_pct": 26.0, "pro_forma_car_pct": 16.68
    })
    assert bank_ue["metrics"]["voting_cap_pct"] == 26.0

    # 3. AEROFLEX thermal mapping
    dc = SecurityMaster.classify_ai_datacenter_exposure("AEROFLEX")
    assert dc["has_ai_datacenter_exposure"] is True
    assert "LIQUID_COOLING_SKIDS" in dc["subsectors_matched"]
    sc = SupplyChainGraphEngine.get_supply_chain_profile("AEROFLEX")
    assert sc["sector"] == "AI_DATA_CENTER_THERMAL"
    assert any("Vertiv" in c for c in sc["primary_customers"])

    # 4. PSU asset monetization coverage
    rec = evaluate_asset_monetization_recovery(1162.0, 9890.0, 36000.0)
    assert rec["is_cosmetic_or_partial_relief"] is True
    assert 11.0 < rec["bank_default_coverage_pct"] < 12.5

    # 5. Chokepoint M&A exposure
    chk = evaluate_chokepoint_ma_exposure("AEGISLOG", target_region="Dubai / Strait of Hormuz", asset_name="Tristar Transport")
    assert chk["is_active_chokepoint_ma"] is True
    assert chk["maritime_insurance_blockade_overlay_pct"] < 0.0

    # 6. SelfLearningEngine new candidate patterns
    sle = SelfLearningEngine()
    detected = sle.detect_knowledge_gaps(
        "SEBI Closing Auction CAS rules, Captive GCC growth cannibalizing IT services, PSU asset monetization, 26% voting cap, and liquid cooling skid."
    )
    found_ids = {d["entity_id"] for d in detected}
    assert {
        "EXCHANGE_CASS_MECHANISM",
        "CAPTIVE_GCC_IT_CANNIBALIZATION",
        "PSU_MONETIZATION_RECOVERY_RATIO",
        "BANK_MA_VOTING_CAP_26PCT",
        "AI_DC_LIQUID_COOLING_SKIDS",
    }.issubset(found_ids)

    # 7. Layman PE formatter
    assert format_clean_pe_display(999.0) == "Loss-Making (N/A)"
    assert format_clean_pe_display(-5.0) == "Loss-Making (N/A)"
    assert format_clean_pe_display(None) == "Loss-Making (N/A)"
    assert format_clean_pe_display(22.4) == "22.4x"
