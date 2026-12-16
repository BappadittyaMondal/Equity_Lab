"""Phase 215: Concall Guidance & Operating Earnings Triage Engine.

Differentiates headline PAT misses (driven by one-off tax/FX/inventory markdowns)
from underlying operating health (expanding core EBITDA margins and surging order books).
Prevents false downgrades during short-term market panic.
"""

from __future__ import annotations

from typing import Dict, Any, List, Optional


class ConcallEarningsTriage:
    """Triage engine reconciling headline accounting net profit with operating reality."""

    @staticmethod
    def audit_earnings_reaction(
        symbol: str,
        headline_pat_growth_yoy_pct: float,
        ebitda_margin_bps_change: float,
        order_inflow_growth_yoy_pct: float,
        exceptional_items_detected: Optional[List[str]] = None,
        revenue_growth_yoy_pct: float = 15.0,
        concall_capex_guidance_positive: bool = True,
        full_year_guidance_yoy_pct: Optional[float] = None,
        h1_actual_yoy_pct: Optional[float] = None,
        trailing_pe: Optional[float] = None,
        standalone_pat_growth_yoy_pct: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Classify quarterly earnings reaction into genuine degradation vs. panic arbitrage opportunity."""
        exceptional_items = exceptional_items_detected or []
        has_one_offs = len(exceptional_items) > 0

        # Panic Arbitrage criteria:
        # Headline PAT drops > 10% YoY, BUT EBITDA margins expanded >= +75 bps,
        # order book / inflows grew >= +15%, and revenue is positive.
        is_headline_miss = headline_pat_growth_yoy_pct < -5.0
        is_operating_sound = ebitda_margin_bps_change >= 75.0 and order_inflow_growth_yoy_pct >= 15.0 and revenue_growth_yoy_pct >= 5.0

        if is_headline_miss and is_operating_sound:
            classification = "EARNINGS_HEADLINE_PANIC_OPPORTUNITY"
            action = "ACCUMULATE_ON_POST_RESULT_SELLOFF"
            is_panic_overdone = True
            confidence_score = 88.0
            thesis = (
                f"Headline PAT dropped {headline_pat_growth_yoy_pct:.1f}% due to one-off items ({', '.join(exceptional_items) if exceptional_items else 'non-operating friction'}), "
                f"but core EBITDA margin expanded by {ebitda_margin_bps_change:+.0f} bps and order inflows surged {order_inflow_growth_yoy_pct:+.1f}%. "
                "The selloff represents transient noise masking underlying structural operating leverage."
            )
        elif headline_pat_growth_yoy_pct >= 0.0 and has_one_offs and ebitda_margin_bps_change <= -50.0:
            classification = "ARTIFICIAL_ONE_OFF_PAT_INFLATION"
            action = "DISCOUNT_NON_RECURRING_GAIN_AUDIT_CORE"
            is_panic_overdone = False
            confidence_score = 90.0
            thesis = (
                f"Headline PAT growth ({headline_pat_growth_yoy_pct:+.1f}%) is artificially supported by non-recurring items "
                f"({', '.join(exceptional_items)}), while core EBITDA margin compressed by {ebitda_margin_bps_change:.0f} bps."
            )
        elif headline_pat_growth_yoy_pct >= 15.0 and ebitda_margin_bps_change >= 0.0:
            classification = "CLEAN_OPERATING_BEAT"
            action = "MAINTAIN_OR_ADD"
            is_panic_overdone = False
            confidence_score = 92.0
            thesis = f"Clean operational compounding: PAT +{headline_pat_growth_yoy_pct:.1f}% YoY, EBITDA margin {ebitda_margin_bps_change:+.0f} bps."
        elif headline_pat_growth_yoy_pct < -15.0 and ebitda_margin_bps_change < -100.0:
            classification = "STRUCTURAL_OPERATING_DECAY"
            action = "EXIT_OR_AVOID"
            is_panic_overdone = False
            confidence_score = 90.0
            thesis = f"Structural deterioration: PAT {headline_pat_growth_yoy_pct:.1f}% YoY and EBITDA margins collapsed by {ebitda_margin_bps_change:+.0f} bps."
        else:
            classification = "NEUTRAL_MIXED_RESULTS"
            action = "HOLD_AND_MONITOR"
            is_panic_overdone = False
            confidence_score = 70.0
            thesis = "Mixed operational results without clear asymmetric distortion."

        h2_runrate_audit = (
            ConcallEarningsTriage.evaluate_implied_h2_runrate(
                full_year_guidance_yoy_pct=full_year_guidance_yoy_pct,
                h1_actual_yoy_pct=h1_actual_yoy_pct,
                trailing_pe=trailing_pe,
            )
            if full_year_guidance_yoy_pct is not None and h1_actual_yoy_pct is not None
            else None
        )
        consol_vs_sa_audit = (
            ConcallEarningsTriage.audit_consol_vs_standalone(
                standalone_pat_yoy_pct=standalone_pat_growth_yoy_pct,
                consol_pat_yoy_pct=headline_pat_growth_yoy_pct,
            )
            if standalone_pat_growth_yoy_pct is not None
            else None
        )

        return {
            "symbol": symbol.upper(),
            "classification": classification,
            "action": action,
            "is_panic_overdone": is_panic_overdone,
            "confidence_score": confidence_score,
            "thesis": thesis,
            "h2_runrate_audit": h2_runrate_audit,
            "consol_vs_standalone_audit": consol_vs_sa_audit,
            "metrics": {
                "headline_pat_growth_yoy_pct": headline_pat_growth_yoy_pct,
                "ebitda_margin_bps_change": ebitda_margin_bps_change,
                "order_inflow_growth_yoy_pct": order_inflow_growth_yoy_pct,
                "revenue_growth_yoy_pct": revenue_growth_yoy_pct,
                "exceptional_items": exceptional_items,
                "concall_capex_guidance_positive": concall_capex_guidance_positive,
            },
        }

    @staticmethod
    def evaluate_implied_h2_runrate(
        full_year_guidance_yoy_pct: float,
        h1_actual_yoy_pct: float,
        trailing_pe: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Compute implied H2 YoY growth required to meet full-year management guidance."""
        implied_h2 = round((2.0 * float(full_year_guidance_yoy_pct)) - float(h1_actual_yoy_pct), 2)
        gap_acceleration = round(implied_h2 - float(h1_actual_yoy_pct), 2)
        execution_cliff = bool(
            gap_acceleration >= 25.0
            or (implied_h2 >= 45.0 and (trailing_pe or 0.0) >= 60.0)
        )
        return {
            "full_year_guidance_yoy_pct": full_year_guidance_yoy_pct,
            "h1_actual_yoy_pct": h1_actual_yoy_pct,
            "implied_h2_required_yoy_pct": implied_h2,
            "h2_minus_h1_acceleration_pct": gap_acceleration,
            "execution_cliff_risk": execution_cliff,
        }

    @staticmethod
    def audit_consol_vs_standalone(
        standalone_pat_yoy_pct: float,
        consol_pat_yoy_pct: float,
    ) -> Dict[str, Any]:
        """Flag sharp Consolidated vs Standalone profit divergence masking subsidiary drag."""
        div = round(float(standalone_pat_yoy_pct) - float(consol_pat_yoy_pct), 2)
        return {
            "standalone_pat_yoy_pct": standalone_pat_yoy_pct,
            "consol_pat_yoy_pct": consol_pat_yoy_pct,
            "sa_minus_consol_pct": div,
            "subsidiary_drag_detected": div >= 15.0,
        }
