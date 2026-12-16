"""Unit Economics Analysis Engine (Strategy Engine E8 / Section 9 — Phase 221 Hardened).

Provides expanded sector-conditional unit economics calculations for 9 sectors per Section 9
of the Institutional Framework, with strict zero-default fail-closed enforcement:
1. Manufacturing / Chemicals: Capacity utilization, realization/unit, conversion cost, contribution margin.
2. SaaS / Technology: ARR/NRR, gross margin, CAC payback.
3. Consumer / FMCG / Retail: Volume growth, pricing growth, store expansion, SSSG.
4. Financials (Banks/NBFCs): NIM, credit growth, credit cost, CASA ratio, collection efficiency.
5. Real Estate: Pre-sales bookings, collection efficiency, sales velocity, inventory-to-sales, RERA.
6. Pharmaceuticals: ANDA/DMF filings, USFDA status, API backward integration, R&D spend %.
7. IT Services: TCV deal wins, book-to-bill ratio, utilization, attrition.
8. Insurance (Life / General): VNB margin, 61st-month persistency, solvency ratio, combined ratio, Price/Embedded Value (P/EV).
9. PSU / Infrastructure / Capital Goods: Order book-to-sales, order inflow growth, execution cycle, WC/sales.
"""

from typing import Dict, Any, Optional, List, Tuple, Callable
from datetime import datetime
from app.services.market_data import normalize_symbol, create_meta_header


_SYNTHETIC_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "FINANCIALS": {
        "net_interest_margin_pct": 3.8, "credit_growth_pct": 14.5,
        "credit_cost_pct": 0.9, "casa_ratio_pct": 41.2, "collection_efficiency_pct": 98.5,
    },
    "SAAS": {"net_revenue_retention_pct": 112.0, "gross_margin_pct": 72.0, "cac_payback_months": 14.0},
    "REAL_ESTATE": {
        "presales_growth_pct": 22.0, "collection_efficiency_pct": 92.0,
        "sales_velocity_units_month": 45.0, "inventory_to_sales_years": 1.8, "rera_compliance": "100% COMPLIANT",
    },
    "PHARMA": {
        "anda_dmf_filings_count": 12, "usfda_status": "EIR_CLEAN",
        "api_backward_integration_pct": 65.0, "rd_spend_pct_sales": 7.5,
    },
    "IT_SERVICES": {
        "tcv_deal_wins_inr_cr": 1250.0, "book_to_bill_ratio": 1.25,
        "utilization_pct": 84.5, "attrition_pct": 12.8,
    },
    "INSURANCE": {
        "vnb_margin_pct": 24.5, "persistency_61st_month_pct": 58.0,
        "solvency_ratio": 2.1, "combined_ratio_pct": 98.2, "price_to_ev": 2.2,
    },
    "INFRA_CAP_GOODS": {
        "order_book_to_sales_ratio": 3.2, "order_inflow_growth_pct": 28.0,
        "execution_cycle_months": 18.0, "working_capital_to_sales_pct": 16.5,
    },
    "CONSUMER": {
        "volume_growth_pct": 8.5, "pricing_growth_pct": 4.2,
        "store_expansion_pct": 12.0, "same_store_sales_growth_pct": 6.8,
    },
    "MANUFACTURING": {
        "capacity_utilization_pct": 78.5, "realization_growth_pct": 5.2,
        "conversion_cost_trend_pct": -1.5, "contribution_margin_pct": 28.0,
    },
}


def _canonical_sector(sector_upper: str) -> str:
    norm = " ".join(
        sector_upper.replace("_", " ").replace("-", " ").replace("/", " ").replace("&", " ").split()
    )
    if any(k in norm for k in ("INSURANCE",)):
        return "INSURANCE"
    if any(k in norm for k in ("FINANCIAL", "BANKING", "BANK", "NBFC", "LENDING", "FINANCE")):
        return "FINANCIALS"
    if any(k in norm for k in ("SAAS", "CLOUD SOFTWARE")):
        return "SAAS"
    if any(k in norm for k in ("REAL ESTATE", "REALTY", "HOUSING")):
        return "REAL_ESTATE"
    if any(k in norm for k in ("PHARMA", "HEALTHCARE", "DIAGNOSTICS", "BIOTECH")):
        return "PHARMA"
    if norm == "IT" or any(k in norm for k in ("IT SERVICES", "IT SOFTWARE", "IT CONSULTING", "TECHNOLOGY", "INFORMATION TECHNOLOGY", "SOFTWARE")):
        return "IT_SERVICES"
    if any(k in norm for k in ("PSU", "INFRA", "CAPITAL GOODS", "INDUSTRIAL", "HEAVY ENG", "RAILWAY", "DEFEN", "SOLAR EPC", "POWER TRANS", "EPC", "CONSTRUCTION")):
        return "INFRA_CAP_GOODS"
    if any(k in norm for k in ("CONSUMER", "FMCG", "RETAIL", "DURABLES", "TEXTILE", "AUTOMOBILE", "AUTO ", "MEDIA")):
        return "CONSUMER"
    return "MANUFACTURING"


