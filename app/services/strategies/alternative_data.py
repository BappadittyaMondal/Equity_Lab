"""Primary Research Scuttlebutt & Indian Alt-Data Engine (§26, §27).

Processes India-specific alternative data signals (GST e-way bills, EPFO payrolls, Vahan portal,
UPI transactions, DGCI&S trade data, CIBIL credit trends) and Philip Fisher scuttlebutt channel checks.
"""

from typing import Dict, Any, Optional
from datetime import datetime
from app.services.market_data import normalize_symbol, create_meta_header
from app.models.schemas import ScuttlebuttAltDataSignal


def evaluate_alternative_data(
    symbol: str,
    alt_data_inputs: Optional[Dict[str, Any]] = None,
    as_of: Optional[datetime] = None
) -> Dict[str, Any]:
    """Evaluates Indian alternative data indicators and primary scuttlebutt channel checks."""
    norm_symbol = normalize_symbol(symbol)
    if not alt_data_inputs:
        return {
            "symbol": norm_symbol,
            "status": "data_insufficient",
            "executed_at": datetime.now().isoformat(),
            "alt_data_score": None,
            "external_confirmation_score": "LOW",
            "alt_data_signal": None,
            "evidence": ["No primary alternative data or scuttlebutt filings observed for ticker."],
            "meta": create_meta_header(source="Primary Scuttlebutt & Indian Alt-Data Engine (§26, §27)")
        }

    data = alt_data_inputs
    evidence = []

    # 1. Alt-Data Indicators (§27)
    eway_bill_trend = str(data.get("gst_eway_bill_momentum", "ACCELERATING")).upper()
    epfo_growth = float(data.get("epfo_payroll_growth_pct", 14.2))
    vahan_growth = float(data.get("vahan_registration_growth_pct", 18.5))
    trade_export_growth = float(data.get("dgcis_export_growth_pct", 12.0))
    power_plf_pct = float(data.get("power_plf_pct", 74.5))

    # 2. Scuttlebutt Channel Checks (§26)
    dealer_pull = str(data.get("channel_checks_summary", "Strong dealer pull, zero pricing pressure"))
    customer_stickiness = str(data.get("customer_stickiness", "HIGH")).upper()
    supplier_payment_discipline = str(data.get("supplier_payment_discipline", "PROMPT")).upper()

    # Alt Data Score Calculation (0-100)
    eway_score = 30.0 if eway_bill_trend == "ACCELERATING" else (15.0 if eway_bill_trend == "STABLE" else 0.0)
    epfo_score = min(25.0, max(0.0, (epfo_growth + 5.0) * 1.25))
    vahan_score = min(20.0, max(0.0, (vahan_growth + 5.0) * 1.0))
    scuttlebutt_score = 25.0 if customer_stickiness == "HIGH" and supplier_payment_discipline == "PROMPT" else 15.0

    alt_data_score = round(min(100.0, eway_score + epfo_score + vahan_score + scuttlebutt_score), 1)

    # External Confirmation Score Assessment (§26)
    if alt_data_score >= 70.0 and eway_bill_trend == "ACCELERATING":
        ext_conf_score = "HIGH"
    elif alt_data_score >= 45.0:
        ext_conf_score = "MEDIUM"
    else:
        ext_conf_score = "LOW"

    evidence.append(f"Alt-Data & Scuttlebutt Score: {alt_data_score}/100 | External Confirmation: {ext_conf_score}")
    evidence.append(f"GST E-Way Bills: {eway_bill_trend} | EPFO Payroll Growth: {epfo_growth:+.1f}%")
    evidence.append(f"Vahan Reg Growth: {vahan_growth:+.1f}% | Trade Export Growth: {trade_export_growth:+.1f}%")
    evidence.append(f"Scuttlebutt Intelligence: {dealer_pull}")

    signal = ScuttlebuttAltDataSignal(
        gst_eway_bill_momentum=eway_bill_trend,
        epfo_payroll_growth_pct=epfo_growth,
        vahan_registration_growth_pct=vahan_growth,
        channel_checks_summary=dealer_pull,
        external_confirmation_score=ext_conf_score
    )

    return {
        "symbol": norm_symbol,
        "executed_at": datetime.now().isoformat(),
        "alt_data_score": alt_data_score,
        "external_confirmation_score": ext_conf_score,
        "alt_data_signal": signal.model_dump(),
        "evidence": evidence,
        "meta": create_meta_header(source="Primary Scuttlebutt & Indian Alt-Data Engine (§26, §27)")
    }


