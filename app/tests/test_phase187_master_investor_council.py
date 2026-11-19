"""Phase 187: Master Investor Council Unit Tests.

Rigorously verifies the 10-Member Master Virtual Investment Committee:
- Core 3: Vijay Kedia, Ashish Kacholia, Mukul Agrawal
- Expanded 7: Raamdeo Agrawal, Dr. Anil Lamba, Sushil Kedia, Akash Bhanshali,
              Madhusudan Kela, Prashant Jain, Sankaran Naren
- Full consensus decisioning, Boardroom Memo synthesis, and REST API dispatch.
"""

import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.services.ai_committee.investment_committee import VirtualInvestmentCommittee, AgentOpinion


@pytest.fixture
def sample_robust_stock():
    """High-quality fortress compounder with strong technicals & macro tailwind."""
    return {
        "cmp": 450.0,
        "current_price": 450.0,
        "market_cap": 8500.0,
        "pe_ratio": 22.0,
        "historical_median_pe": 28.0,
        "pb_ratio": 3.2,
        "historical_median_pb": 4.5,
        "peg_ratio": 0.95,
        "roce_latest": 26.5,
        "roce_3yr": 24.0,
        "roe_latest": 22.0,
        "operating_margin_latest": 21.0,
        "operating_margin_prev_yr": 18.5,
        "sales_growth_3yr": 24.0,
        "pat_growth_3yr": 25.0,
        "pat_growth_latest": 28.0,
        "current_assets": 550.0,
        "current_liabilities": 300.0,
        "current_ratio": 1.83,
        "debt_to_equity": 0.12,
        "cost_of_debt_est": 8.5,
        "interest_coverage": 12.0,
        "cfo_last_year": 420.0,
        "net_profit_last_year": 360.0,
        "capex_last_year": 120.0,
        "fcf_last_year": 300.0,
        "cfo_pat_ratio": 1.17,
        "free_cash_flow_cr": 300.0,
        "fcf_yield_pct": 3.53,
        "cash_and_equiv_cr": 650.0,
        "equity_dilution_3yr_pct": 0.0,
        "promoter_holding": 64.5,
        "pledged_pct": 0.0,
        "rsi_14": 58.5,
        "dist_to_200_ema_pct": 8.5,
        "base_duration_days": 85,
        "runup_15d_pct": 6.2,
        "stop_loss": 415.0,
        "target_price": 560.0,
        "high_52w": 475.0,
        "has_moat": True,
        "has_macro_tailwind": True,
        "pli_eligible": True,
        "quarterly_ebitda_momentum": "ACCELERATING",
        "cyclical_status": "EARLY_RECOVERY",
        "volume_z_score": 1.8,
        "delivery_turnover_5d": 3.5,
    }


@pytest.fixture
def committee():
    return VirtualInvestmentCommittee()


