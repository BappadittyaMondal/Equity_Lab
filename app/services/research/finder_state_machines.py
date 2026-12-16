"""
Institutional Lifecycle State Machines for the Five Core Investment Pillars:
1. Multibagger Finder (Lifecycle Progression & Float Absorption)
2. Turnaround Finder (Relapse-First Dominance & Disaster AVWAP)
3. Swing Trade Finder (Execution Feasibility & Liquidity Capacity)
4. Microcap Finder (Risk-First Discovery & Forensic Shield)
5. SIP / Compounder Finder (Valuation-Responsive Dynamic Allocation)

Strict Zero-Compromise Invariants:
- Deterministic, immutable state transitions.
- Hard fail-closed logic when forensic, regulatory, or liquidity criteria fail.
"""

from typing import Dict, Any, Optional, List
from dataclasses import dataclass
from enum import Enum
from datetime import datetime, timezone


# ==============================================================================
# 1. MULTIBAGGER LIFECYCLE STATE MACHINE
# ==============================================================================

class MultibaggerState(str, Enum):
    UNPROVEN = "UNPROVEN"
    BUILDING = "BUILDING"
    INFLECTING = "INFLECTING"
    BREAKOUT = "BREAKOUT"
    COMPOUNDING = "COMPOUNDING"
    EXHAUSTION = "EXHAUSTION"
    INVALIDATED = "INVALIDATED"


class MultibaggerStateMachine:
    """Tracks secular multibagger progression and enforces structural kill-triggers."""

    @classmethod
    def evaluate(
        cls,
        symbol: str,
        pat_growth_ttm: float,
        pat_growth_prev: float,
        incremental_roic: float,
        wacc: float = 12.0,
        cfo_to_ebitda: float = 0.80,
        promoter_pledge_pct: Optional[float] = 0.0,
        is_breakout_cleared: bool = False,
        consecutive_high_roce_quarters: int = 0,
        valuation_z_score: float = 0.0,
    ) -> Dict[str, Any]:
        """Evaluates Multibagger lifecycle state with hard thesis kill triggers."""
        kill_triggers: List[str] = []

        # 1. Kill Triggers (Immediate transition to INVALIDATED)
        if cfo_to_ebitda < 0.40:
            kill_triggers.append(f"CFO to EBITDA collapse ({cfo_to_ebitda:.2f} < 0.40)")
        if incremental_roic < (wacc - 2.0):
            kill_triggers.append(f"Incremental ROIC below WACC ({incremental_roic:.1f}% < {wacc:.1f}%)")
        if promoter_pledge_pct is None:
            kill_triggers.append("Promoter pledge unverified in production (fail-closed)")
        elif promoter_pledge_pct > 25.0:
            kill_triggers.append(f"Excessive promoter pledge ({promoter_pledge_pct:.1f}% > 25.0%)")

        if kill_triggers:
            return {
                "symbol": symbol.upper(),
                "state": MultibaggerState.INVALIDATED.value,
                "is_investable": False,
                "kill_triggers_fired": kill_triggers,
                "conviction": "THESIS_BREACH_HALT",
                "reinvestment_spread": round(incremental_roic - wacc, 2),
            }

        # 2. Sequential Acceleration: Δ^2(PAT) > 0
        acceleration = pat_growth_ttm - pat_growth_prev

        # 3. State Progression
        if valuation_z_score > 2.5:
            state = MultibaggerState.EXHAUSTION
        elif consecutive_high_roce_quarters >= 6 and pat_growth_ttm >= 20.0:
            state = MultibaggerState.COMPOUNDING
        elif is_breakout_cleared and acceleration > 0 and incremental_roic > wacc:
            state = MultibaggerState.BREAKOUT
        elif acceleration > 5.0 and incremental_roic > wacc:
            state = MultibaggerState.INFLECTING
        elif incremental_roic > wacc and pat_growth_ttm > 10.0:
            state = MultibaggerState.BUILDING
        else:
            state = MultibaggerState.UNPROVEN

        return {
            "symbol": symbol.upper(),
            "state": state.value,
            "is_investable": state in (MultibaggerState.BUILDING, MultibaggerState.INFLECTING, MultibaggerState.BREAKOUT, MultibaggerState.COMPOUNDING),
            "acceleration_delta_pct": round(acceleration, 2),
            "reinvestment_spread": round(incremental_roic - wacc, 2),
            "kill_triggers_fired": [],
            "conviction": "HIGH_GROWTH_CONVEXITY" if state in (MultibaggerState.INFLECTING, MultibaggerState.BREAKOUT, MultibaggerState.COMPOUNDING) else "MONITOR_STAGE",
        }


