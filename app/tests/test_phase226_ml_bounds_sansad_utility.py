"""Phase 226 Regression Tests: ML Horizon Fallback Calibration, Arbiter ₹1,000-₹1,500 Cr
Microcap Alignment, CustomScreener 5Y/Nominal-GDP Optics, Portfolio Capital Utility,
Sansad DSpace Standing Committee Harvester, and Bilingual CPSE/Scapegoat Shield.
"""

import os
from unittest.mock import patch

os.environ.setdefault("OFFLINE_TEST_MODE", "true")


def test_phase226_ml_fallback_never_exceeds_trained_1y_on_rejected_short_horizons():
    from app.services.ml import baseline_model

    class DummyClf:
        classes_ = [0, 1]

        def predict_proba(self, x):
            return [[0.46, 0.54]] * len(x)

    class DummyScaler:
        def transform(self, x):
            return x

    with patch.dict(
        baseline_model._MODEL_CACHES,
        {
            "3D": {"model": DummyClf(), "scaler": DummyScaler(), "is_trained": True, "sample_count": 528, "horizon": "3D", "wf_roc_auc": 0.4349, "score_monotonic": False},
            "30D": {"model": DummyClf(), "scaler": DummyScaler(), "is_trained": True, "sample_count": 528, "horizon": "30D", "wf_roc_auc": 0.4584, "score_monotonic": True},
        },
        clear=False,
    ):
        res_3d_75 = baseline_model.predict_outperformance_prob_details("TCS", 75.0, data_backed=True, horizon="3D")
        res_30d_85 = baseline_model.predict_outperformance_prob_details("TCS", 85.0, data_backed=True, horizon="30D")
        res_3d_35 = baseline_model.predict_outperformance_prob_details("TCS", 35.0, data_backed=False, horizon="3D")

    assert res_3d_75["is_fallback"] is True
    assert res_3d_75["outperformance_probability"] <= 0.58
    assert res_30d_85["outperformance_probability"] <= 0.58
    assert res_3d_75["outperformance_probability"] > res_3d_35["outperformance_probability"]


def test_phase226_custom_screener_distinct_5y_cagr_and_compounder_helpers():
    from app.services.research.custom_screener import CustomScreenerEngine

    # When 5Y CAGR exists, 'Sales growth 5 years' MUST use sales_growth_5yr, NOT alias to 3Y
    co = {
        "symbol": "FIVE_YR_CO",
        "sales_growth_3yr": 24.0,
        "sales_growth_5yr": 9.0,
        "pat_growth_3yr": 20.0,
        "pat_growth_5yr": 15.0,
        "promoter_holding": 58.0,
        "market_cap_cr": 42000.0,
    }
    assert CustomScreenerEngine._eval_boolean_expr(co, "Sales growth 5 years > 12") is False
    assert CustomScreenerEngine._eval_boolean_expr(co, "Sales growth 3 years > 20") is True
    assert CustomScreenerEngine._eval_boolean_expr(co, "Nominal GDP hurdle == 0") is True
    assert CustomScreenerEngine._eval_boolean_expr(co, "Promoter optimal band == 1") is True
    assert CustomScreenerEngine._eval_boolean_expr(co, "Nifty safety tier == 2") is True

    # Backward compatibility: legacy fixture without sales_growth_5yr still falls back cleanly to 3yr
    legacy = {"symbol": "LEGACY_CO", "sales_growth_3yr": 18.0, "promoter_holding": 82.0}
    assert CustomScreenerEngine._eval_boolean_expr(legacy, "Sales growth 5 years > 15") is True
    assert CustomScreenerEngine._eval_boolean_expr(legacy, "Promoter optimal band == 0") is True


def test_phase226_arbiter_microcap_boundary_aligned_to_1500cr():
    from types import SimpleNamespace
    from app.services.decision_brain.arbiter import Arbiter

    arb = Arbiter()
    snap_1250 = SimpleNamespace(
        symbol="MIDMICRO.NS",
        market_cap_cr=1250.0,
        promoter_pledge_pct=0.0,
        is_upper_circuit_locked=False,
        is_lower_circuit_locked=False,
    )
    called_with = {}

    def fake_gate(symbol, **kwargs):
        called_with["symbol"] = symbol
        called_with["mcap"] = kwargs.get("market_cap_cr")

        class Res:
            pass_all_gates = True
            status_code = "APPROVED"
            adv_quality = "VERIFIED_20D"
            veto_reasons = []

        return Res()

    with patch("app.services.research.microcap_integrity_gate.evaluate_microcap_integrity_gate", side_effect=fake_gate):
        arb._apply_governance_veto([], snap=snap_1250, objective="GENERAL")
    assert called_with.get("symbol") == "MIDMICRO.NS"
    assert called_with.get("mcap") == 1250.0