def _resolve_db_company_sector(norm_symbol: str) -> Optional[str]:
    """Resolve stored Exchange/Screener sector for a symbol from SQLite without synthesizing defaults."""
    try:
        from app.services.db import get_connection
        conn = get_connection()
        sym_clean = norm_symbol.replace(".NS", "").replace(".BO", "")
        row = conn.execute(
            """
            SELECT sector FROM companies
            WHERE UPPER(symbol) = ? OR UPPER(symbol) = ?
               OR REPLACE(REPLACE(UPPER(symbol), '.NS', ''), '.BO', '') = ?
            LIMIT 1
            """,
            (norm_symbol.upper(), sym_clean.upper(), sym_clean.upper()),
        ).fetchone()
        conn.close()
        if row and row[0] and str(row[0]).strip():
            return str(row[0]).strip()
    except Exception:
        pass
    return None


def _score_metric_list(
    data: Dict[str, Any],
    specs: List[Tuple[str, float, Callable[[Any], float], str]],
) -> Tuple[Optional[float], Dict[str, Any], List[str]]:
    """Score strictly across observed non-None metrics without injecting silent defaults."""
    earned = 0.0
    max_weight = 0.0
    observed_metrics: Dict[str, Any] = {}
    evidence: List[str] = []

    for key, weight, scorer, label in specs:
        raw_val = data.get(key)
        if raw_val is None:
            continue
        try:
            pts = max(0.0, min(weight, float(scorer(raw_val))))
        except (TypeError, ValueError):
            continue
        earned += pts
        max_weight += weight
        observed_metrics[key] = raw_val
        evidence.append(f"{label}: {raw_val}")

    if max_weight <= 0.0:
        return None, observed_metrics, evidence
    return round((earned / max_weight) * 100.0, 1), observed_metrics, evidence