# ==============================================================================
# 2. TURNAROUND LIFECYCLE STATE MACHINE (RELAPSE-FIRST)
# ==============================================================================

class TurnaroundState(str, Enum):
    DISTRESS = "DISTRESS"
    STABILIZATION = "STABILIZATION"
    EARLY_RECOVERY = "EARLY_RECOVERY"
    CASH_FLOW_CONFIRMED = "CASH_FLOW_CONFIRMED"
    SUSTAINED_RECOVERY = "SUSTAINED_RECOVERY"
    RELAPSE = "RELAPSE"


class TurnaroundStateMachine:
    """Tracks turnaround progression with dominant RELAPSE override and Disaster AVWAP."""

    @classmethod
    def evaluate(
        cls,
        symbol: str,
        current_price: float,
        disaster_avwap: Optional[float] = None,
        piotroski_score: int = 0,
        piotroski_prev: Optional[int] = None,
        cfo_cr: float = 0.0,
        ebitda_cr: float = 0.0,
        debt_reduction_initiated: bool = False,
        is_relapse_signal: bool = False,
    ) -> Dict[str, Any]:
        """Evaluates Turnaround lifecycle state."""
        # Hard Rule: If price breaks below Disaster AVWAP floor or relapse fired -> RELAPSE
        price_below_disaster_floor = (disaster_avwap is not None and disaster_avwap > 0 and current_price > 0) and (current_price < (disaster_avwap * 0.97))
        if is_relapse_signal or price_below_disaster_floor or (piotroski_score <= 2 and cfo_cr < 0):
            floor_pct = round(((current_price - disaster_avwap) / disaster_avwap) * 100.0, 2) if disaster_avwap and disaster_avwap > 0 else None
            return {
                "symbol": symbol.upper(),
                "state": TurnaroundState.RELAPSE.value,
                "is_turnaround_confirmed": False,
                "dominant_override": "RELAPSE_VETO_ACTIVE",
                "price_to_disaster_floor_pct": floor_pct,
                "action": "AVOID_VALUE_TRAP_OR_EXIT",
            }

        f_score_delta = (piotroski_score - piotroski_prev) if piotroski_prev is not None else 0
        above_floor = (current_price >= disaster_avwap) if disaster_avwap and disaster_avwap > 0 else True

        if piotroski_score >= 7 and cfo_cr > 0 and ebitda_cr > 0 and (cfo_cr >= 0.7 * ebitda_cr) and above_floor:
            state = TurnaroundState.SUSTAINED_RECOVERY
        elif cfo_cr > 0 and above_floor:
            state = TurnaroundState.CASH_FLOW_CONFIRMED
        elif f_score_delta >= 2 and above_floor:
            state = TurnaroundState.EARLY_RECOVERY
        elif debt_reduction_initiated or f_score_delta >= 1:
            state = TurnaroundState.STABILIZATION
        else:
            state = TurnaroundState.DISTRESS

        floor_pct = round(((current_price - disaster_avwap) / disaster_avwap) * 100.0, 2) if disaster_avwap and disaster_avwap > 0 else None
        return {
            "symbol": symbol.upper(),
            "state": state.value,
            "is_turnaround_confirmed": state in (TurnaroundState.EARLY_RECOVERY, TurnaroundState.CASH_FLOW_CONFIRMED, TurnaroundState.SUSTAINED_RECOVERY),
            "price_to_disaster_floor_pct": floor_pct,
            "piotroski_delta": f_score_delta,
            "action": "ALLOCATE_TURNAROUND" if state in (TurnaroundState.CASH_FLOW_CONFIRMED, TurnaroundState.SUSTAINED_RECOVERY) else "MONITOR_STABILIZATION",
        }


