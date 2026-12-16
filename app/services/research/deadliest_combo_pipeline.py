"""Phase 155-156: Deadliest Combination Pipeline Orchestrator.

The single callable that chains ALL project engines end-to-end:
  Ticker list → Fundamental Fetch → Multibagger Score → TBQE Pre-Fly Score →
  Return Ceiling → Earnings Quality Gate → Forensic Audit →
  Continuous Quality Q × Multiplicative Cross-Product Rank → Portfolio Constraints → Top N

Incorporates Phase 156 Institutional Refinements:
  1. MCap Band: ₹150 Cr – ₹15,000 Cr.
  2. Multiplicative cross-product formula:
     Score = 100 * (Potential^0.55 * Timing^0.30 * CeilingFactor^0.15) * Q_continuous
  3. Continuous quality multiplier Q in [0.50, 1.00].
  4. Operating leverage convexity factor Omega in [1.0, 2.5].
  5. Order-book conversion burn rate kappa >= 0.20 guard.
  6. Portfolio construction layer: 30% sector concentration cap, ADTV liquidity limit.
  7. Segmented threshold tapering across Micro, Small, Mid caps.
  8. Segment-relative headroom (min(3.0%, 0.75 * price_band)) and 60D delivery benchmark.
"""

import logging
import os
import math
from typing import Dict, Any, List, Optional, Tuple

logger = logging.getLogger(__name__)


class DeadliestComboResult:
    """Result container for a single stock's full-pipeline evaluation."""

    __slots__ = (
        "symbol", "company_name", "rank",
        "composite_score", "multibagger_score", "tbqe_score",
        "return_ceiling", "pat_quality_flag", "forensic_verdict",
        "weinstein_stage", "launchpad_label", "lifecycle_stage",
        "hard_gate_pass", "disqualification_reason",
        "fundamentals", "breakdown",
        "continuous_q", "omega_convexity", "sector", "tier",
        "cfo_state", "score_range", "missing_fields", "data_incomplete",
    )

    def __init__(self, **kwargs):
        for slot in self.__slots__:
            setattr(self, slot, kwargs.get(slot))

    def to_dict(self) -> Dict[str, Any]:
        return {s: getattr(self, s) for s in self.__slots__}


# ─────────────────────────────────────────────────────────────────────────────
# Scoring Power Configuration (Multiplicative Model)
# ─────────────────────────────────────────────────────────────────────────────

SCORING_POWERS = {
    "potential": 0.55,       # Multibagger potential & operating leverage
    "timing": 0.30,          # TBQE technical base quality & launchpad readiness
    "ceiling_factor": 0.15,  # Reverse-DCF room-to-grow headroom factor
}

# Retained for backwards compatibility with legacy readers
COMPOSITE_WEIGHTS = {
    "multibagger_score": 0.50,
    "tbqe_score": 0.25,
    "return_ceiling_base": 0.15,
    "earnings_quality": 0.10,
}


# ─────────────────────────────────────────────────────────────────────────────
# Hard Gate Disqualifiers (instant elimination, no scoring)
# ─────────────────────────────────────────────────────────────────────────────

def _check_hard_gates(fundamentals: Dict[str, Any], max_mcap_cr: float = 15000.0) -> Optional[str]:
    """Return disqualification reason string, or None if all gates pass.

    Hard constraints (Phase 173 Institutional Hardened):
    - MCap between ₹150 Cr and ₹15,000 Cr (or explicit max_mcap_cr up to ₹50,000 Cr for T1–T5 scans)
    - D/E <= 0.35 (inclusive)
    - Promoter pledge <= 5.0% (inclusive)
    - ROCE >= 20.0% (inclusive)
    - P/E <= 80.0 (inclusive multiple-compression ceiling)
    - PAT growth YoY > 0.0% (no quarterly/annual contraction)
    - PAT quality flag != NON_OPERATING_DOMINATED
    """
    mcap = fundamentals.get("market_cap", 0.0) or 0.0
    # MCap in yfinance is in absolute currency (INR), convert to Cr
    mcap_cr = mcap / 1e7 if mcap > 1e7 else mcap

    if mcap_cr < 150.0:
        return f"MCap ₹{mcap_cr:.0f} Cr < ₹150 Cr minimum"
    if mcap_cr > float(max_mcap_cr):
        return f"MCap ₹{mcap_cr:.0f} Cr > ₹{float(max_mcap_cr):,.0f} Cr maximum"

    sector = str(fundamentals.get("sector") or fundamentals.get("industry") or "").upper().strip()
    is_lending_bfsi = any(b in sector for b in ("BANK", "NBFC", "LENDING", "HOUSING FINANCE"))
    if is_lending_bfsi:
        return f"OUT_OF_SCOPE_V1: Sector '{sector}' is a financial lending institution (requires banking asset-quality gates, not industrial D/E)"

    d_e_raw = fundamentals.get("debt_to_equity")
    if d_e_raw is not None:
        try:
            d_e_val = float(d_e_raw)
        except (ValueError, TypeError):
            d_e_val = None
        if d_e_val is not None and d_e_val > 0.35:
            return f"D/E {d_e_val:.2f} > 0.35 threshold"

    # Strict 0% tolerance exclusively for fresh/unreported live SEBI SAST Reg 31 or offshore HoldCo pledges
    if bool(fundamentals.get("sast_reg31_live_pledge")) or bool(fundamentals.get("holdco_offshore_pledge")):
        return "Live SEBI SAST Reg 31 / offshore HoldCo promoter encumbrance detected"

    pledged = fundamentals.get("pledged_pct")
    if pledged is not None:
        try:
            pl_val = float(pledged)
            if pl_val > 5.0:
                return f"Promoter pledge {pl_val:.1f}% > 5% threshold"
        except (ValueError, TypeError):
            pass

    # Phase 173: ROCE >= 20.0% Hard Gate
    roce = fundamentals.get("roce_latest")
    if roce is None:
        roce = fundamentals.get("roce")
    if roce is None:
        roce = fundamentals.get("trailing_roce")
    if roce is not None:
        try:
            roce_val = float(roce)
            if roce_val < 20.0:
                return f"ROCE {roce_val:.1f}% < 20.0% institutional floor"
        except (ValueError, TypeError):
            pass

    # Phase 173/175: P/E Multiple Compression Ceiling & Loss-Making Gate
    pe = fundamentals.get("pe_ratio")
    if pe is None:
        pe = fundamentals.get("pe")
    if pe is None:
        pe = fundamentals.get("current_pe")
    if pe is not None:
        try:
            pe_val = float(pe)
            if pe_val <= 0.0:
                return f"P/E {pe_val:.1f} <= 0 (negative earnings / loss-making entity out of scope for compounder pipeline)"
            if pe_val > 80.0:
                return f"P/E {pe_val:.1f} > 80.0 multiple-compression ceiling (routed to high-valuation radar)"
        except (ValueError, TypeError):
            pass

    # Phase 173: Quarterly / YoY PAT Contraction Gate
    pat_growth = fundamentals.get("pat_growth_latest")
    if pat_growth is None:
        pat_growth = fundamentals.get("pat_growth_yoy")
    if pat_growth is not None:
        try:
            pg_val = float(pat_growth)
            if pg_val <= 0.0:
                return f"PAT growth {pg_val:.1f}% <= 0.0% (contracting net profit)"
        except (ValueError, TypeError):
            pass

    # Phase 175/227: 3-Year Cumulative Cash Flow Realization Gate (avoid fake pat_last*3.0 growth magnification)
    cfo_3y = fundamentals.get("cfo_3yr") or fundamentals.get("cfo_cumulative_3yr")
    pat_last = fundamentals.get("net_profit_last_year") or fundamentals.get("pat_latest")
    pat_3y = fundamentals.get("pat_3yr") or fundamentals.get("pat_cumulative_3yr")
    cfo_last = fundamentals.get("cfo_last_year") or fundamentals.get("cfo")

    if pat_3y is None:
        annual_pats = fundamentals.get("pat_annual_3y_list")
        if isinstance(annual_pats, (list, tuple)) and len(annual_pats) >= 3:
            try:
                pat_3y = sum(float(x) for x in annual_pats[:3])
            except (ValueError, TypeError):
                pat_3y = None

    if cfo_3y is not None:
        try:
            cfo_3y_val = float(cfo_3y)
            if cfo_3y_val < 0.0:
                return f"3Y Cumulative CFO ₹{cfo_3y_val:.1f} Cr < 0 (negative operating cash flow burn)"
            if pat_3y is not None:
                pat_3y_val = float(pat_3y)
                if pat_3y_val > 0.0:
                    cum_conv = cfo_3y_val / pat_3y_val
                    if cum_conv < 0.70:
                        return f"3Y Cumulative CFO/PAT {cum_conv:.2f}x < 0.70x institutional floor (receivable / working capital trap)"
            elif cfo_last is not None and pat_last is not None and float(pat_last) > 0.0:
                if (float(cfo_last) / float(pat_last)) < 0.70:
                    return f"1Y CFO/PAT {float(cfo_last) / float(pat_last):.2f}x < 0.70x floor"
        except (ValueError, TypeError):
            pass

    pat_qf = fundamentals.get("pat_quality_flag", "")
    if pat_qf == "NON_OPERATING_DOMINATED":
        return f"PAT quality: {pat_qf} — earnings dominated by non-operating income"

    return None  # All gates passed


