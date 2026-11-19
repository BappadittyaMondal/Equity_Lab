"""Phase 188 / Phase 205: Comprehensive Unit Test Suite for Tri-Tier Smart Money Radar & Deal Reconstruction Engine."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.strategies.shareholding_pattern import (
    TRI_TIER_SMART_MONEY_REGISTRY,
    classify_smart_money_entity,
    reconstruct_superstar_transactions,
    attribute_smart_money_action,
    query_superstar_radar,
)
from app.services.ai_committee.investment_committee import VirtualInvestmentCommittee


@pytest.fixture
def client():
    return TestClient(app)


# 1. Classification Tests
def test_classify_individual_superstars():
    test_cases = [
        ("Ashish Kacholia", "ASHISH_KACHOLIA", "INDIVIDUAL"),
        ("Radhakishan Damani", "RADHAKISHAN_DAMANI", "INDIVIDUAL"),
        ("Raamdeo Agrawal", "RAAMDEO_AGRAWAL", "INDIVIDUAL"),
        ("Mukul Agrawal", "MUKUL_AGRAWAL", "INDIVIDUAL"),
        ("Vijay Kedia", "VIJAY_KEDIA", "INDIVIDUAL"),
        ("Akash Bhanshali", "AKASH_BHANSHALI", "INDIVIDUAL"),
        ("Madhusudan Kela", "MADHUSUDAN_KELA", "INDIVIDUAL"),
        ("Nemish Shah", "NEMISH_SHAH", "INDIVIDUAL"),
        ("Sunil Singhania", "SUNIL_SINGHANIA", "INDIVIDUAL"),
        ("Dolly Khanna", "DOLLY_KHANNA", "INDIVIDUAL"),
        ("Porinju Veliyath", "PORINJU_VELIYATH", "INDIVIDUAL"),
    ]
    for raw_name, expected_canonical, expected_tier in test_cases:
        res = classify_smart_money_entity(raw_name)
        assert res["matched"] is True, f"Failed for {raw_name}"
        assert res["canonical_name"] == expected_canonical, f"Canonical mismatch for {raw_name}: {res['canonical_name']} vs {expected_canonical}"
        assert res["tier"] == expected_tier, f"Tier mismatch for {raw_name}: {res['tier']} vs {expected_tier}"
        assert res["confidence"] >= 0.85


def test_classify_domestic_diis():
    dii_cases = [
        ("SBI Mutual Fund - Small Cap", "SBI_MUTUAL_FUND", "DOMESTIC_DII"),
        ("HDFC Large and Midcap Fund", "HDFC_MUTUAL_FUND", "DOMESTIC_DII"),
        ("Nippon India Small Cap Fund", "NIPPON_INDIA_MUTUAL_FUND", "DOMESTIC_DII"),
        ("Parag Parikh Flexi Cap Fund", "PARAG_PARIKH_PPFAS", "DOMESTIC_DII"),
        ("Life Insurance Corporation of India (LIC)", "LIFE_INSURANCE_CORP_LIC", "DOMESTIC_DII"),
        ("Quant Active Fund", "QUANT_MUTUAL_FUND", "DOMESTIC_DII"),
    ]
    for raw_name, expected_canonical, expected_tier in dii_cases:
        res = classify_smart_money_entity(raw_name)
        assert res["matched"] is True, f"Failed for {raw_name}"
        assert res["canonical_name"] == expected_canonical, f"Expected {expected_canonical}, got {res['canonical_name']}"
        assert res["tier"] == expected_tier


def test_classify_foreign_fiis():
    fii_cases = [
        ("Government Pension Fund Global", "NORGES_BANK_GPFG", "FOREIGN_FII"),
        ("GIC Private Limited", "GOVERNMENT_OF_SINGAPORE_GIC", "FOREIGN_FII"),
        ("Abu Dhabi Investment Authority", "ABU_DHABI_INV_AUTHORITY_ADIA", "FOREIGN_FII"),
        ("Vanguard Emerging Markets Stock Index", "VANGUARD_GROUP", "FOREIGN_FII"),
        ("BlackRock Global Allocation Fund", "BLACKROCK", "FOREIGN_FII"),
        ("Morgan Stanley Asia (Singapore) Pte", "MORGAN_STANLEY", "FOREIGN_FII"),
    ]
    for raw_name, expected_canonical, expected_tier in fii_cases:
        res = classify_smart_money_entity(raw_name)
        assert res["matched"] is True, f"Failed for {raw_name}"
        assert res["canonical_name"] == expected_canonical, f"Expected {expected_canonical}, got {res['canonical_name']}"
        assert res["tier"] == expected_tier


def test_classify_unmatched_retail():
    unmatched_cases = [
        "Ramesh Kumar Sharma",
        "ABC Trading Private Limited",
        "Random High Networth Investor",
    ]
    for name in unmatched_cases:
        res = classify_smart_money_entity(name)
        assert res["matched"] is False
        assert res["canonical_name"] is None
        assert res["tier"] == "RETAIL_OTHER"
        assert res["confidence"] == 0.0


# 2. Transaction Reconstruction Tests
def test_reconstruct_fresh_entry():
    current_holders = [
        {"holder_name": "Ashish Kacholia", "holding_pct": 2.15, "shares_held": 450000}
    ]
    historical_holders = []
    
    recon = reconstruct_superstar_transactions(
        symbol="TECHNO_FAB",
        current_holders=current_holders,
        historical_holders=historical_holders,
    )
    events = recon["events"]
    assert len(events) == 1
    deal = events[0]
    assert deal["action"] == "FRESH_ENTRY"
    assert deal["investor_name"] == "Ashish Kacholia"
    assert deal["tier"] == "INDIVIDUAL"
    assert deal["delta_pct"] == 2.15
    assert deal["delta_shares"] == 450000
    assert recon["has_recent_fresh_entry"] is True


def test_reconstruct_stake_increase_and_trim():
    historical = [
        {"holder_name": "Raamdeo Agrawal", "holding_pct": 1.50, "shares_held": 150000},
        {"holder_name": "Mukul Agrawal", "holding_pct": 3.00, "shares_held": 300000},
    ]
    current = [
        {"holder_name": "Raamdeo Agrawal", "holding_pct": 2.25, "shares_held": 225000},  # increase
        {"holder_name": "Mukul Agrawal", "holding_pct": 2.10, "shares_held": 210000},    # trim
    ]
    recon = reconstruct_superstar_transactions(
        symbol="ALPHA_CAP",
        current_holders=current,
        historical_holders=historical,
    )
    events = recon["events"]
    assert len(events) == 2
    by_name = {d["investor_name"]: d for d in events}
    
    assert by_name["Raamdeo Agrawal"]["action"] == "STAKE_INCREASE"
    assert by_name["Raamdeo Agrawal"]["delta_pct"] == 0.75
    assert by_name["Raamdeo Agrawal"]["delta_shares"] == 75000

    assert by_name["Mukul Agrawal"]["action"] == "STAKE_TRIM"
    assert by_name["Mukul Agrawal"]["delta_pct"] == -0.90
    assert by_name["Mukul Agrawal"]["delta_shares"] == -90000


def test_reconstruct_phantom_exit_jyoti_structures():
    """Verify exact handling of Ashish Kacholia's exit in Jyoti Structures."""
    historical = [
        {"holder_name": "Ashish Kacholia", "holding_pct": 1.43, "shares_held": 12500000}
    ]
    current = []  # Disappeared from >1% threshold
    
    recon = reconstruct_superstar_transactions(
        symbol="JYOTISTRUC",
        current_holders=current,
        historical_holders=historical,
    )
    events = recon["events"]
    assert len(events) == 1
    deal = events[0]
    assert deal["action"] == "EXIT_OR_SUB_1_PCT"
    assert deal["investor_name"] == "Ashish Kacholia"
    assert deal["tier"] == "INDIVIDUAL"
    assert deal["delta_pct"] == -1.43
    assert deal["sub_1_pct_exit"] is True
    assert deal["is_phantom_exit_risk"] is True
    assert "below mandatory 1%" in deal["disclosure_note"]