# ==============================================================================
# 3. SWING TRADE FEASIBILITY & EXECUTION LAYER
# ==============================================================================

class SwingTradeFeasibilityEngine:
    """Verifies technical setup validity against market liquidity and execution feasibility."""

    @classmethod
    def evaluate(
        cls,
        symbol: str,
        technical_confluence_score: float,
        mtf_verdict: str,
        adtv_cr: float,
        order_size_cr: Optional[float] = None,
        is_circuit_locked: bool = False,
    ) -> Dict[str, Any]:
        """Evaluates swing trade execution feasibility without silent capacity assumptions."""
        # 1. Circuit Lockout Check
        if is_circuit_locked:
            return {
                "symbol": symbol.upper(),
                "feasibility_status": "CIRCUIT_LOCKED_TRADING_HALTED",
                "is_tradable": False,
                "reason": "Stock locked in price circuit filter; 0 execution depth.",
            }

        # 2. Macro Trend Veto
        if "VETOED" in mtf_verdict or "BEARISH" in mtf_verdict:
            return {
                "symbol": symbol.upper(),
                "feasibility_status": "VETOED_AGAINST_WEEKLY_TIDE",
                "is_tradable": False,
                "reason": f"MTF Macro Tide conflict: {mtf_verdict}",
            }

        # 3. Liquidity Capacity Floor & Tiering
        if adtv_cr < 1.0:
            return {
                "symbol": symbol.upper(),
                "feasibility_status": "HIGH_SCORE_NOT_TRADABLE",
                "is_tradable": False,
                "reason": f"ADTV ₹{adtv_cr:.2f}Cr below illiquidity floor of ₹1.0Cr.",
            }

        if order_size_cr is None:
            # Capacity unverified: Do not assume a favorable token order size
            return {
                "symbol": symbol.upper(),
                "feasibility_status": "CAPACITY_UNVERIFIED_DATA_INSUFFICIENT",
                "is_tradable": False,
                "reason": "order_size_cr not provided; capacity cannot be verified against ADV limit.",
            }

        is_institutional_tier = (adtv_cr >= 5.0)
        max_order_allowed = round(0.05 * adtv_cr, 3) if is_institutional_tier else round(0.025 * adtv_cr, 3)

        if order_size_cr > max_order_allowed:
            pct_limit = "5%" if is_institutional_tier else "2.5%"
            return {
                "symbol": symbol.upper(),
                "feasibility_status": "HIGH_SCORE_NOT_TRADABLE",
                "is_tradable": False,
                "reason": f"Order size ₹{order_size_cr:.2f}Cr exceeds {pct_limit} ADV capacity limit of ₹{max_order_allowed:.2f}Cr.",
            }

        # 4. Final Feasibility Check
        is_ready = technical_confluence_score >= 65.0
        status_str = "FEASIBLE_READY_FOR_ENTRY" if is_institutional_tier else "FEASIBLE_TACTICAL_SWING"
        return {
            "symbol": symbol.upper(),
            "feasibility_status": status_str if is_ready else "SETUP_INCOMPLETE",
            "is_tradable": is_ready,
            "adtv_cr": round(adtv_cr, 2),
            "max_position_size_cr": round(max_order_allowed, 2),
            "liquidity_tier": "INSTITUTIONAL_LARGE_BLOCK" if is_institutional_tier else "TACTICAL_ALPHA_SWING",
            "reason": "Technical confluence and execution liquidity fully verified.",
        }


