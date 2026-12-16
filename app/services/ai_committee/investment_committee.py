"""Deterministic Multi-Factor Investment Vector Rules Engine — IC Protocol.

Simulates a structured institutional Investment Committee evaluation across 4 specialized rule-based analytical vectors:
1. Forensic Auditor Vector (Accounting integrity & fraud signals)
2. Valuation Skeptic Vector (Margin of safety & PEG/DCF validation)
3. Growth Optimist Vector (CAGR, CWIP expansion & TAM momentum)
4. Geopolitical & Macro Officer Vector (Sector overlays & macro stress tests)

Calculates reproducible, rule-based consensus conviction scores and formal IC Memos.
"""

import logging
from dataclasses import dataclass
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone

from app.services.market_data import normalize_symbol, create_meta_header, get_ist_now_str
from app.services.research.institutional_multibagger_engine import InstitutionalMultibaggerEngine
from app.services.research.geopolitical_engine import evaluate_geopolitical_risk
from app.services.decision_brain.red_team_engine import evaluate_red_team_review
from app.services.intelligence.sub_agents import (
    ForensicAuditorSubAgent,
    SupplyChainCatalystSubAgent,
    RedTeamBearCaseSubAgent,
)
from app.core.constants import PLEDGE_PRISTINE_MAX, PLEDGE_WARNING_MIN
from app.services.intelligence.committee_arbiter import VirtualICArbiter

logger = logging.getLogger(__name__)


@dataclass
class AgentOpinion:
    agent_name: str
    role: str
    vote: str  # "APPROVE", "CAUTION", "REJECT"
    conviction_weight: float  # 0.0 to 100.0
    key_findings: List[str]
    risk_concerns: List[str]


