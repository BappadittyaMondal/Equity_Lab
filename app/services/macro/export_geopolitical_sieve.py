"""Phase 215: Export-Quarantined Geopolitical & Tariff Sieve.

Evaluates US/EU tariff elasticity, shipping chokepoint risks, and critical mineral exposure.
Crucially quarantines domestic-focused companies (export_revenue_pct <= 25%) with 0.0% penalty,
preventing cross-border macro contagion from suppressing domestic infrastructure compounders.
"""

from __future__ import annotations

from typing import Dict, Any, List, Optional


class ExportGeopoliticalSieve:
    """Sovereign and geopolitical transmission arbiter with strict domestic quarantine."""

    @staticmethod
    def audit_geopolitical_vulnerability(
        symbol: str,
        export_revenue_pct: float,
        us_eu_revenue_share_pct: float = 0.0,
        has_bilateral_pass_through_clauses: bool = True,
        raw_material_china_import_pct: float = 10.0,
        domestic_infra_tailwind: bool = False,
    ) -> Dict[str, Any]:
        """Calculate calibrated geopolitical risk multiplier with absolute domestic quarantine."""
        # Hard quarantine boundary: Purely domestic companies are 100% insulated
        if export_revenue_pct <= 25.0:
            return {
                "symbol": symbol.upper(),
                "status": "DOMESTIC_INSULATED",
                "is_quarantined": True,
                "macro_valuation_haircut_pct": 0.0,
                "conviction_multiplier": 1.0,
                "exposure_tier": "LOW_OR_ZERO_CROSS_BORDER_RISK",
                "rationale": (
                    f"Domestic revenue share is {100.0 - export_revenue_pct:.1f}%. "
                    "Company is quarantined from cross-border tariff disputes and Red Sea freight spikes. "
                    f"Domestic infrastructure tailwind active: {domestic_infra_tailwind}."
                ),
            }

        # For export-reliant companies (export_revenue_pct > 25%), calculate risk
        tariff_penalty = 0.0
        if us_eu_revenue_share_pct > 30.0 and not has_bilateral_pass_through_clauses:
            tariff_penalty += 0.08

        supply_chain_penalty = 0.0
        if raw_material_china_import_pct > 35.0:
            supply_chain_penalty += 0.05

        total_haircut = min(0.18, tariff_penalty + supply_chain_penalty)
        multiplier = round(1.0 - total_haircut, 3)

        if total_haircut > 0.10:
            exposure_tier = "HIGH_EXPORT_TARIFF_VULNERABILITY"
        elif total_haircut > 0.04:
            exposure_tier = "MODERATE_CROSS_BORDER_FRICTION"
        else:
            exposure_tier = "PROTECTED_VIA_PASS_THROUGH_CONTRACTS"

        return {
            "symbol": symbol.upper(),
            "status": "EXPORT_EVALUATED",
            "is_quarantined": False,
            "macro_valuation_haircut_pct": round(total_haircut * 100.0, 1),
            "conviction_multiplier": multiplier,
            "exposure_tier": exposure_tier,
            "rationale": (
                f"Export revenue constitutes {export_revenue_pct:.1f}% (US/EU: {us_eu_revenue_share_pct:.1f}%). "
                f"Pass-through contractual protection: {has_bilateral_pass_through_clauses}. "
                f"China input dependency: {raw_material_china_import_pct:.1f}%. Net haircut: {total_haircut*100:.1f}%."
            ),
        }