class TestPhase187MasterInvestorVectors:
    """Test suite verifying each new investor vector independently."""

    def test_raamdeo_agrawal_qglp_approve(self, committee, sample_robust_stock):
        res: AgentOpinion = committee.raamdeo_agrawal_qglp_vector("TEST", sample_robust_stock)
        assert res.vote == "APPROVE"
        assert res.conviction_weight >= 80.0
        assert "Raamdeo Agrawal" in res.agent_name
        assert any("QGLP" in f or "PEG" in f or "ROCE" in f for f in res.key_findings)

    def test_raamdeo_agrawal_qglp_reject_overvaluation(self, committee, sample_robust_stock):
        expensive = dict(sample_robust_stock)
        expensive["peg_ratio"] = 3.5  # Severe overvaluation
        expensive["pe_ratio"] = 95.0
        res: AgentOpinion = committee.raamdeo_agrawal_qglp_vector("TEST", expensive)
        assert res.vote in ["REJECT", "CAUTION"]
        assert any("PEG" in r or "P/E" in r for r in res.risk_concerns)

    def test_anil_lamba_balance_sheet_approve(self, committee, sample_robust_stock):
        res: AgentOpinion = committee.anil_lamba_balance_sheet_vector("TEST", sample_robust_stock)
        assert res.vote == "APPROVE"
        assert res.conviction_weight >= 80.0
        assert "Dr. Anil Lamba" in res.agent_name
        assert any("Rule 1" in f for f in res.key_findings)
        assert any("Rule 2" in f for f in res.key_findings)

    def test_anil_lamba_balance_sheet_reject_rule1_working_capital_trap(self, committee, sample_robust_stock):
        trap = dict(sample_robust_stock)
        trap["current_ratio"] = 0.82  # Rule 1 violated: Short term funds diverting to long term
        res: AgentOpinion = committee.anil_lamba_balance_sheet_vector("TEST", trap)
        assert res.vote == "REJECT"
        assert any("Rule 1" in r for r in res.risk_concerns)

    def test_anil_lamba_balance_sheet_reject_rule2_negative_leverage_spread(self, committee, sample_robust_stock):
        trap = dict(sample_robust_stock)
        trap["roce_latest"] = 6.0
        trap["cost_of_debt_est"] = 9.5
        trap["debt_to_equity"] = 1.6
        res: AgentOpinion = committee.anil_lamba_balance_sheet_vector("TEST", trap)
        assert res.vote == "REJECT"
        assert any("Rule 2" in r for r in res.risk_concerns)

    def test_sushil_kedia_techno_cycle_approve(self, committee, sample_robust_stock):
        res: AgentOpinion = committee.sushil_kedia_techno_cycle_vector("TEST", sample_robust_stock)
        assert res.vote == "APPROVE"
        assert res.conviction_weight >= 75.0
        assert "Sushil Kedia" in res.agent_name

    def test_sushil_kedia_techno_cycle_reject_poor_rr_and_exhaustion(self, committee, sample_robust_stock):
        extended = dict(sample_robust_stock)
        extended["stop_loss"] = 435.0  # Risk = 15
        extended["target_price"] = 465.0  # Reward = 15 -> RR = 1.0 < 3.0
        extended["runup_15d_pct"] = 35.0  # Exhaustion runup
        res: AgentOpinion = committee.sushil_kedia_techno_cycle_vector("TEST", extended)
        assert res.vote == "REJECT"
        assert any("Risk-to-Reward" in r or "Exhaustion" in r or "runup" in r for r in res.risk_concerns)

    def test_akash_bhanshali_cashflow_compounder_approve(self, committee, sample_robust_stock):
        res: AgentOpinion = committee.akash_bhanshali_cashflow_vector("TEST", sample_robust_stock)
        assert res.vote == "APPROVE"
        assert res.conviction_weight >= 85.0
        assert "Akash Bhanshali" in res.agent_name
        assert any("CFO" in f or "Cash" in f for f in res.key_findings)

    def test_akash_bhanshali_cashflow_compounder_reject_negative_cfo(self, committee, sample_robust_stock):
        unfunded = dict(sample_robust_stock)
        unfunded["cfo_last_year"] = -50.0
        unfunded["cfo_pat_ratio"] = -0.15
        unfunded["debt_to_equity"] = 1.2
        res: AgentOpinion = committee.akash_bhanshali_cashflow_vector("TEST", unfunded)
        assert res.vote == "REJECT"
        assert any("CFO" in r or "Cash Flow" in r for r in res.risk_concerns)

    def test_madhusudan_kela_macro_turnaround_approve(self, committee, sample_robust_stock):
        res: AgentOpinion = committee.madhusudan_kela_macro_turnaround_vector("TEST", sample_robust_stock)
        assert res.vote == "APPROVE"
        assert res.conviction_weight >= 75.0
        assert "Madhusudan Kela" in res.agent_name

    def test_madhusudan_kela_macro_turnaround_reject_contracting_margins(self, committee, sample_robust_stock):
        deteriorating = dict(sample_robust_stock)
        deteriorating["quarterly_ebitda_momentum"] = "DECELERATING"
        deteriorating["operating_margin_latest"] = 7.0
        deteriorating["operating_margin_prev_yr"] = 16.0
        deteriorating["has_macro_tailwind"] = False
        res: AgentOpinion = committee.madhusudan_kela_macro_turnaround_vector("TEST", deteriorating)
        assert res.vote in ["REJECT", "CAUTION"]
        assert len(res.risk_concerns) > 0

    def test_prashant_jain_contrarian_value_approve(self, committee, sample_robust_stock):
        res: AgentOpinion = committee.prashant_jain_contrarian_vector("TEST", sample_robust_stock)
        assert res.vote == "APPROVE"
        assert res.conviction_weight >= 75.0
        assert "Prashant Jain" in res.agent_name

    def test_prashant_jain_contrarian_reject_bubble_valuation(self, committee, sample_robust_stock):
        bubble = dict(sample_robust_stock)
        bubble["pe_ratio"] = 85.0
        bubble["fcf_last_year"] = -20.0
        bubble["fcf_yield_pct"] = -0.2
        res: AgentOpinion = committee.prashant_jain_contrarian_vector("TEST", bubble)
        assert res.vote == "REJECT"
        assert any("Euphoric" in r or "P/E" in r or "FCF" in r for r in res.risk_concerns)

    def test_sankaran_naren_cycle_mean_reversion_approve(self, committee, sample_robust_stock):
        res: AgentOpinion = committee.sankaran_naren_cycle_vector("TEST", sample_robust_stock)
        assert res.vote in ["APPROVE", "CAUTION"]
        assert "Sankaran Naren" in res.agent_name


