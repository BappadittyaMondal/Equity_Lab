"""Phase 215: Dynamic Valuation-Adaptive SIP Throttle Engine.

Provides counter-cyclical capital allocation multipliers for wealth management (SIP_POLICY).
Scales monthly deployment between 0.5x and 2.5x based on trailing Market/Sector P/E percentiles.
Crucially isolated to portfolio construction: NEVER mutates underlying stock screening scores.
"""

from __future__ import annotations

from typing import Dict, Any


class DynamicSIPThrottle:
    """Counter-cyclical valuation throttle for disciplined capital deployment."""

    @staticmethod
    def calculate_deployment_multiplier(
        trailing_pe_percentile: float,
        base_monthly_sip_inr: float = 50000.0,
        is_bear_market_panic: bool = False,
    ) -> Dict[str, Any]:
        """Compute the dynamic SIP allocation multiplier based on market/sector valuation percentiles."""
        pct = max(0.0, min(100.0, trailing_pe_percentile))

        # 5-tier valuation multiplier:
        # P/E < 15th percentile: 2.5x (Aggressive Lumpsum/SIP)
        # P/E 15th to 40th percentile: 1.5x (Elevated Allocation)
        # P/E 40th to 70th percentile: 1.0x (Standard Baseline)
        # P/E 70th to 85th percentile: 0.7x (Calibrated Siphon)
        # P/E >= 85th percentile: 0.5x + Cash Reserve Parking
        if pct < 15.0 or is_bear_market_panic:
            tier = "EXTREME_UNDERVALUATION"
            multiplier = 2.5
            action = "AGGRESSIVE_DOUBLE_SIP_DEPLOYMENT"
            cash_park_pct = 0.0
        elif pct < 40.0:
            tier = "FAVORABLE_VALUATION"
            multiplier = 1.5
            action = "ELEVATED_DEPLOYMENT"
            cash_park_pct = 0.0
        elif pct <= 70.0:
            tier = "FAIR_VALUE_NEUTRAL"
            multiplier = 1.0
            action = "STANDARD_MONTHLY_SIP"
            cash_park_pct = 0.0
        elif pct <= 85.0:
            tier = "ELEVATED_VALUATION_CAUTION"
            multiplier = 0.7
            action = "CALIBRATED_SIPHON"
            cash_park_pct = 30.0
        else:
            tier = "CYCLICAL_EUPHORIA_TOP"
            multiplier = 0.5
            action = "DEFENSIVE_SIP_WITH_LIQUID_CASH_BUILDUP"
            cash_park_pct = 50.0

        recommended_inr = round(base_monthly_sip_inr * multiplier, 2)
        cash_park_inr = round(base_monthly_sip_inr * (cash_park_pct / 100.0), 2)

        return {
            "pe_percentile": pct,
            "valuation_tier": tier,
            "multiplier": multiplier,
            "action": action,
            "base_monthly_sip_inr": base_monthly_sip_inr,
            "recommended_deployment_inr": recommended_inr,
            "cash_park_inr": cash_park_inr,
            "cash_park_pct": cash_park_pct,
            "policy_rule": "CONFINED_TO_PORTFOLIO_CONSTRUCTION_ZERO_STOCK_SCORE_MUTATION",
        }