# ==============================================================================
# 4. MICROCAP RISK-FIRST DISCOVERY MACHINE
# ==============================================================================

class MicrocapRiskFirstGate:
    """Risk-first microcap incubator enforcing capacity limits and forensic shields."""

    @classmethod
    def evaluate(
        cls,
        symbol: str,
        market_cap_cr: Optional[float] = None,
        adtv_30d_cr: Optional[float] = None,
        rpt_to_net_worth_pct: Optional[float] = None,
        has_auditor_resigned_recently: bool = False,
        circuit_frequency_pct: float = 0.0,
        promoter_holding_pct: Optional[float] = None,
        cfo_3y_sum_cr: float = 0.0,
    ) -> Dict[str, Any]:
        """Evaluates microcap eligibility with strict forensic vetoes."""
        if market_cap_cr is None:
            return {
                "symbol": symbol.upper(),
                "is_investable": False,
                "status": "CAPACITY_UNVERIFIED_DATA_INSUFFICIENT",
                "forensic_vetoes": ["Market capitalization missing or unverified."],
                "allowed_market_impact_order_cr": 0.0,
            }

        if market_cap_cr > 1500.0:
            return {
                "symbol": symbol.upper(),
                "is_investable": False,
                "status": "UNIVERSE_OUT_OF_BOUNDS_LARGE_CAP",
                "forensic_vetoes": [f"Market capitalization (₹{market_cap_cr:.1f} Cr) exceeds microcap upper limit (₹1,500 Cr)."],
                "allowed_market_impact_order_cr": 0.0,
            }

        if adtv_30d_cr is None:
            return {
                "symbol": symbol.upper(),
                "is_investable": False,
                "status": "CAPACITY_UNVERIFIED_DATA_INSUFFICIENT",
                "forensic_vetoes": ["ADTV (30-day average daily traded volume) missing or unverified."],
                "allowed_market_impact_order_cr": 0.0,
            }

        if promoter_holding_pct is None:
            return {
                "symbol": symbol.upper(),
                "is_investable": False,
                "status": "ABSTAIN_DATA_INSUFFICIENT",
                "forensic_vetoes": ["Promoter shareholding missing or unverified."],
                "allowed_market_impact_order_cr": 0.0,
            }

        forensic_vetoes: List[str] = []

        # 1. Forensic Red-Flags
        if has_auditor_resigned_recently:
            forensic_vetoes.append("Statutory auditor mid-term resignation detected.")
        if rpt_to_net_worth_pct is not None and rpt_to_net_worth_pct > 5.0:
            forensic_vetoes.append(f"Excessive Related-Party Transactions ({rpt_to_net_worth_pct:.1f}% > 5.0%).")
        if circuit_frequency_pct > 15.0:
            forensic_vetoes.append(f"Manipulated order book: circuit frequency ({circuit_frequency_pct:.1f}% > 15.0%).")
        if promoter_holding_pct < 35.0:
            forensic_vetoes.append(f"Low promoter alignment ({promoter_holding_pct:.1f}% < 35.0%).")
        if cfo_3y_sum_cr <= 0:
            forensic_vetoes.append("Cumulative 3-year Cash from Operations is negative.")

        if forensic_vetoes:
            return {
                "symbol": symbol.upper(),
                "is_investable": False,
                "status": "FORENSIC_OR_LIQUIDITY_VETO",
                "forensic_vetoes": forensic_vetoes,
                "allowed_market_impact_order_cr": 0.0,
            }

        # 2. Three Distinct Capacity Limits
        is_rpt_unverified = (rpt_to_net_worth_pct is None)
        market_impact_limit_cr = round(0.03 * adtv_30d_cr, 3)  # Max 3% ADTV
        if is_rpt_unverified:
            # Capacity halved to 1.25% mcap / ₹75 Lakhs to protect capital while RPT is unobserved
            strategy_position_limit_cr = round(min(0.75, 0.0125 * market_cap_cr), 2)
            status_val = "APPROVED_MICROCAP_PROVISIONAL"
            risk_tier_val = "INCUBATOR_MICROCAP_AMBER_PROVISIONAL"
        else:
            strategy_position_limit_cr = round(min(1.50, 0.025 * market_cap_cr), 2)  # Max 2.5% mcap or ₹1.5Cr
            status_val = "APPROVED_MICROCAP_CANDIDATE"
            risk_tier_val = "INCUBATOR_MICROCAP_WATCH"

        portfolio_risk_budget_pct = 15.0  # Max 15% total portfolio allocation to microcaps

        return {
            "symbol": symbol.upper(),
            "is_investable": True,
            "status": status_val,
            "capacity_limits": {
                "market_impact_limit_cr": market_impact_limit_cr,
                "strategy_position_limit_cr": strategy_position_limit_cr,
                "portfolio_risk_budget_pct": portfolio_risk_budget_pct,
            },
            "forensic_vetoes": [],
            "risk_tier": risk_tier_val,
            "is_rpt_unverified": is_rpt_unverified,
        }


