# -*- coding: utf-8 -*-
"""Phase 207-211: Macro-Quantum Multi-Optics Sieves & Cross-Engine Harmony Regression Tests.

Verifies:
1. Phase 207: MSME Counterparty Fragility Sieve (forensic_auditor.py) - Stable, Stress, and Turnaround forgiveness.
2. Phase 208: Dynamic Market-Cap Scaled Governance & Promoter Decoupling (institutional_multibagger_engine.py).
3. Phase 209: Sub-National State Fiscal & DISCOM Counterparty Sieve (geopolitical_engine.py).
4. Phase 210: Refinancing Solvency Frontier for Headline Panic Dips (panic_vs_derate.py).
5. Phase 211: Circuit Proximity Buffer & Structural Liquidity Sieve (microcap_integrity_gate.py).
"""

import pytest
from typing import Dict, Any

from app.services.research.forensic_auditor import compute_msme_fragility, ForensicAuditor, MSMEFragilityResult
from app.services.research.institutional_multibagger_engine import InstitutionalMultibaggerEngine
from app.services.research.geopolitical_engine import evaluate_sub_national_fiscal_risk
from app.services.research.panic_vs_derate import evaluate_refinancing_solvency_frontier, classify_panic_vs_derate
from app.services.research.microcap_integrity_gate import evaluate_microcap_integrity_gate


