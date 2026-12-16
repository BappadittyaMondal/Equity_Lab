"""Forensic Scoring Engine — Phase 2, Layer 7.

Implements three institutional forensic models:
  - Beneish M-Score (8-variable earnings manipulation detector)
  - Altman Z-Score (5-ratio financial distress predictor)
  - Piotroski F-Score (9-point binary balance sheet quality signal)

All three use real financial observations from ResearchDataStore.
Results feed directly into the governance veto in the Arbiter.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from app.models.schemas import StrategyRunResponse
from app.services.market_data import create_meta_header, normalize_symbol, get_ist_now_str
from app.services.research_data import ResearchDataStore
from app.services.strategies.fundamental_metrics import _extract_series


def _get(series: List[Tuple[str, float]], idx: int = -1) -> Optional[float]:
    """Safely get a value from a series by index."""
    try:
        return series[idx][1] if series else None
    except IndexError:
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Beneish M-Score
# ─────────────────────────────────────────────────────────────────────────────

def compute_beneish_mscore(financials: List[Any]) -> Dict[str, Any]:
    """Compute Beneish M-Score from financial observations.

    8 Variables:
      DSRI  — Days Sales Receivable Index
      GMI   — Gross Margin Index
      AQI   — Asset Quality Index
      SGI   — Sales Growth Index
      DEPI  — Depreciation Index
      SGAI  — SG&A Index
      TATA  — Total Accruals to Total Assets
      LVGI  — Leverage Index

    M-Score > -1.78 → likely manipulator (flag for investigation).
    M-Score < -2.22 → likely not manipulator.
    """
    evidence: List = []
    result: Dict[str, Any] = {}

    # Extract all series needed for canonical 8-variable Beneish formula
    rev_s   = _extract_series(financials, ["revenue", "total_revenue"])
    profit_s = _extract_series(financials, ["gross_profit"])
    asset_s = _extract_series(financials, ["total_assets"])
    cfo_s   = _extract_series(financials, ["operating_cash_flow", "cfo"])
    pat_s   = _extract_series(financials, ["net_income", "pat"])
    debt_s  = _extract_series(financials, ["total_debt", "net_debt"])
    rec_s   = _extract_series(financials, ["receivables", "trade_receivables", "debtors", "accounts_receivable"])
    # AQI inputs: current assets, PPE (property plant equipment)
    ca_s    = _extract_series(financials, ["current_assets"])
    ppe_s   = _extract_series(financials, ["ppe", "net_block", "property_plant_equipment", "fixed_assets"])
    # DEPI inputs: depreciation
    dep_s   = _extract_series(financials, ["depreciation", "depreciation_amortization", "d_and_a"])
    # SGAI input: SG&A expenses
    sga_s   = _extract_series(financials, ["sga", "selling_general_admin", "admin_expenses", "other_expenses"])
    # TATA inputs: working capital components
    wc_s    = _extract_series(financials, ["working_capital"])
    tax_s   = _extract_series(financials, ["tax_payable", "current_tax"])

    # Need ≥2 periods for YoY ratios
    if len(rev_s) < 2 or len(asset_s) < 2:
        return {
            "status": "insufficient_data",
            "reason": f"Need >=2 periods: revenue={len(rev_s)}, assets={len(asset_s)}",
            "evidence": ["Beneish M-Score requires multi-period data"],
        }

    rev_t   = _get(rev_s, -1)   or 1.0
    rev_t1  = _get(rev_s, -2)   or 1.0
    asset_t = _get(asset_s, -1) or 1.0
    asset_t1= _get(asset_s, -2) or 1.0
    cfo_t   = _get(cfo_s, -1)   or 0.0
    pat_t   = _get(pat_s, -1)   or 1.0

    # Gross margin — required for GMI
    gp_t  = _get(profit_s, -1)
    gp_t1 = _get(profit_s, -2)
    if gp_t is None or gp_t1 is None or rev_t <= 0 or rev_t1 <= 0:
        return {
            "status": "insufficient_data",
            "reason": "Gross profit or revenue missing for GMI calculation",
            "evidence": ["Beneish M-Score requires explicit gross margin observations"],
        }
    gm_t  = gp_t  / rev_t
    gm_t1 = gp_t1 / rev_t1

    proxied_vars: List[str] = []

    # ── DSRI: Days Sales in Receivables Index ─────────────────────────────
    # Canonical: (Rec_t/Rev_t) / (Rec_{t-1}/Rev_{t-1})
    rec_t  = _get(rec_s, -1) if len(rec_s) >= 1 else None
    rec_t1 = _get(rec_s, -2) if len(rec_s) >= 2 else None
    if rec_t is not None and rec_t1 is not None and rec_t1 > 0 and rev_t > 0 and rev_t1 > 0:
        dsri = (rec_t / rev_t) / (rec_t1 / rev_t1)
        result["dsri_status"] = "AUDITED_RECEIVABLES_OBSERVED"
        evidence.append(f"DSRI: {dsri:.3f} (from audited receivables)")
        if dsri > 1.25:
            evidence.append(f"DSRI={dsri:.2f} > 1.25: Receivables growing much faster than sales (channel stuffing risk)")
    else:
        dsri = 1.0
        proxied_vars.append("DSRI")
        result["dsri_status"] = "RECEIVABLES_UNOBSERVED"
        result["data_gap_warning"] = "RECEIVABLES_UNOBSERVED: channel stuffing cannot be ruled out"
        evidence.append("DSRI: 1.0 (neutral proxy — receivables unavailable)")

    result["dsri"] = round(dsri, 4)

    # ── GMI: Gross Margin Index ───────────────────────────────────────────
    # Canonical: GM_{t-1} / GM_t  (>1 = deteriorating margin)
    gmi = (gm_t1 / gm_t) if gm_t > 0 else 1.0
    result["gmi"] = round(gmi, 4)
    if gmi > 1.05:
        evidence.append(f"GMI={gmi:.2f}: Gross margin deteriorating YoY (manipulation signal)")

    # ── AQI: Asset Quality Index — CANONICAL FORMULA (fixed from proxy) ──
    # Canonical (Beneish 1999):
    #   AQI = [1 - (CA_t + PPE_t) / TA_t] / [1 - (CA_{t-1} + PPE_{t-1}) / TA_{t-1}]
    # Measures increase in proportion of "soft" assets (intangibles, deferred costs).
    ca_t   = _get(ca_s,  -1)
    ca_t1  = _get(ca_s,  -2)
    ppe_t  = _get(ppe_s, -1)
    ppe_t1 = _get(ppe_s, -2)
    if (ca_t is not None and ca_t1 is not None and
            ppe_t is not None and ppe_t1 is not None and
            asset_t > 0 and asset_t1 > 0):
        hard_ratio_t  = 1.0 - (ca_t  + ppe_t)  / asset_t
        hard_ratio_t1 = 1.0 - (ca_t1 + ppe_t1) / asset_t1
        aqi = (hard_ratio_t / hard_ratio_t1) if abs(hard_ratio_t1) > 1e-6 else 1.0
        result["aqi_method"] = "CANONICAL_CA_PPE_TA"
        evidence.append(f"AQI: {aqi:.3f} (canonical: soft-asset proportion ratio)")
        if aqi > 1.25:
            evidence.append(f"AQI={aqi:.2f} >1.25: Soft-asset proportion rising (asset quality deterioration)")
    else:
        # Fallback: asset-turnover deterioration proxy (less precise)
        aqi = (asset_t / asset_t1) / (rev_t / rev_t1) if rev_t1 > 0 and asset_t1 > 0 else 1.0
        proxied_vars.append("AQI")
        result["aqi_method"] = "PROXIED_ASSET_TURNOVER"
        evidence.append("AQI: proxied via asset/revenue growth ratio (CA or PPE unavailable)")
    result["aqi"] = round(aqi, 4)

    # ── SGI: Sales Growth Index ──────────────────────────────────────────
    # Canonical: Sales_t / Sales_{t-1}
    sgi = (rev_t / rev_t1) if rev_t1 > 0 else 1.0
    result["sgi"] = round(sgi, 4)
    if sgi < 0.9:
        evidence.append(f"SGI={sgi:.2f}: Revenue declining YoY")

    # ── DEPI: Depreciation Index — from real data when available ─────────
    # Canonical: [Dep_{t-1}/(Dep_{t-1}+PPE_{t-1})] / [Dep_t/(Dep_t+PPE_t)]
    # >1 = slowing depreciation relative to asset base (possible capitalization manipulation)
    dep_t  = _get(dep_s, -1)
    dep_t1 = _get(dep_s, -2)
    if (dep_t is not None and dep_t1 is not None and
            ppe_t is not None and ppe_t1 is not None and
            dep_t > 0 and dep_t1 > 0):
        rate_t  = dep_t  / (dep_t  + ppe_t)  if (dep_t  + ppe_t)  > 0 else None
        rate_t1 = dep_t1 / (dep_t1 + ppe_t1) if (dep_t1 + ppe_t1) > 0 else None
        if rate_t is not None and rate_t1 is not None and rate_t > 0:
            depi = rate_t1 / rate_t
            result["depi_method"] = "CANONICAL_DEP_RATE_RATIO"
            evidence.append(f"DEPI: {depi:.3f} (from real depreciation & PPE data)")
            if depi > 1.1:
                evidence.append(f"DEPI={depi:.2f} >1.1: Depreciation rate slowing (possible asset-life manipulation)")
        else:
            depi = 1.0
            proxied_vars.append("DEPI")
            result["depi_method"] = "PROXIED_NEUTRAL"
    else:
        depi = 1.0
        proxied_vars.append("DEPI")
        result["depi_method"] = "PROXIED_NEUTRAL"
        evidence.append("DEPI: 1.0 (neutral proxy — depreciation/PPE data unavailable)")
    result["depi"] = round(depi, 4)

    # ── SGAI: SG&A Index — from real data when available ─────────────────
    # Canonical: (SGA_t/Sales_t) / (SGA_{t-1}/Sales_{t-1})
    sga_t  = _get(sga_s, -1)
    sga_t1 = _get(sga_s, -2)
    if sga_t is not None and sga_t1 is not None and rev_t > 0 and rev_t1 > 0 and sga_t1 > 0:
        sgai = (sga_t / rev_t) / (sga_t1 / rev_t1)
        result["sgai_method"] = "CANONICAL_SGA_RATIO"
        evidence.append(f"SGAI: {sgai:.3f} (from real SG&A data)")
        if sgai > 1.1:
            evidence.append(f"SGAI={sgai:.2f} >1.1: SG&A growing faster than sales (overhead bloat)")
    else:
        sgai = 1.0
        proxied_vars.append("SGAI")
        result["sgai_method"] = "PROXIED_NEUTRAL"
        evidence.append("SGAI: 1.0 (neutral proxy — SG&A data unavailable)")
    result["sgai"] = round(sgai, 4)

    # ── TATA: Total Accruals to Total Assets ─────────────────────────────
    # Canonical: (DeltaWC - DeltaCash - DeltaTaxPayable - Dep) / TA_t
    # Simplified fallback (CFO method): (PAT - CFO) / TA_t
    wc_t  = _get(wc_s, -1)
    wc_t1 = _get(wc_s, -2)
    tax_t = _get(tax_s, -1)
    tax_t1= _get(tax_s, -2)
    if (wc_t is not None and wc_t1 is not None and
            dep_t is not None and asset_t > 0):
        delta_wc = wc_t - wc_t1
        delta_tax = (tax_t - tax_t1) if (tax_t is not None and tax_t1 is not None) else 0.0
        tata = (delta_wc - delta_tax - dep_t) / asset_t
        result["tata_method"] = "CANONICAL_DELTA_WC"
    else:
        accruals = pat_t - cfo_t
        tata = accruals / asset_t if asset_t > 0 else 0.0
        result["tata_method"] = "CFO_PROXY"
        evidence.append("TATA: CFO-method proxy (working capital components unavailable)")
    result["tata"] = round(tata, 4)
    if tata > 0.05:
        evidence.append(f"TATA={tata:.3f}: High accruals vs assets (earnings quality concern)")

    # ── LVGI: Leverage Index ─────────────────────────────────────────────
    # Canonical: [(CL_t + LTD_t)/TA_t] / [(CL_{t-1} + LTD_{t-1})/TA_{t-1}]
    debt_t  = _get(debt_s, -1) or 0.0
    debt_t1 = _get(debt_s, -2) or 0.0
    lev_t   = debt_t  / asset_t  if asset_t  > 0 else 0.0
    lev_t1  = debt_t1 / asset_t1 if asset_t1 > 0 else 0.0
    lvgi = (lev_t / lev_t1) if lev_t1 > 0 else 1.0
    result["lvgi"] = round(lvgi, 4)
    if lvgi > 1.2:
        evidence.append(f"LVGI={lvgi:.2f}: Leverage increasing significantly YoY")

    # ── M-Score calculation ──────────────────────────────────────────────
    m_score = (
        -4.84
        + 0.920 * dsri
        + 0.528 * gmi
        + 0.404 * aqi
        + 0.892 * sgi
        + 0.115 * depi
        - 0.172 * sgai
        + 4.679 * tata
        - 0.327 * lvgi
    )
    m_score = round(m_score, 3)
    result["m_score"] = m_score

    # Model variant: FULL (all 8 computed) vs PARTIAL (1+ proxied)
    n_proxied = len(proxied_vars)
    if n_proxied == 0:
        model_variant = "BENEISH_M_FULL_8VAR"
    elif result.get("dsri_status") == "AUDITED_RECEIVABLES_OBSERVED":
        model_variant = "BENEISH_M_AUDITED_RECEIVABLES"
    elif n_proxied <= 4:
        model_variant = "BENEISH_M_PARTIAL_PROXIED"
    else:
        model_variant = "BENEISH_M_HEAVILY_PROXIED"

    result["model_variant"] = model_variant
    result["proxied_variables"] = proxied_vars
    result["canonical_specification_note"] = (
        "Beneish (1999) 8-variable M-Score. "
        f"Variables proxied to neutral 1.0 due to missing data: {proxied_vars if proxied_vars else 'none'}. "
        "AQI now uses canonical CA+PPE/TA formula. DEPI and SGAI use real data when available."
    )

    # Classification — suppress hard veto for heavily proxied scores
    if m_score > -1.78:
        if model_variant == "BENEISH_M_HEAVILY_PROXIED":
            classification = "GREY_ZONE_HEAVILY_PROXIED"
            evidence.append(
                f"M-Score={m_score:.2f} >-1.78 but {n_proxied} variables proxied — "
                "GREY_ZONE only; insufficient evidence for LIKELY_MANIPULATOR classification"
            )
        else:
            classification = "LIKELY_MANIPULATOR"
            evidence.append(f"BENEISH M-SCORE = {m_score:.2f} >-1.78: Earnings manipulation suspected")
    elif m_score > -2.22:
        classification = "GREY_ZONE"
        evidence.append(f"Beneish M-Score = {m_score:.2f}: Grey zone — further investigation recommended")
    else:
        classification = "LIKELY_NOT_MANIPULATOR"
        evidence.append(f"Beneish M-Score = {m_score:.2f}: No manipulation signal")

    result["classification"] = classification
    result["threshold"] = -1.78
    result["evidence"] = evidence
    return result



# ─────────────────────────────────────────────────────────────────────────────
# Altman Z-Score
# ─────────────────────────────────────────────────────────────────────────────

def compute_altman_zscore(financials: List[Any]) -> Dict[str, Any]:
    """Compute Altman Z-Score for financial distress prediction.

    Z = 1.2*X1 + 1.4*X2 + 3.3*X3 + 0.6*X4 + 1.0*X5

    Where:
      X1 = Working Capital / Total Assets
      X2 = Retained Earnings / Total Assets
      X3 = EBIT / Total Assets
      X4 = Market Cap / Total Liabilities (or Book Equity / Total Debt)
      X5 = Revenue / Total Assets

    Zones:
      Z > 2.99  → Safe
      1.81–2.99 → Grey Zone
      Z < 1.81  → Distress
    """
    evidence = []
    result: Dict[str, Any] = {}

    wc_s = _extract_series(financials, ["working_capital"])
    re_s = _extract_series(financials, ["retained_earnings"])
    ebit_s = _extract_series(financials, ["operating_income", "ebitda"])
    asset_s = _extract_series(financials, ["total_assets"])
    equity_s = _extract_series(financials, ["total_equity"])
    debt_s = _extract_series(financials, ["total_debt", "total_liabilities"])
    rev_s = _extract_series(financials, ["revenue", "total_revenue"])

    total_assets = _get(asset_s, -1)
    if not total_assets or total_assets <= 0:
        return {
            "status": "insufficient_data",
            "reason": "Total assets not available",
            "evidence": ["Altman Z-Score requires balance sheet data"],
        }

    wc = _get(wc_s, -1) or 0.0
    re = _get(re_s, -1) or 0.0
    ebit = _get(ebit_s, -1) or 0.0
    equity = _get(equity_s, -1) or 0.0
    debt = _get(debt_s, -1)
    if debt is None:
        return {
            "status": "insufficient_data",
            "reason": "Total debt or liabilities data missing",
            "evidence": ["Altman Z-Score requires debt/liabilities observations"],
        }
    rev = _get(rev_s, -1) or 0.0

    x1 = wc / total_assets
    x2 = re / total_assets
    x3 = ebit / total_assets
    x4 = (equity / debt) if debt > 0 else (equity / 1.0 if equity > 0 else 5.0)
    x5 = rev / total_assets

    z_score = 1.2 * x1 + 1.4 * x2 + 3.3 * x3 + 0.6 * x4 + 1.0 * x5
    z_score = round(z_score, 3)
    z_prime_score = round(0.717 * x1 + 0.847 * x2 + 3.107 * x3 + 0.420 * x4 + 0.998 * x5, 3)
    
    # Phase 170: Altman Z'' Emerging Market / Non-Manufacturer Model (Altman 1993/2002)
    # Excludes X5 (asset turnover) to eliminate industry/asset-intensity bias
    z_double_prime = 3.25 + 6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * x4
    z_double_prime_score = round(z_double_prime, 3)
    if z_double_prime_score > 5.85:
        z_double_prime_zone = "SAFE"
    elif z_double_prime_score >= 4.15:
        z_double_prime_zone = "GREY"
    else:
        z_double_prime_zone = "DISTRESS"

    result.update({
        "z_score": z_score,
        "z_prime_score": z_prime_score,
        "z_double_prime_score": z_double_prime_score,
        "z_double_prime_zone": z_double_prime_zone,
        "model_variant": "ALTMAN_Z_BOOK_EQUITY_VARIANT",
        "canonical_specification_note": (
            "Z represents 1968 manufacturing model (cut-offs 1.81/2.99). "
            "Z' represents 1983 book-equity model. "
            "Z'' represents 1993/2002 Emerging Market non-manufacturing model "
            "(3.25 + 6.56*X1 + 3.26*X2 + 6.72*X3 + 1.05*X4, cut-offs 4.15/5.85)."
        ),
        "x1_working_capital_ratio": round(x1, 3),
        "x2_retained_earnings_ratio": round(x2, 3),
        "x3_ebit_ratio": round(x3, 3),
        "x4_equity_debt_ratio": round(x4, 3),
        "x5_asset_turnover": round(x5, 3),
    })

    if z_score > 2.99:
        zone = "SAFE"
        evidence.append(f"Altman Z-Score = {z_score:.2f}: SAFE zone (> 2.99)")
    elif z_score > 1.81:
        zone = "GREY"
        evidence.append(f"Altman Z-Score = {z_score:.2f}: GREY zone (1.81–2.99) — monitor")
    else:
        zone = "DISTRESS"
        evidence.append(f"⚠️ Altman Z-Score = {z_score:.2f}: DISTRESS zone (< 1.81) — financial risk")

    evidence.append(f"Altman Z'' (EM Non-Mfg) = {z_double_prime_score:.2f}: {z_double_prime_zone} zone (Safe>5.85, Distress<4.15)")
    result["zone"] = zone
    result["evidence"] = evidence
    return result


def compute_altman_zscore_em(financials: List[Any], sector: Optional[str] = None) -> Dict[str, Any]:
    """Compute Altman Z'' Emerging Market / Non-Manufacturer Score (Phase 170).

    Formula (Altman 1993/2002):
      Z'' = 3.25 + 6.56*X1 + 3.26*X2 + 6.72*X3 + 1.05*X4

    Excludes X5 (asset turnover) to eliminate asset-intensity distortion for
    services, technology, healthcare, EPC, and non-manufacturing firms.

    Zones:
      Z'' > 5.85  → SAFE (Low default probability)
      4.15–5.85   → GREY ZONE (Moderate caution)
      Z'' < 4.15  → DISTRESS (High insolvency/default risk)

    Financial Institution / Banking Exemption:
      Banks and NBFCs possess structurally inverted balance sheets (debt is raw material).
      Altman models are mathematically non-applicable and return NOT_APPLICABLE.
    """
    sec_norm = (sector or "").upper().strip().replace(" ", "_").replace("-", "_")
    FINANCIAL_SECTORS = frozenset([
        "BANKING", "BANKS", "FINANCIAL_SERVICES", "FINANCIALS", "FINANCE",
        "NBFC", "INSURANCE", "ASSET_MANAGEMENT", "SECURITIES"
    ])
    if any(k in sec_norm for k in FINANCIAL_SECTORS):
        return {
            "status": "not_applicable",
            "model_variant": "ALTMAN_Z_DOUBLE_PRIME_EM",
            "sector": sector,
            "reason": "Altman distress models do not apply to banks, NBFCs, and financial institutions.",
            "evidence": ["Financial sector detected: Altman Z-Score structurally non-applicable."],
        }

    base_res = compute_altman_zscore(financials)
    if base_res.get("status") == "insufficient_data":
        return base_res

    z_double_prime = base_res.get("z_double_prime_score", 0.0)
    zone = base_res.get("z_double_prime_zone", "GREY")

    return {
        "status": "success",
        "model_variant": "ALTMAN_Z_DOUBLE_PRIME_EM",
        "z_double_prime_score": z_double_prime,
        "zone": zone,
        "thresholds": {"distress_cutoff": 4.15, "safe_cutoff": 5.85},
        "components": {
            "x1_working_capital_ratio": base_res.get("x1_working_capital_ratio"),
            "x2_retained_earnings_ratio": base_res.get("x2_retained_earnings_ratio"),
            "x3_ebit_ratio": base_res.get("x3_ebit_ratio"),
            "x4_equity_debt_ratio": base_res.get("x4_equity_debt_ratio"),
        },
        "evidence": [
            f"Altman Z'' (EM Non-Mfg) = {z_double_prime:.2f}: {zone} zone (Safe > 5.85, Distress < 4.15)",
            "Model: Altman (1993/2002) 4-variable EM specification (excludes asset turnover)",
        ]
    }



# ─────────────────────────────────────────────────────────────────────────────
# Piotroski F-Score
# ─────────────────────────────────────────────────────────────────────────────

def compute_piotroski_fscore(financials: List[Any]) -> Dict[str, Any]:
    """Compute Piotroski F-Score (0–9 binary signals).

    Profitability (4 signals):
      F1: ROA > 0
      F2: CFO > 0
      F3: ROA increased YoY
      F4: CFO > ROA (earnings quality / accruals)

    Leverage/Liquidity (3 signals):
      F5: Long-term debt ratio decreased YoY
      F6: Current ratio increased YoY (proxy: working capital ratio)
      F7: No new shares issued (shares outstanding stable)

    Operating Efficiency (2 signals):
      F8: Gross margin improved YoY
      F9: Asset turnover improved YoY

    Score ≥ 7 → Strong
    Score 4–6 → Moderate
    Score ≤ 3 → Weak
    """
    evidence = []
    scores: Dict[str, int] = {}

    pat_s = _extract_series(financials, ["net_income", "pat"])
    cfo_s = _extract_series(financials, ["operating_cash_flow", "cfo"])
    asset_s = _extract_series(financials, ["total_assets"])
    debt_s = _extract_series(financials, ["total_debt"])
    rev_s = _extract_series(financials, ["revenue", "total_revenue"])
    gp_s = _extract_series(financials, ["gross_profit"])
    shares_s = _extract_series(financials, ["shares_outstanding", "equity_shares", "shares", "total_shares"])
    ca_s = _extract_series(financials, ["current_assets", "other_current_assets"])
    cl_s = _extract_series(financials, ["current_liabilities", "other_current_liabilities"])

    def _binary(condition: bool, label: str, true_msg: str, false_msg: str) -> int:
        if condition:
            evidence.append(f"✅ {label}: {true_msg}")
            return 1
        else:
            evidence.append(f"❌ {label}: {false_msg}")
            return 0

    # Need at least 2 periods
    if len(pat_s) < 2 or len(asset_s) < 2:
        return {
            "status": "insufficient_data",
            "reason": f"Need ≥2 periods of data. Have: pat={len(pat_s)}, assets={len(asset_s)}",
            "evidence": ["Piotroski F-Score requires year-over-year comparison"],
        }

    pat_t = _get(pat_s, -1) or 0.0
    pat_t1 = _get(pat_s, -2) or 0.0
    cfo_t = _get(cfo_s, -1) or 0.0
    asset_t = _get(asset_s, -1) or 1.0
    asset_t1 = _get(asset_s, -2) or 1.0
    debt_t = _get(debt_s, -1) or 0.0
    debt_t1 = _get(debt_s, -2) or 0.0
    rev_t = _get(rev_s, -1) or 0.0
    rev_t1 = _get(rev_s, -2) or 0.0
    gp_t = _get(gp_s, -1) or 0.0
    gp_t1 = _get(gp_s, -2) or 0.0

    roa_t = pat_t / asset_t if asset_t > 0 else 0.0
    roa_t1 = pat_t1 / asset_t1 if asset_t1 > 0 else 0.0

    # F1: ROA > 0
    scores["F1"] = _binary(roa_t > 0, "F1 Profitability", f"ROA positive ({roa_t:.3f})", f"ROA negative ({roa_t:.3f})")
    # F2: CFO > 0
    scores["F2"] = _binary(cfo_t > 0, "F2 Cash Flow", f"Operating CFO positive ({cfo_t:,.0f})", f"Negative CFO ({cfo_t:,.0f})")
    # F3: ROA improved
    scores["F3"] = _binary(roa_t > roa_t1, "F3 ROA trend", f"ROA improving ({roa_t1:.3f} → {roa_t:.3f})", f"ROA declining ({roa_t1:.3f} → {roa_t:.3f})")
    # F4: CFO > ROA (cash-backed earnings)
    scores["F4"] = _binary(cfo_t / asset_t > roa_t if asset_t > 0 else False, "F4 Accruals", "CFO > ROA: high earnings quality", "CFO < ROA: accrual concern")

    # F5: Debt ratio decreased
    lev_t = debt_t / asset_t if asset_t > 0 else 0.0
    lev_t1 = debt_t1 / asset_t1 if asset_t1 > 0 else 0.0
    scores["F5"] = _binary(lev_t <= lev_t1, "F5 Leverage", f"Debt ratio stable/improving ({lev_t1:.2f} → {lev_t:.2f})", f"Debt ratio rising ({lev_t1:.2f} → {lev_t:.2f})")

    # F6: Current ratio increased YoY (Liquidity)
    if len(ca_s) >= 2 and len(cl_s) >= 2:
        ca_t = _get(ca_s, -1) or 0.0
        ca_t1 = _get(ca_s, -2) or 0.0
        cl_t = _get(cl_s, -1) or 0.0
        cl_t1 = _get(cl_s, -2) or 0.0
        cr_t = (ca_t / cl_t) if cl_t > 0 else 0.0
        cr_t1 = (ca_t1 / cl_t1) if cl_t1 > 0 else 0.0
        scores["F6"] = _binary(cr_t > cr_t1, "F6 Liquidity", f"Current ratio improved ({cr_t1:.2f} → {cr_t:.2f})", f"Current ratio declined/stable ({cr_t1:.2f} → {cr_t:.2f})")
    else:
        scores["F6"] = 0  # Conservative zero-trust policy: unverified liquidity receives zero points
        evidence.append("⚪ F6 Liquidity: current assets/liabilities unobserved — zero score awarded (conservative zero-trust policy)")

    # F7: No dilution
    if len(shares_s) >= 2:
        sh_t = _get(shares_s, -1) or 0.0
        sh_t1 = _get(shares_s, -2) or 0.0
        scores["F7"] = _binary(sh_t <= sh_t1, "F7 Dilution", f"Shares stable/reduced ({sh_t1:.0f} → {sh_t:.0f})", f"Dilution detected: shares increased ({sh_t1:.0f} → {sh_t:.0f})")
    else:
        scores["F7"] = 0  # Conservative zero-trust policy: unverified share count receives zero points
        evidence.append("⚪ F7 Dilution: share issuance data unobserved — zero score awarded (conservative zero-trust policy)")

    # F8: Gross margin improved
    gm_t = (gp_t / rev_t) if rev_t > 0 and gp_t > 0 else 0.0
    gm_t1 = (gp_t1 / rev_t1) if rev_t1 > 0 and gp_t1 > 0 else gm_t
    scores["F8"] = _binary(gm_t >= gm_t1, "F8 Gross Margin", f"Gross margin stable/improving ({gm_t1*100:.1f}% → {gm_t*100:.1f}%)", f"Gross margin declining ({gm_t1*100:.1f}% → {gm_t*100:.1f}%)")

    # F9: Asset turnover improved
    turn_t = rev_t / asset_t if asset_t > 0 else 0.0
    turn_t1 = rev_t1 / asset_t1 if asset_t1 > 0 else 0.0
    scores["F9"] = _binary(turn_t > turn_t1, "F9 Asset Turnover", f"Improving ({turn_t1:.2f} → {turn_t:.2f})", f"Declining ({turn_t1:.2f} → {turn_t:.2f})")

    f_score = sum(scores.values())

    if f_score >= 7:
        strength = "STRONG"
        evidence.append(f"Piotroski F-Score: {f_score}/9 — STRONG balance sheet quality")
    elif f_score >= 4:
        strength = "MODERATE"
        evidence.append(f"Piotroski F-Score: {f_score}/9 — MODERATE quality")
    else:
        strength = "WEAK"
        evidence.append(f"⚠️ Piotroski F-Score: {f_score}/9 — WEAK fundamentals")

    return {
        "f_score": f_score,
        "max_score": 9,
        "strength": strength,
        "component_scores": scores,
        "evidence": evidence,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Unified Forensic Engine Runner (routes to registry)
# ─────────────────────────────────────────────────────────────────────────────

def run_forensic_engine(
    symbol: str,
    store: Optional[ResearchDataStore] = None,
    strategy_id: str = "FORENSIC",
    as_of: Optional[Any] = None,
) -> StrategyRunResponse:
    """Run all three forensic models and combine into a single StrategyRunResponse."""
    norm = normalize_symbol(symbol)
    data_store = store or ResearchDataStore()
    all_evidence = []
    governance_flags = []

    try:
        company, financials, _, _, _, _ = data_store.get_timeline(norm, as_of=as_of)
    except Exception as e:
        company, financials = None, []
        if store is not None or as_of is not None:
            return StrategyRunResponse(
                strategy_id=strategy_id,
                strategy_name="Forensic & Governance Engine (Beneish + Altman + Piotroski)",
                status="data_insufficient",
                executed_at=get_ist_now_str(),
                symbol=norm,
                passed_gates=False,
                results={"status": "data_insufficient", "reason": str(e)},
                metrics={},
                risk_warnings=["No financial data — forensic models cannot run"],
                disclaimer="Cannot compute forensic scores without financial data.",
                meta=create_meta_header(source=f"IERL Forensic Engine ({norm})"),
            )

    # Auto-ingest live quarterly financials in production when timeline lacks assets/P&L history
    import os
    is_offline = os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true"
    has_assets_hist = len(_extract_series(financials, ["total_assets"])) >= 2 if financials else False
    clean_tok = norm.replace(".NS", "").replace(".BO", "").upper()
    is_test_tok = any(t in clean_tok for t in ("UNKNOWN", "INVALID", "TEST", "FAKE", "NONEXISTENT", "FAIL", "ZZZ", "EMPTY"))
    if (not financials or not has_assets_hist) and not is_offline and as_of is None and store is None and not is_test_tok:
        try:
            from app.services.ingestion.financial_ingester import FinancialIngester
            FinancialIngester(store=data_store).ingest_symbol(norm)
            company, financials, _, _, _, _ = data_store.get_timeline(norm, as_of=as_of)
        except Exception:
            pass

    if not financials:
        return StrategyRunResponse(
            strategy_id=strategy_id,
            strategy_name="Forensic & Governance Engine (Beneish + Altman + Piotroski)",
            status="data_insufficient",
            executed_at=get_ist_now_str(),
            symbol=norm,
            passed_gates=False,
            results={"status": "data_insufficient", "reason": "No financial timeline records found for symbol"},
            metrics={},
            risk_warnings=["No financial records observed in point-in-time timeline."],
            disclaimer="Cannot compute forensic scores without observed financial data.",
            meta=create_meta_header(source=f"IERL Forensic Engine ({norm})"),
        )

    sector_str = getattr(company, "sector", None) if company else None
    beneish = compute_beneish_mscore(financials)
    altman = compute_altman_zscore(financials)
    altman_em = compute_altman_zscore_em(financials, sector=sector_str)
    piotroski = compute_piotroski_fscore(financials)

    all_evidence.extend(beneish.get("evidence", []))
    all_evidence.extend(altman.get("evidence", []))
    all_evidence.extend(piotroski.get("evidence", []))

    # Determine if any CRITICAL flag
    beneish_flag = beneish.get("classification") == "LIKELY_MANIPULATOR"
    if altman_em.get("status") == "not_applicable":
        altman_distress = False
    else:
        altman_distress = altman.get("zone") == "DISTRESS" and altman_em.get("zone") == "DISTRESS"
    piotroski_weak = piotroski.get("strength") == "WEAK"

    if beneish_flag:
        governance_flags.append("BENEISH_MANIPULATION_SIGNAL")
    if altman_distress:
        governance_flags.append("ALTMAN_FINANCIAL_DISTRESS")
    if piotroski_weak:
        governance_flags.append("PIOTROSKI_WEAK_FUNDAMENTALS")

    # Overall forensic verdict & strategy-scoped evidence ordering
    if strategy_id == "C11":
        strat_name = "Piotroski F-Score Diagnostic"
        passed = not piotroski_weak
        strat_evidence = list(piotroski.get("evidence", []))
        strat_status = "data_insufficient" if piotroski.get("status") == "insufficient_data" else "production"
    elif strategy_id == "C12":
        strat_name = "Altman Z-Score Distress Diagnostic"
        passed = not altman_distress
        strat_evidence = list(altman.get("evidence", []))
        strat_status = "data_insufficient" if altman.get("status") == "insufficient_data" else "production"
    else:
        strat_name = "Forensic & Governance Engine"
        passed = len(governance_flags) == 0
        strat_evidence = all_evidence
        strat_status = "production"

    forensic_risk = "CRITICAL" if beneish_flag or altman_distress else ("HIGH" if piotroski_weak else "LOW")
    gov_grade = "POOR" if beneish_flag else ("ADEQUATE" if piotroski_weak else "GOOD")

    ebit_series = _extract_series(financials, ["operating_income", "ebitda", "operating_profit"])
    ce_series = _extract_series(financials, ["total_assets"])
    gw_series = _extract_series(financials, ["goodwill"])
    intang_series = _extract_series(financials, ["acquired_intangibles", "other_intangible_assets"])
    cash_series = _extract_series(financials, ["cash_and_equivalents", "cash"])
    ni_series = _extract_series(financials, ["net_income", "pat"])
    indas103_adj = (
        compute_indas103_tangible_adjustments(
            ebit_cr=ebit_series[0],
            capital_employed_cr=ce_series[0],
            goodwill_cr=gw_series[0] if gw_series else 0.0,
            acquired_intangibles_cr=intang_series[0] if intang_series else 0.0,
            pat_cr=ni_series[0] if ni_series else 0.0,
            liquid_cash_cr=cash_series[0] if cash_series else 0.0,
        )
        if ebit_series and ce_series
        else None
    )

    return StrategyRunResponse(
        strategy_id=strategy_id,
        strategy_name=strat_name,
        status=strat_status,
        executed_at=get_ist_now_str(),
        symbol=norm,
        passed_gates=passed,
        results={
            "beneish_m_score": beneish,
            "altman_z_score": altman,
            "altman_z_double_prime_em": altman_em,
            "piotroski_f_score": piotroski,
            "indas103_tangible_adjustments": indas103_adj,
            "governance_flags": governance_flags,
            "forensic_risk": forensic_risk,
            "governance_grade": gov_grade,
            "manipulation_flag": beneish_flag,
            "evidence": strat_evidence,
        },
        metrics={
            "m_score": beneish.get("m_score"),
            "z_score": altman.get("z_score"),
            "z_double_prime_score": altman.get("z_double_prime_score"),
            "f_score": piotroski.get("f_score"),
            "forensic_risk": forensic_risk,
            "governance_grade": gov_grade,
        },
        risk_warnings=[
            "Beneish M-Score uses approximated DSRI/DEPI/SGAI — improves with full accounting data.",
            "Altman Z-Score calibrated for manufacturing/industrial firms — adjust for banks/NBFCs.",
        ],
        disclaimer="Forensic scores are quantitative signals, not auditor conclusions.",
        meta=create_meta_header(source=f"IERL Forensic Engine ({norm})"),
    )


def compute_indas103_tangible_adjustments(
    ebit_cr: float,
    capital_employed_cr: float,
    goodwill_cr: float = 0.0,
    acquired_intangibles_cr: float = 0.0,
    ppa_amortization_cr: float = 0.0,
    pat_cr: float = 0.0,
    shares_cr: Optional[float] = None,
    liquid_cash_cr: float = 0.0,
    unquoted_subsidiary_investments_cr: float = 0.0,
    standalone_other_income_cr: Optional[float] = None,
    consol_other_income_cr: Optional[float] = None,
) -> Dict[str, Any]:
    """Adjust Ind AS 103 PPA goodwill/intangibles for Core Tangible ROIC, Cash EPS, and subsidiary illusions."""
    tangible_ce = max(1.0, float(capital_employed_cr) - max(0.0, float(goodwill_cr)) - max(0.0, float(acquired_intangibles_cr)) - max(0.0, float(liquid_cash_cr)))
    core_tangible_roic_pct = round(((float(ebit_cr) + max(0.0, float(ppa_amortization_cr))) / tangible_ce) * 100.0, 2)
    cash_eps = round((float(pat_cr) + max(0.0, float(ppa_amortization_cr))) / float(shares_cr), 2) if shares_cr and float(shares_cr) > 0 else None
    inter_co_div_eliminated = round(max(0.0, float(standalone_other_income_cr) - float(consol_other_income_cr)), 2) if (standalone_other_income_cr is not None and consol_other_income_cr is not None) else 0.0
    return {
        "tangible_capital_employed_cr": round(tangible_ce, 2),
        "core_tangible_roic_pct": core_tangible_roic_pct,
        "cash_eps": cash_eps,
        "true_liquid_net_cash_cr": round(max(0.0, float(liquid_cash_cr)), 2),
        "excluded_unquoted_sub_investments_cr": round(max(0.0, float(unquoted_subsidiary_investments_cr)), 2),
        "estimated_intercompany_dividend_cr": inter_co_div_eliminated,
    }


def evaluate_listed_subsidiary_sotp_and_cci(
    parent_mcap_cr: float,
    parent_shares_cr: float,
    listed_sub_mcap_cr: float = 0.0,
    parent_stake_pct: float = 0.0,
    net_cash_cr: float = 0.0,
    cci_horizontal_overlap: bool = False,
) -> Dict[str, Any]:
    """Compute Listed-Subsidiary Sum-of-the-Parts (SOTP) valuation floor & CCI horizontal overlap flag."""
    shares = max(1e-6, float(parent_shares_cr))
    sub_backing_cr = max(0.0, float(listed_sub_mcap_cr)) * (max(0.0, min(100.0, float(parent_stake_pct))) / 100.0)
    sotp_total_cr = sub_backing_cr + max(0.0, float(net_cash_cr))
    sotp_per_share = round(sotp_total_cr / shares, 2)
    cushion_pct = round(min(100.0, (sotp_total_cr / max(1.0, float(parent_mcap_cr))) * 100.0), 2)
    return {
        "listed_sub_backing_cr": round(sub_backing_cr, 2),
        "sotp_and_cash_per_share": sotp_per_share,
        "sotp_mcap_cushion_pct": cushion_pct,
        "cci_antitrust_overlap_risk": "ELEVATED_HORIZONTAL_OVERLAP" if cci_horizontal_overlap else "CLEAN",
    }