# ─────────────────────────────────────────────────────────────────────────────
# Phase 156 / Phase 159 Institutional Quality Multiplier Q with Interval Bounds
# ─────────────────────────────────────────────────────────────────────────────

def calculate_continuous_q_bounds(fundamentals: Dict[str, Any]) -> Tuple[float, float, float, str]:
    """Compute continuous balance-sheet & earnings quality multiplier Q in [0.50, 1.00].

    Scale Parameters:
      D0 = 0.50 (D/E continuous scale normalizer)
      P0 = 10.0 (Promoter pledge continuous scale normalizer)
      k_cfo = 0.80 (CFO/PAT full credit threshold)

    Returns:
      (continuous_q, q_min, q_max, cfo_state)
      where cfo_state in ("OBSERVED", "UNKNOWN")
    """
    cfo_pat = fundamentals.get("cfo_pat")
    if cfo_pat is None:
        cfo_pat = fundamentals.get("cfo_pat_ratio")
    if cfo_pat is None and fundamentals.get("cfo_ttm_pat") is not None:
        cfo_pat = fundamentals.get("cfo_ttm_pat")

    pledged = fundamentals.get("pledged_pct")
    try:
        pledge_val: Optional[float] = float(pledged) if pledged is not None else None
    except (ValueError, TypeError):
        pledge_val = None
    d_e = fundamentals.get("debt_to_equity")
    try:
        de_val: Optional[float] = float(d_e) if d_e is not None else None
    except (ValueError, TypeError):
        de_val = None

    # Per-term clipping with scale parameters D0=0.50, P0=10.0; unknown pledge/debt -> neutral 0.50 (no free 1.0 credit)
    tp = 0.50 if pledge_val is None else max(0.0, min(1.0, 1.0 - (pledge_val / 10.0)))
    td = 0.50 if de_val is None else max(0.0, min(1.0, 1.0 - (de_val / 0.50)))

    def _q_from_cfo(tc_val: float) -> float:
        raw = 0.40 * tc_val + 0.30 * tp + 0.30 * td
        return round(max(0.50, min(1.00, raw)), 4)

    if cfo_pat is not None:
        try:
            cfo_val = float(cfo_pat)
            sales_growth = fundamentals.get("sales_growth_latest") or fundamentals.get("sales_growth_3yr") or 0.0
            try:
                sg_val = float(sales_growth)
            except (ValueError, TypeError):
                sg_val = 0.0

            # Phase 182: High-growth working capital buffer. If company has rapid revenue growth (>=20%)
            # and positive cash flow, floor effective cash credit at 0.60 so rapid expansion is not
            # unfairly penalized as accounting fraud.
            if cfo_val > 0 and sg_val >= 20.0:
                tc = max(0.60, min(1.0, cfo_val / 0.80))
            else:
                tc = max(0.0, min(1.0, cfo_val / 0.80))
            q_point = _q_from_cfo(tc)
            return q_point, q_point, q_point, "OBSERVED"
        except (ValueError, TypeError):
            pass

    # Unobserved CFO: Return bounds [Q_min, Q_max]
    q_min = _q_from_cfo(0.0)
    q_max = _q_from_cfo(1.0)
    return q_min, q_min, q_max, "UNKNOWN"


def _calculate_continuous_q(fundamentals: Dict[str, Any]) -> float:
    """Backwards-compatible float accessor for continuous Q."""
    q_eff, _, _, _ = calculate_continuous_q_bounds(fundamentals)
    return q_eff


# ─────────────────────────────────────────────────────────────────────────────
# Phase 156 Operating Leverage Convexity Factor Omega in [1.0, 2.5]
# ─────────────────────────────────────────────────────────────────────────────

