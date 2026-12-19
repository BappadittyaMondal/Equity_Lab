"""Competitive Advantage & Moat Trajectory Engine (Strategy Engine E7 / Tier 2).

Evaluates dynamic Moat Strength (0-100), Moat Trajectory (strengthening/stable/weakening),
and multidimensional competitive advantage dimensions per Section 13 of the Institutional Framework:
1. Pricing Power (1-5)
2. Switching Costs (1-5)
3. Brand Moat / Intangibles (1-5)
4. Network Effects (1-5)
5. Cost Advantage / Scale (1-5)
6. Regulatory / Technical Barriers (1-5)
"""

from typing import Dict, Any, Optional
from datetime import datetime
from app.services.market_data import normalize_symbol, create_meta_header


def evaluate_moat_score(
    symbol: str,
    inputs: Optional[Dict[str, int]] = None,
    as_of: Optional[datetime] = None,
    chokepoint_inputs: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate multidimensional Moat Score (0-100) and Trajectory."""
    norm_symbol = normalize_symbol(symbol)
    
    if not inputs:
        # Check if empirical fundamentals exist for symbol to ground moat assessment
        try:
            from app.services.db import get_connection
            conn = get_connection()
            sym_clean = norm_symbol.replace(".NS", "").replace(".BO", "")
            row = conn.execute(
                "SELECT roce_latest, roe_latest, opm_latest FROM company_fundamentals WHERE symbol = ? OR symbol = ?",
                (norm_symbol, sym_clean)
            ).fetchone()
            conn.close()
            if row and row[0] is not None:
                roce = float(row[0])
                opm = float(row[2]) if row[2] is not None else 15.0
                pricing = 4 if opm >= 20.0 else (3 if opm >= 12.0 else 2)
                cost_adv = 4 if roce >= 25.0 else (3 if roce >= 15.0 else 2)
                barriers = 4 if roce >= 20.0 else 3
                inputs = {
                    "pricing_power": pricing,
                    "switching_costs": 3,
                    "brand_moat": 3,
                    "network_effects": 2,
                    "cost_advantage": cost_adv,
                    "regulatory_barriers": barriers
                }
        except Exception:
            pass

    if not inputs:
        return {
            "symbol": norm_symbol,
            "status": "data_insufficient",
            "executed_at": datetime.now().isoformat(),
            "moat_score": None,
            "moat_classification": "UNASSESSED",
            "moat_trajectory": "UNKNOWN",
            "dimensions": {},
            "evidence": ["Moat qualitative inputs unobserved."],
            "meta": create_meta_header(source="Competitive Advantage Engine (E7)")
        }
    
    # Benchmark inputs (scale 1 to 5)
    defaults = {
        "pricing_power": 3,
        "switching_costs": 3,
        "brand_moat": 3,
        "network_effects": 2,
        "cost_advantage": 3,
        "regulatory_barriers": 3,
    }
    
    ratings = defaults.copy()
    if inputs:
        for k, v in inputs.items():
            if k in ratings:
                ratings[k] = max(1, min(5, int(v)))

    # Compute raw score (Max possible rating sum = 30)
    total_points = sum(ratings.values())
    moat_score = round((total_points / 30.0) * 100.0, 1)

    # Determine Moat Classification
    if moat_score >= 80.0:
        moat_class = "WIDE_MOAT"
    elif moat_score >= 55.0:
        moat_class = "NARROW_MOAT"
    else:
        moat_class = "NO_MOAT"

    # Trajectory heuristic based on pricing power and cost advantage
    if ratings["pricing_power"] >= 4 and ratings["cost_advantage"] >= 4:
        trajectory = "STRENGTHENING"
    elif ratings["pricing_power"] <= 2 and ratings["cost_advantage"] <= 2:
        trajectory = "WEAKENING"
    else:
        trajectory = "STABLE"

    evidence = [
        f"Moat Classification: {moat_class} (Score: {moat_score}/100)",
        f"Moat Trajectory: {trajectory}",
        f"Pricing Power: {ratings['pricing_power']}/5 | Switching Costs: {ratings['switching_costs']}/5",
        f"Cost Advantage: {ratings['cost_advantage']}/5 | Network Effects: {ratings['network_effects']}/5",
    ]

    cp_cfg = chokepoint_inputs if chokepoint_inputs is not None else {}
    chokepoint_reality = evaluate_chokepoint_and_capacity_reality(
        is_midstream_chokepoint=bool(cp_cfg.get("is_midstream_chokepoint", False)),
        has_standard_lockin=bool(cp_cfg.get("has_standard_lockin", False)),
        phase1_capacity_tpa=cp_cfg.get("phase1_capacity_tpa"),
        domestic_demand_tpa=cp_cfg.get("domestic_demand_tpa"),
        cost_gap_vs_import_pct=cp_cfg.get("cost_gap_vs_import_pct"),
    )

    return {
        "symbol": norm_symbol,
        "executed_at": datetime.now().isoformat(),
        "moat_score": moat_score,
        "moat_classification": moat_class,
        "moat_trajectory": trajectory,
        "dimensions": ratings,
        "chokepoint_capacity_reality": chokepoint_reality,
        "evidence": evidence,
        "meta": create_meta_header(source="Competitive Advantage Engine (E7)")
    }


def evaluate_chokepoint_and_capacity_reality(
    is_midstream_chokepoint: bool = False,
    has_standard_lockin: bool = False,
    phase1_capacity_tpa: Optional[float] = None,
    domestic_demand_tpa: Optional[float] = None,
    cost_gap_vs_import_pct: Optional[float] = None,
) -> Dict[str, Any]:
    """Additive Phase 231 advisory check: midstream bottleneck/lock-in quality vs early-stage import-substitution capacity reality."""
    chokepoint_bonus = 0.0
    if is_midstream_chokepoint:
        chokepoint_bonus += 5.0
    if has_standard_lockin:
        chokepoint_bonus += 5.0

    coverage_ratio_pct = None
    catalyst_flag = "NOT_EVALUATED"
    if phase1_capacity_tpa is not None and domestic_demand_tpa is not None and domestic_demand_tpa > 0:
        coverage_ratio_pct = round((float(phase1_capacity_tpa) / float(domestic_demand_tpa)) * 100.0, 2)
        if coverage_ratio_pct < 15.0 or (cost_gap_vs_import_pct is not None and cost_gap_vs_import_pct >= 20.0):
            catalyst_flag = "EARLY_PHASE_HEADLINE_CAUTION"
        elif coverage_ratio_pct >= 40.0 and (cost_gap_vs_import_pct is None or cost_gap_vs_import_pct <= 10.0):
            catalyst_flag = "SCALED_IMPORT_SUBSTITUTION"
        else:
            catalyst_flag = "TRANSITIONAL_RAMP"

    return {
        "is_midstream_chokepoint": bool(is_midstream_chokepoint),
        "has_standard_lockin": bool(has_standard_lockin),
        "advisory_moat_bonus": chokepoint_bonus,
        "phase1_capacity_tpa": phase1_capacity_tpa,
        "domestic_demand_tpa": domestic_demand_tpa,
        "demand_coverage_pct": coverage_ratio_pct,
        "cost_gap_vs_import_pct": cost_gap_vs_import_pct,
        "catalyst_reality_flag": catalyst_flag,
    }
