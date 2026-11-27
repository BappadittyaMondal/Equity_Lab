# -*- coding: utf-8 -*-
"""Phase 216 Tests: Smart-Money Registry Unification, Collision Fixes, Grayzone FPI Shield & Cohort-Isolated Extended Council."""

import os
from fastapi.testclient import TestClient

from app.main import app
from app.services.ai_committee.investment_committee import VirtualInvestmentCommittee
from app.services.strategies.shareholding_pattern import (
    SUPERSTAR_PORTFOLIO_REGISTRY,
    SUPERSTAR_REGISTRY_VERIFIED_QUARTER,
    classify_smart_money_entity,
    get_superstar_portfolio_symbols,
    match_smart_money_entity,
)


def test_collision_free_kedia_damani_and_motilal_matching():
    """Verify middle names match Vijay Kedia without colliding with Sushil Kedia, Damanis, or Motilal MF."""
    assert match_smart_money_entity("VIJAY KISHANCHAND KEDIA") == "VIJAY_KEDIA"
    assert match_smart_money_entity("Vijay Kedia") == "VIJAY_KEDIA"
    assert match_smart_money_entity("Kedia Securities Private Limited") == "VIJAY_KEDIA"
    assert match_smart_money_entity("Sushil Kedia") is None

    # Motilal Oswal Mutual Fund must NOT be misclassified as individual Raamdeo Agrawal
    assert match_smart_money_entity("Motilal Oswal Midcap Fund") == "MOTILAL_OSWAL_MUTUAL_FUND"
    assert match_smart_money_entity("Raamdeo Agrawal") == "RAAMDEO_AGRAWAL"

    # Ramesh Damani vs Radhakishan Damani separation
    assert match_smart_money_entity("Ramesh Damani") == "RAMESH_DAMANI"
    assert classify_smart_money_entity("Ramesh Damani")["canonical_name"] == "RAMESH_DAMANI"
    assert match_smart_money_entity("Radhakishan Damani") == "RADHAKISHAN_DAMANI"
    assert match_smart_money_entity("Bright Star Investments") == "RADHAKISHAN_DAMANI"


def test_short_corporate_alias_safety():
    """Ensure short strings like MAS, KIA, or public do not trigger false institutional FII/DII matches."""
    assert classify_smart_money_entity("MAS Financial Services Ltd")["matched"] is False
    assert classify_smart_money_entity("Kia Motors India")["matched"] is False
    assert classify_smart_money_entity("Public Shareholding Trust")["matched"] is False
    assert match_smart_money_entity("MAS Financial Services Ltd") is None


def test_unified_matching_hidden_aliases_and_new_whales():
    """Verify match_smart_money_entity unifies TRI_TIER whales and hidden family-office filing aliases."""
    assert match_smart_money_entity("Prazim Trading and Investment Co") == "AZIM_PREMJI_FAMILY_OFFICE"
    assert match_smart_money_entity("Jwalamukhi Investment Holdings") == "WESTBRIDGE_CAPITAL"
    assert match_smart_money_entity("Aranda Investments Pte Ltd") == "TEMASEK_HOLDINGS"
    assert match_smart_money_entity("FIH Mauritius Investments Ltd") == "FAIRFAX_INDIA_PREM_WATSA"
    assert match_smart_money_entity("Quant Small Cap Fund") == "QUANT_MUTUAL_FUND"
    assert match_smart_money_entity("WhiteOak Capital Flexi Cap Fund") == "WHITEOAK_CAPITAL"
    assert match_smart_money_entity("Nalanda India Equity Fund") == "PULAK_PRASAD_NALANDA"
    assert match_smart_money_entity("GQG Partners Emerging Markets") == "RAJIV_JAIN_GQG"
    assert match_smart_money_entity("Ajay Upadhyaya") == "AJAY_UPADHYAYA"
    assert match_smart_money_entity("Vikas Khemani") == "VIKAS_KHEMANI"
    assert match_smart_money_entity("Akash Bhanshali") == "AKASH_BHANSHALI"
    assert match_smart_money_entity("Madhusudan Kela") == "MADHUSUDAN_KELA"