class TestPhase187MasterCouncilConsensus:
    """Test suite verifying full 10-member and subset council deliberation."""

    def test_evaluate_master_investor_council_all_10_members(self, committee, sample_robust_stock):
        result = committee.evaluate_master_investor_council("POLYCAB", sample_robust_stock)
        assert result["symbol"] == "POLYCAB"
        assert result["active_members_count"] == 10
        assert len(result["member_opinions"]) == 10

        # Check all 10 member agent names are present
        agent_names = {op["agent_name"] for op in result["member_opinions"]}
        assert "Vijay Kedia Lens" in agent_names
        assert "Ashish Kacholia Lens" in agent_names
        assert "Mukul Agrawal Lens" in agent_names
        assert "Raamdeo Agrawal Lens" in agent_names
        assert "Dr. Anil Lamba Lens" in agent_names
        assert "Sushil Kedia Lens" in agent_names
        assert "Akash Bhanshali Lens" in agent_names
        assert "Madhusudan Kela Lens" in agent_names
        assert "Prashant Jain Lens" in agent_names
        assert "Sankaran Naren Lens" in agent_names

        # Consensus verdict and boardroom memo
        assert result["council_decision"] in [
            "GRAND_COUNCIL_UNANIMOUS_MULTIBAGGER",
            "HIGH_CONVICTION_SUPERSTAR_CONSENSUS",
            "FORTRESS_BALANCE_SHEET_COMPOUNDER"
        ]
        assert result["consensus_conviction_score"] >= 80.0
        assert "MASTER INVESTOR COUNCIL BOARDROOM MEMO" in result["council_memo"]
        assert "POLYCAB" in result["council_memo"]

    def test_evaluate_master_investor_council_subset(self, committee, sample_robust_stock):
        subset = ["RAAMDEO_AGRAWAL", "ANIL_LAMBA", "SUSHIL_KEDIA"]
        result = committee.evaluate_master_investor_council("TATAMOTORS", sample_robust_stock, requested_members=subset)
        assert result["symbol"] == "TATAMOTORS"
        assert result["active_members_count"] == 3
        assert len(result["member_opinions"]) == 3

    def test_evaluate_master_investor_council_fallback_on_empty(self, committee, sample_robust_stock):
        result = committee.evaluate_master_investor_council("INFY", sample_robust_stock, requested_members=[])
        assert result["active_members_count"] == 10

    def test_backward_compatibility_core_ace_investors(self, committee, sample_robust_stock):
        # Original evaluate_ace_investor_committee must remain untouched returning exactly 3 members
        result = committee.evaluate_ace_investor_committee("RELIANCE", sample_robust_stock)
        assert result["symbol"] == "RELIANCE"
        assert len(result["agent_opinions"]) == 3
        assert "committee_decision" in result
        assert "ic_memo" in result


class TestPhase187MasterCouncilAPI:
    """Test suite verifying the FastAPI endpoint for the Master Council."""

    @pytest.fixture
    def client(self):
        return TestClient(app)

    def test_api_master_council_review_endpoint(self, client, sample_robust_stock):
        payload = {
            "symbol": "DIXON",
            "stock_data": sample_robust_stock,
            "requested_members": ["RAAMDEO_AGRAWAL", "PRASHANT_JAIN", "ANIL_LAMBA"]
        }
        response = client.post("/api/v1/research/ai-committee/master-council-review", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["symbol"] == "DIXON"
        assert data["active_members_count"] == 3
        assert len(data["member_opinions"]) == 3
        assert "council_memo" in data
        assert data["consensus_conviction_score"] > 0

    def test_api_ace_investor_review_backward_compatibility(self, client, sample_robust_stock):
        payload = {
            "symbol": "LTIM",
            "stock_data": sample_robust_stock
        }
        response = client.post("/api/v1/research/ai-committee/ace-investor-review", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["symbol"] == "LTIM"
        assert len(data["agent_opinions"]) == 3
        assert "committee_decision" in data