# ==============================================================================
# 5. SIP / COMPOUNDER POLICY ENGINE
# ==============================================================================

class SIPPolicyEngine:
    """Valuation-responsive dynamic allocation policy engine for secular compounders."""

    @classmethod
    def evaluate(
        cls,
        symbol: str,
        roce_10y_avg: Optional[float] = None,
        debt_to_equity: Optional[float] = None,
        valuation_z_score: float = 0.0,
        thesis_intact: bool = True,
        is_price_below_200sma: bool = False,
        prev_multiplier: Optional[float] = None,
        roce_5y_avg: Optional[float] = None,
        roce_3y_avg: Optional[float] = None,
        sector: Optional[str] = None,
        drawdown_from_52w_high: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Evaluates SIP contribution allocation multiplier and thesis preservation."""
        # Cyclical Commodity Peak-Earnings Protection:
        # Cyclical commodities (metals, mining, commodity chemicals, sugar, shipping) must NOT
        # rely on 3Y/5Y harmonic shortcuts that capture peak-cycle super-profits.
        is_cyclical = str(sector or "").upper() in (
            "METALS", "MINING", "METALS_MINING", "COMMODITIES", "COMMODITY_CHEMICALS", "SUGAR", "SHIPPING", "FERTILIZERS"
        )
        if is_cyclical and (roce_10y_avg is None or roce_10y_avg <= 0):
            return {
                "symbol": symbol.upper(),
                "policy_action": "PAUSE_SIP_OR_EXIT_REVIEW",
                "allocation_multiplier": 0.0,
                "reason": "Commodity cyclical sector requires full 10Y economic cycle ROCE validation; 3Y/5Y harmonic shortcut blocked to prevent peak-earnings trap.",
                "accumulate_dry_powder": True,
                "hysteresis_active": prev_multiplier is not None,
            }

        # Available-History Weighted Arithmetic ROCE calculation (0.6x 5Y + 0.4x 3Y)
        if roce_10y_avg is not None and roce_10y_avg > 0:
            effective_roce = float(roce_10y_avg)
        elif roce_5y_avg is not None and roce_3y_avg is not None:
            effective_roce = round(0.6 * float(roce_5y_avg) + 0.4 * float(roce_3y_avg), 2)
        elif roce_5y_avg is not None:
            effective_roce = float(roce_5y_avg)
        else:
            effective_roce = float(roce_10y_avg or 0.0)

        # Hard Invalidation: If thesis broken, ROCE decaying below 15%, or debt missing/excessive -> PAUSE
        if not thesis_intact or effective_roce < 15.0 or debt_to_equity is None or debt_to_equity > 1.0:
            if debt_to_equity is None:
                fail_reason = "Unverified leverage profile: Debt-to-Equity data missing."
            elif debt_to_equity > 1.0:
                fail_reason = f"Excessive balance sheet leverage: D/E {debt_to_equity:.2f} exceeds 1.0 ceiling."
            elif effective_roce < 15.0:
                fail_reason = f"Secular moat decay: ROCE {effective_roce:.1f}% below 15% threshold."
            else:
                fail_reason = "Secular compounder thesis broken or invalidated."
            return {
                "symbol": symbol.upper(),
                "policy_action": "PAUSE_SIP_OR_EXIT_REVIEW",
                "allocation_multiplier": 0.0,
                "reason": fail_reason,
                "accumulate_dry_powder": False,
                "hysteresis_active": prev_multiplier is not None,
            }

        # Valuation-Responsive Allocation Multiplier (with hysteresis deadband when prev_multiplier supplied)
        if prev_multiplier == 0.50 and valuation_z_score > 1.30:
            multiplier = 0.50
            action = "REDUCED_SIP_ACCUMULATE_DRY_POWDER"
            desc = "Valuation extended (> +1.3σ hysteresis hold); deploy half capital and preserve cash buffer."
        elif prev_multiplier == 1.75 and valuation_z_score < -1.30 and is_price_below_200sma:
            multiplier = 1.75
            action = "EXPANDED_SIP_DEPLOY_BUFFER"
            desc = "Severe valuation discount (< -1.3σ hysteresis hold) at support; deploy dry powder."
        elif valuation_z_score > 1.5:
            multiplier = 0.50
            action = "REDUCED_SIP_ACCUMULATE_DRY_POWDER"
            desc = "Valuation extended (> +1.5σ); deploy half capital and preserve cash buffer."
        elif -0.5 <= valuation_z_score <= 0.5:
            multiplier = 1.00
            action = "STANDARD_SIP_EXECUTION"
            desc = "Fair valuation; execute standard monthly tranche."
        elif valuation_z_score < -1.5 and is_price_below_200sma:
            multiplier = 1.75
            action = "EXPANDED_SIP_DEPLOY_BUFFER"
            desc = "Severe valuation discount (< -1.5σ) at long-term support with intact ROCE; deploy dry powder."
        elif valuation_z_score < -0.5:
            multiplier = 1.25
            action = "MILD_EXPANDED_SIP"
            desc = "Moderate valuation discount; scale allocation to 1.25x."
        else:
            multiplier = 0.75
            action = "MODERATE_SIP"
            desc = "Mild premium; scale allocation to 0.75x."

        # Abhishek Kar 41/45-Year Annual Correction Calibrator (Phase 193)
        # Indian markets experience >= 10% intra-year drawdowns in 41 of 45 years.
        # For secular compounders with intact moats, a 10%-15% drawdown represents an annual accumulation tranche.
        is_41_45_opp = False
        if drawdown_from_52w_high is not None and drawdown_from_52w_high >= 10.0:
            is_41_45_opp = True
            if drawdown_from_52w_high >= 15.0 and is_price_below_200sma and multiplier < 2.00:
                multiplier = 2.00
                action = "EXPANDED_SIP_HISTORICAL_PANIC_DEPLOYMENT"
                desc = f"Historical drawdown (-{drawdown_from_52w_high:.1f}% >= 15%) below 200 SMA on intact compounder; maximum 2.0x capital deployment."
            elif multiplier < 1.50:
                multiplier = 1.50
                action = "EXPANDED_SIP_ANNUAL_CORRECTION_ACCUMULATION"
                desc = f"Annual 41/45 correction (-{drawdown_from_52w_high:.1f}% >= 10%) on intact secular compounder; scale allocation to 1.50x."

        return {
            "symbol": symbol.upper(),
            "policy_action": action,
            "allocation_multiplier": multiplier,
            "description": desc,
            "roce_10y_avg": round(effective_roce, 2),
            "hysteresis_active": prev_multiplier is not None,
            "valuation_z_score": round(valuation_z_score, 2),
            "is_41_45_annual_correction_opportunity": is_41_45_opp,
            "drawdown_from_52w_high": round(drawdown_from_52w_high, 2) if drawdown_from_52w_high is not None else None,
            "abhishek_kar_correction_axiom": "Indian market experiences >= 10% intra-year corrections in 41 of 45 years. Standard drawdowns represent accumulation alpha for secular compounders.",
        }


def run_five_tier_finder_scan(
    strategy_kind: str,
    candidates: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Delegate 5-tier MCap bucketing, hysteresis, and ranking validation to FiveTierScannerOrchestrator."""
    from app.services.research.five_tier_scanner import FiveTierScannerOrchestrator

    kind = str(strategy_kind or "VALUE_BUYING").upper().strip()
    tiered: Dict[str, List[Dict[str, Any]]] = {}
    scored_rows: List[Dict[str, Any]] = []
    for row in candidates or []:
        mcap = float(row.get("market_cap_cr") or row.get("market_cap") or 0.0)
        tier = FiveTierScannerOrchestrator.assign_tier_with_hysteresis(
            live_mcap_cr=mcap,
            avg_5d_mcap_cr=row.get("avg_5d_mcap_cr"),
            prior_tier=row.get("prior_tier"),
        )
        item = dict(row)
        item["tier"] = tier
        if kind == "PRE_FLY":
            item["strategy_eval"] = FiveTierScannerOrchestrator.score_pre_fly_ignition(
                daily_rsi=float(row.get("daily_rsi") or row.get("rsi") or 50.0),
                weekly_rsi=float(row.get("weekly_rsi") or 50.0),
                atr_10=float(row.get("atr_10") or 1.0),
                atr_40=float(row.get("atr_40") or 1.0),
                vol_5d=float(row.get("vol_5d") or 1.0),
                vol_20d=float(row.get("vol_20d") or 1.0),
            )
        elif kind == "MICRO_MULTIBAGGER":
            item["strategy_eval"] = {
                "mmcs_score": FiveTierScannerOrchestrator.score_micro_multibagger_mmcs(
                    incremental_roic_pct=float(row.get("incremental_roic_pct") or row.get("roce") or 15.0),
                    eps_growth_pct=float(row.get("eps_growth_pct") or 15.0),
                    cfo_pat_ratio=float(row.get("cfo_pat_ratio") or 0.8),
                    sector_median_pe=float(row.get("sector_median_pe") or 25.0),
                    stock_pe=float(row.get("stock_pe") or 20.0),
                )
            }
        else:
            item["strategy_eval"] = FiveTierScannerOrchestrator.score_value_buying(
                pe_ratio=float(row.get("pe_ratio") or 20.0),
                roce_pct=float(row.get("roce_pct") or row.get("roce") or 15.0),
                cfo_pat_ratio=float(row.get("cfo_pat_ratio") or 0.8),
                debt_to_equity=float(row.get("debt_to_equity") or 0.2),
            )
        item["working_capital_divergence"] = (
            FiveTierScannerOrchestrator.evaluate_working_capital_divergence(
                float(row["receivables_yoy_pct"]),
                float(row["sales_yoy_pct"]),
                net_cash_cr=float(row.get("net_cash_cr") or 0.0),
                pat_growth_pct=float(row.get("pat_growth_pct") or 0.0),
            )
            if row.get("receivables_yoy_pct") is not None and row.get("sales_yoy_pct") is not None
            else None
        )
        if tier:
            tiered.setdefault(tier, []).append(item)
        scored_rows.append(item)

    qa = FiveTierScannerOrchestrator.validate_staircase_and_ladder(scored_rows)
    return {"strategy_kind": kind, "tiers": tiered, "rows": scored_rows, "qa_validation": qa}
