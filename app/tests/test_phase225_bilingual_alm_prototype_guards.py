"""Phase 225 Regression Suite: Bilingual (hi/bn) Video Q&A, Channel Attribution,
Fear-Funnel Quarantine, Non-Conflicting IL&FS ALM Matrix, Prototype Backlog Separation,
and RE_RATING Archetype Alignment.
"""

from unittest.mock import patch

from app.services.research.video_intelligence_engine import VideoIntelligenceEngine
from app.services.research.forensic_auditor import ForensicAuditor, evaluate_alm_circular_spv_risk
from app.services.strategies.unit_economics import evaluate_unit_economics
from app.services.research.intent_adaptive_engine import (
    QueryAdaptiveConstraintEngine,
    ARCHETYPE_WEIGHT_PROFILES,
)
from app.services.research.self_learning_engine import SelfLearningEngine


def test_phase225_video_bilingual_hi_bn_qa_and_channel_forwarding():
    segments = [
        {"start": 10.0, "duration": 5.0, "timestamp": "00:10", "text": "आज भारत-कनाडा सेपा व्यापार समझौते और टैरिफ कटौती पर चर्चा हुई।"},
        {"start": 30.0, "duration": 5.0, "timestamp": "00:30", "text": "৬ থেকে ৮ মাসের জরুরি তহবিল এবং ইএমআই ছাড়া বিনিয়োগ করা উচিত।"},
        {"start": 50.0, "duration": 5.0, "timestamp": "00:50", "text": "सेबी के 3:30 कैश सेशन नियम लागू हो रहे हैं।"},
    ]

    qa_hi = VideoIntelligenceEngine.synthesize_qa(segments, user_query="टैरिफ कटौती पर क्या चर्चा हुई?", language_pref="hi")
    assert "00:10" in qa_hi["cited_timestamps"]

    qa_bn = VideoIntelligenceEngine.synthesize_qa(segments, user_query="জরুরি তহবিল এবং বিনিয়োগ নিয়ে কি বলা হয়েছে?", language_pref="bn")
    assert "00:30" in qa_bn["cited_timestamps"]

    mock_res = {
        "status": "SUCCESS",
        "video_id": "3_tOZaiNtQU",
        "language": "en",
        "segments": [{"start": 5.0, "duration": 4.0, "timestamp": "00:05", "text": "India-Canada trade talks progress toward CEPA."}],
        "full_text": "India-Canada trade talks progress toward CEPA.",
    }
    with patch("app.services.ingestion.youtube_transcript_service.YouTubeTranscriptService.fetch_transcript", return_value=mock_res):
        res = VideoIntelligenceEngine.analyze_youtube_video(
            "3_tOZaiNtQU",
            title="PM Visit to Czechia and Canada",
            channel_name="ET Now",
        )
    assert res["source_classification"]["tier"] == "TIER_1_OFFICIAL_CONCALL"
    assert res["source_classification"]["credibility_grade"] == "A+"


def test_phase225_fear_funnel_quarantine_and_trade_prototype_fact_checks():
    scam_class = VideoIntelligenceEngine.classify_source_epistemic_tier(
        title="2027 World War Crash Forecast",
        description="मार्च 2027 में -64% crash और न्यूक्लियर अटैक, डर का ही खेल है, कॉल करें 9876543210 और माथे पर कील चुभा लें।",
        channel="AstroPanic",
    )
    assert scam_class["credibility_grade"] == "D"
    assert scam_class["epistemic_weight"] == 0.0
    assert scam_class["fear_funnel_quarantine_flag"] is True
    assert "PHYSICAL_SELF_HARM_HAZARD" in scam_class["fear_funnel_markers"]

    clean_edu = VideoIntelligenceEngine.classify_source_epistemic_tier(
        title="Why IL&FS Collapsed — Accounting Forensics",
        description="Asset-liability mismatch and short-term commercial paper funding long-term SPVs led to default.",
        channel="Dr. Anil Lamba",
    )
    assert clean_edu["credibility_grade"] == "B"
    assert clean_edu["fear_funnel_quarantine_flag"] is False
    assert clean_edu["epistemic_weight"] == 0.45

    proto_facts = VideoIntelligenceEngine.fact_check_claims(
        "Consortium won L1 bid for 5 prototypes of AMCA over 54 months after India-Canada CEPA talks.",
        company_data={"pe_ratio": 96.0, "mod_award_signed": False, "gazetted_tariff_schedule": False},
    )
    topics = {f["topic"] for f in proto_facts}
    assert "PROTOTYPE_VS_COMMERCIAL_PRODUCTION" in topics
    assert "TRADE_PACT_RATIFICATION_LAG" in topics