class TestPhase207To211MacroQuantumSieves:
    """Master test suite for Phases 207-211."""

    def test_phase207_msme_fragility_stable(self):
        """Verify healthy debtor turnover yields stable rating with 0% haircut."""
        res = compute_msme_fragility(dso=42.0, unorganized_channel_pct=25.0)
        assert res.status == "STABLE"
        assert not res.is_fragile
        assert res.risk_haircut_pct == 0.0
        assert res.fragility_score is not None

    def test_phase207_msme_fragility_critical_and_turnaround_forgiveness(self):
        """Verify high DSO triggers critical MSME fragility, with turnaround forgiveness."""
        # General archetype: full 25% haircut
        res_gen = compute_msme_fragility(dso=165.0, unorganized_channel_pct=60.0, archetype="GENERAL")
        assert res_gen.status == "CRITICAL_MSME_FRAGILITY"
        assert res_gen.is_fragile
        assert res_gen.risk_haircut_pct == 25.0

        # Turnaround archetype: capped at 15% haircut to avoid turnaround deadlock
        res_ta = compute_msme_fragility(dso=165.0, unorganized_channel_pct=60.0, archetype="TURNAROUND")
        assert res_ta.status == "CRITICAL_MSME_FRAGILITY"
        assert res_ta.is_fragile
        assert res_ta.risk_haircut_pct == 15.0

    def test_phase207_forensic_auditor_integration(self):
        """Verify ForensicAuditor integrates msme_fragility_result cleanly."""
        fa = ForensicAuditor()
        res = fa.audit_equity(
            "TEST_CORP",
            dso=155.0,
            unorganized_channel_pct=65.0,
            related_party_pct=5.0,
            auditor_resigned_recently=False,
            net_income_3y_cagr=10.0,
            ocf_3y_cagr=8.0
        )
        assert res.msme_fragility_result is not None
        assert res.msme_fragility_result.is_fragile
        assert any("MSME_FRAGILITY" in f for f in res.red_flags)

    def test_phase208_promoter_decoupling_microcap_scaling(self):
        """Verify sub-1000Cr microcaps are not penalized for lack of formal CXO layer."""
        micro_item = {
            "symbol": "TINY_TITAN",
            "market_cap_cr": 480.0,
            "promoter_holding_pct": 58.0,
            "pledged_pct": 0.0,
            "non_promoter_cxo_count": 0
        }
        res_micro = InstitutionalMultibaggerEngine.evaluate_promoter_decoupling_and_governance(micro_item)
        assert res_micro["status"] == "HIGH_CONVICTION_FOUNDER_LED_MICROCAP"
        assert res_micro["governance_multiplier"] == 1.05
        assert res_micro["decoupling_score"] >= 80.0

    def test_phase208_promoter_decoupling_largecap_strictness(self):
        """Verify largecaps without institutional CXO delegation receive caution penalty."""
        large_item = {
            "symbol": "MEGACORP",
            "market_cap_cr": 12000.0,
            "non_promoter_cxo_count": 0,
            "tier1_erp_verified": False
        }
        res_large = InstitutionalMultibaggerEngine.evaluate_promoter_decoupling_and_governance(large_item)
        assert res_large["status"] == "GOVERNANCE_LAG_FOR_SCALE"
        assert res_large["governance_multiplier"] == 0.90

    def test_phase209_sub_national_fiscal_stress_and_tailwinds(self):
        """Verify sub-national state fiscal risk differentiates distressed border states from capex hubs."""
        # Distressed state (Punjab) with heavy DISCOM exposure
        res_stress = evaluate_sub_national_fiscal_risk(
            "PUNJAB_EPC",
            client_states=["PUNJAB"],
            discom_exposure_pct=55.0
        )
        assert res_stress["status"] == "SUB_NATIONAL_FISCAL_STRESS"
        assert res_stress["is_counterparty_stressed"] is True
        assert res_stress["sub_national_overlay_pct"] <= -20.0

        # High-growth corridor (Gujarat + UP Defense Corridor)
        res_corridor = evaluate_sub_national_fiscal_risk(
            "BHARAT_INFRA",
            client_states=["GUJARAT", "UTTAR_PRADESH"]
        )
        assert res_corridor["status"] == "SUB_NATIONAL_CORRIDOR_HEALTHY"
        assert res_corridor["is_counterparty_stressed"] is False
        assert res_corridor["sub_national_overlay_pct"] > 10.0

    def test_phase210_refinancing_solvency_frontier(self):
        """Verify refinancing solvency frontier separates transitory panic from structural traps."""
        # Low risk: High cash, healthy CFO, low short-term debt
        item_healthy = {
            "symbol": "BLUECHIP",
            "short_term_debt": 5.0,
            "finance_costs": 1.0,
            "cfo_latest": 80.0,
            "cash_and_equivalents": 50.0,
            "debt": 10.0
        }
        res_healthy = evaluate_refinancing_solvency_frontier(item_healthy)
        assert res_healthy["verdict"] == "TRANSITORY_PANIC_BUYING_OPPORTUNITY"
        assert res_healthy["is_zero_net_debt"] is True

        # High risk: Massive short term debt, negative CFO
        item_trap = {
            "symbol": "DEBT_TRAP",
            "short_term_debt": 250.0,
            "finance_costs": 40.0,
            "cfo_latest": -20.0,
            "cash_and_equivalents": 10.0,
            "debt": 300.0
        }
        res_trap = evaluate_refinancing_solvency_frontier(item_trap)
        assert res_trap["verdict"] == "REFINANCING_DISTRESS_TRAP"
        assert res_trap["risk_level"] == "CRITICAL_SOLVENCY_RISK"

    def test_phase211_circuit_proximity_and_zero_bid_trap(self):
        """Verify circuit proximity and zero-bid depth trigger immediate liquidity veto."""
        # Within 1.5% of lower circuit
        res_circ = evaluate_microcap_integrity_gate(
            "CIRCUIT_STOCK",
            promoter_pledge_pct=0.0,
            cfo_ebitda_ratio=1.1,
            asm_gsm_stage="CLEAN",
            current_price=201.0,
            lower_circuit_limit=200.0
        )
        assert not res_circ.pass_all_gates
        assert any("Circuit Lock Trap" in r for r in res_circ.veto_reasons)
        assert res_circ.circuit_proximity_buffer_pct is not None
        assert res_circ.circuit_proximity_buffer_pct <= 1.5

        # Zero bid with sell overhang
        res_zero = evaluate_microcap_integrity_gate(
            "FROZEN_STOCK",
            promoter_pledge_pct=0.0,
            cfo_ebitda_ratio=1.1,
            asm_gsm_stage="CLEAN",
            bid_quantity=0.0,
            ask_quantity=100000.0
        )
        assert not res_zero.pass_all_gates
        assert any("Zero Bid Liquidity Trap" in r for r in res_zero.veto_reasons)
