"""Phase 229 Regression Tests: Live Follow-the-Money Ingestion Sync,
Multi-Tranche & Bulk/XBRL Reconstruction, Anti-Trap Guards, and Cross-Engine Rebalancing.
"""

from datetime import date, datetime, timezone
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app
from app.services.data_ingestion.smart_money_sync import SmartMoneySyncService
from app.services.decision_brain.debate_engine import ENGINE_CATEGORIES
from app.services.research.intent_adaptive_engine import QueryAdaptiveConstraintEngine
from app.services.research_data import ResearchDataStore
from app.services.strategies.shareholding_pattern import (
    attribute_smart_money_action,
    classify_smart_money_entity,
    evaluate_shareholding_pattern,
    match_smart_money_entity,
    reconstruct_superstar_transactions,
)


def test_phase229_registry_hygiene_and_scheme_matching():
    # Token-safe Ashish Kacholia matches middle names while rejecting unrelated surname collisions
    assert match_smart_money_entity("ASHISH RAMESHCHANDRA KACHOLIA") == "ASHISH_KACHOLIA"
    assert match_smart_money_entity("Kacholia Ashish") == "ASHISH_KACHOLIA"
    assert match_smart_money_entity("Ramesh Kacholia") is None
    assert classify_smart_money_entity("Ramesh Kacholia")["matched"] is False

    # Newly harmonized / expanded whales, MFs & scheme names
    assert classify_smart_money_entity("Nikhil Kamath NKSquared")["canonical_name"] == "NIKHIL_KAMATH"
    assert classify_smart_money_entity("PGIM India Flexi Cap Fund")["canonical_name"] == "PGIM_INDIA_MF"
    assert classify_smart_money_entity("SAGEONE-FLAGSHIP GROWTH OE FUND")["canonical_name"] == "SAMIT_VARTAK_SAGEONE"
    assert classify_smart_money_entity("BUOYANT CAPITAL PRIVATE LIMITED")["canonical_name"] == "BUOYANT_CAPITAL"
    assert classify_smart_money_entity("HDFC Flexi Cap Fund")["canonical_name"] == "HDFC_MUTUAL_FUND"
    assert classify_smart_money_entity("Quant Flexi Cap Fund")["canonical_name"] == "QUANT_MUTUAL_FUND"


def test_phase229_multi_tranche_aggregation_vwap_split_and_bulk_entry(tmp_path: Path, monkeypatch):
    db_file = str(tmp_path / "phase229_sm.sqlite3")
    store = ResearchDataStore(database_path=db_file)
    monkeypatch.setattr("app.services.research_data.ResearchDataStore", lambda database_path=None: store)
    store.upsert_company({"symbol": "BAJAJHCARE.NS", "legal_name": "Bajaj Healthcare Ltd"})
    # Record 2:1 split after early deal date to test corporate-action price adjustment
    store.add_corporate_action({
        "symbol": "BAJAJHCARE.NS",
        "action_type": "split",
        "ratio_numerator": 2.0,
        "ratio_denominator": 1.0,
        "ex_date": "2026-12-01",
        "announced_at": "2026-11-25T00:00:00+00:00",
        "source_name": "TEST",
        "source_url": "https://www.nseindia.com/",
        "confidence": 1.0,
    })

    # 1. Two tranches of SBI MF in curr_holders must sum instead of overwriting
    # 2. Brand-new Vijay Kedia bulk buys absent from quarterly holders must still reconstruct as FRESH_ENTRY
    recon = reconstruct_superstar_transactions(
        symbol="BAJAJHCARE",
        current_holders=[
            {"holder_name": "SBI Mutual Fund", "holding_pct": 5.75, "shares_held": 575000},
            {"holder_name": "SBI Optimal Equity Fund", "holding_pct": 0.64, "shares_held": 64000},
        ],
        historical_holders=[],
        bulk_deals=[
            {"client_name": "VIJAY KISHANLAL KEDIA", "deal_date": "2026-11-10", "transaction_type": "BUY", "quantity": 100000, "trade_price": 800.0, "published_at": "2026-11-10T18:30:00Z"},
            {"client_name": "KEDIA SECURITIES PVT LTD", "deal_date": "2026-12-15", "transaction_type": "BUY", "quantity": 100000, "trade_price": 390.0, "published_at": "2026-12-15T18:30:00Z"},
        ],
        as_of="2026-12-16T00:00:00Z",
        current_price=410.0,
    )
    by_canon = {e["canonical_name"]: e for e in recon["events"]}
    assert by_canon["SBI_MUTUAL_FUND"]["current_holding_pct"] == 6.39
    assert by_canon["SBI_MUTUAL_FUND"]["tranches_count"] == 2

    vk = by_canon["VIJAY_KEDIA"]
    assert vk["action"] == "FRESH_ENTRY"
    assert vk["first_deal_date"] == "2026-11-10"
    assert vk["deal_date"] == "2026-12-15"
    assert vk["tranches_count"] == 2
    assert vk["trade_price_inr"] == 595.0  # (800*100k + 390*100k)/200k
    # Split-adjusted cost basis: Nov deal (800 / 2 = 400) & Dec deal (390 / 1 = 390) => 395.0
    assert vk["split_adjusted_price_inr"] == 395.0
    assert vk["cmp_vs_exec_pct"] == 3.8  # (410 - 395) / 395 * 100