def test_grayzone_operator_fpi_caution_quarantine():
    """Operator-linked FPIs must emit GRAYZONE_FPI_CAUTION and NEVER trigger bullish smart money."""
    res = classify_smart_money_entity("Elara India Opportunities Fund Ltd")
    assert res["matched"] is True
    assert res["tier"] == "GRAYZONE_FPI_CAUTION"
    assert res["is_caution_fpi"] is True
    assert match_smart_money_entity("Elara India Opportunities Fund Ltd") is None
    assert match_smart_money_entity("Albula Investment Fund") is None


def test_superstar_portfolio_ghost_exits_pruned():
    """Verify confirmed Q2 FY27 ghost exits are removed while active holdings remain intact."""
    assert SUPERSTAR_REGISTRY_VERIFIED_QUARTER == "Q2_FY27"
    kedia = get_superstar_portfolio_symbols("Vijay Kedia")
    assert "REPRO" not in kedia
    assert "IWARE" in kedia and "PATELENG" in kedia

    kacholia = get_superstar_portfolio_symbols("Ashish Kacholia")
    assert "E2E" not in kacholia
    assert "SJS" not in kacholia
    assert "REPRO" not in kacholia
    assert "ARDEE" in kacholia and "SAFARI" in kacholia

    assert "AKASH_BHANSHALI" in SUPERSTAR_PORTFOLIO_REGISTRY
    assert "MADHUSUDAN_KELA" in SUPERSTAR_PORTFOLIO_REGISTRY


def test_extended_committee_preserves_default_10_and_cohort_isolation():
    """Default council stays 10 members; extended cohort runs 18 vectors without killing micro-caps."""
    os.environ["OFFLINE_TEST_MODE"] = "true"
    default_res = VirtualInvestmentCommittee.evaluate_master_investor_council("SHILCHAR")
    assert len(default_res["member_opinions"]) == 10

    # Micro-cap (<5,000 Cr) with great fundamentals but <5,000 Cr market cap
    micro_data = {
        "symbol": "TESTMICRO",
        "market_cap": 850.0,
        "promoter_holding": 64.0,
        "pledged_pct": 0.0,
        "debt_to_equity": 0.08,
        "roce_latest": 28.0,
        "roce_3yr": 25.0,
        "roe_latest": 24.0,
        "incremental_roic": 29.0,
        "asset_turnover": 1.9,
        "sales_growth_3yr": 26.0,
        "pat_growth_3yr": 30.0,
        "pat_growth_latest": 34.0,
        "cfo_last_year": 95.0,
        "net_profit_last_year": 75.0,
        "capex_last_year": 18.0,
        "fcf_last_year": 77.0,
        "volume_z_score": 2.4,
        "delivery_turnover_5d": 2.9,
        "current_price": 460.0,
        "high_52w": 480.0,
        "pe_ratio": 19.0,
        "pb_ratio": 3.2,
        "current_assets": 220.0,
        "current_liabilities": 100.0,
        "current_ratio": 2.2,
        "interest_coverage": 15.0,
        "has_moat": True,
    }
    ext_res = VirtualInvestmentCommittee.evaluate_master_investor_council(
        "TESTMICRO",
        stock_data=micro_data,
        include_extended_cohort=True,
    )
    assert len(ext_res["member_opinions"]) == 18
    assert ext_res["council_decision"] in {
        "GRAND_COUNCIL_UNANIMOUS_MULTIBAGGER",
        "HIGH_CONVICTION_SUPERSTAR_CONSENSUS",
    }

    # Prashant Jain role clarifies 3P Investment Managers while keeping compatibility key
    pj = [m for m in ext_res["member_opinions"] if m["agent_name"] == "Prashant Jain Lens"][0]
    assert "3P Investment Managers" in pj["role"]


def test_master_council_api_extended_cohort():
    """Verify REST endpoint supports opt-in extended institutional cohort cleanly."""
    client = TestClient(app)
    resp = client.post(
        "/api/v1/research/ai-committee/master-council-review",
        json={
            "symbol": "TCS",
            "requested_members": ["QUANT_MF", "MOTILAL_MF", "PULAK_PRASAD", "RAJEEV_THAKKAR"],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["active_members_count"] == 4
