"""Unit and Integration Tests for Phase 215: Sovereign Geopolitical, Circuit-Risk Liquidity & Concall Earnings Triage.

Validates:
1. CircuitLiquiditySieve: Days-to-Liquidate (DTL) stress thresholds and Free Float Turnover Ratio (FFTR).
2. Daily Volume Spread Analysis (VSA): Lower-shadow absorption wicks on EOD daily bars without tick dependencies.
3. ConcallEarningsTriage: Isolates headline PAT misses from expanding core EBITDA and order inflows.
4. ExportGeopoliticalSieve: Strict domestic insulation (export <= 25%) and calibrated export tariff haircuts.
5. DynamicSIPThrottle: 5-tier valuation multiplier strictly confined to portfolio construction.
6. SpecialSituationsEngine: Legal decree asset claim valuation and Adjusted Enterprise Value.
7. REST API endpoint contract for /api/v1/research/ai-committee/phase215-sovereign-sieve.
"""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.microstructure.circuit_liquidity_sieve import CircuitLiquiditySieve
from app.services.forensic.concall_earnings_triage import ConcallEarningsTriage
from app.services.macro.export_geopolitical_sieve import ExportGeopoliticalSieve
from app.services.sip.dynamic_sip_throttle import DynamicSIPThrottle
from app.services.research.special_situations_engine import SpecialSituationsEngine


@pytest.fixture
def client():
    return TestClient(app)


def test_circuit_liquidity_sieve_stress_detection():
    """Verify CircuitLiquiditySieve flags illiquid micro-caps with DTL > 5 days and enforces 50% haircut."""
    # Illiquid micro-cap scenario: Position 100,000 shares in a stock with 50,000 ADTV
    # Stressed liquidation capacity = 10% of 50k = 5k/day -> DTL = 20 days!
    res = CircuitLiquiditySieve.evaluate_circuit_risk(
        symbol="TIGHTCAP",
        target_position_shares=100000.0,
        adtv_30d_shares=50000.0,
        free_float_shares=1000000.0,
        volume_30d_shares=1500000.0,
        market_cap_cr=800.0,
        promoter_holding_pct=72.0,
        institutional_holding_pct=0.5,
    )
    assert res["is_circuit_vulnerable"] is True
    assert res["status"] == "CIRCUIT_VULNERABLE"
    assert res["dtl_stress_days"] == 20.0
    assert res["recommended_sizing_multiplier"] == 0.50
    assert "LIQUIDITY_ASYMMETRY_WARNING" in res["warning"]

    # Liquid mega-cap scenario: Position 10,000 shares in a stock with 2,000,000 ADTV
    res_liquid = CircuitLiquiditySieve.evaluate_circuit_risk(
        symbol="POLYCAB",
        target_position_shares=10000.0,
        adtv_30d_shares=2000000.0,
        free_float_shares=50000000.0,
        volume_30d_shares=40000000.0,
        market_cap_cr=110000.0,
        promoter_holding_pct=61.0,
        institutional_holding_pct=26.0,
    )
    assert res_liquid["is_circuit_vulnerable"] is False
    assert res_liquid["status"] == "LIQUID_PASS"
    assert res_liquid["dtl_stress_days"] < 1.0
    assert res_liquid["recommended_sizing_multiplier"] == 1.0


def test_daily_vsa_absorption_detection():
    """Verify Daily VSA accurately detects stopping absorption wicks without intraday tick dependency."""
    # Bullish hammer/absorption: Open 100, High 102, Low 90, Close 101, Spread = 12
    # Lower wick = min(100, 101) - 90 = 10. Absorption ratio = 10/12 = 0.833 (83%)
    res_bull = CircuitLiquiditySieve.evaluate_daily_vsa_absorption(
        open_price=100.0,
        high_price=102.0,
        low_price=90.0,
        close_price=101.0,
        volume=300000.0,
        avg_volume_50d=150000.0,  # RVOL = 2.0x
    )
    assert res_bull["absorption_detected"] is True
    assert res_bull["vsa_signal"] == "BULLISH_STOPPING_ABSORPTION"
    assert res_bull["absorption_ratio"] > 0.80
    assert res_bull["rvol"] == 2.0

    # Bearish distribution wick: Open 100, High 115, Low 99, Close 100, Spread = 16
    # Upper wick = 115 - 100 = 15. Distribution ratio = 15/16 = 0.937
    res_bear = CircuitLiquiditySieve.evaluate_daily_vsa_absorption(
        open_price=100.0,
        high_price=115.0,
        low_price=99.0,
        close_price=100.0,
        volume=400000.0,
        avg_volume_50d=200000.0,
    )
    assert res_bear["distribution_detected"] is True
    assert res_bear["vsa_signal"] == "BEARISH_EXHAUSTION_DISTRIBUTION"


def test_concall_earnings_triage_panic_arbitrage():
    """Verify ConcallEarningsTriage distinguishes headline PAT noise from expanding operating health."""
    # Scenario: Cable company had headline PAT drop 18% due to copper mark-to-market,
    # but core EBITDA margins expanded 140 bps and order book grew 35% YoY
    res = ConcallEarningsTriage.audit_earnings_reaction(
        symbol="KEI",
        headline_pat_growth_yoy_pct=-18.0,
        ebitda_margin_bps_change=140.0,
        order_inflow_growth_yoy_pct=35.0,
        exceptional_items_detected=["Copper MTM inventory loss", "Higher deferred tax"],
        revenue_growth_yoy_pct=22.0,
    )
    assert res["classification"] == "EARNINGS_HEADLINE_PANIC_OPPORTUNITY"
    assert res["is_panic_overdone"] is True
    assert res["action"] == "ACCUMULATE_ON_POST_RESULT_SELLOFF"
    assert res["confidence_score"] == 88.0

    # Scenario: Genuine structural deterioration
    res_decay = ConcallEarningsTriage.audit_earnings_reaction(
        symbol="DECAYINGCO",
        headline_pat_growth_yoy_pct=-35.0,
        ebitda_margin_bps_change=-220.0,
        order_inflow_growth_yoy_pct=-10.0,
        exceptional_items_detected=[],
    )
    assert res_decay["classification"] == "STRUCTURAL_OPERATING_DECAY"
    assert res_decay["is_panic_overdone"] is False
    assert res_decay["action"] == "EXIT_OR_AVOID"