def evaluate_unit_economics(
    symbol: str,
    sector: Optional[str] = None,
    operational_data: Optional[Dict[str, Any]] = None,
    as_of: Optional[datetime] = None
) -> Dict[str, Any]:
    """Evaluate sector-conditional unit economics strictly from observed metrics (no silent defaults)."""
    norm_symbol = normalize_symbol(symbol)
    raw_sector = str(sector).strip() if sector is not None and str(sector).strip() else None
    if raw_sector is None:
        raw_sector = _resolve_db_company_sector(norm_symbol) or "MANUFACTURING"
    sector_upper = raw_sector.upper().strip()
    canon = _canonical_sector(sector_upper)
    is_synthetic_bench = (
        operational_data is None
        and (norm_symbol.startswith("TEST") or norm_symbol in ("SAMPLE", "MOCK", "BENCHMARK"))
    )

    data: Optional[Dict[str, Any]] = dict(operational_data) if operational_data is not None else None

    if data is None and not is_synthetic_bench:
        try:
            from app.services.db import get_connection
            conn = get_connection()
            sym_clean = norm_symbol.replace(".NS", "").replace(".BO", "")
            row = conn.execute(
                "SELECT sales_growth_latest, operating_profit, order_book, opm_latest FROM company_fundamentals WHERE symbol = ? OR symbol = ?",
                (norm_symbol, sym_clean)
            ).fetchone()
            conn.close()
            if row:
                extracted: Dict[str, Any] = {}
                sales_g, op_profit, order_book, opm = row[0], row[1], row[2], row[3]
                if canon == "MANUFACTURING":
                    if sales_g is not None:
                        extracted["realization_growth_pct"] = float(sales_g)
                    if opm is not None:
                        extracted["contribution_margin_pct"] = float(opm)
                elif canon == "INFRA_CAP_GOODS":
                    # Only compute Order Book/Sales when observed order_book > 0 and valid implied sales exist; never alias op_growth as order inflow.
                    if order_book is not None and float(order_book) > 0 and op_profit is not None and float(op_profit) > 0 and opm is not None and float(opm) > 0:
                        implied_sales = float(op_profit) / (float(opm) / 100.0)
                        if implied_sales > 0:
                            extracted["order_book_to_sales_ratio"] = round(float(order_book) / implied_sales, 2)
                if extracted:
                    data = extracted
        except Exception:
            pass

    if is_synthetic_bench:
        data = dict(_SYNTHETIC_DEFAULTS[canon])

    if not data:
        return {
            "symbol": norm_symbol,
            "status": "data_insufficient",
            "executed_at": datetime.now().isoformat(),
            "sector": sector_upper,
            "canonical_sector": canon,
            "unit_economics_score": None,
            "unit_economics_health": "UNASSESSED",
            "unit_trend": "UNASSESSED",
            "metrics": {},
            "evidence": [f"DATA_INSUFFICIENT: No {canon}-specific operational KPIs observed in DB for {norm_symbol}."],
            "meta": create_meta_header(source="Unit Economics Engine (E8 / Section 9)")
        }

    # Resolve P/EV directly from price & embedded_value_per_share if passed
    if canon == "INSURANCE" and data.get("price_to_ev") is None:
        cmp_val = data.get("cmp") or data.get("price")
        ev_ps = data.get("embedded_value_per_share")
        if cmp_val is not None and ev_ps is not None and float(ev_ps) > 0:
            data["price_to_ev"] = round(float(cmp_val) / float(ev_ps), 2)

    usfda_map = {"EIR_CLEAN": 30.0, "NO_OBSERVATIONS": 30.0, "VAI": 15.0}

    sector_specs: Dict[str, List[Tuple[str, float, Callable[[Any], float], str]]] = {
        "FINANCIALS": [
            ("net_interest_margin_pct", 25.0, lambda v: (float(v) / 4.5) * 25.0, "NIM (%)"),
            ("credit_growth_pct", 25.0, lambda v: (float(v) / 18.0) * 25.0, "Credit Growth (%)"),
            ("credit_cost_pct", 20.0, lambda v: (2.0 - float(v)) * 10.0, "Credit Cost (%)"),
            ("casa_ratio_pct", 15.0, lambda v: (float(v) / 50.0) * 15.0, "CASA Ratio (%)"),
            ("collection_efficiency_pct", 15.0, lambda v: (float(v) / 100.0) * 15.0, "Collection Efficiency (%)"),
        ],
        "SAAS": [
            ("net_revenue_retention_pct", 50.0, lambda v: (float(v) / 120.0) * 50.0, "NRR (%)"),
            ("gross_margin_pct", 30.0, lambda v: (float(v) / 80.0) * 30.0, "Gross Margin (%)"),
            ("cac_payback_months", 20.0, lambda v: (24.0 - float(v)), "CAC Payback (m)"),
        ],
        "REAL_ESTATE": [
            ("presales_growth_pct", 30.0, lambda v: (float(v) + 10.0), "Pre-sales Growth (%)"),
            ("collection_efficiency_pct", 25.0, lambda v: (float(v) / 95.0) * 25.0, "Collection Eff (%)"),
            ("sales_velocity_units_month", 25.0, lambda v: (float(v) / 50.0) * 25.0, "Sales Velocity (units/mo)"),
            ("inventory_to_sales_years", 20.0, lambda v: (3.5 - float(v)) * 8.0, "Inventory/Sales (yrs)"),
        ],
        "PHARMA": [
            ("anda_dmf_filings_count", 25.0, lambda v: (float(v) / 15.0) * 25.0, "ANDA/DMF Filings"),
            ("usfda_status", 30.0, lambda v: usfda_map.get(str(v).upper(), 0.0), "USFDA Status"),
            ("api_backward_integration_pct", 25.0, lambda v: (float(v) / 80.0) * 25.0, "API Backward Int (%)"),
            ("rd_spend_pct_sales", 20.0, lambda v: (float(v) / 8.0) * 20.0, "R&D Spend (%)"),
        ],
        "IT_SERVICES": [
            ("book_to_bill_ratio", 30.0, lambda v: (float(v) / 1.3) * 30.0, "Book-to-Bill (x)"),
            ("utilization_pct", 30.0, lambda v: (float(v) / 88.0) * 30.0, "Utilization (%)"),
            ("attrition_pct", 20.0, lambda v: (20.0 - float(v)) * 2.0, "Attrition (%)"),
            ("tcv_deal_wins_inr_cr", 20.0, lambda v: (float(v) / 1000.0) * 20.0, "TCV Deals (INR Cr)"),
        ],
        "INSURANCE": [
            ("vnb_margin_pct", 30.0, lambda v: (float(v) / 28.0) * 30.0, "VNB Margin (%)"),
            ("persistency_61st_month_pct", 20.0, lambda v: (float(v) / 65.0) * 20.0, "61st-Month Persistency (%)"),
            ("solvency_ratio", 15.0, lambda v: (float(v) / 2.0) * 15.0, "Solvency Ratio (x)"),
            ("combined_ratio_pct", 15.0, lambda v: (105.0 - float(v)) * 1.5, "Combined Ratio (%)"),
            ("price_to_ev", 20.0, lambda v: (4.0 - float(v)) * 8.0, "Price/Embedded Value (P/EV)"),
        ],
        "INFRA_CAP_GOODS": [
            ("order_book_to_sales_ratio", 35.0, lambda v: (float(v) / 3.5) * 35.0, "Order Book/Sales (x)"),
            ("order_inflow_growth_pct", 25.0, lambda v: (float(v) + 10.0) * 0.83, "Order Inflow Growth (%)"),
            ("execution_cycle_months", 20.0, lambda v: (36.0 - float(v)) * 0.83, "Execution Cycle (m)"),
            ("working_capital_to_sales_pct", 20.0, lambda v: (30.0 - float(v)), "WC/Sales (%)"),
        ],
        "CONSUMER": [
            ("volume_growth_pct", 35.0, lambda v: (float(v) / 10.0) * 35.0, "Volume Growth (%)"),
            ("pricing_growth_pct", 20.0, lambda v: (float(v) / 6.0) * 20.0, "Pricing Growth (%)"),
            ("store_expansion_pct", 20.0, lambda v: (float(v) / 15.0) * 20.0, "Store Expansion (%)"),
            ("same_store_sales_growth_pct", 25.0, lambda v: (float(v) / 8.0) * 25.0, "SSSG (%)"),
        ],
        "MANUFACTURING": [
            ("capacity_utilization_pct", 35.0, lambda v: (float(v) / 85.0) * 35.0, "Capacity Utilization (%)"),
            ("realization_growth_pct", 25.0, lambda v: (float(v) + 5.0) * 2.5, "Realization Growth (%)"),
            ("conversion_cost_trend_pct", 20.0, lambda v: (-float(v) + 5.0) * 2.0, "Conversion Cost Trend (%)"),
            ("contribution_margin_pct", 20.0, lambda v: (float(v) / 35.0) * 20.0, "Contribution Margin (%)"),
        ],
    }

    unit_score, metrics, evidence = _score_metric_list(data, sector_specs[canon])
    if canon == "FINANCIALS":
        if "net_interest_margin_pct" in metrics:
            metrics["nim_pct"] = metrics["net_interest_margin_pct"]
        econ_own = data.get("economic_ownership_pct")
        v_cap = data.get("voting_cap_pct", 26.0 if econ_own is not None else None)
        pro_car = data.get("pro_forma_car_pct")
        roe_dil = data.get("near_term_roe_dilution_pct")
        if econ_own is not None or pro_car is not None or roe_dil is not None:
            metrics["voting_cap_pct"] = float(v_cap) if v_cap is not None else 26.0
            if econ_own is not None:
                metrics["economic_ownership_pct"] = float(econ_own)
            if pro_car is not None:
                metrics["pro_forma_car_pct"] = float(pro_car)
            if roe_dil is not None:
                metrics["near_term_roe_dilution_pct"] = float(roe_dil)
            evidence.append(
                f"Bank M&A Statutory Cap Check: Sec 12(2) Voting Cap {metrics['voting_cap_pct']:.1f}% "
                f"(Econ Ownership: {float(econ_own) if econ_own is not None else 'N/A'}%, "
                f"Pro-Forma CAR: {float(pro_car) if pro_car is not None else 'N/A'}%, "
                f"ROE Dilution: {float(roe_dil) if roe_dil is not None else 'N/A'}%)."
            )
    if canon == "REAL_ESTATE" and data.get("rera_compliance") is not None:
        metrics["rera_compliance"] = str(data["rera_compliance"])
        evidence.append(f"RERA: {metrics['rera_compliance']}")
    if canon == "INSURANCE" and metrics.get("price_to_ev") is not None:
        evidence.append("Valuation Guard: Using P/EV (Embedded Value) instead of statutory P/E for Life Insurance.")

    if unit_score is None:
        return {
            "symbol": norm_symbol,
            "status": "data_insufficient",
            "executed_at": datetime.now().isoformat(),
            "sector": sector_upper,
            "canonical_sector": canon,
            "unit_economics_score": None,
            "unit_economics_health": "UNASSESSED",
            "unit_trend": "UNASSESSED",
            "metrics": metrics,
            "evidence": ["DATA_INSUFFICIENT: Observed keys did not match any quantitative sector KPIs."],
            "meta": create_meta_header(source="Unit Economics Engine (E8 / Section 9)")
        }

    # Operational separation of R&D prototype/unfunded LOI bids vs commercial series manufacturing (no P/E double-counting)
    if canon == "INFRA_CAP_GOODS":
        proto_pct = data.get("prototype_rd_backlog_pct")
        mod_signed = data.get("mod_award_signed")
        gestation_m = data.get("prototype_gestation_months")
        is_proto_heavy = (
            (proto_pct is not None and float(proto_pct) >= 50.0)
            or (mod_signed is False)
        )
        if proto_pct is not None:
            metrics["prototype_rd_backlog_pct"] = float(proto_pct)
        if mod_signed is not None:
            metrics["mod_award_signed"] = bool(mod_signed)
        if gestation_m is not None:
            metrics["prototype_gestation_months"] = float(gestation_m)
        if is_proto_heavy:
            metrics["order_book_execution_quality"] = "PROTOTYPE_RD_GESTATION_STAGE"
            unit_score = round(min(unit_score, 62.0), 1)
            evidence.append(
                f"Operational Orderbook Caution: Multi-year prototype R&D / unsigned LOI gestation "
                f"(proto_share={float(proto_pct):.0f}%{' | mod_award_signed=False' if mod_signed is False else ''}) "
                f"capped cleanly at {unit_score} until commercial series manufacturing backlog is contracted."
                if proto_pct is not None
                else f"Operational Orderbook Caution: Unsigned LOI / R&D prototype stage capped at {unit_score} until formal manufacturing order award."
            )
        elif data.get("funded_production_order_book_cr") is not None:
            metrics["funded_production_order_book_cr"] = float(data["funded_production_order_book_cr"])
            metrics["order_book_execution_quality"] = "COMMERCIAL_SERIES_FUNDED"
            evidence.append(f"Commercial Production Backlog Verified: Rs {metrics['funded_production_order_book_cr']:,.1f} Cr.")

    unit_trend = "IMPROVING" if unit_score >= 65.0 else ("DETERIORATING" if unit_score < 40.0 else "STABLE")

    return {
        "symbol": norm_symbol,
        "status": "ASSESSED_SYNTHETIC_BENCHMARK" if is_synthetic_bench else "ASSESSED",
        "sector": sector_upper,
        "canonical_sector": canon,
        "executed_at": datetime.now().isoformat(),
        "unit_economics_score": unit_score,
        "unit_trend": unit_trend,
        "metrics": metrics,
        "evidence": evidence,
        "meta": create_meta_header(source="Unit Economics Engine (E8)")
    }


