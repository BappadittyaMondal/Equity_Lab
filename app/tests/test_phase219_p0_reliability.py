"""Phase 219 P0 Reliability Regression Tests."""

import sqlite3
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from app.services.query.nl_quant_compiler import NLQuantCompiler
from app.services.ml.evt_gpd_engine import EVTGPDEngine
from app.services.research.footnote_rpt_auditor import FootnoteRPTAuditor
from app.services.data_ingestion.surveillance_resolver import SurveillanceResolver
from app.services.risk.surveillance_gate import evaluate_surveillance_and_cost_gate
from app.services.strategies.short_term_prediction_engine import ShortTermPredictionEngine
from scripts.nightly_watchlist_scan import compute_weekly_digest_diff


def test_nl_quant_compiler_decimal_and_word_boundaries():
    compiler = NLQuantCompiler()
    q_cr = compiler.compile_natural_language_query("market cap under 50 cr")
    assert q_cr["compiled_filters"].get("max_market_cap_cr") == 50.0

    q_words = compiler.compile_natural_language_query("stocks with zero debt and good profit")
    assert "target_sectors" not in q_words["compiled_filters"]
    assert q_words["compiled_filters"].get("max_debt_to_equity") == 0.1

    q_k = compiler.compile_natural_language_query("IT stocks market cap under 500k cr")
    assert q_k["compiled_filters"].get("target_sectors") == ["IT"]
    assert q_k["compiled_filters"].get("max_market_cap_cr") == 500000.0


def test_evt_gpd_thin_tail_exponential_continuity():
    engine = EVTGPDEngine()
    rng = np.random.default_rng(123)
    # Bounded light-tailed loss sample where PWM shape xi can be <= 0
    bounded = -rng.uniform(0.0, 0.03, 300)
    res = engine.fit_gpd_tail_exceedances(bounded)
    assert res["var_99_pct"] > 0.0
    assert res["expected_shortfall_99_pct"] >= res["var_99_pct"]


def test_honest_unverified_governance_and_surveillance(monkeypatch):
    rpt = FootnoteRPTAuditor().audit_governance_and_footnotes("UNKNOWN_TICKER_XYZ", rpt_data={})
    assert rpt["governance_status"] == "UNVERIFIED"
    assert rpt["governance_score"] is None
    assert rpt["data_mode"] == "INSUFFICIENT_DATA"

    surv = SurveillanceResolver().resolve("UNKNOWN_TICKER_XYZ")
    assert surv["surveillance_verified"] is False
    assert surv["asm_stage"] == "UNVERIFIED"
    assert surv["circuit_band_pct"] is None
    assert surv["data_source"] == "UNVERIFIED_ABSENT_IN_DB"

    # Resolver -> Gate end-to-end propagation (even under OFFLINE_TEST_MODE=true)
    gate_from_resolver = evaluate_surveillance_and_cost_gate("UNKNOWN_TICKER_XYZ", surveillance_data=surv)
    assert gate_from_resolver.hard_gate_status == "DATA_INSUFFICIENT"
    assert gate_from_resolver.circuit_lock_risk == "UNKNOWN"
    assert gate_from_resolver.asm_stage == "UNVERIFIED"

    # Production fail-closed guard when surveillance_data is omitted
    monkeypatch.setenv("OFFLINE_TEST_MODE", "false")
    gate_prod = evaluate_surveillance_and_cost_gate("UNKNOWN_TICKER_XYZ")
    assert gate_prod.hard_gate_status == "DATA_INSUFFICIENT"
    assert gate_prod.circuit_lock_risk == "UNKNOWN"
    assert gate_prod.asm_stage == "UNKNOWN"


def test_watchlist_js_has_no_hardcoded_demo_scores():
    js_path = Path("frontend_deploy/js/watchlist_panel.js")
    text = js_path.read_text(encoding="utf-8")
    assert "DEFAULT_WATCHLIST" not in text
    assert "realPrice = 1500" not in text
    assert "realScore = 85" not in text
    assert "UNVERIFIED" in text