def test_export_geopolitical_sieve_domestic_quarantine():
    """Verify ExportGeopoliticalSieve 100% insulates domestic stocks while evaluating export players."""
    # Domestic power cable manufacturer with 5% exports (e.g. V-Marc, Universal Cables)
    res_domestic = ExportGeopoliticalSieve.audit_geopolitical_vulnerability(
        symbol="VMARC",
        export_revenue_pct=5.0,
        us_eu_revenue_share_pct=0.0,
        domestic_infra_tailwind=True,
    )
    assert res_domestic["status"] == "DOMESTIC_INSULATED"
    assert res_domestic["is_quarantined"] is True
    assert res_domestic["macro_valuation_haircut_pct"] == 0.0
    assert res_domestic["conviction_multiplier"] == 1.0

    # Export-reliant auto ancillary with 60% exports to US/EU without pass-through clauses
    res_export = ExportGeopoliticalSieve.audit_geopolitical_vulnerability(
        symbol="EXPORTCORP",
        export_revenue_pct=65.0,
        us_eu_revenue_share_pct=45.0,
        has_bilateral_pass_through_clauses=False,
        raw_material_china_import_pct=40.0,
    )
    assert res_export["status"] == "EXPORT_EVALUATED"
    assert res_export["is_quarantined"] is False
    assert res_export["macro_valuation_haircut_pct"] > 10.0
    assert res_export["conviction_multiplier"] < 0.90


def test_dynamic_sip_throttle_multipliers():
    """Verify DynamicSIPThrottle computes 5 counter-cyclical tiers strictly for portfolio allocation."""
    # Deep undervaluation (P/E < 15th percentile)
    res_cheap = DynamicSIPThrottle.calculate_deployment_multiplier(
        trailing_pe_percentile=10.0,
        base_monthly_sip_inr=50000.0,
    )
    assert res_cheap["valuation_tier"] == "EXTREME_UNDERVALUATION"
    assert res_cheap["multiplier"] == 2.5
    assert res_cheap["recommended_deployment_inr"] == 125000.0
    assert res_cheap["cash_park_pct"] == 0.0

    # Euphoric peak (P/E > 85th percentile)
    res_froth = DynamicSIPThrottle.calculate_deployment_multiplier(
        trailing_pe_percentile=92.0,
        base_monthly_sip_inr=50000.0,
    )
    assert res_froth["valuation_tier"] == "CYCLICAL_EUPHORIA_TOP"
    assert res_froth["multiplier"] == 0.5
    assert res_froth["recommended_deployment_inr"] == 25000.0
    assert res_froth["cash_park_pct"] == 50.0


def test_special_situations_claim_arbitrage():
    """Verify SpecialSituationsEngine accurately values non-operating legal claims."""
    # Case: Kiri Industries SICC award: Market cap ₹1,500 Cr, Gross claim ₹4,000 Cr, Singapore SICC
    res = SpecialSituationsEngine.evaluate_claim_arbitrage(
        symbol="KIRIINDUS",
        market_cap_cr=1500.0,
        debt_cr=100.0,
        cash_cr=50.0,
        gross_decree_claim_cr=4000.0,
        jurisdiction="SINGAPORE_SICC",
    )
    assert res["is_asymmetric_special_situation"] is True
    assert res["enforcement_probability"] == 0.70
    assert res["expected_claim_cr"] == 2800.0  # 4000 * 0.70
    # Unadjusted EV = 1500 + 100 - 50 = 1550 Cr. Adjusted EV = 1550 - 2800 = -1250 Cr (Deep discount!)
    assert res["adjusted_ev_cr"] < 0.0
    assert "DEEP_ASYMMETRIC_CLAIM_ARBITRAGE" in res["tier"]


def test_phase215_api_endpoint(client):
    """Verify FastAPI endpoint /api/v1/research/ai-committee/phase215-sovereign-sieve."""
    payload = {
        "symbol": "VMARC",
        "target_position_shares": 50000.0,
        "adtv_30d_shares": 80000.0,
        "free_float_shares": 1500000.0,
        "volume_30d_shares": 2400000.0,
        "market_cap_cr": 4000.0,
        "headline_pat_growth_yoy_pct": -12.0,
        "ebitda_margin_bps_change": 120.0,
        "order_inflow_growth_yoy_pct": 25.0,
        "exceptional_items": ["Tax re-assessment", "FX MTM"],
        "export_revenue_pct": 10.0,
        "us_eu_revenue_share_pct": 5.0,
    }
    response = client.post("/api/v1/research/ai-committee/phase215-sovereign-sieve", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["symbol"] == "VMARC"
    assert data["phase"] == "PHASE_215_SOVEREIGN_LIQUIDITY_TRIAGE"
    assert data["circuit_liquidity"]["status"] in ["CIRCUIT_VULNERABLE", "LIQUID_PASS"]
    assert data["concall_earnings_triage"]["is_panic_overdone"] is True
    assert data["export_geopolitical"]["is_quarantined"] is True