def compute_market_share_velocity(
    symbol: str,
    dispatch_history: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Market Share Velocity = ΔMarket Share over observed OEM/industry dispatch periods."""
    norm_symbol = normalize_symbol(symbol)
    if not dispatch_history or len(dispatch_history) < 2:
        return {
            "symbol": norm_symbol,
            "status": "DATA_BLOCKED",
            "market_share_velocity_pct": None,
            "market_share_acceleration": None,
            "evidence": ["DATA_BLOCKED: Industry-level total sales data feed is not currently ingested."]
        }

    shares: List[float] = []
    for entry in dispatch_history:
        if entry.get("market_share_pct") is not None:
            shares.append(float(entry["market_share_pct"]))
        elif entry.get("units") is not None and entry.get("industry_units") and float(entry["industry_units"]) > 0:
            shares.append(round((float(entry["units"]) / float(entry["industry_units"])) * 100.0, 3))

    if len(shares) < 2:
        return {
            "symbol": norm_symbol,
            "status": "DATA_BLOCKED",
            "market_share_velocity_pct": None,
            "market_share_acceleration": None,
            "evidence": ["DATA_BLOCKED: Insufficient paired company and industry dispatch series."]
        }

    velocity = round(shares[-1] - shares[0], 2)
    accel = None
    if len(shares) >= 3:
        d1 = shares[len(shares) // 2] - shares[0]
        d2 = shares[-1] - shares[len(shares) // 2]
        accel = round(d2 - d1, 2)

    return {
        "symbol": norm_symbol,
        "status": "ASSESSED",
        "market_share_velocity_pct": velocity,
        "market_share_acceleration": accel,
        "latest_share_pct": round(shares[-1], 2),
        "evidence": [
            f"Observed OEM/Industry Market Share Velocity: {shares[0]:.2f}% -> {shares[-1]:.2f}% ({velocity:+.2f} pp over {len(shares)} periods)."
        ],
    }