class VirtualInvestmentCommittee:
    """Deterministic Rule-Based Boardroom Consensus Orchestrator."""

    @staticmethod
    def _num(data: Dict[str, Any], *keys: str, default: Optional[float] = 0.0) -> Optional[float]:
        """Return first non-None numeric field from keys without conflating 0.0 with missing."""
        for key in keys:
            val = data.get(key)
            if val is not None:
                try:
                    return float(val)
                except (ValueError, TypeError):
                    continue
        return default

    @classmethod
    def forensic_auditor_agent(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates accounting quality, CFO vs PAT, and earnings manipulation signals."""
        cfo = cls._num(stock_data, "cfo_last_year", default=0.0)
        pat = cls._num(stock_data, "net_profit_last_year", default=0.0)
        # Normalize raw INR to Crores if necessary
        if abs(pat) > 1e6:
            pat = pat / 1e7
        if abs(cfo) > 1e6:
            cfo = cfo / 1e7

        capex = cls._num(stock_data, "capex_last_year", default=0.0)
        if abs(capex) > 1e6:
            capex = capex / 1e7

        raw_fcf = cls._num(stock_data, "fcf_last_year", default=None)
        fcf = raw_fcf if raw_fcf is not None else (cfo - capex)
        if abs(fcf) > 1e6:
            fcf = fcf / 1e7

        piotroski = stock_data.get("piotroski_score")

        findings = []
        concerns = []

        if cfo > pat and cfo > 0.0:
            findings.append(f"Strong Cash Conversion: CFO (₹{cfo:.1f} Cr) > PAT (₹{pat:.1f} Cr). High earnings quality.")
        elif cfo <= 0.0 and pat > 0.0:
            concerns.append(f"Earnings Quality Warning: CFO data unobserved or negligible (₹{cfo:.1f} Cr) against PAT (₹{pat:.1f} Cr).")
        else:
            concerns.append(f"Earnings Quality Warning: CFO (₹{cfo:.1f} Cr) < PAT (₹{pat:.1f} Cr). Working capital lag.")

        if fcf < -500.0:
            concerns.append(f"Severe Free Cash Flow Burn: FCF is -₹{abs(fcf):.1f} Cr. Capex trap risk active.")
        elif fcf > 0.0:
            findings.append(f"Positive FCF Generation: FCF is +₹{fcf:.1f} Cr.")

        if piotroski is not None and float(piotroski) > 0.0:
            p_val = float(piotroski)
            if p_val >= 7.0:
                findings.append(f"High Financial Strength: Piotroski F-Score is {int(p_val)}/9.")
            elif p_val <= 3.0:
                concerns.append(f"Weak Piotroski F-Score ({int(p_val)}/9). Balance sheet stress.")
            else:
                findings.append(f"Moderate Piotroski F-Score ({int(p_val)}/9).")
        else:
            concerns.append("Piotroski F-Score unverified in corporate filings.")

        is_fcf_burn = fcf < -1000.0
        is_confirmed_weak_piotroski = (piotroski is not None and 0.0 < float(piotroski) <= 3.0)

        vote = "REJECT" if (is_fcf_burn or is_confirmed_weak_piotroski) else ("CAUTION" if concerns else "APPROVE")
        weight = 85.0 if vote == "APPROVE" else (60.0 if vote == "CAUTION" else 30.0)

        return AgentOpinion(
            agent_name="Forensic Auditor",
            role="Accounting Integrity & Fraud Detection",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns
        )

    @classmethod
    def valuation_skeptic_agent(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates valuation safety margin, PEG ratio, and downside risk."""
        from app.services.utils.safe_extractor import SafeDataExtractor
        pe = SafeDataExtractor.get_numeric(stock_data, "pe_ratio")
        peg = SafeDataExtractor.get_numeric(stock_data, "peg_ratio")
        debt_to_equity = SafeDataExtractor.get_numeric(stock_data, "debt_to_equity")

        findings = []
        concerns = []

        if peg is None:
            concerns.append("Valuation Safety Unverified: PEG ratio missing.")
        elif peg < 1.0 and peg > 0.0:
            findings.append(f"Attractive Valuation Safety: PEG ratio is {peg:.2f} (< 1.0 growth at reasonable price).")
        elif peg > 2.0:
            concerns.append(f"Valuation Stretch: PEG ratio is {peg:.2f} (> 2.0 premium valuation).")

        if debt_to_equity is None:
            concerns.append("Solvency Unverified: Debt-to-Equity ratio missing.")
        elif debt_to_equity < 0.3:
            findings.append(f"Low Solvency Risk: Debt-to-Equity is {debt_to_equity:.2f}x (Conservative balance sheet).")
        elif debt_to_equity > 1.0:
            concerns.append(f"High Leverage: Debt-to-Equity is {debt_to_equity:.2f}x.")

        if (debt_to_equity is not None and debt_to_equity > 1.5) or (peg is not None and peg > 3.0):
            vote = "REJECT"
        elif concerns:
            vote = "CAUTION"
        else:
            vote = "APPROVE"
        weight = 90.0 if vote == "APPROVE" else (65.0 if vote == "CAUTION" else 35.0)

        return AgentOpinion(
            agent_name="Valuation Skeptic",
            role="Margin of Safety & Valuation Discipline",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns
        )

    @classmethod
    def growth_optimist_agent(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates revenue/PAT CAGR, CWIP capacity expansion, and growth momentum."""
        raw_sales = stock_data.get("sales_growth_3yr")
        raw_pat = stock_data.get("pat_growth_3yr")
        raw_roce = stock_data.get("roce_3yr")

        sales_growth = float(raw_sales) if raw_sales is not None else None
        pat_growth = float(raw_pat) if raw_pat is not None else None
        roce = float(raw_roce) if raw_roce is not None else None

        findings = []
        concerns = []

        if sales_growth is None:
            concerns.append("Unverified Revenue Growth: 3-Yr Sales CAGR is unobserved/missing.")
        elif pat_growth is not None and sales_growth > 25.0 and pat_growth > 25.0:
            findings.append(f"High Growth Inflection: 3-Yr Sales CAGR {sales_growth:.1f}% & PAT CAGR {pat_growth:.1f}%.")
        elif sales_growth < 10.0:
            concerns.append(f"Slow Growth Trajectory: 3-Yr Sales CAGR is only {sales_growth:.1f}%.")

        if roce is None:
            concerns.append("Capital Efficiency Unverified: 3-Yr ROCE is unobserved/missing.")
        elif roce > 20.0:
            findings.append(f"Exceptional Capital Efficiency: 3-Yr ROCE is {roce:.1f}%.")
        elif roce < 12.0:
            concerns.append(f"Subpar ROCE ({roce:.1f}%). Below institutional cost of capital threshold.")

        if (sales_growth is not None and sales_growth < 5.0) and (roce is not None and roce < 10.0):
            vote = "REJECT"
        elif concerns:
            vote = "CAUTION"
        else:
            vote = "APPROVE"
        weight = 95.0 if vote == "APPROVE" else (65.0 if vote == "CAUTION" else 40.0)

        return AgentOpinion(
            agent_name="Growth Optimist",
            role="TAM Expansion & Operating Inflection",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns
        )

    @classmethod
    def macro_geopolitical_officer(cls, symbol: str) -> AgentOpinion:
        """Evaluates macro geopolitical overlays, sector tailwinds/headwinds, and trade risks."""
        clean_sym = symbol.replace(".NS", "").replace(".BO", "").upper()
        geo_res = evaluate_geopolitical_risk(clean_sym)

        overlay_pct = geo_res.get("overlay_pct", 0.0)
        overlay_type = geo_res.get("overlay_type", "NEUTRAL")
        reason = geo_res.get("overlay_reason", "")

        findings = []
        concerns = []

        if overlay_pct > 0.0:
            findings.append(f"Macro Tailwind ({overlay_type}): {overlay_pct:+.1f}% — {reason}.")
        elif overlay_pct < 0.0:
            concerns.append(f"Macro Risk Headwind ({overlay_type}): {overlay_pct:+.1f}% — {reason}.")

        vote = "REJECT" if overlay_pct <= -25.0 else ("CAUTION" if overlay_pct < 0.0 else "APPROVE")
        weight = 85.0 if vote == "APPROVE" else (55.0 if vote == "CAUTION" else 30.0)

        return AgentOpinion(
            agent_name="Macro/Geopolitical Officer",
            role="Macro Overlay & Geopolitical Risk",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns
        )

    @classmethod
    def evaluate_investment_committee(
        cls,
        symbol: str,
        stock_data: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Runs the multi-agent IC debate and produces a consensus conviction score & IC Memo."""
        import os
        is_offline = os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true"
        norm_sym = normalize_symbol(symbol)
        clean_sym = norm_sym.replace(".NS", "").replace(".BO", "").upper()

        data = stock_data
        if not data:
            try:
                from app.services.data_ingestion.screener_connector import ScreenerCloudConnector
                data = ScreenerCloudConnector.get_company_fundamentals(clean_sym)
            except Exception:
                data = None

        if not data:
            if is_offline:
                data = {
                    "symbol": clean_sym,
                    "sales_growth_3yr": 35.0,
                    "pat_growth_3yr": 45.0,
                    "roce_3yr": 28.0,
                    "cfo_last_year": 250.0,
                    "net_profit_last_year": 180.0,
                    "capex_last_year": 40.0,
                    "fcf_last_year": 210.0,
                    "debt_to_equity": 0.05,
                    "pe_ratio": 22.0,
                    "peg_ratio": 0.8,
                    "piotroski_score": 8
                }
            else:
                return {
                    "symbol": clean_sym,
                    "committee_decision": "ABSTAIN_DATA_INSUFFICIENT",
                    "consensus_conviction_score": 0.0,
                    "agent_opinions": [],
                    "ic_memo": f"=== INSTITUTIONAL INVESTMENT COMMITTEE (IC) MEMO: {clean_sym} ===\nFINAL COMMITTEE DECISION: ABSTAIN_DATA_INSUFFICIENT (Consensus Weight: 0.0/100)\n\nEXECUTIVE REASONING:\nAbstaining due to unverified fundamental observations in production.",
                    "meta": create_meta_header(source="Virtual Investment Committee")
                }

        # 1. Execute all 4 Agent Opinions
        forensic = cls.forensic_auditor_agent(clean_sym, data)
        valuation = cls.valuation_skeptic_agent(clean_sym, data)
        growth = cls.growth_optimist_agent(clean_sym, data)
        macro = cls.macro_geopolitical_officer(clean_sym)

        opinions = [forensic, valuation, growth, macro]

        # 2. Execute Skill-42 Domain Sub-Agents & Synthesize via VirtualICArbiter
        sub_forensic_report = ForensicAuditorSubAgent().evaluate(
            clean_sym,
            ownership_snapshot={"promoter_pledge_pct": data.get("pledged_pct", 0.0)}
        )
        sub_supply_report = SupplyChainCatalystSubAgent().evaluate(
            clean_sym,
            sector=data.get("sector")
        )
        sub_red_team_report = RedTeamBearCaseSubAgent().evaluate(
            clean_sym,
            de_ratio=data.get("debt_to_equity")
        )

        arbiter = VirtualICArbiter()
        sub_agent_reports = [sub_forensic_report, sub_supply_report, sub_red_team_report]
        avg_raw_conviction = sum(op.conviction_weight for op in opinions) / len(opinions)
        synthesis = arbiter.synthesize(sub_agent_reports, base_score=avg_raw_conviction)

        # 3. Consensus Resolution (Adjusted by Arbiter synthesis)
        approve_count = sum(1 for op in opinions if op.vote == "APPROVE")
        caution_count = sum(1 for op in opinions if op.vote == "CAUTION")
        reject_count = sum(1 for op in opinions if op.vote == "REJECT")

        avg_conviction = synthesis["adjusted_score"]

        if reject_count >= 2 or synthesis["is_halted"] or avg_conviction < 50.0:
            committee_decision = "REJECT_INVESTMENT"
        elif approve_count >= 3:
            committee_decision = "STRONG_CONVICTION_BUY"
        elif approve_count >= 2:
            committee_decision = "MODERATE_BUY"
        else:
            committee_decision = "CAUTION_WATCHLIST"

        # 4. Generate Executive IC Memo
        ic_memo_lines = [
            f"=== INSTITUTIONAL INVESTMENT COMMITTEE (IC) MEMO: {clean_sym} ===",
            f"FINAL COMMITTEE DECISION: {committee_decision} (Consensus Weight: {avg_conviction:.1f}/100)",
            f"VOTE BREAKDOWN: {approve_count} APPROVE | {caution_count} CAUTION | {reject_count} REJECT\n",
            "--- AGENT DEBATE FINDINGS ---"
        ]

        for op in opinions:
            ic_memo_lines.append(f"[{op.agent_name} ({op.role})] -> Vote: {op.vote} (Weight: {op.conviction_weight:.0f})")
            for f in op.key_findings:
                ic_memo_lines.append(f"  + FINDING: {f}")
            for r in op.risk_concerns:
                ic_memo_lines.append(f"  - RISK: {r}")

        if synthesis["invalidation_triggers"]:
            ic_memo_lines.append("\n--- THESIS INVALIDATION TRIGGERS ---")
            for trig in synthesis["invalidation_triggers"]:
                ic_memo_lines.append(f"  ! TRIGGER: {trig}")

        ic_memo_text = "\n".join(ic_memo_lines)

        return {
            "symbol": clean_sym,
            "committee_decision": committee_decision,
            "consensus_conviction_score": round(avg_conviction, 1),
            "vote_summary": {
                "approve": approve_count,
                "caution": caution_count,
                "reject": reject_count
            },
            "agent_opinions": [
                {
                    "agent_name": op.agent_name,
                    "role": op.role,
                    "vote": op.vote,
                    "conviction_weight": op.conviction_weight,
                    "key_findings": op.key_findings,
                    "risk_concerns": op.risk_concerns
                }
                for op in opinions
            ],
            "arbiter_synthesis": synthesis,
            "ic_memo": ic_memo_text,
            "executed_at": get_ist_now_str(),
            "meta": create_meta_header(source=f"Deterministic IC Rules Engine ({clean_sym})")
        }

    @classmethod
    def kedia_smile_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Kedia's SMILE framework: Promoter skin-in-the-game, debt-free fortress, and multi-year runway."""
        prom_hold = cls._num(stock_data, "promoter_holding", "promoter_holding_pct", default=50.0)
        pledge = cls._num(stock_data, "pledged_pct", "promoter_pledge_pct", default=0.0)
        debt_eq = cls._num(stock_data, "debt_to_equity", default=0.0)
        roce = cls._num(stock_data, "roce_latest", "roce_3yr", default=15.0)
        mcap = cls._num(stock_data, "market_cap_cr", "market_cap", default=2500.0)
        if mcap > 5_000_000.0:
            mcap = mcap / 1e7
        cfo = cls._num(stock_data, "cfo_last_year", default=0.0)
        pat = cls._num(stock_data, "net_profit_last_year", default=0.0)
        if abs(cfo) > 5_000_000.0:
            cfo = cfo / 1e7
        if abs(pat) > 5_000_000.0:
            pat = pat / 1e7

        findings = []
        concerns = []

        # S - Small in size / under-tracked market share
        if mcap <= 10000.0:
            findings.append(f"Small Base Runway (S): Market cap Rs {mcap:.0f} Cr provides compounding headroom.")
        else:
            concerns.append(f"Base Scale Limit (S): Large market cap (Rs {mcap:.0f} Cr) dampens multi-fold SMILE multiplier.")

        # M - Management track record & integrity
        if prom_hold >= 50.0 and pledge <= PLEDGE_PRISTINE_MAX:
            findings.append(f"Pristine Insider Alignment (M): Promoter holding {prom_hold:.1f}%, near-zero pledge ({pledge:.1f}%).")
        elif prom_hold < 40.0:
            concerns.append(f"Low Skin in the Game (M): Promoter holding is only {prom_hold:.1f}%.")

        if pledge > PLEDGE_WARNING_MIN:
            concerns.append(f"Promoter Pledge Vulnerability: {pledge:.1f}% shares encumbered.")

        # I & L - Conservative Solvency & Long Runway
        if debt_eq <= 0.25:
            findings.append(f"Fortress Balance Sheet (I/L): Debt-to-Equity is {debt_eq:.2f}x (virtually debt-free).")
        elif debt_eq > 0.60:
            concerns.append(f"Leverage Stress: Debt-to-Equity is {debt_eq:.2f}x (exceeds Kedia 0.30 threshold).")

        # E - Execution through cycles
        if roce >= 18.0:
            findings.append(f"Cycle-Tested Capital Efficiency (E): ROCE is {roce:.1f}% through business cycles.")
        elif roce < 12.0:
            concerns.append(f"Subpar Capital Allocation: ROCE is only {roce:.1f}%.")

        if pat > 0 and cfo > pat:
            findings.append(f"High Earnings Quality: CFO (Rs {cfo:.1f} Cr) converts fully into reported PAT (Rs {pat:.1f} Cr).")
        elif pat > 0 and cfo < 0:
            concerns.append("Distributive Earnings Red Flag: Negative operating cash flow despite positive accounting profit.")

        vote = "REJECT" if (pledge > 20.0 or debt_eq > 1.0 or prom_hold < 35.0) else ("CAUTION" if concerns else "APPROVE")
        weight = 90.0 if vote == "APPROVE" else (60.0 if vote == "CAUTION" else 30.0)

        return AgentOpinion(
            agent_name="Vijay Kedia Lens",
            role="SMILE Governance, Low Leverage & Long Runway",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns
        )

    @classmethod
    def kacholia_scalability_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Kacholia's capital scalability: Incremental ROIC, Fixed Asset Turnover, and CWIP monetization."""
        from app.services.research.intent_adaptive_engine import calculate_core_operating_ex_cwip_roce
        from app.services.strategies.shareholding_pattern import evaluate_preferential_allotment_quality

        roce = cls._num(stock_data, "roce_latest", "roce_3yr", default=15.0)
        inc_roic = cls._num(stock_data, "incremental_roic", "inc_roic", default=roce)
        asset_turn = cls._num(stock_data, "asset_turnover", "fixed_asset_turnover", default=1.2)
        sales_3y = cls._num(stock_data, "sales_growth_3yr", "sales_cagr_3y", default=15.0)
        pat_3y = cls._num(stock_data, "pat_growth_3yr", default=18.0)
        cfo = cls._num(stock_data, "cfo_last_year", default=0.0)
        pat = cls._num(stock_data, "net_profit_last_year", default=0.0)
        debt_eq = cls._num(stock_data, "debt_to_equity", default=0.1)

        findings = []
        concerns = []

        # Phase 186: Ex-CWIP Core Operating ROCE Normalization
        core_roce_eval = calculate_core_operating_ex_cwip_roce(stock_data)
        if core_roce_eval.get("is_cwip_adjusted") and core_roce_eval.get("core_roce") is not None:
            effective_roce = core_roce_eval["core_roce"]
            findings.append(f"Ex-CWIP Core ROCE Inflection: {effective_roce:.1f}% (+{core_roce_eval['expansion_lift_pts']:.1f} pts lift over reported {roce:.1f}%) due to active plant productivity.")
        else:
            effective_roce = roce

        # Incremental Capital Productivity
        target_check_roic = max(inc_roic, effective_roce)
        if target_check_roic >= 22.0:
            findings.append(f"Superior Incremental ROIC: {target_check_roic:.1f}% (falling incremental capital required per Rs 100 Cr revenue).")
        elif target_check_roic >= 16.0:
            findings.append(f"Healthy Incremental Return: ROIC {target_check_roic:.1f}%.")
        else:
            concerns.append(f"Capital-Intensive Growth: Incremental ROIC is only {target_check_roic:.1f}%.")

        # Operating leverage & asset turnover
        if asset_turn >= 1.5:
            findings.append(f"High Fixed Asset Productivity: Asset turnover is {asset_turn:.2f}x.")
        elif asset_turn < 1.0:
            concerns.append(f"Sluggish Asset Utilization: Fixed asset turn is {asset_turn:.2f}x.")

        if sales_3y >= 18.0 and pat_3y >= 22.0:
            findings.append(f"Convex Operating Leverage: 3Y Sales CAGR {sales_3y:.1f}% translating into PAT CAGR {pat_3y:.1f}%.")
        elif sales_3y < 10.0:
            concerns.append(f"Subdued Growth Runway: 3Y Sales CAGR is {sales_3y:.1f}%.")

        # Phase 186: Order Book-to-Bill & Margin Floor
        order_book = cls._num(stock_data, "order_book", "order_book_cr", default=0.0)
        ann_rev = cls._num(stock_data, "total_revenue", "sales_latest", "revenue_ttm", default=1.0)
        opm = cls._num(stock_data, "opm", "operating_margin", default=15.0)
        if order_book > 0 and ann_rev > 0:
            raw_b2b = order_book / max(1.0, ann_rev)
            if raw_b2b >= 2.0:
                if opm < 12.0:
                    concerns.append(f"L1 Margin Risk: High Book-to-Bill ({raw_b2b:.2f}x) carries thin margin buffer ({opm:.1f}% < 12.0%).")
                else:
                    findings.append(f"High-Visibility Order Backlog: Book-to-Bill {raw_b2b:.2f}x with safe margin buffer ({opm:.1f}%).")

        # Phase 186: Gated Preferential Allotment Quality
        pref_eval = stock_data.get("preferential_allotment_quality")
        if not pref_eval or not isinstance(pref_eval, dict):
            pref_eval = evaluate_preferential_allotment_quality(stock_data)
        if pref_eval.get("has_preferential_issue"):
            if pref_eval.get("is_positive_catalyst"):
                findings.append(f"High-Conviction Growth Capital: {pref_eval.get('actionable_insight')}")
            elif pref_eval.get("operator_risk_flag"):
                concerns.append(f"Operator Risk: {pref_eval.get('actionable_insight')}")

        if pat > 0 and cfo >= (0.75 * pat):
            findings.append(f"Disciplined Working Capital: CFO/PAT ratio is {cfo / max(1.0, pat):.2f}x.")
        elif pat > 0 and cfo < (0.50 * pat):
            concerns.append("Working Capital Drain: Operating cash conversion is under 50% of net profit.")

        if debt_eq > 0.80:
            concerns.append(f"Capex Leverage Burden: Debt/Equity is {debt_eq:.2f}x.")

        vote = "REJECT" if (target_check_roic < 10.0 and roce < 10.0) or debt_eq > 1.3 else ("CAUTION" if concerns else "APPROVE")
        weight = 90.0 if vote == "APPROVE" else (65.0 if vote == "CAUTION" else 35.0)

        return AgentOpinion(
            agent_name="Ashish Kacholia Lens",
            role="Capital Scalability, Incremental ROIC & Operating Leverage",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns
        )

    @classmethod
    def agrawal_inflection_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Agrawal's techno-funda framework: Earnings acceleration, delivery volume surge, and base breakouts."""
        pat_growth_latest = cls._num(stock_data, "pat_growth_latest", "pat_growth_yoy", default=20.0)
        pat_growth_3y = cls._num(stock_data, "pat_growth_3yr", default=15.0)
        vol_z = cls._num(stock_data, "volume_z_score", "vol_z", default=1.5)
        dtr = cls._num(stock_data, "delivery_turnover_5d", "dtr_5d", default=2.0)
        current_price = cls._num(stock_data, "current_price", "price", default=100.0)
        high_52w = cls._num(stock_data, "high_52w", default=current_price * 1.1)

        findings = []
        concerns = []

        # Fundamental Acceleration
        if pat_growth_latest >= 25.0:
            findings.append(f"Explosive Earnings Inflection: Latest quarter PAT growth +{pat_growth_latest:.1f}% (accelerating above 3Y {pat_growth_3y:.1f}%).")
        elif pat_growth_latest >= 15.0:
            findings.append(f"Solid PAT Inflection: Latest growth +{pat_growth_latest:.1f}%.")
        else:
            concerns.append(f"Lacking Operating Inflection: Latest PAT growth is only {pat_growth_latest:.1f}%.")

        # Technical Delivery Footprint Confirmation
        if vol_z >= 2.0 and dtr >= 2.0:
            findings.append(f"Heavy Institutional Accumulation: Volume Z-Score +{vol_z:.1f}s, Float Delivery Turnover {dtr:.1f}%.")
        elif vol_z >= 1.0:
            findings.append(f"Positive Accumulation Footprint: Volume Z-Score +{vol_z:.1f}s.")
        else:
            concerns.append("Muted Volume Participation: Price movement unconfirmed by institutional delivery expansion.")

        # Price Proximity to 52W High
        proximity_pct = ((high_52w - current_price) / max(1.0, high_52w)) * 100.0
        if proximity_pct <= 10.0:
            findings.append(f"Stage 2 Breakout Proximity: Trading within {proximity_pct:.1f}% of 52-week high.")
        elif proximity_pct > 25.0:
            concerns.append(f"Technical Lag: Trading {proximity_pct:.1f}% below 52-week high (overhead supply resistance).")

        vote = "REJECT" if (pat_growth_latest < 0.0 and pat_growth_3y < 5.0) else ("CAUTION" if concerns else "APPROVE")
        weight = 95.0 if vote == "APPROVE" else (65.0 if vote == "CAUTION" else 35.0)

        return AgentOpinion(
            agent_name="Mukul Agrawal Lens",
            role="Techno-Funda Operating Inflection & Volume Breakout",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns
        )

    @classmethod
    def raamdeo_agrawal_qglp_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Raamdeo Agrawal's QGLP framework: Quality of business & management, Growth, Longevity, and Price."""
        roce = cls._num(stock_data, "roce_latest", "roce_3yr", "roce", default=15.0)
        roe = cls._num(stock_data, "roe_latest", "roe", default=15.0)
        sales_3y = cls._num(stock_data, "sales_growth_3yr", "sales_growth_5yr", default=12.0)
        pat_growth = cls._num(stock_data, "pat_growth_latest", "pat_growth_3yr", default=15.0)
        pe = cls._num(stock_data, "pe_ratio", "pe", default=25.0)
        peg = round(pe / max(1.0, pat_growth), 2) if pat_growth > 0 else 99.0
        prom_hold = cls._num(stock_data, "promoter_holding", "promoter_holding_pct", default=50.0)
        pledge = cls._num(stock_data, "pledged_pct", "promoter_pledge_pct", default=0.0)
        debt_eq = cls._num(stock_data, "debt_to_equity", default=0.0)
        cfo = cls._num(stock_data, "cfo_last_year", default=0.0)
        pat = cls._num(stock_data, "net_profit_last_year", default=0.0)

        findings = []
        concerns = []

        # Q - Quality of Business & Management
        if roce >= 20.0 and roe >= 18.0:
            findings.append(f"Moated Capital Efficiency (Q): ROCE {roce:.1f}% & ROE {roe:.1f}% exceed Raamdeo's 20% hurdle.")
        elif roce < 13.0:
            concerns.append(f"Subpar Return Ratios (Q): ROCE of {roce:.1f}% indicates weak business moat.")

        if prom_hold >= 50.0 and pledge <= 5.0 and debt_eq <= 0.35:
            findings.append(f"Quality Management (Q): Promoter holding {prom_hold:.1f}%, near-zero pledge, conservative leverage (D/E {debt_eq:.2f}x).")
        elif pledge > 15.0 or debt_eq > 0.80:
            concerns.append(f"Governance/Solvency Drag: Pledge {pledge:.1f}%, D/E {debt_eq:.2f}x.")

        # G - Growth in Earnings
        if pat_growth >= 18.0 and sales_3y >= 14.0:
            findings.append(f"Strong Growth Engine (G): Trailing PAT growth +{pat_growth:.1f}% on 3Y sales CAGR {sales_3y:.1f}%.")
        elif pat_growth < 8.0:
            concerns.append(f"Sluggish Growth (G): Earnings growth (+{pat_growth:.1f}%) fails compounding benchmark.")

        # L - Longevity & Cash Conversion
        if pat > 0 and cfo >= 0.80 * pat:
            findings.append(f"Earnings Longevity (L): CFO/PAT ratio {cfo/max(1.0, pat):.2f}x validates cash compounding.")
        elif pat > 0 and cfo < 0.50 * pat:
            concerns.append("Poor Cash Realization (L): High accrual earnings without operating cash flow conversion.")

        # P - Price & PEG
        if peg <= 1.2:
            findings.append(f"Attractive Valuation (P): PEG ratio {peg:.2f}x offers significant margin of safety.")
        elif peg > 2.5 or pe > 70.0:
            concerns.append(f"Valuation Stretch (P): PEG {peg:.2f}x / P/E {pe:.1f}x prices in multi-year perfection.")

        vote = "REJECT" if (roce < 10.0 or debt_eq > 1.0 or pledge > 25.0) else ("CAUTION" if concerns else "APPROVE")
        weight = 92.0 if vote == "APPROVE" else (65.0 if vote == "CAUTION" else 30.0)

        return AgentOpinion(
            agent_name="Raamdeo Agrawal Lens",
            role="QGLP Framework: Quality, Growth, Longevity & Reasonable Price",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns
        )

    @classmethod
    def anil_lamba_balance_sheet_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Dr. Anil Lamba's rules: Romancing the Balance Sheet (Working capital discipline & ROCE leverage spread)."""
        curr_assets = cls._num(stock_data, "current_assets", default=0.0)
        curr_liab = cls._num(stock_data, "current_liabilities", default=0.0)
        raw_cr = cls._num(stock_data, "current_ratio", default=None)
        current_ratio = raw_cr if raw_cr is not None else (curr_assets / max(1.0, curr_liab) if curr_assets and curr_liab else 1.5)
        roce = cls._num(stock_data, "roce_latest", "roce", default=15.0)
        debt_eq = cls._num(stock_data, "debt_to_equity", default=0.0)
        interest_cov = cls._num(stock_data, "interest_coverage", default=5.0)
        cfo = cls._num(stock_data, "cfo_last_year", default=0.0)
        ebit = cls._num(stock_data, "ebit", "operating_profit", "net_profit_last_year", default=0.0)

        findings = []
        concerns = []

        # Rule 1: Working Capital Discipline (Current Ratio >= 1.33)
        if current_ratio >= 1.33:
            findings.append(f"Lamba Rule 1 Pass: Current ratio {current_ratio:.2f}x >= 1.33 (long-term funds finance working capital).")
        elif current_ratio < 1.0:
            concerns.append(f"Lamba Rule 1 Critical Breach: Current ratio {current_ratio:.2f}x < 1.0 (short-term funds diverted into fixed assets/deficit).")
        else:
            concerns.append(f"Working Capital Cushion Thin: Current ratio {current_ratio:.2f}x is below ideal 1.33 benchmark.")

        # Rule 2: Operating Return vs Cost of Debt (The Leverage Test)
        cost_of_debt = cls._num(stock_data, "cost_of_debt", default=9.5)
        spread = roce - cost_of_debt
        if spread >= 5.0:
            findings.append(f"Lamba Rule 2 Pass (Positive Spread): ROCE ({roce:.1f}%) exceeds cost of debt ({cost_of_debt:.1f}%) by +{spread:.1f}% (leverage creates shareholder wealth).")
        elif spread < 0.0 and debt_eq > 0.30:
            concerns.append(f"Lamba Rule 2 Destructive Leverage: ROCE ({roce:.1f}%) is LESS than cost of debt ({cost_of_debt:.1f}%) by {spread:.1f}% on D/E {debt_eq:.2f}x.")
        else:
            findings.append(f"Moderate Leverage Spread: ROCE-Debt Cost spread is {spread:.1f}%.")

        # Rule 3: Cash Conversion Tracking
        if cfo > 0 and (ebit <= 0 or cfo >= 0.70 * ebit):
            findings.append(f"Clean Operating Cash Realization: CFO (Rs {cfo:.1f} Cr) confirms operating profit velocity.")
        elif cfo < 0 and ebit > 0:
            concerns.append("Paper Profit Red Flag: Negative operating cash flow despite positive EBIT (profits trapped in working capital).")

        vote = "REJECT" if (current_ratio < 1.0 or (spread < 0 and debt_eq > 0.60) or interest_cov < 1.5) else ("CAUTION" if concerns else "APPROVE")
        weight = 95.0 if vote == "APPROVE" else (60.0 if vote == "CAUTION" else 25.0)

        return AgentOpinion(
            agent_name="Dr. Anil Lamba Lens",
            role="Romancing the Balance Sheet: Working Capital & Financial Leverage Spread",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns
        )

    @classmethod
    def sushil_kedia_techno_cycle_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Sushil Kedia's technical geometry: Elliott wave cycles, moving average alignment & risk-reward geometry."""
        price = cls._num(stock_data, "current_price", "price", default=100.0)
        ema_50 = cls._num(stock_data, "ema_50", "ema_20", default=price * 0.98)
        ema_200 = cls._num(stock_data, "ema_200", default=price * 0.92)
        rsi = cls._num(stock_data, "rsi_14", "rsi", default=55.0)
        vol_z = cls._num(stock_data, "volume_z_score", "vol_z", default=1.2)
        high_52w = cls._num(stock_data, "high_52w", default=price * 1.1)
        runup_15d = cls._num(stock_data, "runup_15d_pct", "runup_pct", default=0.0)
        stop_loss_val = cls._num(stock_data, "stop_loss", "technical_stop_loss", default=None)
        target_val = cls._num(stock_data, "target_price", "technical_target_1", default=None)

        findings = []
        concerns = []

        # Market Geometry & Elliott Wave Trend Alignment
        if price >= ema_50 and ema_50 >= ema_200:
            findings.append(f"Bullish Geometric Alignment: Price (Rs {price:.1f}) > 50 EMA > 200 EMA (Stage 2 / Wave 3-5 Impulse).")
        elif price < ema_200:
            concerns.append(f"Broken Market Geometry: Price (Rs {price:.1f}) below 200 EMA (Stage 4 / Wave C Correction).")
        else:
            findings.append("Intermediate Consolidation: Price holding between 50 and 200 EMA.")

        # Momentum & Divergence Check
        if 45.0 <= rsi <= 68.0:
            findings.append(f"Constructive Wave Momentum: RSI(14) at {rsi:.1f} in healthy impulse accumulation zone.")
        elif rsi > 78.0:
            concerns.append(f"Overextended Climax Warning: RSI at {rsi:.1f} (late-stage Wave 5 exhaustion / distribution risk).")
        elif rsi < 35.0:
            concerns.append(f"Severe Negative Momentum: RSI at {rsi:.1f} (falling knife / ongoing liquidation).")

        # Exhaustion Runup Gate
        if runup_15d >= 25.0:
            concerns.append(f"Exhaustion Climax Warning: Stock extended >25% in 15 sessions (+{runup_15d:.1f}%); late-stage Wave 5 blow-off risk.")

        # Asymmetric Risk-Reward (Reward/Risk >= 3:1)
        rr_ratio = None
        if stop_loss_val is not None and target_val is not None:
            risk = max(0.1, price - float(stop_loss_val))
            reward = max(0.0, float(target_val) - price)
            rr_ratio = reward / risk
            if rr_ratio >= 3.0:
                findings.append(f"Asymmetric R:R Geometry: Reward/Risk {rr_ratio:.2f}:1 fulfills Kedia 3:1 hurdle.")
            elif rr_ratio < 1.5:
                concerns.append(f"Poor Risk-to-Reward Geometry: R:R ratio {rr_ratio:.2f}:1 fails asymmetric 3:1 hurdle.")
        else:
            stop_dist = max(0.0, ((price - ema_50) / max(1.0, price)) * 100.0)
            upside_room = max(0.0, ((high_52w * 1.2 - price) / max(1.0, price)) * 100.0)
            if stop_dist <= 10.0 and upside_room >= 25.0:
                findings.append(f"Asymmetric R:R Geometry: Favorable stop distance {stop_dist:.1f}% with upside runway {upside_room:.1f}% (R:R >= 3:1).")
            elif stop_dist > 18.0:
                concerns.append(f"Poor Risk Geometry: Stop-loss distance ({stop_dist:.1f}%) exceeds prudent 10% risk budget.")

        if vol_z >= 1.5:
            findings.append(f"Impulse Volume Footprint: Volume Z-score +{vol_z:.1f}s confirms institutional participation.")

        is_reject = (price < (ema_200 * 0.95)) or (runup_15d >= 30.0) or (rr_ratio is not None and rr_ratio < 1.2)
        vote = "REJECT" if is_reject else ("CAUTION" if concerns else "APPROVE")
        weight = 90.0 if vote == "APPROVE" else (65.0 if vote == "CAUTION" else 35.0)

        return AgentOpinion(
            agent_name="Sushil Kedia Lens",
            role="Technical Market Geometry, Elliott Waves & Asymmetric Risk-Reward",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns
        )

    @classmethod
    def akash_bhanshali_cashflow_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Akash Bhanshali's Enam-style high-conviction compounding: Fortress balance sheet, cash surpluses & self-funded reinvestment."""
        debt_eq = cls._num(stock_data, "debt_to_equity", default=0.0)
        cfo = cls._num(stock_data, "cfo_last_year", "cfo_cr", default=0.0)
        pat = cls._num(stock_data, "net_profit_last_year", "pat_cr", default=0.0)
        capex = cls._num(stock_data, "capex_last_year", default=0.0)
        raw_fcf = cls._num(stock_data, "fcf_last_year", default=None)
        fcf = raw_fcf if raw_fcf is not None else (cfo - capex)
        roce = cls._num(stock_data, "roce_latest", "roce_3yr", default=15.0)
        prom_hold = cls._num(stock_data, "promoter_holding", "promoter_holding_pct", default=55.0)
        pledge = cls._num(stock_data, "pledged_pct", default=0.0)

        findings = []
        concerns = []

        # Solvency Fortress & Net Cash
        if debt_eq <= 0.15:
            findings.append(f"Net-Cash Fortress: Debt-to-Equity is {debt_eq:.2f}x (negligible leverage, immune to interest rate hikes).")
        elif debt_eq > 0.40:
            concerns.append(f"Leverage Discomfort: Debt/Equity {debt_eq:.2f}x exceeds Bhanshali's conservative threshold.")

        # Cash Compounding & FCF
        if pat > 0 and cfo >= pat:
            findings.append(f"Cash Conversion Champion: CFO (Rs {cfo:.1f} Cr) >= PAT (Rs {pat:.1f} Cr) with 100%+ cash conversion.")
        elif cfo <= 0:
            concerns.append(f"Cash Drain: Operating CFO (Rs {cfo:.1f} Cr) is negative; cash destruction violates fortress criteria.")
        elif pat > 0 and cfo < 0.60 * pat:
            concerns.append("Weak Cash Yield: Operating cash flow conversion trails reported profit.")

        if fcf > 0:
            findings.append(f"Self-Funded Growth: Generates positive Free Cash Flow (Rs {fcf:.1f} Cr) after funding growth capex.")
        else:
            concerns.append("Negative Free Cash Flow: Capex requirements exceed operating cash generation.")

        # High Return on Reinvestment
        if roce >= 20.0:
            findings.append(f"High Reinvestment Rate: ROCE {roce:.1f}% ensures rapid internal equity compounding.")
        elif roce < 12.0:
            concerns.append(f"Low Asset Productivity: ROCE {roce:.1f}% below hurdle.")

        if prom_hold >= 50.0 and pledge == 0.0:
            findings.append(f"Unencumbered Skin-in-the-Game: Promoter holding {prom_hold:.1f}% with zero encumbrance.")

        vote = "REJECT" if (debt_eq > 0.80 or roce < 10.0 or pledge > 20.0 or cfo <= 0) else ("CAUTION" if concerns else "APPROVE")
        weight = 94.0 if vote == "APPROVE" else (65.0 if vote == "CAUTION" else 30.0)

        return AgentOpinion(
            agent_name="Akash Bhanshali Lens",
            role="Cash-Surplus Balance Sheet & High-Conviction Reinvestment Compounder",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns
        )

    @classmethod
    def madhusudan_kela_macro_turnaround_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Madhusudan Kela's MKVentures framework: Macro catalysts, sector tailwinds & asymmetric turnaround inflections."""
        pat_growth_latest = cls._num(stock_data, "pat_growth_latest", "pat_growth_yoy", default=15.0)
        opm = cls._num(stock_data, "opm", "operating_margin", "operating_margin_latest", default=14.0)
        opm_prev = cls._num(stock_data, "operating_margin_prev_yr", default=None)
        debt_eq = cls._num(stock_data, "debt_to_equity", default=0.2)
        cwip = cls._num(stock_data, "cwip", "cwip_cr", default=0.0)
        cap_emp = cls._num(stock_data, "capital_employed", default=100.0)
        sector = str(stock_data.get("sector") or stock_data.get("industry") or "").lower()
        ebitda_momentum = str(stock_data.get("quarterly_ebitda_momentum") or "").upper()
        has_macro = stock_data.get("has_macro_tailwind")

        findings = []
        concerns = []

        # Macro Capex Alignment
        macro_themes = ["capital goods", "defense", "defence", "infrastructure", "infra", "power", "railway", "engineering", "manufacturing", "electronics", "renewable"]
        is_macro_aligned = (has_macro is True) or (has_macro is None and any(t in sector for t in macro_themes)) or bool(stock_data.get("is_macro_aligned"))

        if is_macro_aligned:
            findings.append("Macro Priority Alignment: Operating in government capex/PLI priority sector.")
        else:
            concerns.append("Lack of Macro Catalyst: Non-priority thematic sector without macro tailwinds.")

        # Capacity Inflection / Operating Leverage Kick
        cwip_ratio = (cwip / max(1.0, cap_emp)) * 100.0
        if cwip_ratio >= 15.0:
            findings.append(f"Upcoming Capacity Catalyst: CWIP is {cwip_ratio:.1f}% of capital base, priming operational expansion.")

        # Operating Margin & EBITDA Inflection Momentum
        if opm_prev is not None and float(opm_prev) > 0 and opm < float(opm_prev) - 4.0:
            concerns.append(f"Operating Margin Compression: Margin contracted from {float(opm_prev):.1f}% to {opm:.1f}%.")
        
        if ebitda_momentum == "DECELERATING":
            concerns.append("Operating Deceleration: Quarterly EBITDA momentum is decelerating.")

        if pat_growth_latest >= 25.0:
            findings.append(f"Operational Leverage Kick: PAT accelerating at +{pat_growth_latest:.1f}% YoY.")
        elif pat_growth_latest < 5.0:
            concerns.append(f"Lacking Turnaround Traction: Trailing earnings growth (+{pat_growth_latest:.1f}%) lacks inflection momentum.")

        # Solvency Safety Buffer
        if debt_eq <= 0.60:
            findings.append(f"Prudent Solvency Buffer: Debt-to-Equity {debt_eq:.2f}x provides runway to endure cycle fluctuations.")
        elif debt_eq > 1.10:
            concerns.append(f"High Financial Overhang: D/E {debt_eq:.2f}x elevates downside risk if cycle turns.")

        is_reject = (debt_eq > 1.40 and pat_growth_latest < 0) or (ebitda_momentum == "DECELERATING" and not is_macro_aligned)
        vote = "REJECT" if is_reject else ("CAUTION" if concerns else "APPROVE")
        weight = 90.0 if vote == "APPROVE" else (65.0 if vote == "CAUTION" else 35.0)

        return AgentOpinion(
            agent_name="Madhusudan Kela Lens",
            role="Macro Sector Catalysts, Operating Leverage & Asymmetric Turnarounds",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns
        )

    @classmethod
    def prashant_jain_contrarian_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Prashant Jain's 3-3-3 rule & contrarian value: Durable business moat, low multiple & anti-bubble discipline."""
        pe = cls._num(stock_data, "pe_ratio", "pe", default=20.0)
        roce = cls._num(stock_data, "roce_latest", "roce_3yr", default=16.0)
        debt_eq = cls._num(stock_data, "debt_to_equity", default=0.2)
        cfo = cls._num(stock_data, "cfo_last_year", default=0.0)
        has_moat = bool(stock_data.get("has_moat") or stock_data.get("is_market_leader") or roce >= 18.0)

        findings = []
        concerns = []

        # 3-3-3 Contrarian Valuation Discipline
        if pe <= 25.0 and has_moat:
            findings.append(f"Contrarian Value Sweet-Spot: Moated market leader trading at reasonable valuation (P/E {pe:.1f}x).")
        elif pe > 60.0:
            concerns.append(f"Euphoric Valuation Bubble: P/E {pe:.1f}x violates Prashant Jain's strict bubble-avoidance discipline.")
        else:
            findings.append(f"Fair Valuation Range: P/E {pe:.1f}x within acceptable institutional limits.")

        # Moat & Cycle-Tested ROCE
        if roce >= 18.0:
            findings.append(f"Cycle-Tested Moat: ROCE {roce:.1f}% indicates enduring competitive advantage.")
        elif roce < 12.0:
            concerns.append(f"Weak Economic Moat: Capital efficiency is only {roce:.1f}%.")

        # Balance Sheet Stamina (3-5 Year Horizon)
        if debt_eq <= 0.35:
            findings.append(f"Sturdy Balance Sheet: D/E {debt_eq:.2f}x ensures multi-year staying power.")
        elif debt_eq > 0.75:
            concerns.append(f"Debt Load Drag: Debt/Equity {debt_eq:.2f}x dampens long-term compounding.")

        if cfo > 0:
            findings.append(f"Authentic Cash Generator: Operating cash flow Rs {cfo:.1f} Cr confirms economic value addition.")

        vote = "REJECT" if (pe >= 75.0 or (roce < 10.0 and debt_eq > 0.80)) else ("CAUTION" if concerns else "APPROVE")
        weight = 92.0 if vote == "APPROVE" else (65.0 if vote == "CAUTION" else 30.0)

        return AgentOpinion(
            agent_name="Prashant Jain Lens",
            role="3P Investment Managers (Ex-HDFC AMC) — Contrarian Value, 3-3-3 Discipline & Moated FCF",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns
        )

    @classmethod
    def quant_mf_vlrt_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Quant MF (Sandeep Tandon) VLRT Framework: Valuation, Liquidity Z-score, Risk & Timing inflection."""
        pe = cls._num(stock_data, "pe_ratio", default=24.0)
        vol_z = cls._num(stock_data, "volume_z_score", default=1.2)
        deliv_turn = cls._num(stock_data, "delivery_turnover_5d", default=1.5)
        debt_eq = cls._num(stock_data, "debt_to_equity", default=0.3)
        price = cls._num(stock_data, "current_price", "price", default=100.0)
        high_52w = cls._num(stock_data, "high_52w", default=120.0)
        proximity = (price / high_52w) if high_52w > 0 else 0.85

        findings, concerns = [], []
        if vol_z >= 1.5 or deliv_turn >= 2.0:
            findings.append(f"VLRT Liquidity Expansion: Volume Z={vol_z:.1f}, Delivery Turnover={deliv_turn:.1f}x signals institutional accumulation.")
        else:
            concerns.append(f"Muted Liquidity Impulse: Volume Z={vol_z:.1f} awaits VLRT liquidity ignition.")
        if pe <= 35.0 and debt_eq <= 0.60:
            findings.append(f"Balanced Risk & Valuation: P/E {pe:.1f}x with D/E {debt_eq:.2f}x.")
        elif pe > 65.0:
            concerns.append(f"VLRT Valuation Stretch: P/E {pe:.1f}x raises euphoric timing risk.")
        if proximity >= 0.80:
            findings.append(f"Adaptive Timing Strength: Trading at {proximity*100:.0f}% of 52W high.")

        vote = "REJECT" if (pe > 75.0 and vol_z < 0.5) else ("CAUTION" if concerns else "APPROVE")
        weight = 87.0 if vote == "APPROVE" else (62.0 if vote == "CAUTION" else 34.0)
        return AgentOpinion(
            agent_name="Quant MF (VLRT) Lens",
            role="Quant Mutual Fund (Sandeep Tandon) — Adaptive Valuation, Liquidity, Risk & Timing",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns,
        )

    @classmethod
    def motilal_mf_higrowth_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Motilal Oswal MF Active Desk: Hi-Quality Hi-Growth earnings compounding (>20%)."""
        sales_g = cls._num(stock_data, "sales_growth_3yr", default=18.0)
        pat_g = cls._num(stock_data, "pat_growth_3yr", default=20.0)
        roce = cls._num(stock_data, "roce_latest", "roce_3yr", default=18.0)
        pe = cls._num(stock_data, "pe_ratio", default=28.0)

        findings, concerns = [], []
        if pat_g >= 20.0 and sales_g >= 15.0:
            findings.append(f"Hi-Growth Compounding: 3Y Sales +{sales_g:.1f}%, PAT +{pat_g:.1f}%.")
        else:
            concerns.append(f"Sub-Threshold Growth: Sales {sales_g:.1f}% / PAT {pat_g:.1f}% below 20% momentum hurdle.")
        if roce >= 18.0:
            findings.append(f"Quality Capital Efficiency: ROCE {roce:.1f}% validates durable economic profit.")
        else:
            concerns.append(f"Modest ROCE ({roce:.1f}%) below Hi-Quality threshold.")

        vote = "REJECT" if (pat_g < 8.0 and roce < 12.0) else ("CAUTION" if concerns or pe > 80.0 else "APPROVE")
        weight = 88.0 if vote == "APPROVE" else (63.0 if vote == "CAUTION" else 35.0)
        return AgentOpinion(
            agent_name="Motilal Oswal MF Lens",
            role="Motilal Oswal MF Active Desk (Niket Shah / Ajay Khandelwal) — Hi-Quality Hi-Growth",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns,
        )

    @classmethod
    def hdfc_mf_active_garp_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Active HDFC MF Desk (Chirag Setalvad / Roshi Jain): Disciplined GARP & balance sheet durability."""
        pe = cls._num(stock_data, "pe_ratio", default=22.0)
        pat_g = cls._num(stock_data, "pat_growth_3yr", default=18.0)
        roce = cls._num(stock_data, "roce_latest", default=18.0)
        debt_eq = cls._num(stock_data, "debt_to_equity", default=0.25)
        peg = (pe / pat_g) if pat_g > 0 else 3.0

        findings, concerns = [], []
        if peg <= 1.5 and roce >= 16.0:
            findings.append(f"HDFC Active GARP Sweet-Spot: PEG {peg:.2f}x with ROCE {roce:.1f}%.")
        elif peg > 2.5 or pe > 55.0:
            concerns.append(f"Valuation Margin Eroded: PEG {peg:.2f}x / P/E {pe:.1f}x leaves thin margin of safety.")
        if debt_eq <= 0.45:
            findings.append(f"Prudent Leverage: D/E {debt_eq:.2f}x.")
        else:
            concerns.append(f"Balance Sheet Leverage ({debt_eq:.2f}x) raises cycle risk.")

        vote = "REJECT" if (pe > 75.0 or (roce < 10.0 and debt_eq > 0.8)) else ("CAUTION" if concerns else "APPROVE")
        weight = 89.0 if vote == "APPROVE" else (64.0 if vote == "CAUTION" else 34.0)
        return AgentOpinion(
            agent_name="HDFC MF Active GARP Lens",
            role="HDFC Mutual Fund Active Desk (Chirag Setalvad / Roshi Jain) — Disciplined GARP",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns,
        )

    @classmethod
    def sbi_mf_dii_anchor_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates SBI MF Active Desk (R. Srinivasan / Dinesh Balachandran): Institutional scale, CFO stamina & liquidity."""
        mcap = cls._num(stock_data, "market_cap_cr", "market_cap", default=5000.0)
        if mcap > 5_000_000.0:
            mcap = mcap / 1e7
        cfo = cls._num(stock_data, "cfo_last_year", default=0.0)
        roce = cls._num(stock_data, "roce_latest", default=16.0)

        findings, concerns = [], []
        if mcap >= 5000.0:
            findings.append(f"Institutional Capacity Fit: Market cap Rs {mcap:.0f} Cr supports flagship DII deployment.")
        else:
            concerns.append(f"DII Liquidity Constraint: Market cap Rs {mcap:.0f} Cr below Rs 5,000 Cr institutional depth threshold.")
        if cfo > 0 and roce >= 15.0:
            findings.append(f"Cash & Capital Discipline: Positive CFO Rs {cfo:.1f} Cr and ROCE {roce:.1f}%.")
        else:
            concerns.append("Sub-institutional cash conversion or ROCE < 15%.")

        vote = "REJECT" if (cfo <= 0 and roce < 10.0) else ("CAUTION" if concerns else "APPROVE")
        weight = 88.0 if vote == "APPROVE" else (62.0 if vote == "CAUTION" else 36.0)
        return AgentOpinion(
            agent_name="SBI MF Anchor Lens",
            role="SBI Mutual Fund Active Desk (R. Srinivasan / Dinesh Balachandran) — DII Liquidity & Quality",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns,
        )

    @classmethod
    def sunil_singhania_meets_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Sunil Singhania (Abakkus) MEETS Framework: Management, Earnings >15%, Events, Timing & Structural ROE."""
        roe = cls._num(stock_data, "roe_latest", default=17.0)
        pat_g = cls._num(stock_data, "pat_growth_3yr", default=18.0)
        pe = cls._num(stock_data, "pe_ratio", default=22.0)
        prom = cls._num(stock_data, "promoter_holding", default=50.0)

        findings, concerns = [], []
        if roe >= 15.0 and pat_g >= 15.0:
            findings.append(f"MEETS Structural Threshold Met: ROE {roe:.1f}% with 3Y PAT growth {pat_g:.1f}%.")
        else:
            concerns.append(f"Earnings/ROE Lag: ROE {roe:.1f}% / PAT growth {pat_g:.1f}% below MEETS 15%+15% floor.")
        if pe <= 30.0 and prom >= 45.0:
            findings.append(f"Abakkus Valuation & Alignment: P/E {pe:.1f}x with {prom:.1f}% promoter skin-in-game.")
        elif pe > 50.0:
            concerns.append(f"Timing/Valuation Discipline Breach: P/E {pe:.1f}x leaves little upside re-rating room.")

        vote = "REJECT" if (pe > 70.0 or roe < 10.0) else ("CAUTION" if concerns else "APPROVE")
        weight = 89.0 if vote == "APPROVE" else (64.0 if vote == "CAUTION" else 35.0)
        return AgentOpinion(
            agent_name="Sunil Singhania (Abakkus) Lens",
            role="Abakkus Asset Manager (MEETS Framework) — Mid/Small-Cap Structural Alpha",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns,
        )

    @classmethod
    def kenneth_andrade_capcycle_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Kenneth Andrade (Old Bridge Capital) Capital-Cycle Philosophy: Low debt, asset turns & cycle inflection."""
        debt_eq = cls._num(stock_data, "debt_to_equity", default=0.25)
        asset_turn = cls._num(stock_data, "asset_turnover", default=1.4)
        cfo = cls._num(stock_data, "cfo_last_year", default=0.0)

        findings, concerns = [], []
        if asset_turn >= 1.2 and debt_eq <= 0.35:
            findings.append(f"Capital-Cycle Survivor Profile: Asset turnover {asset_turn:.2f}x with lean D/E {debt_eq:.2f}x.")
        else:
            concerns.append(f"Capital Intensity / Leverage Risk: Asset turn {asset_turn:.2f}x, D/E {debt_eq:.2f}x.")
        if cfo > 0:
            findings.append(f"Downcycle Cash Generation: CFO Rs {cfo:.1f} Cr enables market-share capture.")
        else:
            concerns.append("Negative operating cash flow impairs capital-cycle survivability.")

        vote = "REJECT" if (debt_eq > 1.0 and cfo <= 0) else ("CAUTION" if concerns else "APPROVE")
        weight = 88.0 if vote == "APPROVE" else (63.0 if vote == "CAUTION" else 35.0)
        return AgentOpinion(
            agent_name="Kenneth Andrade (Old Bridge) Lens",
            role="Old Bridge Capital — Capital-Cycle Inflection & Lean Balance Sheet Efficiency",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns,
        )

    @classmethod
    def pulak_prasad_nalanda_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Pulak Prasad (Nalanda India Fund) Evolutionary Value: High ROCE (>20%), zero debt & durable moat."""
        roce = cls._num(stock_data, "roce_3yr", "roce_latest", default=20.0)
        debt_eq = cls._num(stock_data, "debt_to_equity", default=0.1)
        pledged = cls._num(stock_data, "pledged_pct", default=0.0)

        findings, concerns = [], []
        if roce >= 20.0 and debt_eq <= 0.15:
            findings.append(f"Nalanda Evolutionary Quality: 3Y ROCE {roce:.1f}% with virtually debt-free balance sheet (D/E {debt_eq:.2f}x).")
        else:
            concerns.append(f"Fails Nalanda Capital Filter: ROCE {roce:.1f}% (<20%) or leverage D/E {debt_eq:.2f}x (>0.15x).")
        if pledged > 0.0:
            concerns.append(f"Governance Elimination: Promoter pledge ({pledged:.1f}%) violates zero-compromise integrity filter.")

        vote = "REJECT" if (roce < 14.0 or debt_eq > 0.50 or pledged > 5.0) else ("CAUTION" if concerns else "APPROVE")
        weight = 92.0 if vote == "APPROVE" else (60.0 if vote == "CAUTION" else 28.0)
        return AgentOpinion(
            agent_name="Pulak Prasad (Nalanda) Lens",
            role="Nalanda India Fund — Evolutionary High-ROCE Zero-Debt Permanent Owners",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns,
        )

    @classmethod
    def rajeev_thakkar_ppfas_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Rajeev Thakkar (PPFAS) Philosophy: Owner earnings, FCF yield, governance purity & downside margin of safety."""
        cfo = cls._num(stock_data, "cfo_last_year", default=0.0)
        raw_fcf = cls._num(stock_data, "fcf_last_year", default=None)
        fcf = raw_fcf if raw_fcf is not None else cfo * 0.6
        pe = cls._num(stock_data, "pe_ratio", default=22.0)
        pledged = cls._num(stock_data, "pledged_pct", default=0.0)

        findings, concerns = [], []
        if fcf > 0 and pe <= 30.0:
            findings.append(f"PPFAS Downside Protection: Positive FCF Rs {fcf:.1f} Cr at reasonable P/E {pe:.1f}x.")
        elif pe > 50.0 or fcf <= 0:
            concerns.append(f"Insufficient Margin of Safety: P/E {pe:.1f}x or FCF Rs {fcf:.1f} Cr.")
        if pledged == 0.0:
            findings.append("Zero Promoter Pledge Governance Hygiene.")
        else:
            concerns.append(f"Promoter Pledging ({pledged:.1f}%) triggers governance caution.")

        vote = "REJECT" if (pledged > 10.0 or (fcf <= 0 and pe > 45.0)) else ("CAUTION" if concerns else "APPROVE")
        weight = 90.0 if vote == "APPROVE" else (63.0 if vote == "CAUTION" else 32.0)
        return AgentOpinion(
            agent_name="Rajeev Thakkar (PPFAS) Lens",
            role="Parag Parikh Flexi Cap (PPFAS) — Downside Protection, FCF & Governance Purity",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns,
        )

    @classmethod
    def sankaran_naren_cycle_vector(cls, symbol: str, stock_data: Dict[str, Any]) -> AgentOpinion:
        """Evaluates Sankaran Naren's contrarian cycle allocation: Mean reversion, deep value percentiles & margin of safety."""
        pb = cls._num(stock_data, "pb_ratio", "price_to_book", default=2.5)
        pe = cls._num(stock_data, "pe_ratio", default=20.0)
        interest_cov = cls._num(stock_data, "interest_coverage", default=4.5)
        debt_eq = cls._num(stock_data, "debt_to_equity", default=0.3)

        findings = []
        concerns = []

        # Counter-Cyclical Valuation
        if pb <= 2.0 or pe <= 16.0:
            findings.append(f"Counter-Cyclical Deep Value: P/B {pb:.2f}x / P/E {pe:.1f}x at historical cyclical discount.")
        elif pb > 6.0 and pe > 45.0:
            concerns.append(f"Late-Cycle Euphoria Risk: P/B {pb:.2f}x / P/E {pe:.1f}x vulnerable to sharp mean reversion.")
        else:
            findings.append(f"Mid-Cycle Valuation: P/B {pb:.2f}x, P/E {pe:.1f}x.")

        # Staying Power to Survive Downcycle
        if interest_cov >= 3.5 and debt_eq <= 0.50:
            findings.append(f"Resilient Cyclical Stamina: Interest coverage {interest_cov:.1f}x with moderate D/E {debt_eq:.2f}x.")
        elif interest_cov < 2.0:
            concerns.append(f"Trough Solvency Strain: Interest coverage ({interest_cov:.1f}x) leaves little buffer for downcycles.")

        vote = "REJECT" if ((pb > 7.0 and pe > 50.0) or interest_cov < 1.5) else ("CAUTION" if concerns else "APPROVE")
        weight = 90.0 if vote == "APPROVE" else (65.0 if vote == "CAUTION" else 35.0)

        return AgentOpinion(
            agent_name="Sankaran Naren Lens",
            role="Contrarian Cycle Allocation, Mean Reversion & Multi-Year Valuation Percentiles",
            vote=vote,
            conviction_weight=weight,
            key_findings=findings,
            risk_concerns=concerns
        )


    @classmethod
    def evaluate_ace_investor_committee(
        cls,
        symbol: str,
        stock_data: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Runs the simulated Indian Ace Investor (Kedia, Kacholia, Agrawal) committee debate."""
        import os
        is_offline = os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true"
        norm_sym = normalize_symbol(symbol)
        clean_sym = norm_sym.replace(".NS", "").replace(".BO", "").upper()

        data = stock_data
        if not data:
            try:
                from app.services.data_ingestion.screener_connector import ScreenerCloudConnector
                data = ScreenerCloudConnector.get_company_fundamentals(clean_sym)
            except Exception:
                data = None

        if not data:
            if is_offline:
                data = {
                    "symbol": clean_sym,
                    "market_cap": 2500.0,
                    "promoter_holding": 58.0,
                    "pledged_pct": 0.0,
                    "debt_to_equity": 0.15,
                    "roce_latest": 24.0,
                    "roce_3yr": 22.0,
                    "incremental_roic": 26.0,
                    "asset_turnover": 1.8,
                    "sales_growth_3yr": 28.0,
                    "pat_growth_3yr": 35.0,
                    "pat_growth_latest": 42.0,
                    "cfo_last_year": 180.0,
                    "net_profit_last_year": 140.0,
                    "capex_last_year": 40.0,
                    "fcf_last_year": 140.0,
                    "volume_z_score": 2.2,
                    "delivery_turnover_5d": 3.1,
                    "current_price": 450.0,
                    "high_52w": 475.0,
                }
            else:
                return {
                    "symbol": clean_sym,
                    "committee_decision": "ABSTAIN_DATA_INSUFFICIENT",
                    "consensus_conviction_score": 0.0,
                    "agent_opinions": [],
                    "ic_memo": f"=== ACE INVESTOR BOARDROOM MEMO: {clean_sym} ===\nFINAL COMMITTEE DECISION: ABSTAIN_DATA_INSUFFICIENT\n\nAbstaining due to unobserved fundamental data.",
                    "meta": create_meta_header(source="Ace Investor Virtual Committee")
                }

        # 1. Execute all 3 Ace Investor Vectors
        kedia = cls.kedia_smile_vector(clean_sym, data)
        kacholia = cls.kacholia_scalability_vector(clean_sym, data)
        agrawal = cls.agrawal_inflection_vector(clean_sym, data)

        opinions = [kedia, kacholia, agrawal]

        # 2. Execute Skill 42 Four-Lens Synthesis
        from app.services.research.genai_redteam_service import GenAIRedTeamService
        skill42_synthesis = GenAIRedTeamService.synthesize_four_lens_evidence(clean_sym, data)

        # 3. Consensus & Sweet-Spot Resolution
        approve_count = sum(1 for op in opinions if op.vote == "APPROVE")
        caution_count = sum(1 for op in opinions if op.vote == "CAUTION")
        reject_count = sum(1 for op in opinions if op.vote == "REJECT")
        avg_conviction = sum(op.conviction_weight for op in opinions) / len(opinions)

        has_fatal_red_flag = any("CRITICAL" in rf for rf in skill42_synthesis.get("red_flags", []))

        if reject_count >= 2 or has_fatal_red_flag or avg_conviction < 50.0:
            committee_decision = "REJECT_INVESTMENT"
        elif approve_count == 3:
            committee_decision = "TRIPLE_CONVICTION_MULTIBAGGER"
        elif kedia.vote == "APPROVE" and kacholia.vote == "APPROVE":
            committee_decision = "KEDIA_KACHOLIA_STRUCTURAL_COMPOUNDER"
        elif agrawal.vote == "APPROVE" and kacholia.vote == "APPROVE":
            committee_decision = "AGRAWAL_KACHOLIA_GROWTH_MOMENTUM"
        elif kedia.vote == "APPROVE":
            committee_decision = "KEDIA_COMPOUNDER"
        elif kacholia.vote == "APPROVE":
            committee_decision = "KACHOLIA_SCALABILITY_PLAY"
        elif agrawal.vote == "APPROVE":
            committee_decision = "AGRAWAL_MOMENTUM_INFLECTION"
        else:
            committee_decision = "CAUTION_WATCHLIST"

        # 4. Generate Structured IC Memo
        ic_memo_lines = [
            f"=== ACE INVESTOR BOARDROOM (IC) MEMO: {clean_sym} ===",
            f"FINAL COMMITTEE DECISION: {committee_decision} (Consensus Weight: {avg_conviction:.1f}/100)",
            f"VOTE BREAKDOWN: {approve_count} APPROVE | {caution_count} CAUTION | {reject_count} REJECT\n",
            "--- INVESTOR DEBATE FINDINGS ---"
        ]

        for op in opinions:
            ic_memo_lines.append(f"[{op.agent_name} ({op.role})] -> Vote: {op.vote} (Weight: {op.conviction_weight:.0f})")
            for f in op.key_findings:
                ic_memo_lines.append(f"  + FINDING: {f}")
            for r in op.risk_concerns:
                ic_memo_lines.append(f"  - RISK: {r}")

        if skill42_synthesis.get("red_flags"):
            ic_memo_lines.append("\n--- SKILL 42 RED FLAGS ---")
            for rf in skill42_synthesis["red_flags"]:
                ic_memo_lines.append(f"  ! FLAG: {rf}")

        if skill42_synthesis.get("contradictions"):
            ic_memo_lines.append("\n--- CONTRADICTIONS ---")
            for c in skill42_synthesis["contradictions"]:
                ic_memo_lines.append(f"  ~ CONTRADICTION: {c}")

        ic_memo_text = "\n".join(ic_memo_lines)

        return {
            "symbol": clean_sym,
            "committee_decision": committee_decision,
            "consensus_conviction_score": round(avg_conviction, 1),
            "vote_summary": {
                "approve": approve_count,
                "caution": caution_count,
                "reject": reject_count
            },
            "agent_opinions": [
                {
                    "agent_name": op.agent_name,
                    "role": op.role,
                    "vote": op.vote,
                    "conviction_weight": op.conviction_weight,
                    "key_findings": op.key_findings,
                    "risk_concerns": op.risk_concerns
                }
                for op in opinions
            ],
            "skill42_four_lens_synthesis": skill42_synthesis,
            "ic_memo": ic_memo_text,
            "executed_at": get_ist_now_str(),
            "meta": create_meta_header(source=f"Ace Investor Virtual Committee ({clean_sym})")
        }

    @classmethod
    def evaluate_master_investor_council(
        cls,
        symbol: str,
        stock_data: Optional[Dict[str, Any]] = None,
        requested_members: Optional[List[str]] = None,
        include_extended_cohort: bool = False,
    ) -> Dict[str, Any]:
        """Runs the Master Investor Council debate (10 Core default vectors + optional Extended Institutional Cohort)."""
        import os
        is_offline = os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true"
        norm_sym = normalize_symbol(symbol)
        clean_sym = norm_sym.replace(".NS", "").replace(".BO", "").upper()

        data = stock_data
        if not data:
            try:
                from app.services.data_ingestion.screener_connector import ScreenerCloudConnector
                data = ScreenerCloudConnector.get_company_fundamentals(clean_sym)
            except Exception:
                data = None

        if not data:
            if is_offline:
                data = {
                    "symbol": clean_sym,
                    "market_cap": 2500.0,
                    "promoter_holding": 58.0,
                    "pledged_pct": 0.0,
                    "debt_to_equity": 0.15,
                    "roce_latest": 24.0,
                    "roce_3yr": 22.0,
                    "roe_latest": 21.0,
                    "incremental_roic": 26.0,
                    "asset_turnover": 1.8,
                    "sales_growth_3yr": 22.0,
                    "pat_growth_3yr": 25.0,
                    "pat_growth_latest": 28.0,
                    "cfo_last_year": 180.0,
                    "net_profit_last_year": 140.0,
                    "capex_last_year": 40.0,
                    "fcf_last_year": 140.0,
                    "volume_z_score": 2.2,
                    "delivery_turnover_5d": 3.1,
                    "current_price": 450.0,
                    "high_52w": 475.0,
                    "pe_ratio": 22.0,
                    "pb_ratio": 3.5,
                    "current_assets": 450.0,
                    "current_liabilities": 250.0,
                    "current_ratio": 1.80,
                    "interest_coverage": 10.0,
                    "sector": "Manufacturing",
                    "has_moat": True,
                }
            else:
                return {
                    "symbol": clean_sym,
                    "council_decision": "ABSTAIN_DATA_INSUFFICIENT",
                    "consensus_conviction_score": 0.0,
                    "active_members_count": 0,
                    "vote_summary": {
                        "approve": 0,
                        "caution": 0,
                        "reject": 0
                    },
                    "member_opinions": [],
                    "council_memo": f"=== MASTER INVESTOR COUNCIL MEMO: {clean_sym} ===\nFINAL DECISION: ABSTAIN_DATA_INSUFFICIENT\n\nAbstaining due to unobserved fundamental data.",
                    "executed_at": get_ist_now_str(),
                    "meta": create_meta_header(source="Master Investor Council")
                }

        # Core 10 default council vectors (preserved exact default count for backwards compatibility)
        CORE_VECTORS = {
            "VIJAY_KEDIA": lambda: cls.kedia_smile_vector(clean_sym, data),
            "ASHISH_KACHOLIA": lambda: cls.kacholia_scalability_vector(clean_sym, data),
            "MUKUL_AGRAWAL": lambda: cls.agrawal_inflection_vector(clean_sym, data),
            "RAAMDEO_AGRAWAL": lambda: cls.raamdeo_agrawal_qglp_vector(clean_sym, data),
            "ANIL_LAMBA": lambda: cls.anil_lamba_balance_sheet_vector(clean_sym, data),
            "SUSHIL_KEDIA": lambda: cls.sushil_kedia_techno_cycle_vector(clean_sym, data),
            "AKASH_BHANSHALI": lambda: cls.akash_bhanshali_cashflow_vector(clean_sym, data),
            "MADHUSUDAN_KELA": lambda: cls.madhusudan_kela_macro_turnaround_vector(clean_sym, data),
            "PRASHANT_JAIN": lambda: cls.prashant_jain_contrarian_vector(clean_sym, data),
            "SANKARAN_NAREN": lambda: cls.sankaran_naren_cycle_vector(clean_sym, data),
        }

        EXTENDED_INSTITUTIONAL_VECTORS = {
            "PRASHANT_JAIN_3P": lambda: cls.prashant_jain_contrarian_vector(clean_sym, data),
            "QUANT_MF": lambda: cls.quant_mf_vlrt_vector(clean_sym, data),
            "QUANT_MUTUAL_FUND": lambda: cls.quant_mf_vlrt_vector(clean_sym, data),
            "MOTILAL_MF": lambda: cls.motilal_mf_higrowth_vector(clean_sym, data),
            "MOTILAL_OSWAL_MUTUAL_FUND": lambda: cls.motilal_mf_higrowth_vector(clean_sym, data),
            "HDFC_MF": lambda: cls.hdfc_mf_active_garp_vector(clean_sym, data),
            "HDFC_MUTUAL_FUND": lambda: cls.hdfc_mf_active_garp_vector(clean_sym, data),
            "SBI_MF": lambda: cls.sbi_mf_dii_anchor_vector(clean_sym, data),
            "SBI_MUTUAL_FUND": lambda: cls.sbi_mf_dii_anchor_vector(clean_sym, data),
            "SUNIL_SINGHANIA": lambda: cls.sunil_singhania_meets_vector(clean_sym, data),
            "KENNETH_ANDRADE": lambda: cls.kenneth_andrade_capcycle_vector(clean_sym, data),
            "PULAK_PRASAD": lambda: cls.pulak_prasad_nalanda_vector(clean_sym, data),
            "PULAK_PRASAD_NALANDA": lambda: cls.pulak_prasad_nalanda_vector(clean_sym, data),
            "RAJEEV_THAKKAR": lambda: cls.rajeev_thakkar_ppfas_vector(clean_sym, data),
            "PARAG_PARIKH_PPFAS": lambda: cls.rajeev_thakkar_ppfas_vector(clean_sym, data),
        }

        EXTENDED_CANONICAL_KEYS = [
            "QUANT_MF",
            "MOTILAL_MF",
            "HDFC_MF",
            "SBI_MF",
            "SUNIL_SINGHANIA",
            "KENNETH_ANDRADE",
            "PULAK_PRASAD",
            "RAJEEV_THAKKAR",
        ]

        ALL_VECTORS = {**CORE_VECTORS, **EXTENDED_INSTITUTIONAL_VECTORS}

        # Filter vectors if requested
        if requested_members and isinstance(requested_members, list):
            active_keys = []
            seen_req = set()
            for req in requested_members:
                k = req.upper().strip()
                if k in ALL_VECTORS and k not in seen_req:
                    active_keys.append(k)
                    seen_req.add(k)
            if not active_keys:
                active_keys = list(CORE_VECTORS.keys())
        elif include_extended_cohort:
            active_keys = list(CORE_VECTORS.keys()) + EXTENDED_CANONICAL_KEYS
        else:
            active_keys = list(CORE_VECTORS.keys())

        opinions = [ALL_VECTORS[k]() for k in active_keys]

        # Micro-Cap Cohort Isolation Guardrail:
        # On <5,000 Cr small/micro-caps, mega-DII/FII liquidity thresholds remain advisory only
        # so institutional size mandates do not vote-skew or kill valid early-stage compounders.
        mcap_cr = cls._num(data, "market_cap_cr", "market_cap", default=2500.0)
        if mcap_cr > 5_000_000.0:
            mcap_cr = mcap_cr / 1e7
        large_cap_only_advisory = {
            "SBI MF Anchor Lens",
            "HDFC MF Active GARP Lens",
            "Pulak Prasad (Nalanda) Lens",
            "Rajeev Thakkar (PPFAS) Lens",
        }
        if include_extended_cohort and mcap_cr < 5000.0:
            voting_opinions = [op for op in opinions if op.agent_name not in large_cap_only_advisory]
            if not voting_opinions:
                voting_opinions = opinions
        else:
            voting_opinions = opinions

        # Vote and consensus aggregation over eligible voting cohort
        approve_count = sum(1 for op in voting_opinions if op.vote == "APPROVE")
        caution_count = sum(1 for op in voting_opinions if op.vote == "CAUTION")
        reject_count = sum(1 for op in voting_opinions if op.vote == "REJECT")
        avg_conviction = sum(op.conviction_weight for op in voting_opinions) / len(voting_opinions)

        op_map = {op.agent_name: op for op in opinions}

        # Consensus Decision Resolution
        if reject_count >= max(2, int(len(voting_opinions) * 0.40)) or avg_conviction < 50.0:
            council_decision = "REJECT_INVESTMENT"
        elif approve_count == len(voting_opinions):
            council_decision = "GRAND_COUNCIL_UNANIMOUS_MULTIBAGGER"
        elif approve_count >= int(len(voting_opinions) * 0.70):
            council_decision = "HIGH_CONVICTION_SUPERSTAR_CONSENSUS"
        elif ("Raamdeo Agrawal Lens" in op_map and op_map["Raamdeo Agrawal Lens"].vote == "APPROVE") and \
             ("Dr. Anil Lamba Lens" in op_map and op_map["Dr. Anil Lamba Lens"].vote == "APPROVE") and \
             ("Akash Bhanshali Lens" in op_map and op_map["Akash Bhanshali Lens"].vote == "APPROVE"):
            council_decision = "FORTRESS_BALANCE_SHEET_COMPOUNDER"
        elif ("Ashish Kacholia Lens" in op_map and op_map["Ashish Kacholia Lens"].vote == "APPROVE") and \
             ("Mukul Agrawal Lens" in op_map and op_map["Mukul Agrawal Lens"].vote == "APPROVE"):
            council_decision = "CAPITAL_SCALABILITY_GROWTH_INFLECTION"
        elif ("Prashant Jain Lens" in op_map and op_map["Prashant Jain Lens"].vote == "APPROVE") and \
             ("Sankaran Naren Lens" in op_map and op_map["Sankaran Naren Lens"].vote == "APPROVE"):
            council_decision = "CONTRARIAN_VALUE_DEEP_SAFETY"
        elif ("Sushil Kedia Lens" in op_map and op_map["Sushil Kedia Lens"].vote == "APPROVE") and \
             ("Mukul Agrawal Lens" in op_map and op_map["Mukul Agrawal Lens"].vote == "APPROVE"):
            council_decision = "TECHNO_CYCLE_MOMENTUM_BREAKOUT"
        else:
            council_decision = "SELECTIVE_WATCHLIST_OPPORTUNITY"

        # Boardroom memo
        memo_lines = [
            f"=== MASTER INVESTOR COUNCIL BOARDROOM MEMO: {clean_sym} ===",
            f"FINAL COUNCIL DECISION: {council_decision} (Consensus Conviction: {avg_conviction:.1f}/100)",
            f"COUNCIL SIZE: {len(opinions)} Active Members | Breakdown: {approve_count} APPROVE | {caution_count} CAUTION | {reject_count} REJECT\n",
            "--- DELIBERATION FINDINGS BY MEMBER ---"
        ]

        for op in opinions:
            memo_lines.append(f"[{op.agent_name} ({op.role})] -> Vote: {op.vote} (Weight: {op.conviction_weight:.0f})")
            for f in op.key_findings:
                memo_lines.append(f"  + FINDING: {f}")
            for r in op.risk_concerns:
                memo_lines.append(f"  - RISK: {r}")

        memo_text = "\n".join(memo_lines)

        return {
            "symbol": clean_sym,
            "council_decision": council_decision,
            "consensus_conviction_score": round(avg_conviction, 1),
            "active_members_count": len(opinions),
            "vote_summary": {
                "approve": approve_count,
                "caution": caution_count,
                "reject": reject_count
            },
            "member_opinions": [
                {
                    "agent_name": op.agent_name,
                    "role": op.role,
                    "vote": op.vote,
                    "conviction_weight": op.conviction_weight,
                    "key_findings": op.key_findings,
                    "risk_concerns": op.risk_concerns
                }
                for op in opinions
            ],
            "council_memo": memo_text,
            "executed_at": get_ist_now_str(),
            "meta": create_meta_header(source=f"Master Investor Council ({clean_sym})")
        }