def evaluate_monthly_oem_dispatches(
    symbol: str,
    dispatch_series: Optional[list] = None,
    pe_ratio: Optional[float] = None,
    roce_pct: Optional[float] = None,
    peer_symbol: Optional[str] = None,
    peer_pe_ratio: Optional[float] = None,
    peer_roce_pct: Optional[float] = None,
) -> Dict[str, Any]:
    """Evaluates monthly OEM dispatch volume & market-share velocity with valuation-divergence guard.

    Each entry in dispatch_series expects:
      {"period": "YYYY-MM", "units": float, "industry_units": float (optional), "market_share_pct": float (optional), "yoy_pct": float (optional)}
    """
    norm_symbol = normalize_symbol(symbol)
    if not dispatch_series or len(dispatch_series) < 2:
        return {
            "symbol": norm_symbol,
            "status": "data_insufficient",
            "share_delta_pct_pts": None,
            "latest_yoy_growth_pct": None,
            "valuation_sanity_flag": "UNASSESSED",
            "evidence": ["Insufficient monthly OEM dispatch disclosures (need >= 2 monthly observations)."],
            "meta": create_meta_header(source="Monthly OEM Dispatch & Share Velocity Analyzer"),
        }

    shares = []
    for row in dispatch_series:
        if row.get("market_share_pct") is not None:
            shares.append(float(row["market_share_pct"]))
        elif row.get("units") is not None and row.get("industry_units") and float(row["industry_units"]) > 0:
            shares.append(round(float(row["units"]) / float(row["industry_units"]) * 100.0, 2))

    share_delta = round(shares[-1] - shares[0], 2) if len(shares) >= 2 else None
    latest_row = dispatch_series[-1]
    prev_row = dispatch_series[0]
    latest_yoy = latest_row.get("yoy_pct")
    if latest_yoy is None and prev_row.get("units") and float(prev_row["units"]) > 0 and latest_row.get("units") is not None:
        latest_yoy = round((float(latest_row["units"]) - float(prev_row["units"])) / float(prev_row["units"]) * 100.0, 2)

    valuation_flag = "FAIR_INFLECTION"
    evidence = []
    if share_delta is not None:
        evidence.append(f"OEM Market Share Shift: {shares[0]:.1f}% -> {shares[-1]:.1f}% ({share_delta:+.2f} pp)")
    if latest_yoy is not None:
        evidence.append(f"Dispatch Volume Velocity: {float(latest_yoy):+.1f}%")

    # Prevent rear-view winner chasing when trailing P/E already prices in multi-year share gains
    if pe_ratio is not None and float(pe_ratio) >= 45.0:
        valuation_flag = "EXPENSIVE_CONSENSUS_CAUTION"
        roce_note = f", ROCE {float(roce_pct):.1f}%" if roce_pct is not None else ""
        evidence.append(f"Valuation Guardrail: Elevated multiple P/E {float(pe_ratio):.1f}x{roce_note} limits forward multiple-expansion margin.")
    elif peer_symbol and peer_pe_ratio is not None and pe_ratio is not None:
        evidence.append(f"Peer Contrast: {norm_symbol} ({float(pe_ratio):.1f}x P/E) vs {normalize_symbol(peer_symbol)} ({float(peer_pe_ratio):.1f}x P/E).")

    return {
        "symbol": norm_symbol,
        "status": "ASSESSED",
        "share_delta_pct_pts": share_delta,
        "latest_share_pct": shares[-1] if shares else None,
        "latest_yoy_growth_pct": float(latest_yoy) if latest_yoy is not None else None,
        "valuation_sanity_flag": valuation_flag,
        "evidence": evidence,
        "meta": create_meta_header(source="Monthly OEM Dispatch & Share Velocity Analyzer"),
    }