def test_reconstruct_bulk_deal_enrichment():
    historical = []
    current = [
        {"holder_name": "Vijay Kedia", "holding_pct": 1.65, "shares_held": 200000}
    ]
    bulk_deals = [
        {
            "client_name": "VIJAY KEDIA",
            "deal_type": "BUY",
            "quantity": 200000,
            "trade_price": 425.50,
            "deal_date": "2026-08-14",
        }
    ]
    recon = reconstruct_superstar_transactions(
        symbol="KEDIA_PICK",
        current_holders=current,
        historical_holders=historical,
        bulk_deals=bulk_deals,
    )
    events = recon["events"]
    assert len(events) == 1
    deal = events[0]
    assert deal["action"] == "FRESH_ENTRY"
    assert deal["trade_price_inr"] == 425.50
    assert deal["deal_date"] == "2026-08-14"
    assert deal["trade_value_cr"] == pytest.approx(8.51, rel=1e-2)


# 3. Attribution & Forensic Reasoning Tests
def test_attribute_smart_money_entry():
    stock_data = {
        "sales_growth_3y": 32.0,
        "pat_growth_latest": 45.0,
        "operating_margin": 22.0,
        "operating_margin_prev_yr": 18.0,
        "debt_to_equity": 0.08,
        "cwip": 50.0,
        "capital_employed": 200.0,
        "pe": 18.0,
    }
    attribution = attribute_smart_money_action(
        symbol="SOLAR_ENG",
        investor_name="Ashish Kacholia",
        action="FRESH_ENTRY",
        stock_data=stock_data,
    )
    assert attribution["conviction_level"] == "HIGH"
    assert len(attribution["drivers"]) >= 2
    assert any("Operating Leverage" in d for d in attribution["drivers"])
    assert any("Capacity Commercialization" in d for d in attribution["drivers"])