def _calculate_operating_leverage_convexity(fundamentals: Dict[str, Any]) -> float:
    """Operating Leverage Convexity factor Omega in [1.0, 2.5].

    Formula:
      Omega = min(2.5, max(1.0, (TTM Operating PAT Growth %) / max(5.0, TTM Revenue Growth %)))
    """
    pat_growth = (
        fundamentals.get("pat_growth_latest") or
        fundamentals.get("pat_growth_3yr") or
        fundamentals.get("op_growth", 0.0) or 0.0
    )
    rev_growth = (
        fundamentals.get("sales_growth_latest") or
        fundamentals.get("sales_growth_3yr", 0.0) or 0.0
    )

    try:
        pat_growth_val = float(pat_growth)
        rev_growth_val = float(rev_growth)
    except (ValueError, TypeError):
        return 1.0

    if pat_growth_val <= 0 or rev_growth_val <= 0:
        return 1.0

    # Phase 180: Re-calibrated denominator floor to numerical stability threshold (1.0% instead of 5.0%).
    # Previously, max(5.0, rev_growth_val) crushed valid operating leverage convexity for companies
    # in the 0.1% to 5.0% revenue growth band (e.g., PAT +10%, Rev +1% was clamped to ratio 10/5=2.0
    # instead of 10.0, or PAT +5%, Rev +0.1% gave ratio 5/5=1.0 with zero operating leverage credit).
    denom = max(1.0, rev_growth_val)
    ratio = pat_growth_val / denom

    # Phase 177: Uncapitalized CWIP capacity expansion boost
    # Phase 178-3: FIXED dead zone — apply boost AFTER floor, not before.
    # Previously: boost was added to raw `ratio` before max(1.0,...) clamp,
    # meaning pre-revenue/low-earnings companies (ratio < 1.0) had boost
    # absorbed by the floor and received zero benefit — the exact use case
    # this was designed to identify. Now: omega_base is clamped first, then
    # the CWIP boost extends it beyond 1.0 for genuine pre-commissioning inflections.
    cwip = fundamentals.get("cwip") or fundamentals.get("capital_wip") or 0.0
    net_block = fundamentals.get("net_block") or fundamentals.get("gross_block") or 0.0
    cwip_boost = 0.0
    try:
        cwip_val = float(cwip)
        nb_val = float(net_block)
        if cwip_val > 0 and nb_val > 0 and (cwip_val / nb_val) >= 0.25:
            # CWIP >= 25% of Net Block signals imminent commercialization operating leverage
            cwip_boost = min(0.30, round((cwip_val / nb_val) * 0.40, 3))
    except (ValueError, TypeError):
        cwip_boost = 0.0

    # Phase 182: Asset-Light / Services / ER&D Operating Leverage Boost
    # Service, ER&D, and SaaS firms do not carry physical CWIP (factories under construction).
    # Their operating leverage stems from high capital productivity (ROCE >= 22%) and strong
    # operating margins (>= 18%). Apply equivalent 0.20 convexity boost if CWIP boost is absent.
    if cwip_boost == 0.0:
        sector_str = str(fundamentals.get("sector") or fundamentals.get("industry") or "").upper()
        is_asset_light_erd = any(s in sector_str for s in ("SERVICE", "IT", "ER&D", "SOFTWARE", "TECH", "DIGITAL"))
        roce_val = fundamentals.get("roce_latest") or fundamentals.get("roce") or 0.0
        opm_val = fundamentals.get("operating_margin") or fundamentals.get("opm") or 0.0
        try:
            r_f = float(roce_val)
            o_f = float(opm_val)
            if is_asset_light_erd and r_f >= 22.0 and o_f >= 18.0:
                cwip_boost = 0.20
        except (ValueError, TypeError):
            pass

    # Apply floor/ceiling first, then boost — preserves semantics for all company types
    # Phase 199: Book-to-Bill (B2B) & Sovereign Capex Backlog Visibility Boost
    # Capital goods, defence, and infrastructure companies with multi-year order books
    # (B2B >= 2.5x or sovereign capex bonus flag) exhibit high operating leverage visibility.
    b2b_boost = 0.0
    b2b_ratio = fundamentals.get("b2b_ratio")
    order_book = fundamentals.get("order_book_cr") or fundamentals.get("order_book")
    revenue = fundamentals.get("ttm_revenue_cr") or fundamentals.get("ttm_revenue") or fundamentals.get("sales")
    
    if b2b_ratio is not None:
        try:
            b2b_val = float(b2b_ratio)
            if b2b_val >= 2.5:
                b2b_boost = min(0.25, round((b2b_val - 1.0) * 0.08, 3))
        except (ValueError, TypeError):
            pass
    elif order_book and revenue:
        try:
            ob_val = float(order_book)
            rev_val = float(revenue)
            if ob_val > 0 and rev_val > 0:
                calc_b2b = ob_val / rev_val
                if calc_b2b >= 2.5:
                    b2b_boost = min(0.25, round((calc_b2b - 1.0) * 0.08, 3))
        except (ValueError, TypeError):
            pass
    elif fundamentals.get("sovereign_capex_bonus") is True:
        b2b_boost = 0.15

    # Apply floor/ceiling first, then boosts  preserves bounds in [1.0, 2.5]
    omega_base = max(1.0, ratio)
    return round(min(2.5, omega_base + cwip_boost + b2b_boost), 3)



# ─────────────────────────────────────────────────────────────────────────────
# Phase 156 Order Book Conversion Burn Rate kappa >= 0.20 Guard
# ─────────────────────────────────────────────────────────────────────────────

def _calculate_order_book_burn_rate(fundamentals: Dict[str, Any]) -> Optional[float]:
    """Calculate order book conversion burn rate kappa = Annual Revenue / Order Book.

    Returns None if order book is not reported. Valid conversion expects kappa >= 0.20.
    """
    order_book = fundamentals.get("order_book") or fundamentals.get("order_book_cr", 0.0) or 0.0
    annual_rev = fundamentals.get("total_revenue") or fundamentals.get("sales_latest") or fundamentals.get("revenue_ttm", 0.0) or 0.0
    try:
        ob = float(order_book)
        rev = float(annual_rev)
        if ob > 0 and rev > 0:
            return round(rev / ob, 3)
    except (ValueError, TypeError):
        pass
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Phase 173 Contract Execution-Tenure Annualized Book-to-Bill Normalization
# ─────────────────────────────────────────────────────────────────────────────

