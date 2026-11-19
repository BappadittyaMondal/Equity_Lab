"""SEBI PIT (Prohibition of Insider Trading) & Preferential Warrant Intelligence Engine.

Provides forensic transaction filtering (Reg 7(2)), promoter open-market net flow calculations,
and preferential warrant moneyness/conversion risk diagnostics for Indian equities.
"""

from typing import Dict, Any, Optional, List
import re
from datetime import datetime

from app.services.market_data import get_ist_now_str, normalize_symbol, create_meta_header
from app.services.strategies.shareholding_pattern import classify_smart_money_entity


# Noise transaction modes that must NOT be counted as active open-market accumulation
NOISE_TRANSACTION_MODES = {
    "ESOP",
    "ESOP_ALLOTMENT",
    "INTER_SE",
    "INTER_SE_TRANSFER",
    "GIFT",
    "OFF_MARKET_TRANSFER",
    "PLEDGE_CREATION",
    "PLEDGE_INVOCATION",
    "PLEDGE_RELEASE",
    "RIGHTS_ISSUE",
    "BONUS_ISSUE",
    "SCHEME_OF_ARRANGEMENT",
    "TRANSMISSION",
}


class SEBIInsiderTradingRadar:
    """Forensic analyzer for SEBI PIT Regulation 7(2) disclosures and promoter market flows."""

    @classmethod
    def filter_and_aggregate_pit_transactions(
        cls,
        transactions: Optional[List[Dict[str, Any]]] = None,
        lookback_days: int = 90
    ) -> Dict[str, Any]:
        """Filters out non-market noise (ESOPs, gifts, inter-se transfers) and computes net promoter cash flow."""
        raw_list = transactions if isinstance(transactions, list) else []

        valid_open_market: List[Dict[str, Any]] = []
        noise_events: List[Dict[str, Any]] = []

        total_buy_val_inr = 0.0
        total_sell_val_inr = 0.0
        total_buy_shares = 0
        total_sell_shares = 0

        promoter_buy_val_inr = 0.0
        promoter_sell_val_inr = 0.0

        for tx in raw_list:
            if not isinstance(tx, dict):
                continue

            person = str(tx.get("person_name") or tx.get("acquirer_name") or "").strip()
            cat = str(tx.get("category") or tx.get("person_category") or "OTHER").upper().strip()
            mode = str(tx.get("mode") or tx.get("acquisition_mode") or "OPEN_MARKET").upper().strip().replace(" ", "_")
            tx_type = str(tx.get("type") or tx.get("transaction_type") or tx.get("action") or "BUY").upper().strip()
            qty = abs(int(tx.get("quantity") or tx.get("shares_count") or 0))
            val = abs(float(tx.get("value_inr") or tx.get("total_value") or (qty * float(tx.get("price") or 0.0))))

            # Detect noise
            is_noise = any(noise_mode in mode for noise_mode in NOISE_TRANSACTION_MODES) or ("GIFT" in mode) or ("ESOP" in mode)
            if is_noise:
                noise_events.append({
                    "person": person,
                    "category": cat,
                    "mode": mode,
                    "type": tx_type,
                    "quantity": qty,
                    "value_inr": val,
                    "reason_excluded": f"Non-cash/administrative corporate transfer ({mode})"
                })
                continue

            # Classify open-market transaction
            record = {
                "person": person,
                "category": cat,
                "mode": "OPEN_MARKET",
                "type": tx_type,
                "quantity": qty,
                "value_inr": val,
                "trade_date": tx.get("trade_date") or tx.get("date"),
                "is_promoter_or_kmp": any(k in cat for k in ["PROMOTER", "DIRECTOR", "KMP", "MANAGING_DIRECTOR"])
            }
            valid_open_market.append(record)

            if tx_type in ["BUY", "ACQUISITION"]:
                total_buy_val_inr += val
                total_buy_shares += qty
                if record["is_promoter_or_kmp"]:
                    promoter_buy_val_inr += val
            elif tx_type in ["SELL", "DISPOSAL"]:
                total_sell_val_inr += val
                total_sell_shares += qty
                if record["is_promoter_or_kmp"]:
                    promoter_sell_val_inr += val

        net_promoter_val_inr = promoter_buy_val_inr - promoter_sell_val_inr
        net_promoter_val_cr = round(net_promoter_val_inr / 1e7, 3)
        promoter_buy_cr = round(promoter_buy_val_inr / 1e7, 3)
        promoter_sell_cr = round(promoter_sell_val_inr / 1e7, 3)

        # Signal Classification
        if promoter_buy_cr >= 1.00 and promoter_sell_cr == 0.0:
            signal = "STRONG_INSIDER_ACCUMULATION"
            conviction = "HIGH"
            thesis = f"Promoters/Directors deployed net ₹{promoter_buy_cr:.2f} Cr in aggressive open-market purchases with zero insider sales."
        elif promoter_buy_cr >= 0.25 and net_promoter_val_cr > 0.0:
            signal = "MODERATE_INSIDER_ACCUMULATION"
            conviction = "MEDIUM"
            thesis = f"Net promoter open-market accumulation of ₹{net_promoter_val_cr:.2f} Cr."
        elif 0.0 < promoter_buy_cr < 0.25 and net_promoter_val_cr > 0.0:
            signal = "TOKEN_OPTICAL_BUY"
            conviction = "LOW"
            thesis = f"Promoter purchases under ₹25 Lakhs (₹{promoter_buy_cr * 100:.1f} Lakhs). Possible optical sentiment management; do not treat as primary buy trigger."
        elif promoter_sell_cr >= 2.00:
            signal = "HEAVY_INSIDER_DISTRIBUTION"
            conviction = "HIGH_RISK"
            thesis = f"CAUTION: Promoters/Directors dumped net ₹{promoter_sell_cr:.2f} Cr shares in open market."
        elif promoter_sell_cr > 0.50:
            signal = "MODERATE_INSIDER_DISTRIBUTION"
            conviction = "MODERATE_RISK"
            thesis = f"Promoters/Insiders trimmed ₹{promoter_sell_cr:.2f} Cr shares in open market."
        else:
            signal = "NEUTRAL"
            conviction = "NEUTRAL"
            thesis = "No material promoter open-market buying or selling detected."

        return {
            "signal": signal,
            "conviction": conviction,
            "thesis": thesis,
            "net_promoter_flow_cr": net_promoter_val_cr,
            "promoter_gross_buy_cr": promoter_buy_cr,
            "promoter_gross_sell_cr": promoter_sell_cr,
            "open_market_records_count": len(valid_open_market),
            "noise_records_filtered_count": len(noise_events),
            "open_market_records": valid_open_market,
            "noise_filtered_records": noise_events
        }