def test_attribute_smart_money_exit_valuation_bubble():
    stock_data = {
        "pe": 78.0,
        "operating_margin": 10.0,
        "operating_margin_prev_yr": 16.0,
        "runup_15d_pct": 30.0,
        "cfo_last_year": -15.0,
    }
    attribution = attribute_smart_money_action(
        symbol="BUBBLE_CORP",
        investor_name="Mukul Agrawal",
        action="EXIT_OR_SUB_1_PCT",
        stock_data=stock_data,
    )
    assert attribution["conviction_level"] == "HIGH"
    assert any("Valuation Euphoria" in d for d in attribution["drivers"])
    assert any("Margin Deterioration" in d for d in attribution["drivers"])


# 4. Universal Radar Query Filtering Tests
def test_query_superstar_radar():
    sample_records = [
        {"entity_name": "Ashish Kacholia", "tier": "INDIVIDUAL", "action": "FRESH_ENTRY", "symbol": "TECHNO"},
        {"entity_name": "SBI Mutual Fund", "tier": "DOMESTIC_DII", "action": "STAKE_INCREASE", "symbol": "INFY"},
        {"entity_name": "Norges Bank GPFG", "tier": "FOREIGN_FII", "action": "FRESH_ENTRY", "symbol": "TCS"},
        {"entity_name": "Vijay Kedia", "tier": "INDIVIDUAL", "action": "EXIT_OR_SUB_1_PCT", "symbol": "OLDCO"},
    ]
    # Filter by tier INDIVIDUAL
    res_ind = query_superstar_radar(tier="INDIVIDUAL", sample_records=sample_records)
    assert res_ind["matched_count"] == 2
    assert len(res_ind["records"]) == 2
    assert all(r["tier"] == "INDIVIDUAL" for r in res_ind["records"])

    # Filter by action FRESH_ENTRY
    res_entry = query_superstar_radar(action="FRESH_ENTRY", sample_records=sample_records)
    assert res_entry["matched_count"] == 2
    assert all(r["action"] == "FRESH_ENTRY" for r in res_entry["records"])

    # Filter by both
    res_ind_entry = query_superstar_radar(tier="INDIVIDUAL", action="FRESH_ENTRY", sample_records=sample_records)
    assert res_ind_entry["matched_count"] == 1
    assert res_ind_entry["records"][0]["symbol"] == "TECHNO"


# 5. Investment Committee Fallback Parity Test
def test_investment_committee_fallback_parity(monkeypatch):
    """Verify evaluate_master_investor_council returns all schema keys cleanly on fallback."""
    monkeypatch.setenv("OFFLINE_TEST_MODE", "false")
    # Force ScreenerCloudConnector to return None to test the fallback branch
    from app.services.data_ingestion import screener_connector
    monkeypatch.setattr(screener_connector.ScreenerCloudConnector, "get_company_fundamentals", lambda sym: None)

    res = VirtualInvestmentCommittee.evaluate_master_investor_council(
        symbol="EMPTY_STOCK",
        stock_data=None,
    )
    expected_keys = [
        "symbol",
        "council_decision",
        "consensus_conviction_score",
        "active_members_count",
        "vote_summary",
        "member_opinions",
        "council_memo",
        "executed_at",
        "meta",
    ]
    for key in expected_keys:
        assert key in res, f"Missing key in master council response: {key}"
    assert res["active_members_count"] == 0
    assert res["vote_summary"] == {"approve": 0, "caution": 0, "reject": 0}
    assert res["council_decision"] == "ABSTAIN_DATA_INSUFFICIENT"


# 6. REST API Endpoints Verification Tests
def test_api_superstar_radar(client):
    payload = {
        "tier": "INDIVIDUAL",
        "action": "FRESH_ENTRY",
        "sample_records": [
            {"entity_name": "Ashish Kacholia", "tier": "INDIVIDUAL", "action": "FRESH_ENTRY", "symbol": "ABC"},
            {"entity_name": "HDFC Mutual Fund", "tier": "DOMESTIC_DII", "action": "FRESH_ENTRY", "symbol": "XYZ"},
        ]
    }
    response = client.post("/api/v1/research/ai-committee/superstar-radar", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["count"] == 1
    assert data["results"][0]["entity_name"] == "Ashish Kacholia"


def test_api_superstar_reconstruct(client):
    payload = {
        "symbol": "JYOTISTRUC",
        "current_holders": [],
        "historical_holders": [
            {"holder_name": "Ashish Kacholia", "holding_pct": 1.43, "shares_held": 12500000}
        ],
        "bulk_deals": [],
        "stock_data": {"pe": 55.0, "roce": 8.0}
    }
    response = client.post("/api/v1/research/ai-committee/superstar-reconstruct", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["symbol"] == "JYOTISTRUC"
    assert data["deals_count"] == 1
    reconstructed = data["reconstructed_deals"][0]
    assert reconstructed["action"] == "EXIT_OR_SUB_1_PCT"
    assert reconstructed["sub_1_pct_exit"] is True
    assert "attribution" in reconstructed
    assert "drivers" in reconstructed["attribution"]