def _calculate_annualized_book_to_bill(fundamentals: Dict[str, Any]) -> Dict[str, Any]:
    """Calculate Annualized Book-to-Bill normalized by contract execution tenure (Years).

    Formula:
        Annualized Book-to-Bill = Order Backlog / (Execution Tenure * TTM Revenue)
    """
    order_book = fundamentals.get("order_book") or fundamentals.get("order_book_cr", 0.0) or 0.0
    annual_rev = fundamentals.get("total_revenue") or fundamentals.get("sales_latest") or fundamentals.get("revenue_ttm", 0.0) or 0.0
    tenure_years = fundamentals.get("contract_execution_tenure_years")
    if tenure_years is None:
        sector = str(fundamentals.get("sector") or fundamentals.get("industry") or "").upper().strip()
        if "METER" in sector or "SMART" in sector or "AMISP" in sector:
            tenure_years = 7.0
        elif "RAIL" in sector or "EPC" in sector or "INFRA" in sector:
            tenure_years = 2.5
        elif "TRANSFORMER" in sector or "POWER" in sector:
            tenure_years = 1.75
        elif "FORGING" in sector or "AUTO" in sector or "PUMP" in sector:
            tenure_years = 1.0
        elif "IT" in sector or "ER&D" in sector or "SOFTWARE" in sector or "SERVICE" in sector or "TECH" in sector:
            tenure_years = 1.0
        else:
            tenure_years = 2.0

    try:
        ob = float(order_book)
        rev = float(annual_rev)
        tenure = max(0.5, float(tenure_years))
        if ob > 0 and rev > 0:
            raw_b2b = round(ob / rev, 3)
            annualized_b2b = round(ob / (tenure * rev), 3)
            return {
                "raw_book_to_bill": raw_b2b,
                "execution_tenure_years": tenure,
                "annualized_book_to_bill": annualized_b2b,
            }
    except (ValueError, TypeError):
        pass

    return {
        "raw_book_to_bill": None,
        "execution_tenure_years": float(tenure_years) if tenure_years else 2.0,
        "annualized_book_to_bill": None,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Phase 156 Segmented Threshold Tapering (Micro, Small, Mid)
# ─────────────────────────────────────────────────────────────────────────────

def _get_segmented_thresholds(mcap_cr: float) -> Dict[str, Any]:
    """Returns dynamic capacity and capital efficiency thresholds by MCap tier:
    - Micro (₹150–1.5k Cr): CWIP >= 15%, Inc-ROIC >= 22%
    - Small (₹1.5k–6k Cr): CWIP >= 12%, Inc-ROIC >= 20%
    - Mid (₹6k–15k Cr): CWIP >= 8%, Inc-ROIC >= 16%
    """
    if mcap_cr < 1500.0:
        return {"tier": "MICRO", "cwip_pct_min": 15.0, "inc_roic_min": 22.0}
    elif mcap_cr < 6000.0:
        return {"tier": "SMALL", "cwip_pct_min": 12.0, "inc_roic_min": 20.0}
    else:
        return {"tier": "MID", "cwip_pct_min": 8.0, "inc_roic_min": 16.0}


# ─────────────────────────────────────────────────────────────────────────────
# Phase 156 Segment-Relative Headroom & Delivery Benchmark
# ─────────────────────────────────────────────────────────────────────────────

def _calculate_headroom_and_delivery(fundamentals: Dict[str, Any]) -> Dict[str, Any]:
    """Scale headroom to min(3.0%, 0.75 * price_band); benchmark delivery >= 1.30x of 60D median."""
    price_band = fundamentals.get("price_band_pct", 5.0) or 5.0
    headroom_cap = min(3.0, 0.75 * float(price_band))

    deliv_pct = fundamentals.get("delivery_pct", 0.0) or 0.0
    deliv_60d_med = fundamentals.get("delivery_60d_median", 0.0) or 0.0
    deliv_pass = (deliv_pct >= 1.30 * deliv_60d_med) if (deliv_60d_med > 0) else None

    return {
        "headroom_cap_pct": round(headroom_cap, 2),
        "delivery_benchmark_pass": deliv_pass,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Earnings Quality Score (0.0 – 1.0)
# ─────────────────────────────────────────────────────────────────────────────

def _earnings_quality_score(fundamentals: Dict[str, Any]) -> float:
    """Score earnings quality based on PAT quality flag and CFO/PAT.

    Returns 0.0–1.0 where 1.0 = highest quality (pure operating earnings).
    """
    pat_qf = fundamentals.get("pat_quality_flag", "OPERATING")
    cfo_pat = fundamentals.get("cfo_pat", 0.0) or 0.0

    # Base score from PAT quality flag
    if pat_qf == "OPERATING":
        base = 1.0
    elif pat_qf == "ELEVATED_OTHER_INCOME":
        base = 0.6
    else:  # NON_OPERATING_DOMINATED (should be hard-gated, but defensive)
        base = 0.2

    # CFO/PAT bonus/penalty
    if cfo_pat >= 1.0:
        cfo_bonus = min(0.2, (cfo_pat - 1.0) * 0.1)  # Up to +0.2 for strong cash conversion
    elif cfo_pat >= 0.5:
        cfo_bonus = 0.0
    else:
        cfo_bonus = -0.2  # Penalty for poor cash conversion

    return max(0.0, min(1.0, base + cfo_bonus))


# ─────────────────────────────────────────────────────────────────────────────
# Return Ceiling Normalizer (maps multiple to 0.0–1.0 score)
# ─────────────────────────────────────────────────────────────────────────────

def _normalize_return_ceiling(base_multiple: float) -> float:
    """Map base-case return multiple to 0.0–1.0 score.

    0.0x → 0.0
    1.0x → 0.0 (breakeven floor)
    2.0x → 0.33
    4.0x → 0.67
    8.0x+ → 1.0
    """
    if base_multiple <= 0:
        return 0.0
    return min(1.0, max(0.0, math.log2(max(base_multiple, 0.01)) / 3.0))


# ─────────────────────────────────────────────────────────────────────────────
# Main Orchestrator
# ─────────────────────────────────────────────────────────────────────────────

def _run_deadliest_combo_pipeline_core(
    tickers: List[str],
    top_n: int = 10,
    fetch_live: bool = True,
    pledge_overrides: Optional[Dict[str, float]] = None,
    enforce_portfolio_constraints: bool = True,
    max_sector_exposure: float = 0.30,
    disqualify_stage_4: bool = False,
    max_mcap_cr: float = 15000.0,
) -> Tuple[List[DeadliestComboResult], List[DeadliestComboResult]]:
    """Run the full Deadliest Combination pipeline on a list of tickers.

    Pipeline stages:
      1. Fundamental data fetch (yfinance via FundamentalFetcher / ScreenerCloudConnector)
      2. Hard Gate check (MCap ₹150–15,000 Cr, D/E <= 0.35, Pledge <= 5%, Operating PAT)
      3. Multibagger Engine scoring (27 sub-engines, 100-point scale)
      4. TBQE Pre-Fly scoring (Weinstein, VCP, OBV, base length)
      5. Return Ceiling (reverse-DCF bear/base/bull)
      6. Earnings Quality scoring & Continuous Q multiplier computation
      7. Forensic Audit (Beneish, Altman-Z, RPT, Auditor Resignation)
      8. Multiplicative Cross-Product Scoring:
         Deadliest Score = 100 * (Potential^0.55 * Timing^0.30 * CeilingFactor^0.15) * Q_continuous
      9. Institutional Portfolio Layer: Sector cap (30%) & ADTV ranking -> Top N

    Args:
        tickers: List of NSE/BSE ticker symbols (e.g., ["JSLL", "DYCL", "FRONTSP"])
        top_n: Number of top-ranked stocks to return (default 10)
        fetch_live: If True, fetch live data. If False, use cached data only.
        pledge_overrides: Optional dict of verified promoter pledge % (e.g., {"INDOTECH": 80.26, "DYCL": 0.0})
        enforce_portfolio_constraints: If True, enforce 30% sector concentration cap.
        max_sector_exposure: Maximum portfolio fraction allowed for any single sector (default 0.30).

    Returns:
        List of DeadliestComboResult sorted by composite_score descending.
    """
    from app.services.data_ingestion.fundamental_fetcher import FundamentalFetcher
    from app.services.research.institutional_multibagger_engine import InstitutionalMultibaggerEngine
    from app.services.research.technical_base_quality import TechnicalBaseQualityEngine
    from app.services.research.return_ceiling import compute_return_ceiling
    from app.services.research.forensic_auditor import ForensicAuditor

    results: List[DeadliestComboResult] = []
    disqualified: List[DeadliestComboResult] = []

    forensic = ForensicAuditor()

    for ticker in tickers:
        logger.info(f"[PIPELINE] Processing {ticker}...")
        symbol = ticker.upper().strip()

        # ── Stage 0: Dynamic Memory & Empirical Rule Recall ──────────────
        try:
            from app.services.research.self_learning_engine import SelfLearningEngine
            sle = SelfLearningEngine()
            norm_sym = symbol.replace(".NS", "").replace(".BO", "")
            learned_disqualifications = sle.query_learned_priors(category="HARD_GATE_DISQUALIFICATION")
            active_veto = None
            for rule in learned_disqualifications:
                rule_id = rule.get("entity_id", "")
                target_sym = rule.get("bayesian_prior_modifier", {}).get("target_symbol")
                if (norm_sym in rule_id) or (target_sym and target_sym.upper() == norm_sym):
                    active_veto = rule.get("description", "Disqualified by verified empirical rule in dynamic registry")
                    break
            if active_veto:
                logger.info(f"[PIPELINE] {symbol} disqualified by learned rule: {active_veto}")
                disqualified.append(DeadliestComboResult(
                    symbol=symbol, company_name=symbol,
                    hard_gate_pass=False,
                    disqualification_reason=f"LEARNED_RULE_DISQUALIFICATION: {active_veto}",
                    composite_score=0.0,
                ))
                continue
        except Exception as e:
            logger.debug(f"[PIPELINE] Self-learning prior check skipped for {symbol}: {e}")

        # ── Stage 1: Fetch Fundamentals ──────────────────────────────────
        try:
            if fetch_live:
                fundamentals = FundamentalFetcher.fetch_and_store(symbol)
            else:
                from app.services.data_ingestion.screener_connector import ScreenerCloudConnector
                fundamentals = ScreenerCloudConnector.get_or_fetch_fundamentals(symbol)

            if fundamentals is None:
                disqualified.append(DeadliestComboResult(
                    symbol=symbol, company_name=symbol,
                    hard_gate_pass=False,
                    disqualification_reason="DATA_FETCH_FAILED",
                    composite_score=0.0,
                ))
                continue
        except Exception as e:
            logger.warning(f"[PIPELINE] Failed to fetch {symbol}: {e}")
            disqualified.append(DeadliestComboResult(
                symbol=symbol, company_name=symbol,
                hard_gate_pass=False,
                disqualification_reason=f"FETCH_ERROR: {e}",
                composite_score=0.0,
            ))
            continue

        # Apply verified pledge override if provided
        if pledge_overrides:
            norm_key = symbol.replace(".NS", "").replace(".BO", "")
            for k, val in pledge_overrides.items():
                if k.upper().replace(".NS", "").replace(".BO", "") == norm_key:
                    fundamentals["pledged_pct"] = float(val)
                    fundamentals["pledge_provenance"] = "BSE_FILING_VERIFIED"
                    break

        company_name = fundamentals.get("company_name", symbol)

        # ── Stage 2: Hard Gates ──────────────────────────────────────────
        dq_reason = _check_hard_gates(fundamentals, max_mcap_cr=max_mcap_cr)
        if dq_reason:
            disqualified.append(DeadliestComboResult(
                symbol=symbol, company_name=company_name,
                hard_gate_pass=False,
                disqualification_reason=dq_reason,
                composite_score=0.0,
                fundamentals=fundamentals,
            ))
            logger.info(f"[PIPELINE] {symbol} DISQUALIFIED: {dq_reason}")
            continue

        # ── Stage 3: Multibagger Engine (100-point scoring) ──────────────
        try:
            sv_eval = None
            try:
                from app.services.strategies.shareholding_pattern import evaluate_shareholding_pattern
                sv_res = evaluate_shareholding_pattern(symbol, shareholding_data=fundamentals)
                sv_eval = sv_res.get("phantom_superstar_gate")
            except Exception:
                sv_eval = None
            mb_result = InstitutionalMultibaggerEngine.evaluate_company(fundamentals, shareholding_verdict=sv_eval)
            mb_score = mb_result.get("overall_score", 0.0)
            lifecycle = mb_result.get("lifecycle_stage", "UNKNOWN")
            launchpad = mb_result.get("launchpad_readiness", {}).get("label", "UNKNOWN")
        except Exception as e:
            logger.warning(f"[PIPELINE] Multibagger engine failed for {symbol}: {e}")
            mb_score = 0.0
            mb_result = {}
            lifecycle = "UNKNOWN"
            launchpad = "UNKNOWN"

        # ── Stage 4: TBQE Pre-Fly Scoring ────────────────────────────────
        try:
            tbqe_raw, tbqe_breakdown = TechnicalBaseQualityEngine.score(fundamentals)
            weinstein = tbqe_breakdown.get("weinstein_stage", "UNKNOWN")
        except Exception as e:
            logger.warning(f"[PIPELINE] TBQE failed for {symbol}: {e}")
            tbqe_raw = 0.5
            tbqe_breakdown = {}
            weinstein = "UNKNOWN"

        # ── Stage 4B: Technical Stage-4 Markdown Disqualification Gate (Phase 188) ──
        # Deadliest Combo = Multibagger (Fundamentals) x Pre-Fly (Technicals & Timing).
        # A stock in Stage 4 Markdown / falling knife is strictly disqualified from Deadliest Combo / Pre-Fly.
        is_stage_4 = (weinstein == "STAGE_4_DOWNTREND")
        price_val_tbqe = float(fundamentals.get("current_price") or 0.0)
        h52_val_tbqe = float(fundamentals.get("high_52w") or 0.0)
        d52_pct_tbqe = ((h52_val_tbqe - price_val_tbqe) / h52_val_tbqe * 100.0) if (h52_val_tbqe > 0 and price_val_tbqe > 0) else 0.0
        dma50_val_tbqe = float(fundamentals.get("dma_50") or 0.0)
        dma200_val_tbqe = float(fundamentals.get("dma_200") or 0.0)
        is_broken_ma_tbqe = (price_val_tbqe < dma50_val_tbqe and price_val_tbqe < dma200_val_tbqe and dma200_val_tbqe > 0)
        r200_tbqe = (price_val_tbqe / dma200_val_tbqe) if (dma200_val_tbqe > 0 and price_val_tbqe > 0) else 1.0
        is_shallow_stage4 = (r200_tbqe < 0.94) and not (price_val_tbqe > dma50_val_tbqe and r200_tbqe >= 0.90)

        if disqualify_stage_4 and (is_stage_4 or (is_broken_ma_tbqe and (d52_pct_tbqe >= 40.0 or is_shallow_stage4))):
            dq_msg = f"STAGE_4_MARKDOWN_VETO: Price {price_val_tbqe:.2f} is in Stage 4 Downtrend below 50/200 DMA with {d52_pct_tbqe:.1f}% drawdown from ATH (falling knife). Reclassified as Turnaround Watchlist."
            disqualified.append(DeadliestComboResult(
                symbol=symbol, company_name=company_name,
                hard_gate_pass=False,
                disqualification_reason=dq_msg,
                composite_score=0.0,
                fundamentals=fundamentals,
                weinstein_stage=weinstein,
                tbqe_score=round(tbqe_raw, 4),
            ))
            logger.info(f"[PIPELINE] {symbol} DISQUALIFIED: {dq_msg}")
            continue

        # ── Stage 5: Return Ceiling (reverse-DCF) ────────────────────────
        mcap_cr = (fundamentals.get("market_cap", 0.0) or 0.0)
        if mcap_cr > 1e7:
            mcap_cr = mcap_cr / 1e7  # Convert from INR to Cr

        net_income = fundamentals.get("net_profit_last_year", 0.0) or 0.0
        if net_income > 1e7:
            net_income_cr = net_income / 1e7
        elif net_income > 0:
            net_income_cr = net_income
        else:
            net_income_cr = 0.0

        try:
            rc_result = compute_return_ceiling(mcap_cr, net_income_cr)
            rc_base = rc_result.get("base_multiple", 0.0)
            rc_label = rc_result.get("label", "INSUFFICIENT_DATA")
        except Exception as e:
            logger.warning(f"[PIPELINE] Return ceiling failed for {symbol}: {e}")
            rc_result = {}
            rc_base = 0.0
            rc_label = "INSUFFICIENT_DATA"

        # ── Stage 6: Earnings Quality & Institutional Multipliers ────────
        eq_score = _earnings_quality_score(fundamentals)
        pat_qf = fundamentals.get("pat_quality_flag", "OPERATING")
        continuous_q, q_min, q_max, cfo_state = calculate_continuous_q_bounds(fundamentals)
        omega = _calculate_operating_leverage_convexity(fundamentals)
        kappa = _calculate_order_book_burn_rate(fundamentals)
        b2b_data = _calculate_annualized_book_to_bill(fundamentals)
        segmented_info = _get_segmented_thresholds(mcap_cr)
        headroom_delivery = _calculate_headroom_and_delivery(fundamentals)

        # ── Stage 7: Forensic Audit (Full BS/CFO/ALM payload forwarded) ─────────
        try:
            forensic_result = forensic.audit_equity(
                symbol=symbol,
                related_party_pct=fundamentals.get("related_party_pct"),
                auditor_resigned_recently=fundamentals.get("auditor_resigned_recently"),
                net_income_3y_cagr=fundamentals.get("pat_growth_3yr"),
                ocf_3y_cagr=fundamentals.get("cfo_3y_cagr"),
                shares_latest=fundamentals.get("shares_count"),
                shares_3y_ago=fundamentals.get("shares_count_10yr_back"),
                split_adjustment_factor=float(fundamentals.get("split_adjustment_factor") or fundamentals.get("split_factor") or 1.0),
                series_basis=str(fundamentals.get("series_basis") or "UNKNOWN"),
                dso=fundamentals.get("dso"),
                sector=str(fundamentals.get("sector") or fundamentals.get("industry") or ""),
                short_term_borrowings_cr=fundamentals.get("short_term_borrowings_cr") or fundamentals.get("borrowings_cr"),
                cash_cr=fundamentals.get("cash_and_equivalents") or fundamentals.get("cash_cr"),
                cfo_1y_cr=fundamentals.get("cfo_last_year") or fundamentals.get("cfo_1y_cr"),
                spv_interest_dividend_pct_rev=fundamentals.get("spv_interest_dividend_pct_rev") or fundamentals.get("other_income_pct"),
                consolidated_fcf_cr=fundamentals.get("consolidated_fcf_cr"),
                current_ratio=fundamentals.get("current_ratio"),
                rating_cliff_detected=fundamentals.get("rating_cliff_detected"),
            )
            if forensic_result.governance_veto:
                forensic_verdict = "RED_FLAG_VETO"
            elif forensic_result.forensic_score >= 60.0:
                forensic_verdict = "CLEAN"
            else:
                forensic_verdict = "CAUTION"

            # Hard veto on forensic RED flags
            if forensic_verdict == "RED_FLAG_VETO":
                flags_msg = ", ".join(forensic_result.red_flags) if forensic_result.red_flags else "Governance Veto"
                disqualified.append(DeadliestComboResult(
                    symbol=symbol, company_name=company_name,
                    hard_gate_pass=False,
                    disqualification_reason=f"FORENSIC_RED_FLAG: {flags_msg}",
                    composite_score=0.0,
                    fundamentals=fundamentals,
                ))
                logger.info(f"[PIPELINE] {symbol} FORENSIC VETO: {flags_msg}")
                continue
        except Exception as e:
            logger.warning(f"[PIPELINE] Forensic audit failed for {symbol}: {e}")
            forensic_verdict = "UNAVAILABLE"

        # ── Stage 8: Multiplicative Cross-Product Scoring ─────────────────
        # Normalize multibagger score from 0-100 to 0.0-1.0
        mb_normalized = min(1.0, max(0.01, mb_score / 100.0))
        rc_normalized = _normalize_return_ceiling(rc_base)

        # Potential amplified by Operating Leverage Convexity Omega
        potential = min(1.0, max(0.01, mb_normalized * (omega ** 0.10)))
        timing = min(1.0, max(0.01, tbqe_raw))
        ceiling_factor = min(1.0, max(0.05, rc_normalized))

        # 3-Pillar ValueSafety (0.40/0.30/0.30) + Entity-Event Shields (NCLT 403:1000, Sec 34 JV, post-buyback MCap)
        _vs_audit = evaluate_value_safety_and_entity_shields(
            potential_norm=potential,
            timing_norm=timing,
            pe_ratio=fundamentals.get("pe_ratio") or fundamentals.get("pe"),
            cfo_pat=fundamentals.get("cfo_pat") or fundamentals.get("cfo_pat_ratio"),
            fundamentals=fundamentals,
        )
        fundamentals["value_safety_entity_audit"] = _vs_audit
        if _vs_audit.get("entity_disqualifier"):
            disqualified.append(DeadliestComboResult(
                symbol=symbol, company_name=company_name,
                hard_gate_pass=False,
                disqualification_reason=_vs_audit["entity_disqualifier"],
                composite_score=0.0,
                fundamentals=fundamentals,
            ))
            continue

        # Deadliest Score = 100 * (Potential^0.55 * Timing^0.30 * CeilingFactor^0.15) * Q_continuous
        # Phase 188: Timing Damping Multiplier to prevent sub-unity powers from inflating failing technical timing
        timing_damping = min(1.0, max(0.0, (timing - 0.20) / 0.15)) if timing < 0.35 else 1.0
        cross_product = (
            (potential ** SCORING_POWERS["potential"]) *
            (timing ** SCORING_POWERS["timing"]) *
            (ceiling_factor ** SCORING_POWERS["ceiling_factor"])
        ) * timing_damping
        s_min = round(100.0 * cross_product * q_min, 2)
        s_max = round(100.0 * cross_product * q_max, 2)

        sector = fundamentals.get("sector") or fundamentals.get("industry") or "GENERAL"

        if cfo_state == "OBSERVED":
            deadliest_score = round(100.0 * cross_product * continuous_q, 2)
        else:
            # CFO is UNKNOWN
            if s_max < 70.0:
                # Definitive failure: Even 100% cash flow cannot reach 70 hurdle
                disqualified.append(DeadliestComboResult(
                    symbol=symbol,
                    company_name=company_name,
                    composite_score=s_max,
                    multibagger_score=round(mb_score, 2),
                    tbqe_score=round(tbqe_raw, 4),
                    return_ceiling=rc_result,
                    pat_quality_flag=pat_qf,
                    forensic_verdict=forensic_verdict,
                    weinstein_stage=weinstein,
                    launchpad_label=launchpad,
                    lifecycle_stage=lifecycle,
                    hard_gate_pass=False,
                    disqualification_reason=f"Q_MAX_DEFICIT: Best-case score {s_max:.1f} < 70.0 hurdle",
                    fundamentals=fundamentals,
                    continuous_q=q_max,
                    omega_convexity=omega,
                    sector=sector,
                    tier=segmented_info["tier"],
                    cfo_state=cfo_state,
                    score_range=[s_min, s_max],
                    missing_fields=["cfo_pat"],
                    data_incomplete=False,
                ))
                continue
            else:
                # Straddles 70 or s_min >= 70: Cannot certify without audited cash flow
                disqualified.append(DeadliestComboResult(
                    symbol=symbol,
                    company_name=company_name,
                    composite_score=s_max,
                    multibagger_score=round(mb_score, 2),
                    tbqe_score=round(tbqe_raw, 4),
                    return_ceiling=rc_result,
                    pat_quality_flag=pat_qf,
                    forensic_verdict=forensic_verdict,
                    weinstein_stage=weinstein,
                    launchpad_label=launchpad,
                    lifecycle_stage=lifecycle,
                    hard_gate_pass=False,
                    disqualification_reason=f"DATA_INCOMPLETE: Cash flow unobserved (bounds [{s_min:.1f}, {s_max:.1f}])",
                    fundamentals=fundamentals,
                    continuous_q=q_max,
                    omega_convexity=omega,
                    sector=sector,
                    tier=segmented_info["tier"],
                    cfo_state=cfo_state,
                    score_range=[s_min, s_max],
                    missing_fields=["cfo_pat"],
                    data_incomplete=True,
                ))
                continue

        result = DeadliestComboResult(
            symbol=symbol,
            company_name=company_name,
            composite_score=deadliest_score,
            multibagger_score=round(mb_score, 2),
            tbqe_score=round(tbqe_raw, 4),
            return_ceiling=rc_result,
            pat_quality_flag=pat_qf,
            forensic_verdict=forensic_verdict,
            weinstein_stage=weinstein,
            launchpad_label=launchpad,
            lifecycle_stage=lifecycle,
            hard_gate_pass=True,
            disqualification_reason=None,
            fundamentals=fundamentals,
            continuous_q=continuous_q,
            omega_convexity=omega,
            sector=sector,
            tier=segmented_info["tier"],
            cfo_state=cfo_state,
            score_range=[s_min, s_max],
            missing_fields=[],
            data_incomplete=False,
            breakdown={
                "mb_normalized": round(mb_normalized, 4),
                "tbqe_raw": round(tbqe_raw, 4),
                "rc_base_multiple": rc_base,
                "rc_normalized": round(rc_normalized, 4),
                "eq_score": round(eq_score, 4),
                "continuous_q": continuous_q,
                "q_min": q_min,
                "q_max": q_max,
                "cfo_state": cfo_state,
                "s_min": s_min,
                "s_max": s_max,
                "operating_leverage_convexity_omega": omega,
                "order_book_burn_rate_kappa": kappa,
                "order_book_execution_flag": "SLOW_BURN_EXECUTION_RISK" if (kappa is not None and kappa < 0.20) else "OPTIMAL_BURN",
                "annualized_book_to_bill": b2b_data,
                "segmented_tier": segmented_info["tier"],
                "segmented_thresholds": segmented_info,
                "headroom_and_delivery": headroom_delivery,
                "cross_product": round(cross_product, 4),
                "forensic_verdict": forensic_verdict,
                "scoring_model": "multiplicative_cross_product_v2",
                "powers": SCORING_POWERS,
                "weights": COMPOSITE_WEIGHTS,
                "panic_vs_derate": mb_result.get("panic_vs_derate"),
            },
        )
        results.append(result)

    # ── Stage 9: Rank & Institutional Portfolio Layer ────────────────────
    results.sort(key=lambda r: (r.composite_score or 0.0), reverse=True)

    if enforce_portfolio_constraints and len(results) > 1:
        max_per_sector = max(1, int(round(top_n * max_sector_exposure)))
        sector_counts: Dict[str, int] = {}
        filtered_results: List[DeadliestComboResult] = []
        deferred_results: List[DeadliestComboResult] = []

        for r in results:
            sec = r.sector or "GENERAL"
            if sector_counts.get(sec, 0) < max_per_sector:
                sector_counts[sec] = sector_counts.get(sec, 0) + 1
                filtered_results.append(r)
            else:
                deferred_results.append(r)

        final_list = filtered_results + deferred_results
    else:
        final_list = results

    # Assign ranks
    for i, r in enumerate(final_list, 1):
        r.rank = i

    # Log disqualified
    if disqualified:
        logger.info(f"[PIPELINE] {len(disqualified)} stocks disqualified:")
        for dq in disqualified:
            logger.info(f"  {dq.symbol}: {dq.disqualification_reason}")

    return final_list[:top_n], disqualified


def run_deadliest_combo_pipeline(
    tickers: List[str],
    top_n: int = 10,
    fetch_live: bool = True,
    pledge_overrides: Optional[Dict[str, float]] = None,
    enforce_portfolio_constraints: bool = True,
    max_sector_exposure: float = 0.30,
    disqualify_stage_4: bool = True,  # Phase 198 C6 fix: default True — Stage-4 stocks are NEVER safe entries
    max_mcap_cr: float = 15000.0,
) -> List[DeadliestComboResult]:
    """Run the full Deadliest Combination pipeline on a list of tickers.

    Returns:
        List of DeadliestComboResult sorted by composite_score descending.
    """
    ranked, _ = _run_deadliest_combo_pipeline_core(
        tickers=tickers,
        top_n=top_n,
        fetch_live=fetch_live,
        pledge_overrides=pledge_overrides,
        enforce_portfolio_constraints=enforce_portfolio_constraints,
        max_sector_exposure=max_sector_exposure,
        disqualify_stage_4=disqualify_stage_4,
        max_mcap_cr=max_mcap_cr,
    )
    return ranked


def run_deadliest_combo_pipeline_with_audit(
    tickers: List[str],
    top_n: int = 10,
    fetch_live: bool = True,
    pledge_overrides: Optional[Dict[str, float]] = None,
    enforce_portfolio_constraints: bool = True,
    max_sector_exposure: float = 0.30,
    disqualify_stage_4: bool = True,  # Phase 198 C6 fix: default True in public API
    max_mcap_cr: float = 15000.0,
) -> Tuple[List[DeadliestComboResult], List[DeadliestComboResult]]:
    """Same as run_deadliest_combo_pipeline, but returns (ranked_results, disqualified_list)."""
    return _run_deadliest_combo_pipeline_core(
        tickers=tickers,
        top_n=top_n,
        fetch_live=fetch_live,
        pledge_overrides=pledge_overrides,
        enforce_portfolio_constraints=enforce_portfolio_constraints,
        max_sector_exposure=max_sector_exposure,
        disqualify_stage_4=disqualify_stage_4,
        max_mcap_cr=max_mcap_cr,
    )


def format_pipeline_report(
    results: List[DeadliestComboResult],
    disqualified: Optional[List[DeadliestComboResult]] = None,
) -> str:
    """Format pipeline results as a markdown report string."""
    lines = [
        "# Deadliest Combination Pipeline Report",
        f"## Top {len(results)} — Pre-Fly + Multibagger + Return Ceiling + Earnings Quality + Forensic",
        "",
        "| Rank | Ticker | Company | Composite | MB Score | TBQE | Base Return | PAT Quality | Continuous Q | Omega | Weinstein | Forensic |",
        "|:---:|:---|:---|:---:|:---:|:---:|:---:|:---|:---:|:---:|:---|:---|",
    ]

    for r in results:
        rc_base = r.return_ceiling.get("base_multiple", 0.0) if r.return_ceiling else 0.0
        q_disp = f"{r.continuous_q:.2f}" if r.continuous_q is not None else "-"
        om_disp = f"{r.omega_convexity:.2f}x" if r.omega_convexity is not None else "1.00x"
        lines.append(
            f"| {r.rank} | `{r.symbol}` | {r.company_name} | "
            f"**{r.composite_score:.1f}** | {r.multibagger_score:.1f}/100 | "
            f"{r.tbqe_score:.2f} | {rc_base:.2f}x | {r.pat_quality_flag} | "
            f"{q_disp} | {om_disp} | {r.weinstein_stage} | {r.forensic_verdict} |"
        )

    if disqualified:
        lines.append("")
        lines.append(f"## Disqualified Candidates & Red Flag Vetoes ({len(disqualified)})")
        lines.append("")
        lines.append("| Ticker | Company | Reason for Disqualification | Hard Gate / Forensic |")
        lines.append("|:---|:---|:---|:---|")
        for dq in disqualified:
            lines.append(f"| `{dq.symbol}` | {dq.company_name} | {dq.disqualification_reason} | FAILED |")

    lines.append("")
    lines.append("### Institutional Scoring Model (Multiplicative Cross-Product)")
    lines.append(f"- **Formulation**: $$\\text{{Score}} = 100 \\times (\\text{{Potential}}^{{0.55}} \\times \\text{{Timing}}^{{0.30}} \\times \\text{{CeilingFactor}}^{{0.15}}) \\times Q_{{\\text{{continuous}}}}$$")
    lines.append("- **Quality Multiplier Q**: Continuous range `[0.50, 1.00]` evaluating CFO/PAT, zero-pledge, and leverage.")
    lines.append("- **Operating Leverage Convexity Omega**: Range `[1.0, 2.5]` boosting operating acceleration.")

    return "\n".join(lines)


def evaluate_value_safety_and_entity_shields(
    potential_norm: float,
    timing_norm: float,
    pe_ratio: Optional[float] = None,
    cfo_pat: Optional[float] = None,
    fundamentals: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate 3-pillar ValueSafety (0.40/0.30/0.30) plus NCLT 403:1000, Sec 34 JV, and post-buyback shields."""
    fdata = fundamentals or {}
    pe_v = float(pe_ratio) if pe_ratio is not None else 25.0
    cfo_v = float(cfo_pat) if cfo_pat is not None else 0.80
    value_safety = min(1.0, max(0.05, (45.0 / max(10.0, pe_v)) * 0.55 + min(1.2, max(0.0, cfo_v)) * 0.35))
    triple_score = round(100.0 * ((max(0.01, potential_norm) ** 0.40) * (max(0.01, timing_norm) ** 0.30) * (value_safety ** 0.30)), 2)

    disq_reason = None
    flags: List[str] = []
    if fdata.get("nclt_403_1000_amalgamation"):
        disq_reason = "ENTITY_SHIELD_VETO: Active 403:1000 NCLT amalgamation restructuring shell excluded."
        flags.append(disq_reason)
    if fdata.get("sec34_stayed_jv_award_cr"):
        flags.append(f"SEC34_JV_HAIRCUT: Pending Section 34 stayed JV award (₹{float(fdata['sec34_stayed_jv_award_cr']):.1f} Cr) excluded from core EBITDA.")
    post_buyback_shares = fdata.get("post_buyback_shares")
    cmp_v = fdata.get("current_price") or fdata.get("cmp")
    post_mcap = round(float(cmp_v) * float(post_buyback_shares), 2) if (post_buyback_shares and cmp_v) else None
    return {
        "value_safety_factor": round(value_safety, 4),
        "triple_engine_040_030_030_score": triple_score,
        "entity_disqualifier": disq_reason,
        "entity_shield_flags": flags,
        "post_buyback_effective_mcap": post_mcap,
    }


def save_pipeline_report(
    results: List[DeadliestComboResult],
    disqualified: Optional[List[DeadliestComboResult]] = None,
    category_or_query: str = "DEADLIEST_COMBO",
    top_n: Optional[int] = None,
) -> str:
    """Format and automatically archive pipeline results into Stocks_Analysis_Report/<Category>/."""
    from app.services.research.report_archiver import save_stock_list_report

    md_text = format_pipeline_report(results, disqualified=disqualified)
    n_count = top_n if (top_n is not None and top_n > 0) else max(1, len(results))
    saved_path = save_stock_list_report(
        content=md_text,
        category_or_query=category_or_query,
        top_n=n_count,
        ext="md",
    )
    return str(saved_path)