def test_phase229_fresh_entry_anti_trap_guards():
    trap = attribute_smart_money_action(
        symbol="E2ERAIL",
        investor_name="Vijay Kedia",
        action="FRESH_ENTRY",
        stock_data={"cfo_last_year": -102.0, "net_fii_dii_qoq_pct": -4.12},
        cmp_vs_exec_pct=209.0,
    )
    assert trap["conviction_level"] == "LOW"
    assert trap["follow_status"] == "FORENSIC_GHOST_TRAP"
    assert any("NEGATIVE_CFO_ENTRY_TRAP" in f for f in trap["trap_flags"])
    assert any("OVEREXTENDED_COST_BASIS" in f for f in trap["trap_flags"])

    clean = attribute_smart_money_action(
        symbol="BAJAJHCARE",
        investor_name="Vijay Kedia",
        action="FRESH_ENTRY",
        stock_data={"cfo_last_year": 85.0, "pat_growth_latest": 35.0, "debt_to_equity": 0.15, "pe": 18.0},
        cmp_vs_exec_pct=2.5,
    )
    assert clean["conviction_level"] == "HIGH"
    assert clean["follow_status"] == "FRESH_VALUE_WINDOW"


def test_phase229_live_parsers_nullable_ownership_and_db_auto_hydration(tmp_path: Path):
    db_file = str(tmp_path / "phase229_sync.sqlite3")
    store = ResearchDataStore(database_path=db_file)
    svc = SmartMoneySyncService(store=store)
    store.upsert_company({"symbol": "TESTSM.NS", "legal_name": "Test Smart Co"})

    # Nullable fii_pct / dii_pct must succeed without IntegrityError
    snap = store.add_ownership_snapshot({
        "symbol": "TESTSM.NS",
        "period_end": date(2026, 9, 30),
        "promoter_pct": 60.0,
        "fii_pct": None,
        "dii_pct": None,
        "public_pct": 40.0,
        "published_at": datetime(2026, 10, 15, tzinfo=timezone.utc),
        "source_name": "YFINANCE_NULL_TEST",
        "source_url": "https://finance.yahoo.com/",
        "confidence": 0.7,
    })
    assert snap.fii_pct is None

    # Test NSE large deal parser + idempotent dedup
    deals = svc.parse_nse_large_deals_payload({
        "as_on_date": "15-Dec-2026",
        "BULK_DEALS_DATA": [
            {"symbol": "TESTSM", "name": "Test Smart Co", "clientName": "VIJAY KISHANLAL KEDIA", "buySell": "BUY", "qty": "100000", "watp": "400.0", "date": "15-Dec-2026"},
        ],
        "BLOCK_DEALS_DATA": [
            {"symbol": "TESTSM", "name": "Test Smart Co", "clientName": "SAGEONE-FLAGSHIP GROWTH OE FUND", "buySell": "BUY", "qty": "50000", "watp": "402.0", "date": "15-Dec-2026"},
        ],
    })
    assert len(deals) == 2
    assert all(d["is_smart_money"] for d in deals)
    r1 = store.add_bulk_deal(deals[0])
    r2 = store.add_bulk_deal(deals[0])
    assert not r1.get("deduplicated") and r2.get("deduplicated") is True

    # Test Screener HTML ownership parser
    sample_html = """
    <section id="shareholding"><table>
      <tr><th></th><th>Jun 2026</th><th>Sep 2026</th></tr>
      <tr><td>Promoters&nbsp;+</td><td>58.59%</td><td>58.58%</td></tr>
      <tr><td>FIIs&nbsp;+</td><td>2.00%</td><td>2.50%</td></tr>
      <tr><td>DIIs&nbsp;+</td><td>1.80%</td><td>2.20%</td></tr>
      <tr><td>Public&nbsp;+</td><td>37.61%</td><td>36.72%</td></tr>
    </table></section>
    """
    snaps = svc.parse_screener_shareholding_html(sample_html, "TESTSM")
    assert len(snaps) == 2
    assert snaps[-1]["period_end"] == "2026-09-30"
    assert snaps[-1]["fii_pct"] == 2.50

    # Test NSE XBRL XML parser (decimal ratio 0.0169 -> 1.69% & skips Promoter family rows)
    xml_sample = b"""<?xml version="1.0" encoding="UTF-8"?>
    <xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:in-bse-shp="http://www.bseindia.com/xbrl/shp/2025-10-31/in-bse-shp">
      <xbrli:context id="D_MF1">
        <xbrli:entity><xbrli:identifier scheme="http://www.bseindia.com">539872</xbrli:identifier></xbrli:entity>
        <xbrli:period><xbrli:startDate>2026-07-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period>
        <xbrli:scenario><xbrldi:typedMember dimension="in-bse-shp:DetailsOfSharesHeldByMutualFundsOrUTIAxis"><in-bse-shp:MutualFundsOrUTIDomain>MF_1</in-bse-shp:MutualFundsOrUTIDomain></xbrldi:typedMember></xbrli:scenario>
      </xbrli:context>
      <xbrli:context id="I_MF1">
        <xbrli:entity><xbrli:identifier scheme="http://www.bseindia.com">539872</xbrli:identifier></xbrli:entity>
        <xbrli:period><xbrli:instant>2026-09-30</xbrli:instant></xbrli:period>
        <xbrli:scenario><xbrldi:typedMember dimension="in-bse-shp:DetailsOfSharesHeldByMutualFundsOrUTIAxis"><in-bse-shp:MutualFundsOrUTIDomain>MF_1</in-bse-shp:MutualFundsOrUTIDomain></xbrldi:typedMember></xbrli:scenario>
      </xbrli:context>
      <xbrli:context id="D_PROM1">
        <xbrli:entity><xbrli:identifier scheme="http://www.bseindia.com">539872</xbrli:identifier></xbrli:entity>
        <xbrli:period><xbrli:startDate>2026-07-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period>
        <xbrli:scenario><xbrldi:typedMember dimension="in-bse-shp:DetailsOfSharesHeldByPromotersAxis"><in-bse-shp:PromoterDomain>PROM_1</in-bse-shp:PromoterDomain></xbrldi:typedMember></xbrli:scenario>
      </xbrli:context>
      <xbrli:context id="I_PROM1">
        <xbrli:entity><xbrli:identifier scheme="http://www.bseindia.com">539872</xbrli:identifier></xbrli:entity>
        <xbrli:period><xbrli:instant>2026-09-30</xbrli:instant></xbrli:period>
        <xbrli:scenario><xbrldi:typedMember dimension="in-bse-shp:DetailsOfSharesHeldByPromotersAxis"><in-bse-shp:PromoterDomain>PROM_1</in-bse-shp:PromoterDomain></xbrldi:typedMember></xbrli:scenario>
      </xbrli:context>
      <in-bse-shp:NameOfTheShareholder contextRef="D_MF1">HDFC MUTUAL FUND - HDFC PHARMA FUND</in-bse-shp:NameOfTheShareholder>
      <in-bse-shp:NumberOfFullyPaidUpEquityShares contextRef="I_MF1">568918</in-bse-shp:NumberOfFullyPaidUpEquityShares>
      <in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="I_MF1">0.0169</in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares>
      <in-bse-shp:NameOfTheShareholder contextRef="D_PROM1">RANDOM PROMOTER PERSON</in-bse-shp:NameOfTheShareholder>
      <in-bse-shp:NumberOfFullyPaidUpEquityShares contextRef="I_PROM1">1000000</in-bse-shp:NumberOfFullyPaidUpEquityShares>
      <in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="I_PROM1">0.3500</in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares>
    </xbrli:xbrl>
    """
    xbrl_rows = svc.parse_nse_shp_xbrl(xml_sample, "TESTSM", "2026-09-30")
    assert len(xbrl_rows) == 1
    assert xbrl_rows[0]["canonical_name"] == "HDFC_MUTUAL_FUND"
    assert xbrl_rows[0]["holding_pct"] == 1.69