def test_zero_legacy_sql_or_deprecated_gemini_imports():
    bad_hits = []
    for root in (Path("app"), Path("scripts")):
        for pyf in root.rglob("*.py"):
            if "__pycache__" in str(pyf) or pyf.name == "test_phase219_p0_reliability.py":
                continue
            txt = pyf.read_text(encoding="utf-8", errors="ignore")
            if "INSERT OR REPLACE" in txt or "google.generativeai" in txt:
                bad_hits.append(str(pyf))
    assert bad_hits == [], f"Found disallowed patterns in: {bad_hits}"


def test_conformal_stratification_and_atr_scaling(tmp_path):
    db_file = tmp_path / "test_conformal.db"
    conn = sqlite3.connect(db_file)
    conn.execute(
        """CREATE TABLE outcome_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT,
            horizon_days INTEGER,
            horizon_months INTEGER,
            actual_return_pct REAL,
            pre_fix_unverified INTEGER DEFAULT 0
        )"""
    )
    # 100 skewed rows on RELIANCE.NS + 5 rows each on 6 peers
    for i in range(100):
        conn.execute("INSERT INTO outcome_ledger (symbol, horizon_days, horizon_months, actual_return_pct) VALUES ('RELIANCE.NS', 10, 1, ?)", (1.0 + (i % 5) * 0.2,))
    for sym in ("TCS.NS", "INFY.NS", "BEL.NS", "HAL.NS", "TRENT.NS", "POLYCAB.NS"):
        for j in range(5):
            conn.execute("INSERT INTO outcome_ledger (symbol, horizon_days, horizon_months, actual_return_pct) VALUES (?, 10, 1, ?)", (sym, 3.0 + j))
    conn.commit()
    conn.close()

    def _mock_conn():
        c = sqlite3.connect(db_file)
        c.row_factory = sqlite3.Row
        return c

    with patch("app.services.db.get_db_connection", side_effect=_mock_conn):
        pooled = ShortTermPredictionEngine._fetch_outcome_ledger_residuals(10, symbol="SMALLCAP.NS", max_per_symbol=10)
        # 10 from RELIANCE + 5*6 from peers = 40 (NOT 130 with RELIANCE dominating!)
        assert len(pooled) == 40

        cones_low_vol = ShortTermPredictionEngine.generate_conformal_prediction_cones(
            current_price=1000.0, atr_14=18.0, symbol="SMALLCAP.NS"
        )
        cones_high_vol = ShortTermPredictionEngine.generate_conformal_prediction_cones(
            current_price=1000.0, atr_14=36.0, symbol="SMALLCAP.NS"
        )
        emp_low = cones_low_vol["horizon_10d"]["empirical_conformal_cone"]
        emp_high = cones_high_vol["horizon_10d"]["empirical_conformal_cone"]
        assert emp_low["finite_sample_adjusted"] is True
        assert emp_high["volatility_scale_factor"] > emp_low["volatility_scale_factor"]
        assert emp_high["conformal_95_pct"]["spread_pct"] > emp_low["conformal_95_pct"]["spread_pct"]


def test_weekly_digest_diff_detection():
    prev = {
        "RELIANCE.NS": {"conviction_score": 68.0, "verdict": "Buy", "primary_thesis": "Stable refining margin"},
        "TCS.NS": {"conviction_score": 76.0, "verdict": "Buy", "primary_thesis": "Deal wins"},
        "INFY.NS": {"conviction_score": 62.0, "verdict": "Accumulate", "primary_thesis": "Steady"},
    }
    curr = {
        "RELIANCE.NS": {"conviction_score": 81.0, "verdict": "Strong Buy", "primary_thesis": "Jio ARPU + O2C expansion"},
        "TCS.NS": {"conviction_score": 74.0, "verdict": "Buy", "primary_thesis": "Deal wins"},
        "BEL.NS": {"conviction_score": 83.0, "verdict": "Strong Buy", "primary_thesis": "Defense orderbook"},
    }
    diff = compute_weekly_digest_diff(curr, prev, "2026-11-23T10:00:00Z", "2026-11-30T10:00:00Z")
    assert diff["has_previous_snapshot"] is True
    assert diff["new_entries"] == ["BEL.NS"]
    assert diff["removed_entries"] == ["INFY.NS"]
    assert any(x["symbol"] == "RELIANCE.NS" and x["to_verdict"] == "Strong Buy" for x in diff["verdict_changes"])
    assert any(x["symbol"] == "RELIANCE.NS" and x["score_delta"] == 13.0 for x in diff["score_deltas"])


