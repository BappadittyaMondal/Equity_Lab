"""Phase 189 / Phase 214: Unit Test Suite for SEBI PIT Insider Trading & Preferential Warrant Intelligence Engine."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.strategies.insider_trading_radar import (
    SEBIInsiderTradingRadar,
    PreferentialWarrantRadar,
    analyze_insider_and_warrant_intelligence,
)


@pytest.fixture
def client():
    return TestClient(app)


def test_pit_filter_esop_and_noise():
    raw_txs = [
        {
            "person_name": "Ramesh Gupta",
            "category": "EMPLOYEE",
            "mode": "ESOP_ALLOTMENT",
            "type": "ACQUISITION",
            "quantity": 10000,
            "value_inr": 1500000.0,
        },
        {
            "person_name": "Suresh Promoter",
            "category": "PROMOTER_GROUP",
            "mode": "INTER_SE_TRANSFER",
            "type": "TRANSFER",
            "quantity": 500000,
            "value_inr": 75000000.0,
        },
        {
            "person_name": "Anita Director",
            "category": "PROMOTER_DIRECTOR",
            "mode": "OPEN_MARKET",
            "type": "BUY",
            "quantity": 25000,
            "value_inr": 5000000.0,
        },
    ]

    res = SEBIInsiderTradingRadar.filter_and_aggregate_pit_transactions(raw_txs)
    assert res["noise_records_filtered_count"] == 2
    assert res["open_market_records_count"] == 1
    assert res["open_market_records"][0]["person"] == "Anita Director"
    assert res["open_market_records"][0]["mode"] == "OPEN_MARKET"


def test_pit_strong_promoter_accumulation():
    txs = [
        {
            "person_name": "Managing Director",
            "category": "PROMOTER_DIRECTOR",
            "mode": "OPEN_MARKET",
            "type": "BUY",
            "quantity": 100000,
            "value_inr": 25000000.0,  # 2.5 Cr
        }
    ]
    res = SEBIInsiderTradingRadar.filter_and_aggregate_pit_transactions(txs)
    assert res["signal"] == "STRONG_INSIDER_ACCUMULATION"
    assert res["conviction"] == "HIGH"
    assert res["net_promoter_flow_cr"] == 2.50
    assert res["promoter_gross_buy_cr"] == 2.50
    assert res["promoter_gross_sell_cr"] == 0.0


def test_pit_token_optical_buy():
    txs = [
        {
            "person_name": "Promoter Cousin",
            "category": "PROMOTER_GROUP",
            "mode": "OPEN_MARKET",
            "type": "BUY",
            "quantity": 2000,
            "value_inr": 1500000.0,  # 15 Lakhs (< 25 Lakhs threshold)
        }
    ]
    res = SEBIInsiderTradingRadar.filter_and_aggregate_pit_transactions(txs)
    assert res["signal"] == "TOKEN_OPTICAL_BUY"
    assert res["conviction"] == "LOW"
    assert "optical sentiment management" in res["thesis"]


def test_pit_heavy_insider_distribution():
    txs = [
        {
            "person_name": "Promoter Trustee",
            "category": "PROMOTER",
            "mode": "OPEN_MARKET",
            "type": "SELL",
            "quantity": 200000,
            "value_inr": 35000000.0,  # 3.5 Cr
        }
    ]
    res = SEBIInsiderTradingRadar.filter_and_aggregate_pit_transactions(txs)
    assert res["signal"] == "HEAVY_INSIDER_DISTRIBUTION"
    assert res["conviction"] == "HIGH_RISK"
    assert res["promoter_gross_sell_cr"] == 3.50


def test_warrant_deep_in_the_money():
    warrants = [
        {
            "allottee_name": "Promoter Growth Trust",
            "quantity": 1000000,
            "issue_price": 200.0,
            "conversion_period_months": 18,
        }
    ]
    res = PreferentialWarrantRadar.evaluate_warrants(warrants=warrants, current_market_price=300.0)
    assert res["overall_verdict"] == "ACCRETIVE_CAPITAL_INFUSION_HIGH"
    eval_item = res["warrant_evaluations"][0]
    assert eval_item["conversion_status"] == "DEEP_IN_THE_MONEY"
    assert eval_item["moneyness_pct"] == 50.0
    assert eval_item["conversion_probability"] == "HIGH"


def test_warrant_out_of_the_money_lapse_risk():
    warrants = [
        {
            "allottee_name": "Preferential Investor",
            "quantity": 500000,
            "issue_price": 250.0,
            "conversion_period_months": 18,
        }
    ]
    res = PreferentialWarrantRadar.evaluate_warrants(warrants=warrants, current_market_price=180.0)
    assert res["overall_verdict"] == "SPECULATIVE_WARRANT_LAPSE_RISK"
    eval_item = res["warrant_evaluations"][0]
    assert eval_item["conversion_status"] == "OUT_OF_THE_MONEY_LAPSE_RISK"
    assert eval_item["moneyness_pct"] == -28.0
    assert eval_item["conversion_probability"] == "LOW_LAPSE_HAZARD"


def test_warrant_superstar_allottee():
    warrants = [
        {
            "allottee_name": "Mukul Agrawal",
            "quantity": 800000,
            "issue_price": 150.0,
        }
    ]
    res = PreferentialWarrantRadar.evaluate_warrants(warrants=warrants, current_market_price=220.0)
    assert len(res["superstar_allottees_found"]) == 1
    assert "Mukul Agrawal" in res["superstar_allottees_found"][0]
    eval_item = res["warrant_evaluations"][0]
    assert eval_item["is_superstar_allottee"] is True


def test_unified_insider_and_warrant_intelligence():
    pit_txs = [
        {
            "person_name": "Executive Director",
            "category": "DIRECTOR",
            "mode": "OPEN_MARKET",
            "type": "BUY",
            "quantity": 50000,
            "value_inr": 15000000.0,
        }
    ]
    warrants = [
        {
            "allottee_name": "Ashish Kacholia",
            "quantity": 400000,
            "issue_price": 250.0,
        }
    ]
    summary = analyze_insider_and_warrant_intelligence(
        symbol="GROWTH_CO",
        pit_transactions=pit_txs,
        warrants=warrants,
        current_market_price=340.0,
    )
    assert summary["symbol"] == "GROWTH_CO"
    assert len(summary["primary_catalysts"]) >= 2
    assert any("SEBI PIT Insider Accumulation" in c for c in summary["primary_catalysts"])
    assert any("Ashish Kacholia" in c for c in summary["primary_catalysts"])
    assert "meta" in summary
    assert "executed_at" in summary


def test_api_insider_warrant_radar(client):
    payload = {
        "symbol": "TECH_CORP",
        "pit_transactions": [
            {
                "person_name": "Founder Promoter",
                "category": "PROMOTER",
                "mode": "OPEN_MARKET",
                "type": "BUY",
                "quantity": 60000,
                "value_inr": 18000000.0,
            }
        ],
        "warrants": [
            {
                "allottee_name": "Vijay Kedia",
                "quantity": 300000,
                "issue_price": 250.0,
            }
        ],
        "current_market_price": 350.0,
    }
    response = client.post("/api/v1/research/ai-committee/insider-warrant-radar", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["symbol"] == "TECH_CORP"
    assert data["pit_insider_analysis"]["signal"] == "STRONG_INSIDER_ACCUMULATION"
    assert "Vijay Kedia" in str(data["warrant_intelligence"]["superstar_allottees_found"])