class PreferentialWarrantRadar:
    """Evaluates preferential warrant allotments, superstar allottees, and moneyness lapse risks."""

    @classmethod
    def evaluate_warrants(
        cls,
        warrants: Optional[List[Dict[str, Any]]] = None,
        current_market_price: Optional[float] = None,
        debt_to_equity: Optional[float] = None
    ) -> Dict[str, Any]:
        """Assesses warrant dilution, conversion probability, superstar participation, and lapse risks."""
        raw_list = warrants if isinstance(warrants, list) else []
        cmp = float(current_market_price or 0.0)

        evaluated: List[Dict[str, Any]] = []
        total_warrant_shares = 0
        total_planned_infusion_cr = 0.0
        superstar_allottees: List[str] = []

        for w in raw_list:
            if not isinstance(w, dict):
                continue

            allottee = str(w.get("allottee_name") or w.get("investor_name") or "PROMOTER_GROUP").strip()
            qty = abs(int(w.get("warrant_quantity") or w.get("quantity") or 0))
            issue_px = float(w.get("issue_price") or w.get("exercise_price") or 0.0)
            val_cr = round((qty * issue_px) / 1e7, 2) if issue_px > 0 and qty > 0 else float(w.get("amount_cr") or 0.0)
            period_months = int(w.get("conversion_period_months") or 18)

            # Check superstar status of allottee
            classified = classify_smart_money_entity(allottee)
            is_superstar = classified["matched"]
            if is_superstar and classified.get("display_name"):
                superstar_allottees.append(f"{classified['display_name']} ({classified['tier']})")

            # Moneyness calculation
            if issue_px > 0 and cmp > 0:
                moneyness_pct = round(((cmp - issue_px) / issue_px) * 100.0, 1)
            else:
                moneyness_pct = 0.0

            if moneyness_pct >= 30.0:
                status = "DEEP_IN_THE_MONEY"
                conversion_probability = "HIGH"
                note = f"CMP is +{moneyness_pct:.1f}% above warrant issue price (₹{issue_px:.1f}). High economic incentive to exercise remaining 75% payment."
            elif moneyness_pct <= -15.0:
                status = "OUT_OF_THE_MONEY_LAPSE_RISK"
                conversion_probability = "LOW_LAPSE_HAZARD"
                note = f"CMP is {moneyness_pct:.1f}% BELOW warrant issue price (₹{issue_px:.1f}). Severe risk of allottees forfeiting 25% deposit and letting warrants lapse."
            else:
                status = "AT_THE_MONEY"
                conversion_probability = "MODERATE"
                note = f"CMP near warrant strike (₹{issue_px:.1f}). Conversion depends on near-term operational performance."

            total_warrant_shares += qty
            total_planned_infusion_cr += val_cr

            evaluated.append({
                "allottee": allottee,
                "is_superstar_allottee": is_superstar,
                "superstar_details": classified if is_superstar else None,
                "warrant_quantity": qty,
                "issue_price": issue_px,
                "total_planned_value_cr": val_cr,
                "current_market_price": cmp,
                "moneyness_pct": moneyness_pct,
                "conversion_status": status,
                "conversion_probability": conversion_probability,
                "analyst_note": note,
            })

        has_lapse_hazard = any(e["conversion_status"] == "OUT_OF_THE_MONEY_LAPSE_RISK" for e in evaluated)
        has_deep_itm = any(e["conversion_status"] == "DEEP_IN_THE_MONEY" for e in evaluated)

        if has_deep_itm and not has_lapse_hazard:
            overall_verdict = "ACCRETIVE_CAPITAL_INFUSION_HIGH"
        elif has_lapse_hazard:
            overall_verdict = "SPECULATIVE_WARRANT_LAPSE_RISK"
        elif evaluated:
            overall_verdict = "NEUTRAL_AT_THE_MONEY"
        else:
            overall_verdict = "NO_ACTIVE_WARRANTS"

        return {
            "overall_verdict": overall_verdict,
            "total_active_warrants_count": len(evaluated),
            "total_warrant_shares": total_warrant_shares,
            "total_planned_infusion_cr": round(total_planned_infusion_cr, 2),
            "superstar_allottees_found": superstar_allottees,
            "warrant_evaluations": evaluated
        }