def test_phase226_portfolio_utility_diagnostic_and_sansad_harvester():
    from app.services.research.portfolio_construction import evaluate_portfolio_construction
    from app.services.ingestion.sansad_committee_harvester import (
        parse_dspace_search_payload,
        extract_policy_bottleneck_signals,
    )

    p_res = evaluate_portfolio_construction(
        "TINYBET",
        mivs_score=76.0,
        adtv_cr=1.5,
        archetype="MICRO_MULTIBAGGER",
        portfolio_inputs={"market_cap_cr": 1200.0},
    )
    diag = p_res.get("portfolio_utility_diagnostic", {})
    assert diag["is_subscale_microcap_warning"] is True
    assert diag["portfolio_double_impact_pct"] == round(p_res["recommended_position_pct"], 2)
    assert any("Portfolio Utility Diagnostic" in e for e in p_res["evidence"])

    sample_dspace = {
        "_embedded": {
            "searchResult": {
                "_embedded": {
                    "objects": [
                        {
                            "_embedded": {
                                "indexableObject": {
                                    "uuid": "54a140d0-7a56-4001-8320-e400ba03b2ad",
                                    "handle": "123456789/1538521",
                                    "name": "Twenty-Seventh Report on Infrastructure Development to Augment Washed Coal Production",
                                    "metadata": {
                                        "dc.contributor.committeename": [{"value": "Committee on Coal, Mines and Steel"}],
                                        "dc.date.issued": [{"value": "2026-07-29"}],
                                    },
                                }
                            }
                        },
                        {
                            "_embedded": {
                                "indexableObject": {
                                    "uuid": "e091fe78-a91d-4d62-b0da-f46c6f97a637",
                                    "handle": "123456789/1543489",
                                    "name": "Third Report of the Committee on Absence of Members from the Sittings of the House",
                                    "metadata": {
                                        "dc.contributor.committeename": [{"value": "Committee on Absence of Members from the sittings of the House"}],
                                        "dc.date.issued": [{"value": "2026-07-23"}],
                                    },
                                }
                            }
                        },
                    ]
                }
            }
        }
    }
    parsed = parse_dspace_search_payload(sample_dspace)
    assert len(parsed) == 2
    assert parsed[0]["is_investable_committee"] is True
    assert parsed[1]["is_investable_committee"] is False

    signals = extract_policy_bottleneck_signals(parsed)
    assert signals["reports_scanned"] == 2
    assert signals["whitelisted_reports_matched"] == 1
    assert signals["active_bottleneck_themes"][0]["theme_id"] == "COKING_COAL_WASHERY_DEFICIT"
    assert "COALINDIA" in signals["active_bottleneck_themes"][0]["primary_beneficiaries"]
    assert signals["active_bottleneck_themes"][0]["requires_fundamental_cfo_and_pe_gate"] is True


def test_phase226_video_shield_flags_cpse_distortion_and_scapegoat():
    from app.services.research.video_intelligence_engine import VideoIntelligenceEngine

    src = VideoIntelligenceEngine.classify_source_epistemic_tier(
        title="80 Reports Buried Behind Delimitation",
        description="कांग्रेस आम आदमी पार्टी भिखारी हो चुके हैं, फ्री दे देकर मुसलमानों को अपना दिवालिया निकाल लिया",
        channel="Coffee With Sumeet Jain",
    )
    assert src["ideological_contamination_flag"] is True
    assert src["credibility_grade"] in ("C", "D")
    assert src["epistemic_weight"] <= 0.15

    fcs = VideoIntelligenceEngine.fact_check_claims(
        transcript_text="हेवी इंडस्ट्रीज में 21 में से 20 कंपनीज ऑलरेडी बंद है या लॉस मेकिंग है।"
    )
    assert any(f["topic"] == "CPSE_TURNAROUND_CENSUS_DISTORTION" for f in fcs)