def test_phase225_alm_spv_conflict_free_sector_scoping():
    # 1. Infra holding company with IL&FS signature circularity triggers hard contagion risk
    bad_infra = evaluate_alm_circular_spv_risk(
        sector="INFRASTRUCTURE",
        short_term_borrowings_cr=1200.0,
        cash_cr=100.0,
        cfo_1y_cr=50.0,
        spv_interest_dividend_pct_rev=85.0,
        consolidated_fcf_cr=-400.0,
        current_ratio=0.65,
        rating_cliff_detected=True,
    )
    assert bad_infra.status == "CRITICAL_ILFS_CONTAGION_RISK"
    assert bad_infra.circular_spv_trap is True

    # 2. FMCG negative working capital (CR < 1.0) must NOT trip ALM penalty
    clean_fmcg = evaluate_alm_circular_spv_risk(
        sector="FMCG Consumer",
        short_term_borrowings_cr=0.0,
        current_ratio=0.72,
    )
    assert clean_fmcg.status == "SECTOR_EXEMPT"
    assert clean_fmcg.risk_haircut_pct == 0.0

    # 3. Deposit-funded Bank must NOT trigger corporate CR/ST borrowing mismatch
    clean_bank = evaluate_alm_circular_spv_risk(
        sector="BANKING",
        short_term_borrowings_cr=50000.0,
        cash_cr=10000.0,
        cfo_1y_cr=5000.0,
        current_ratio=0.80,
    )
    assert clean_bank.status == "SECTOR_EXEMPT"

    # 4. ForensicAuditor preserves exact existing signature & returns alm_spv_result cleanly
    auditor = ForensicAuditor()
    default_res = auditor.audit_equity("TEST_DEFAULT")
    assert default_res.alm_spv_result.status == "DATA_UNAVAILABLE"

    ilfs_res = auditor.audit_equity(
        "TEST_INFRA_HOLDING",
        related_party_pct=10.0,
        auditor_resigned_recently=False,
        net_income_3y_cagr=5.0,
        ocf_3y_cagr=-12.0,
        sector="Infrastructure",
        short_term_borrowings_cr=900.0,
        cash_cr=80.0,
        cfo_1y_cr=20.0,
        spv_interest_dividend_pct_rev=78.0,
        consolidated_fcf_cr=-300.0,
    )
    assert ilfs_res.governance_veto is True
    assert any("CIRCULAR_SPV_YIELD_TRAP" in rf for rf in ilfs_res.red_flags)


def test_phase225_unit_economics_prototype_separation_rerating_and_sle():
    # Operational prototype R&D cap inside INFRA_CAP_GOODS without P/E double-counting
    ue_proto = evaluate_unit_economics(
        "DATAPATTNS",
        sector="Defence",
        operational_data={
            "order_book_to_sales_ratio": 4.2,
            "order_inflow_growth_pct": 35.0,
            "prototype_rd_backlog_pct": 75.0,
            "mod_award_signed": False,
        },
    )
    assert ue_proto["metrics"]["order_book_execution_quality"] == "PROTOTYPE_RD_GESTATION_STAGE"
    assert ue_proto["unit_economics_score"] <= 62.0

    # RE_RATING harmonization without hijacking compound PRE_FLY queries
    assert QueryAdaptiveConstraintEngine.detect_query_intent("top re-rating stocks in India") == "RE_RATING"
    assert QueryAdaptiveConstraintEngine.detect_query_intent("all re-rating pre-fly rocket setups") == "PRE_FLY"
    assert abs(sum(ARCHETYPE_WEIGHT_PROFILES["RE_RATING"].values()) - 1.0) < 1e-6

    sle = SelfLearningEngine()
    assert "ILFS_ALM_SPV_CIRCULARITY" in sle.UNMAPPED_CANDIDATE_PATTERNS
    assert "DEFENCE_PROTOTYPE_VS_PRODUCTION" in sle.UNMAPPED_CANDIDATE_PATTERNS
