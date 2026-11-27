"""Phase 215: Special Situations & Asymmetric Legal Decree Valuation Engine.

Evaluates companies with non-operating court decrees, arbitration awards, or demerger claims
(e.g., Kiri Industries SICC award, bankrupt asset liquidation payouts).
Decoupled from standard operational screeners to prevent false commodity-trap flags.
"""

from __future__ import annotations

from typing import Dict, Any, Optional


class SpecialSituationsEngine:
    """Valuation arbiter for legally binding decrees and asset claims."""

    # Jurisdictional enforcement confidence table
    ENFORCEMENT_PROBABILITY_MAP: Dict[str, float] = {
        "DOMESTIC_SUPREME_COURT": 0.85,
        "DOMESTIC_HIGH_COURT": 0.75,
        "SINGAPORE_SICC": 0.70,
        "LONDON_LCIA": 0.75,
        "CROSS_BORDER_RECIPROCAL": 0.55,
        "NON_EXTRADITION_JURISDICTION": 0.35,
    }

    @classmethod
    def evaluate_claim_arbitrage(
        cls,
        symbol: str,
        market_cap_cr: float,
        debt_cr: float,
        cash_cr: float,
        gross_decree_claim_cr: float,
        jurisdiction: str = "SINGAPORE_SICC",
        expected_resolution_months: int = 12,
        promoter_warrant_conversion_verified: bool = True,
    ) -> Dict[str, Any]:
        """Compute decree-adjusted Enterprise Value and Asymmetry Ratio."""
        jurisdiction_clean = jurisdiction.upper()
        prob = cls.ENFORCEMENT_PROBABILITY_MAP.get(jurisdiction_clean, 0.50)

        # Non-Operating Claim Valuation:
        # Expected Net Claim = Gross Claim * Enforcement Probability
        expected_claim_cr = round(gross_decree_claim_cr * prob, 2)
        unadjusted_ev = round(market_cap_cr + debt_cr - cash_cr, 2)
        adjusted_ev = round(unadjusted_ev - expected_claim_cr, 2)

        claim_to_mcap_ratio = round(gross_decree_claim_cr / market_cap_cr, 2) if market_cap_cr > 0 else 0.0
        is_asymmetric_special_situation = bool(claim_to_mcap_ratio >= 1.50 and prob >= 0.60)

        if is_asymmetric_special_situation:
            tier = "DEEP_ASYMMETRIC_CLAIM_ARBITRAGE"
            thesis = (
                f"Gross claim of ₹{gross_decree_claim_cr:.1f} Cr represents {claim_to_mcap_ratio:.1f}x market cap. "
                f"Under {jurisdiction_clean} (enforcement prob: {prob*100:.0f}%), probability-weighted claim is ₹{expected_claim_cr:.1f} Cr, "
                f"collapsing Adjusted EV to ₹{adjusted_ev:.1f} Cr. Operating P&L downcycles do not capture this off-balance-sheet asset value."
            )
        else:
            tier = "STANDARD_OR_UNVERIFIED_CLAIM"
            thesis = "Claim value does not create structural asymmetric mispricing relative to current Enterprise Value."

        return {
            "symbol": symbol.upper(),
            "tier": tier,
            "is_asymmetric_special_situation": is_asymmetric_special_situation,
            "jurisdiction": jurisdiction_clean,
            "enforcement_probability": prob,
            "gross_claim_cr": gross_decree_claim_cr,
            "expected_claim_cr": expected_claim_cr,
            "claim_to_mcap_ratio": claim_to_mcap_ratio,
            "unadjusted_ev_cr": unadjusted_ev,
            "adjusted_ev_cr": adjusted_ev,
            "expected_resolution_months": expected_resolution_months,
            "promoter_aligned": promoter_warrant_conversion_verified,
            "thesis": thesis,
        }
