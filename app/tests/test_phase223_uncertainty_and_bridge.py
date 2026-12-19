"""Phase 223 Uncertainty, Horizon ML Gating, Geo Bridge & Ingestion Scope Tests.

Verifies:
1. Short-term prediction cones surface empirical split-conformal bounds (not narrower Gaussian ATR) when n >= 20 calibrated outcomes exist.
2. ML predictor isolates per-horizon models even after _load_active_model_from_db() populates _MODEL_CACHE, and falls back when WF ROC-AUC < 0.52.
3. Geo_Economy_politics bridge reflects updated RBI +50 bps tightening (repo_rate_pct=6.00, HIGH severity, extended_sections 207-209).
4. Tier 0 ingestion script supports '--scope universe' cleanly across all registered companies.
"""

import json
from pathlib import Path
from unittest.mock import patch


def test_phase223_empirical_conformal_bounds_not_understated_by_gaussian():
    from app.services.strategies.short_term_prediction_engine import ShortTermPredictionEngine

    # Fat-tailed empirical residuals (+/-15% at 95th percentile vs tighter ATR)
    residuals = {10: [2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0, 19.0, 20.0, 22.0, 25.0]}
    cones = ShortTermPredictionEngine.generate_conformal_prediction_cones(
        current_price=1000.0,
        atr_14=15.0,
        directional_bias_pct=0.0,
        empirical_residuals_by_horizon=residuals,
    )
    h10 = cones["horizon_10d"]
    assert h10["is_empirically_calibrated"] is True
    assert h10["cone_methodology"] == "EMPIRICAL_SPLIT_CONFORMAL_QUANTILE"
    assert h10["statistical_type"] == "EMPIRICAL_NONPARAMETRIC_CONFORMAL_CONE"
    assert h10["conformal_95_pct"]["spread_pct"] >= h10["empirical_conformal_cone"]["conformal_95_pct"]["spread_pct"]
    assert h10["conformal_95_pct"]["spread_pct"] > h10["parametric_atr_volatility_cone_95"]["spread_pct"]


def test_phase223_ml_horizon_isolation_and_wf_auc_fallback(monkeypatch):
    from app.services.ml import baseline_model

    # Force a sub-random active global cache entry (e.g. 3D WF-AUC=0.43)
    with patch.dict(baseline_model._MODEL_CACHE, {"is_trained": True, "sample_count": 528, "wf_roc_auc": 0.4349}):
        # Trained 10D horizon with WF-AUC >= 0.52 must remain isolated and active
        class DummyClf:
            classes_ = [0, 1]
            def predict_proba(self, x):
                return [[0.42, 0.58]]

        class DummyScaler:
            def transform(self, x):
                return x

        with patch.dict(
            baseline_model._MODEL_CACHES,
            {
                "3D": {"model": DummyClf(), "scaler": DummyScaler(), "is_trained": True, "sample_count": 528, "horizon": "3D", "wf_roc_auc": 0.4349},
                "10D": {"model": DummyClf(), "scaler": DummyScaler(), "is_trained": True, "sample_count": 528, "horizon": "10D", "wf_roc_auc": 0.5391},
            },
            clear=False,
        ):
            res_3d = baseline_model.predict_outperformance_prob_details("TCS", 65.0, data_backed=True, horizon="3D")
            res_10d = baseline_model.predict_outperformance_prob_details("TCS", 65.0, data_backed=True, horizon="10D")
            assert res_3d["is_fallback"] is True
            assert res_3d["ml_status"] == "fallback_below_wf_auc_threshold"
            assert res_3d["raw_ml_probability"] == 0.58
            assert res_10d["is_fallback"] is False
            assert res_10d["ml_status"] == "trained"
            assert res_10d["outperformance_probability"] == 0.58
            assert res_10d["wf_roc_auc"] == 0.5391


def test_phase223_geo_snapshot_rbi_600bps_and_extended_sections():
    from app.services.research.geopolitical_engine import evaluate_geopolitical_risk

    snap = json.loads(Path("data/dynamic_knowledge/geo_sectors_snapshot.json").read_text(encoding="utf-8"))
    rbi = snap["regimes"]["RBI_DEC2026_TIGHTENING_CYCLE"]
    assert rbi["repo_rate_pct"] == 6.00
    assert rbi["severity"] == "HIGH"
    expected_sections = {"Section 207", "Section 208", "Section 209", "Section 226", "Section 227"}
    assert expected_sections.issubset(set(snap.get("extended_sections", [])))

    g_hdfc = evaluate_geopolitical_risk("HDFCBANK", sector="FINANCIALS")
    bridge = g_hdfc["geo_knowledge_bridge"]
    assert expected_sections.issubset(set(bridge["extended_sections"]))
    assert bridge["snapshot_delta_pct"] <= -2.5


def test_phase223_run_ingestion_universe_scope():
    from scripts.run_ingestion import resolve_target_symbols, build_arg_parser
    from app.services.research_data import ResearchDataStore

    args = build_arg_parser().parse_args(["--scope", "universe", "--limit", "15"])
    assert args.scope == "universe"
    assert args.limit == 15

    syms = resolve_target_symbols(ResearchDataStore(), scope="universe", limit=15)
    assert len(syms) == 15


def test_phase223_horizon_training_never_clobbers_global_cache():
    from app.services.ml import baseline_model

    baseline_model.train_baseline_model(horizon=None, force_retrain=True)
    snap_before = baseline_model._MODEL_CACHE.get("wf_roc_auc")
    baseline_model.train_baseline_model(horizon="1Y", force_retrain=True)
    assert baseline_model._MODEL_CACHE.get("wf_roc_auc") == snap_before
    p_hi = baseline_model.predict_outperformance_prob("RELIANCE", 85.0, data_backed=True)
    p_lo = baseline_model.predict_outperformance_prob("RELIANCE", 35.0, data_backed=False)
    assert p_hi > p_lo

