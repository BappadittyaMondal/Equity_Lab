"""Integration test for Point-in-Time Arbiter Strategy Engine Dispatching.

Asserts that calling Arbiter._collect_engine_outputs / arbitrate(symbol, as_of=earlier_date) without mocking
correctly routes the as_of parameter down to research engines, ensuring that engine
outputs (metrics and results) reflect ONLY data published on or before as_of.
"""

from datetime import datetime, timezone
import pytest

from app.models.schemas import CompanyUpsertRequest, FinancialObservationIn
from app.services.decision_brain.arbiter import Arbiter
from app.services.research_data import ResearchDataStore


def test_unmocked_arbiter_engine_dispatch_point_in_time():
    """Verify Arbiter passes as_of down to engines and engines respect the point-in-time cutoff."""
    store = ResearchDataStore()
    symbol = "PIT_DISPATCH_TEST"

    # 1. Register company
    store.upsert_company(CompanyUpsertRequest(
        symbol=symbol,
        legal_name="PIT Dispatch Test Corp",
        sector="Technology"
    ))

    # 2. Seed Q0 financial observation published on 2024-03-31
    store.add_financial_observation(FinancialObservationIn(
        symbol=symbol,
        metric="revenue",
        value=800.0,
        unit="INR_CRORES",
        currency="INR",
        period_end="2023-12-31",
        period_type="quarterly",
        statement_scope="standalone",
        published_at=datetime(2024, 3, 31, 12, 0, tzinfo=timezone.utc),
        source_name="BSE_FILING",
        source_url="https://bseindia.com/filings/0",
        confidence=0.98
    ))

    # 3. Seed Q1 financial observation published on 2024-06-30
    store.add_financial_observation(FinancialObservationIn(
        symbol=symbol,
        metric="revenue",
        value=1000.0,
        unit="INR_CRORES",
        currency="INR",
        period_end="2024-03-31",
        period_type="quarterly",
        statement_scope="standalone",
        published_at=datetime(2024, 6, 30, 12, 0, tzinfo=timezone.utc),
        source_name="BSE_FILING",
        source_url="https://bseindia.com/filings/1",
        confidence=0.98
    ))

    # 4. Seed Q2 financial observation published on 2024-09-30 (significantly higher numbers)
    store.add_financial_observation(FinancialObservationIn(
        symbol=symbol,
        metric="revenue",
        value=5000.0,
        unit="INR_CRORES",
        currency="INR",
        period_end="2024-06-30",
        period_type="quarterly",
        statement_scope="standalone",
        published_at=datetime(2024, 9, 30, 12, 0, tzinfo=timezone.utc),
        source_name="BSE_FILING",
        source_url="https://bseindia.com/filings/2",
        confidence=0.98
    ))

    arbiter = Arbiter()

    # 5. Collect engine outputs AS OF 2024-07-15 (BEFORE Q2 publication)
    as_of_july = datetime(2024, 7, 15, 0, 0, tzinfo=timezone.utc)
    outputs_july = arbiter._collect_engine_outputs(symbol, as_of=as_of_july)

    e1_july = next((out for out in outputs_july if out["engine_id"] == "E1"), None)
    assert e1_july is not None, "E1 engine output must exist"

    raw_july = e1_july["raw"]
    latest_rev_july = raw_july.metrics.get("latest_revenue")
    assert latest_rev_july == 1000.0, f"Expected latest_revenue to be 1000.0 (Q1) as of July 2024, but got {latest_rev_july}"

    # 6. Collect engine outputs AS OF 2024-10-15 (AFTER Q2 publication)
    as_of_oct = datetime(2024, 10, 15, 0, 0, tzinfo=timezone.utc)
    outputs_oct = arbiter._collect_engine_outputs(symbol, as_of=as_of_oct)

    e1_oct = next((out for out in outputs_oct if out["engine_id"] == "E1"), None)
    assert e1_oct is not None

    raw_oct = e1_oct["raw"]
    latest_rev_oct = raw_oct.metrics.get("latest_revenue")
    assert latest_rev_oct == 5000.0, f"Expected latest_revenue to be 5000.0 (Q2) as of October 2024, but got {latest_rev_oct}"

    # 7. Verify full arbitration run as of July 2024 completes successfully
    call_july = arbiter.arbitrate(symbol, as_of=as_of_july)
    assert call_july is not None
    assert call_july.symbol == "PIT_DISPATCH_TEST.NS" or call_july.symbol == "PIT_DISPATCH_TEST"


def test_options_engines_respect_as_of():
    """Verify options engines (A1 & A3) respect as_of point-in-time parameters during historical replay."""
    from app.services.strategies.registry import run_strategy_module

    as_of_historical = datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc)
    as_of_recent = datetime(2024, 8, 1, 0, 0, tzinfo=timezone.utc)

    # Test A1 Option Arbitrage Engine
    res_a1_hist = run_strategy_module("A1", symbol="NIFTY", as_of=as_of_historical)
    res_a1_rec = run_strategy_module("A1", symbol="NIFTY", as_of=as_of_recent)

    assert res_a1_hist.meta.as_of == as_of_historical.isoformat()
    assert res_a1_rec.meta.as_of == as_of_recent.isoformat()
    assert res_a1_hist.results["spot_price"] != res_a1_rec.results["spot_price"], "A1 spot price should vary across distinct historical as_of dates"

    # Test A3 Iron Condor Engine
    res_a3_hist = run_strategy_module("A3", symbol="NIFTY", as_of=as_of_historical)
    res_a3_rec = run_strategy_module("A3", symbol="NIFTY", as_of=as_of_recent)

    assert res_a3_hist.meta.as_of == as_of_historical.isoformat()
    assert res_a3_rec.meta.as_of == as_of_recent.isoformat()
    assert res_a3_hist.results["spot_price"] != res_a3_rec.results["spot_price"], "A3 spot price should vary across distinct historical as_of dates"


def test_engines_accept_iso_string_as_of():
    """Verify that passing string as_of (e.g. '2024-01-01') does NOT raise TypeError or AttributeError in A1, A3, E6."""
    from app.services.strategies.registry import run_strategy_module

    str_as_of = "2024-01-01"

    # A1 Option Arbitrage
    res_a1 = run_strategy_module("A1", symbol="NIFTY", as_of=str_as_of)
    assert res_a1 is not None
    assert res_a1.status == "production"

    # A3 Iron Condor
    res_a3 = run_strategy_module("A3", symbol="NIFTY", as_of=str_as_of)
    assert res_a3 is not None
    assert res_a3.status == "production"

    # E6 Quality Growth Screener
    res_e6 = run_strategy_module("E6", symbol="RELIANCE", as_of=str_as_of)
    assert res_e6 is not None
    assert res_e6.status == "production"


def test_all_canonical_engines_dispatch_with_string_as_of():
    """Verify all 40 canonical engines can be dispatched with string as_of without crashing."""
    from app.services.strategies.registry import list_strategy_modules, run_strategy_module

    str_as_of = "2024-01-01"
    modules = list_strategy_modules()
    assert len(modules) >= 40, f"Expected at least 40 canonical engines, found {len(modules)}"

    for mod in modules:
        res = run_strategy_module(mod.id, symbol="RELIANCE", as_of=str_as_of)
        assert res is not None
        assert res.strategy_id == mod.id