def test_weekly_diff_api_endpoint_contract():
    from app.main import app
    client = TestClient(app)
    res_hist = client.get("/api/v1/digest/weekly-history")
    assert res_hist.status_code == 200
    assert "snapshots" in res_hist.json()


def test_comparison_dict_quote_computes_full_metrics(monkeypatch):
    import pandas as pd
    from app.models.schemas import ComparisonRequest
    from app.services import comparison

    dates = pd.date_range("2025-01-01", periods=10, freq="B")
    def fake_hist(symbol, **kwargs):
        base = [100 + i * 2 for i in range(10)] if "AAA" in symbol else [100 + i for i in range(10)]
        return pd.DataFrame({"Close": base, "Volume": [100000] * 10}, index=dates)

    def fake_quote(symbol, **kwargs):
        return {
            "symbol": symbol,
            "price": 118.0,
            "change_percent": 1.2,
            "pe_ratio": 21.5,
            "market_cap_cr": 5000.0,
            "fifty_two_week_high": 125.0,
            "fifty_two_week_low": 90.0,
        }

    monkeypatch.setattr(comparison, "get_history", fake_hist)
    monkeypatch.setattr(comparison, "get_quote", fake_quote)
    res = comparison.compare_stocks(ComparisonRequest(symbols=["AAA", "BBB"], period="1y", benchmark="^NSEI"))
    m = res.metrics_data["AAA.NS"]
    assert m["status"] == "OK"
    assert m["price_return_pct"] is not None and m["price_return_pct"] > 0
    assert m["vectors"]["vector_3_valuation_implied_growth"]["pe_ratio"] == 21.5


def test_promoter_behaviour_no_hardcoded_benchmark_bypass():
    from app.services.strategies.promoter_behaviour import evaluate_promoter_behaviour

    for sym in ("RELIANCE", "TCS", "INFY"):
        res = evaluate_promoter_behaviour(sym)
        chk = res["governance_checklist"]
        assert chk["hard_gate_status"] == "AMBER"
        assert chk["related_party_risk"] == "DATA_UNVERIFIED"
        assert chk["audit_integrity"] == "DATA_UNVERIFIED"


def test_registry_empty_e12_e13_and_clean_c11_evidence():
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from app.services.strategies.registry import run_strategy_module
    from app.services.strategies.forensic_engine import run_forensic_engine

    e12 = run_strategy_module("E12", "NONEXISTENT_CONCALL_XYZ")
    e13 = run_strategy_module("E13", "NONEXISTENT_CATALYST_XYZ")
    assert e12.status == "data_insufficient"
    assert e13.status == "data_insufficient"

    # C11 Piotroski evidence should prioritize Piotroski rather than prepending Beneish missing note
    obs_list = []
    for yr, rev, pat, cfo, assets, debt, gp in [
        ("2024-03-31", 1000.0, 100.0, 120.0, 1500.0, 200.0, 400.0),
        ("2025-03-31", 1200.0, 140.0, 160.0, 1600.0, 150.0, 500.0),
    ]:
        for m_name, val in [("revenue", rev), ("net_income", pat), ("operating_cash_flow", cfo), ("total_assets", assets), ("total_debt", debt), ("gross_profit", gp)]:
            obs_list.append(SimpleNamespace(metric=m_name, period_end=yr, value=val, unit="INR_CR", confidence=0.9))
    mock_store = MagicMock()
    mock_store.get_timeline.return_value = (SimpleNamespace(sector="IT"), obs_list, [], [], [], [])
    c11 = run_forensic_engine("PIOTCHECK", store=mock_store, strategy_id="C11")
    ev = c11.results.get("evidence", [])
    assert ev and not any("Beneish M-Score requires" in item for item in ev)


