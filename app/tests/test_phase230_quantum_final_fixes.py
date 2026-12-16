"""Regression tests for Phase 230 final DNA/RNA repairs and cross-engine harmonization."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from app.services.research_data import ResearchDataStore
from app.services.data_ingestion.smart_money_sync import SmartMoneySyncService
from app.services.strategies.shareholding_pattern import (
    evaluate_shareholding_pattern,
    reconstruct_superstar_transactions,
)
from app.services.research.intent_adaptive_engine import (
    QueryAdaptiveConstraintEngine,
    ARCHETYPE_WEIGHT_PROFILES,
)
from app.services.research.microcap_integrity_gate import evaluate_microcap_integrity_gate


def test_phase230_ownership_priority_ignores_yfinance_null_shadowing(tmp_path, monkeypatch):
    """Screener quarterly FII/DII rows must never be shadowed by newer yfinance None snapshots."""
    db_file = tmp_path / "p230_shp.sqlite3"
    store = ResearchDataStore(database_path=str(db_file))
    store.upsert_company({"symbol": "BAJAJHCARE.NS", "legal_name": "Bajaj Healthcare Ltd"})
    store.add_ownership_snapshot({
        "symbol": "BAJAJHCARE.NS",
        "period_end": "2026-06-30",
        "promoter_pct": 58.59,
        "fii_pct": 2.19,
        "dii_pct": 1.92,
        "public_pct": 37.30,
        "published_at": "2026-06-30T23:59:59+00:00",
        "source_name": "SCREENER_QUARTERLY_SHP",
        "source_url": "https://www.screener.in/company/BAJAJHCARE/",
        "confidence": 0.94,
    })
    store.add_ownership_snapshot({
        "symbol": "BAJAJHCARE.NS",
        "period_end": "2026-09-30",
        "promoter_pct": 58.58,
        "fii_pct": 2.09,
        "dii_pct": 1.96,
        "public_pct": 37.36,
        "published_at": "2026-09-30T23:59:59+00:00",
        "source_name": "SCREENER_QUARTERLY_SHP",
        "source_url": "https://www.screener.in/company/BAJAJHCARE/",
        "confidence": 0.94,
    })
    # Synthetic newer yfinance row with fii_pct=None, dii_pct=None
    store.add_ownership_snapshot({
        "symbol": "BAJAJHCARE.NS",
        "period_end": "2026-12-16",
        "promoter_pct": 60.86,
        "fii_pct": None,
        "dii_pct": None,
        "public_pct": 37.23,
        "published_at": "2026-12-16T08:00:00+00:00",
        "source_name": "yfinance",
        "source_url": "https://finance.yahoo.com/quote/BAJAJHCARE.NS/holders/",
        "confidence": 0.88,
    })

    monkeypatch.setattr("app.services.research_data.ResearchDataStore", lambda: store)
    res = evaluate_shareholding_pattern("BAJAJHCARE")
    pi = res["pattern_intelligence"]
    assert pi["fii_holding_pct"] == 2.09
    assert pi["dii_mf_holding_pct"] == 1.96
    assert pi["fii_qoq_change"] == -0.10
    assert pi["dii_qoq_change"] == 0.04


def test_phase230_partial_caller_dict_merges_sqlite_holdings_safely(tmp_path, monkeypatch):
    """Partial caller dicts (DeadliestCombo fundamentals) still hydrate DB smart money, while explicit [] stays respected."""
    db_file = tmp_path / "p230_merge.sqlite3"
    store = ResearchDataStore(database_path=str(db_file))
    store.upsert_company({"symbol": "TESTSM.NS", "legal_name": "Test Smart Money Ltd"})
    store.upsert_smart_money_holding({
        "symbol": "TESTSM.NS",
        "quarter_end": "2026-09-30",
        "holder_name": "HDFC MUTUAL FUND - FLEXI CAP FUND",
        "canonical_name": "HDFC_MUTUAL_FUND",
        "tier": "DOMESTIC_DII",
        "holding_pct": 2.40,
        "shares_count": 100000,
    })
    store.add_bulk_deal({
        "symbol": "TESTSM.NS",
        "deal_date": "2026-12-15",
        "deal_type": "BULK",
        "client_name": "VIJAY KISHANLAL KEDIA",
        "transaction_type": "BUY",
        "quantity": 500000,
        "trade_price": 400.0,
        "value_cr": 20.0,
        "is_smart_money": True,
        "smart_money_entity": "VIJAY_KEDIA",
        "published_at": "2026-12-15T18:30:00+00:00",
        "source_name": "NSE_BULK_DEALS",
    })

    monkeypatch.setattr("app.services.research_data.ResearchDataStore", lambda: store)
    # 1. Partial dict without holder keys merges SQLite smart money & bulk deals
    merged = evaluate_shareholding_pattern("TESTSM", shareholding_data={"fii_holding": 5.0, "dii_holding": 4.0})
    assert "HDFC_MUTUAL_FUND" in merged["smart_money_clustering"]["tracked_entities"]
    assert merged["daily_bulk_deals"]["tracked_smart_money_count"] == 1

    # 2. Explicit empty tracked_holders=[] from unit tests is never overwritten
    explicit = evaluate_shareholding_pattern(
        "TESTSM",
        shareholding_data={"fii_holding_pct": 5.0, "dii_mf_holding_pct": 4.0, "tracked_holders": [], "historical_holders": []},
    )
    assert explicit["smart_money_clustering"]["tracked_entities"] == []


def test_phase230_reconstruct_snapshot_price_fallback_and_action_sort(tmp_path, monkeypatch):
    """reconstruct_superstar_transactions uses market_daily_snapshots fallback for cmp_vs_exec_pct and puts actions first."""
    db_file = tmp_path / "p230_recon.sqlite3"
    store = ResearchDataStore(database_path=str(db_file))
    store.upsert_company({"symbol": "BTEST.NS", "legal_name": "Beta Test Ltd"})
    store.add_market_daily_snapshot({
        "symbol": "BTEST.NS",
        "trading_date": "2026-12-15",
        "open_price": 440.0,
        "high_price": 455.0,
        "low_price": 438.0,
        "close_price": 450.0,
        "volume": 200000,
        "published_at": "2026-12-15T10:30:00+00:00",
        "source_name": "yfinance",
        "source_url": "https://finance.yahoo.com",
    })
    store.upsert_smart_money_holding({
        "symbol": "BTEST.NS",
        "quarter_end": "2026-09-30",
        "holder_name": "AARAV RETAIL SHAREHOLDER",
        "canonical_name": None,
        "tier": "RETAIL_OTHER",
        "holding_pct": 3.5,
        "shares_count": 100000,
    })
    store.upsert_smart_money_holding({
        "symbol": "BTEST.NS",
        "quarter_end": "2026-06-30",
        "holder_name": "AARAV RETAIL SHAREHOLDER",
        "canonical_name": None,
        "tier": "RETAIL_OTHER",
        "holding_pct": 3.5,
        "shares_count": 100000,
    })
    store.add_bulk_deal({
        "symbol": "BTEST.NS",
        "deal_date": "2026-12-15",
        "deal_type": "BULK",
        "client_name": "VIJAY KISHANLAL KEDIA",
        "transaction_type": "BUY",
        "quantity": 100000,
        "trade_price": 400.0,
        "value_cr": 4.0,
        "is_smart_money": True,
        "smart_money_entity": "VIJAY_KEDIA",
        "published_at": "2026-12-15T18:30:00+00:00",
        "source_name": "NSE_BULK_DEALS",
    })

    monkeypatch.setattr("app.services.research_data.ResearchDataStore", lambda: store)
    with patch("app.services.data_ingestion.screener_connector.ScreenerCloudConnector.get_company_fundamentals", return_value=None):
        rec = reconstruct_superstar_transactions("BTEST")
    events = rec["events"]
    assert len(events) == 2
    assert events[0]["canonical_name"] == "VIJAY_KEDIA"
    assert events[0]["action"] == "FRESH_ENTRY"
    assert events[0]["cmp_vs_exec_pct"] == 12.5


def test_phase230_screener_fundamentals_and_xbrl_pledge_parser():
    """Verify Screener HTML ratio/CF parser and SEBI XBRL boolean pledge declaration parser."""
    html = """
    <ul id="top-ratios">
      <li><span class="name">Market Cap</span><span class="nowrap value">₹ 476 Cr.</span></li>
      <li><span class="name">Current Price</span><span class="nowrap value">₹ 201</span></li>
      <li><span class="name">High / Low</span><span class="nowrap value">₹ 354 / 195</span></li>
      <li><span class="name">ROCE</span><span class="nowrap value">132 %</span></li>
      <li><span class="name">ROE</span><span class="nowrap value">137 %</span></li>
    </ul>
    <section id="profit-loss"><table class="data-table">
      <tr><th></th><th>Mar 2025</th><th>Mar 2026</th></tr>
      <tr><td class="text">Operating Profit</td><td>48</td><td>48</td></tr>
      <tr><td class="text">OPM %</td><td>35%</td><td>30%</td></tr>
      <tr><td class="text">Net Profit</td><td>34</td><td>34</td></tr>
    </table></section>
    <section id="cash-flow"><table class="data-table">
      <tr><th></th><th>Mar 2024</th><th>Mar 2025</th><th>Mar 2026</th></tr>
      <tr><td class="text">Cash from Operating Activity +</td><td>33</td><td>34</td><td>31</td></tr>
    </table></section>
    <section id="balance-sheet"><table class="data-table">
      <tr><th></th><th>Mar 2026</th></tr>
      <tr><td class="text">Equity Capital</td><td>12</td></tr>
      <tr><td class="text">Reserves</td><td>26</td></tr>
      <tr><td class="text">Borrowings +</td><td>3</td></tr>
    </table></section>
    """
    parsed = SmartMoneySyncService.parse_screener_fundamentals_html(html, "KSOLVES")
    assert parsed["market_cap"] == 476.0
    assert parsed["current_price"] == 201.0
    assert parsed["roce_latest"] == 132.0
    assert parsed["cfo_last_year"] == 31.0
    assert parsed["cfo_3yr"] == 98.0
    assert round(parsed["debt_to_equity"], 3) == round(3.0 / 38.0, 3)

    xbrl = b"""<?xml version="1.0" encoding="UTF-8"?>
    <xbrl xmlns:in-capmkt="http://www.nseindia.com/xbrl">
      <in-capmkt:WhetherAnySharesHeldByPromotersAreEncumberedUnderPledged contextRef="MainI">false</in-capmkt:WhetherAnySharesHeldByPromotersAreEncumberedUnderPledged>
      <in-capmkt:WhetherAnySharesHeldByPromotersAreEncumberedUnderPledgedForPromoterAndPromoterGroup contextRef="MainI">false</in-capmkt:WhetherAnySharesHeldByPromotersAreEncumberedUnderPledgedForPromoterAndPromoterGroup>
    </xbrl>"""
    assert SmartMoneySyncService.parse_nse_shp_pledge_pct(xbrl) == 0.0

    # Microcap integrity gate still fails closed on unknown symbols without DB records
    unk = evaluate_microcap_integrity_gate("UNKNOWN_UNVERIFIED_MICRO")
    assert unk.pass_all_gates is False
    assert unk.status_code == "REJECTED_INSUFFICIENT_DATA"


def test_phase230_intent_plural_and_blended_compound_routing():
    """Compound queries blend orthogonal weights cleanly while single-intent & negated clauses stay untouched."""
    # Single intent invariant
    q_pure = "follow the money Vijay Kedia fresh entry"
    assert QueryAdaptiveConstraintEngine.detect_query_intent(q_pure) == "SMART_SUPERSTAR_INVESTOR"
    assert QueryAdaptiveConstraintEngine.get_blended_weight_profile(q_pure) == ARCHETYPE_WEIGHT_PROFILES["SMART_SUPERSTAR_INVESTOR"]

    # Negated clause zero leakage
    q_neg = "not a 3d swing trade, find long-term sip compounder"
    assert QueryAdaptiveConstraintEngine.detect_query_intent(q_neg) == "SIP_COMPOUNDER"
    assert QueryAdaptiveConstraintEngine.get_blended_weight_profile(q_neg) == ARCHETYPE_WEIGHT_PROFILES["SIP_COMPOUNDER"]

    # Plural 3 days + Smart Money compound blend
    q_sw_sm = "follow the money mutual fund fresh entry last 3 days swing"
    assert QueryAdaptiveConstraintEngine.detect_query_intent(q_sw_sm) == "SWING_3D"
    w_sw_sm = QueryAdaptiveConstraintEngine.get_blended_weight_profile(q_sw_sm)
    assert round(sum(w_sw_sm.values()), 4) == 1.0
    assert w_sw_sm["TECHNICAL"] >= 0.38
    assert w_sw_sm["GOVERNANCE"] >= 0.14

    # SIP + Tariff geopolitical + margin crash
    q_sip_mac = "SIP compounder for 10 years but Q2 margin crash and US tariff risk"
    w_sip_mac = QueryAdaptiveConstraintEngine.get_blended_weight_profile(q_sip_mac)
    assert round(sum(w_sip_mac.values()), 4) == 1.0
    assert w_sip_mac["MACRO"] >= 0.16
    assert w_sip_mac["FORENSIC"] >= 0.22
    assert w_sip_mac["FUNDAMENTAL"] >= 0.25