def analyze_insider_and_warrant_intelligence(
    symbol: str,
    pit_transactions: Optional[List[Dict[str, Any]]] = None,
    warrants: Optional[List[Dict[str, Any]]] = None,
    current_market_price: Optional[float] = None,
    debt_to_equity: Optional[float] = None
) -> Dict[str, Any]:
    """Unified engine synthesizing SEBI PIT insider trades and preferential warrant intelligence."""
    norm_sym = normalize_symbol(symbol).replace(".NS", "").replace(".BO", "").upper()

    pit_res = SEBIInsiderTradingRadar.filter_and_aggregate_pit_transactions(pit_transactions)
    warrant_res = PreferentialWarrantRadar.evaluate_warrants(
        warrants=warrants,
        current_market_price=current_market_price,
        debt_to_equity=debt_to_equity
    )

    catalysts: List[str] = []
    risks: List[str] = []

    if pit_res["signal"] == "STRONG_INSIDER_ACCUMULATION":
        catalysts.append(f"SEBI PIT Insider Accumulation: {pit_res['thesis']}")
    elif pit_res["signal"] == "HEAVY_INSIDER_DISTRIBUTION":
        risks.append(f"SEBI PIT Insider Distribution: {pit_res['thesis']}")

    if warrant_res["overall_verdict"] == "ACCRETIVE_CAPITAL_INFUSION_HIGH":
        catalysts.append(f"Accretive Capital Priming: Warrants are deep in the money with ₹{warrant_res['total_planned_infusion_cr']} Cr capital infusion expected.")
    elif warrant_res["overall_verdict"] == "SPECULATIVE_WARRANT_LAPSE_RISK":
        risks.append("Warrant Cancellation Hazard: Market price is below strike price; high probability of warrant forfeiture without equity realization.")

    if warrant_res["superstar_allottees_found"]:
        catalysts.append(f"Marquee Superstars in Preferential Allotment: {', '.join(warrant_res['superstar_allottees_found'])}")

    return {
        "symbol": norm_sym,
        "pit_insider_analysis": pit_res,
        "warrant_intelligence": warrant_res,
        "primary_catalysts": catalysts,
        "structural_risks": risks,
        "executed_at": get_ist_now_str(),
        "meta": create_meta_header(source="SEBI PIT Insider & Warrant Intelligence Engine")
    }