def test_phase229_cross_engine_rebalancing_intent_and_live_db_api(tmp_path: Path, monkeypatch):
    assert ENGINE_CATEGORIES["E9"] == "GOVERNANCE"
    assert ENGINE_CATEGORIES["E10"] == "GOVERNANCE"
    assert QueryAdaptiveConstraintEngine.detect_query_intent("follow the money mutual fund fresh entry") == "SMART_SUPERSTAR_INVESTOR"
    assert QueryAdaptiveConstraintEngine.detect_query_intent("FII DII bulk deal entry with date and price") == "SMART_SUPERSTAR_INVESTOR"

    db_file = str(tmp_path / "phase229_api.sqlite3")
    store = ResearchDataStore(database_path=db_file)
    monkeypatch.setattr("app.services.research_data.ResearchDataStore", lambda database_path=None: store)
    store.upsert_company({"symbol": "BAJAJHCARE.NS", "legal_name": "Bajaj Healthcare Ltd"})
    store.add_bulk_deal({
        "symbol": "BAJAJHCARE.NS",
        "deal_date": "2026-12-15",
        "deal_type": "BULK",
        "client_name": "VIJAY KISHANLAL KEDIA",
        "transaction_type": "BUY",
        "quantity": 800000,
        "trade_price": 393.86,
        "published_at": "2026-12-15T18:30:00+00:00",
        "source_name": "NSE_BULK_DEALS",
    })
    store.add_bulk_deal({
        "symbol": "BAJAJHCARE.NS",
        "deal_date": "2026-12-15",
        "deal_type": "BULK",
        "client_name": "VIJAY KISHANLAL KEDIA",
        "transaction_type": "BUY",
        "quantity": 179318,
        "trade_price": 390.24,
        "published_at": "2026-12-15T18:30:00+00:00",
        "source_name": "NSE_BULK_DEALS",
    })

    client = TestClient(app)
    r_radar = client.post("/api/v1/research/ai-committee/superstar-radar", json={"tier": "INDIVIDUAL"})
    assert r_radar.status_code == 200
    assert r_radar.json()["source_mode"] == "LIVE_DB_STORE"
    assert r_radar.json()["count"] >= 1

    r_recon = client.post("/api/v1/research/ai-committee/superstar-reconstruct", json={"symbol": "BAJAJHCARE"})
    assert r_recon.status_code == 200
    body = r_recon.json()
    assert body["deals_count"] >= 1
    by_canon = {e["canonical_name"]: e for e in body["reconstructed_deals"]}
    assert by_canon["VIJAY_KEDIA"]["action"] == "FRESH_ENTRY"
    assert by_canon["VIJAY_KEDIA"]["deal_date"] == "2026-12-15"
    assert 390.0 < by_canon["VIJAY_KEDIA"]["trade_price_inr"] < 394.0
    assert by_canon["VIJAY_KEDIA"]["tranches_count"] == 2
    assert "attribution" in by_canon["VIJAY_KEDIA"]