def test_arbiter_swing_category_override_rebalance():
    from app.services.decision_brain.arbiter import Arbiter
    arb = Arbiter()
    sample_outputs = [
        {"engine_id": "SWING_30D_CONFLUENCE", "category_override": "TECHNICAL", "verdict": "Buy", "confidence": 85, "score_0_100": 72.0, "status": "production"},
        {"engine_id": "B5", "verdict": "Avoid", "confidence": 85, "score_0_100": 40.0, "status": "production"},
        {"engine_id": "E1", "verdict": "Avoid", "confidence": 85, "score_0_100": 35.0, "status": "production"},
    ]
    score_swing, cats_swing = arb._compute_weighted_score(sample_outputs, objective="SWING_10D")
    assert "TECHNICAL" in cats_swing
    assert cats_swing["TECHNICAL"] > 30.0
    assert score_swing > 0.0


def test_baseline_model_horizon_days_strict_isolation(tmp_path, monkeypatch):
    from app.services.ml import baseline_model

    db_file = tmp_path / "test_horizons.db"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE conviction_calls (id INTEGER PRIMARY KEY, data_backed INTEGER DEFAULT 1)")
    conn.execute("""CREATE TABLE prediction_ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, timestamp TEXT, score REAL, verdict TEXT,
        confidence TEXT, reference_price REAL, thesis TEXT, model_version TEXT, created_at TEXT,
        pre_fix_unverified INTEGER DEFAULT 0, conviction_call_id INTEGER
    )""")
    conn.execute("""CREATE TABLE outcome_ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT, prediction_id INTEGER, symbol TEXT,
        horizon_months INTEGER, horizon_days INTEGER, actual_return_pct REAL,
        benchmark_return_pct REAL, excess_return_pct REAL, outcome_class TEXT,
        recorded_at TEXT, pre_fix_unverified INTEGER DEFAULT 0
    )""")
    conn.execute("""CREATE TABLE model_versions (
        version TEXT PRIMARY KEY, released_at TEXT, configuration_json TEXT, backtest_summary TEXT, human_approved_by TEXT
    )""")
    for i in range(25):
        score = 40 + (i % 45)
        conn.execute("INSERT INTO prediction_ledger (symbol, timestamp, score, verdict, confidence, reference_price, thesis) VALUES (?, ?, ?, 'Buy', 'Confirmed', 100.0, 'isolated horizon cohort')", (f"SYM{i%6}.NS", f"2025-01-{(i%20)+1:02d}T10:00:00Z", score))
        pid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        # 25 rows strictly at horizon_days=3 (horizon_months=1) and 30 rows strictly at horizon_days=30 (horizon_months=1)
        ex3 = 2.0 if i % 2 == 0 else -1.5
        conn.execute("INSERT INTO outcome_ledger (prediction_id, symbol, horizon_months, horizon_days, actual_return_pct, benchmark_return_pct, excess_return_pct, outcome_class, recorded_at) VALUES (?, ?, 1, 3, ?, 0.5, ?, 'OUTPERFORM', '2025-02-01')", (pid, f"SYM{i%6}.NS", ex3 + 0.5, ex3))
        ex30 = 4.0 if i % 2 == 0 else -2.0
        conn.execute("INSERT INTO outcome_ledger (prediction_id, symbol, horizon_months, horizon_days, actual_return_pct, benchmark_return_pct, excess_return_pct, outcome_class, recorded_at) VALUES (?, ?, 1, 30, ?, 1.0, ?, 'OUTPERFORM', '2025-03-01')", (pid, f"SYM{i%6}.NS", ex30 + 1.0, ex30))
        if i < 5:
            # Extra 5 rows on horizon_days=30 so count is 30 vs 25!
            conn.execute("INSERT INTO outcome_ledger (prediction_id, symbol, horizon_months, horizon_days, actual_return_pct, benchmark_return_pct, excess_return_pct, outcome_class, recorded_at) VALUES (?, ?, 1, 30, 5.0, 1.0, 4.0, 'OUTPERFORM', '2025-03-02')", (pid, f"SYM{i%6}.NS"))
    conn.commit()
    conn.close()

    def _mock_db():
        c = sqlite3.connect(db_file)
        c.row_factory = sqlite3.Row
        return c

    monkeypatch.setattr(baseline_model, "_get_db_connection", _mock_db)
    r3 = baseline_model.train_baseline_model(force_retrain=True, horizon="3D")
    r30 = baseline_model.train_baseline_model(force_retrain=True, horizon="30D")
    assert r3["sample_count"] == 25
    assert r30["sample_count"] == 30
