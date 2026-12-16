"""
Main Turnaround Prediction Engine Entry Point (E20).

Orchestrates PIT data ingestion, feature extraction, 2-layer probability model,
lifecycle state evaluation, and returns a fully certified StrategyRunResponse.
"""

from datetime import datetime
from typing import Any, Dict, Optional, List
import os
import logging

logger = logging.getLogger(__name__)

from app.models.schemas import StrategyRunResponse
from app.services.market_data import create_meta_header, get_ist_now_str
from app.services.turnaround.feature_engine import extract_turnaround_features
from app.services.turnaround.label_engine import evaluate_historical_damage, classify_turnaround_stage
from app.services.turnaround.lifecycle import evaluate_lifecycle_state
from app.services.turnaround.turnaround_model import predict_turnaround_probabilities


def get_mock_turnaround_financials(symbol: str) -> list[dict[str, Any]]:
    """Return mock financial history for offline testing mode."""
    return [
        {"revenue_inr": 1200.0, "opm_pct": 22.0, "pat_inr": 150.0, "cfo_inr": 160.0, "roce_pct": 24.0, "debt_inr": 300.0},
        {"revenue_inr": 900.0, "opm_pct": 11.0, "pat_inr": 50.0, "cfo_inr": 55.0, "roce_pct": 11.0, "debt_inr": 480.0},
        {"revenue_inr": 980.0, "opm_pct": 14.0, "pat_inr": 72.0, "cfo_inr": 80.0, "roce_pct": 13.5, "debt_inr": 450.0},
        {"revenue_inr": 1080.0, "opm_pct": 17.5, "pat_inr": 98.0, "cfo_inr": 110.0, "roce_pct": 17.0, "debt_inr": 390.0},
    ]


def run_turnaround_engine(symbol: str, as_of: Optional[str] = None) -> StrategyRunResponse:
    """Run E20 Turnaround Prediction Engine for given symbol."""
    is_offline = os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true"
    
    # 1. Fetch Timeline Financials from Institutional ResearchDataStore
    financials = []
    is_heuristic_timeline = False
    try:
        from app.services.research_data import ResearchDataStore
        from app.services.market_data import normalize_symbol
        norm_sym = normalize_symbol(symbol)
        parsed_as_of = None
        if as_of:
            if isinstance(as_of, datetime):
                parsed_as_of = as_of
            elif isinstance(as_of, str):
                try:
                    parsed_as_of = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
                except Exception:
                    parsed_as_of = None

        ds = ResearchDataStore()
        _, obs_list, _, _, _, _ = ds.get_timeline(norm_sym, as_of=parsed_as_of)
        if obs_list:
            period_map: Dict[str, Dict[str, float]] = {}
            for obs in obs_list:
                p_end = getattr(obs, "period_end", None)
                if not p_end:
                    continue
                if p_end not in period_map:
                    period_map[p_end] = {}
                m_name = getattr(obs, "metric", "").lower()
                try:
                    val = float(getattr(obs, "value", 0.0))
                except (ValueError, TypeError):
                    continue
                if m_name in ("revenue", "revenue_inr", "sales", "total_revenue"):
                    period_map[p_end]["revenue_inr"] = val
                elif m_name in ("opm", "opm_pct", "operating_margin", "ebitda_margin_pct"):
                    period_map[p_end]["opm_pct"] = val
                elif m_name in ("pat", "pat_inr", "net_profit", "net_income"):
                    period_map[p_end]["pat_inr"] = val
                elif m_name in ("cfo", "cfo_inr", "cash_from_ops", "operating_cash_flow"):
                    period_map[p_end]["cfo_inr"] = val
                elif m_name in ("roce", "roce_pct"):
                    period_map[p_end]["roce_pct"] = val
                elif m_name in ("debt", "debt_inr", "net_debt", "gross_debt", "total_debt"):
                    period_map[p_end]["debt_inr"] = val

            sorted_periods = sorted(period_map.keys())
            financials = [{"period_end": p, **period_map[p]} for p in sorted_periods]
    except Exception as err:
        logger.debug("Failed to query ResearchDataStore financial timeline for %s: %s", symbol, err)

    if not financials or len(financials) < 2:
        if not is_offline:
            meta = create_meta_header(source="Turnaround Prediction Engine (E20)")
            meta["data_mode"] = "INSUFFICIENT_DATA"
            return StrategyRunResponse(
                strategy_id="E20",
                strategy_name="Institutional Turnaround Prediction Engine",
                status="data_insufficient",
                executed_at=get_ist_now_str(),
                symbol=symbol,
                passed_gates=False,
                results={"symbol": symbol, "data_status": "insufficient_financial_observations", "turnaround_score": 0.0},
                metrics={"score": 0.0, "turnaround_score": 0.0},
                risk_warnings=["Insufficient multi-period financial timeline to evaluate corporate turnaround (min 2 periods required)."],
                disclaimer="Real multi-period financial observation data required for corporate turnaround evaluation.",
                meta=meta
            )
        financials = get_mock_turnaround_financials(symbol)

    if not financials:
        if not is_offline:
            meta = create_meta_header(source="Turnaround Prediction Engine (E20)")
            meta["data_mode"] = "INSUFFICIENT_DATA"
            return StrategyRunResponse(
                strategy_id="E20",
                strategy_name="Institutional Turnaround Prediction Engine",
                status="data_insufficient",
                executed_at=get_ist_now_str(),
                symbol=symbol,
                passed_gates=False,
                results={"symbol": symbol, "data_status": "insufficient_financial_observations", "turnaround_score": 0.0},
                metrics={"score": 0.0, "turnaround_score": 0.0},
                risk_warnings=["Insufficient financial observations to evaluate corporate turnaround."],
                disclaimer="Real financial observation data required for corporate turnaround evaluation.",
                meta=meta
            )
        financials = get_mock_turnaround_financials(symbol)

    quote = {"price_change_6m_pct": 12.0} if is_offline else {"price_change_6m_pct": 0.0}
    if not is_offline:
        try:
            from app.services.market_data import get_quote
            q = get_quote(symbol)
            if q and hasattr(q, "price_change_6m_pct") and q.price_change_6m_pct is not None:
                quote = {"price_change_6m_pct": float(q.price_change_6m_pct)}
        except Exception as err:
            logger.debug("Failed to get quote price change for %s: %s", symbol, err)

    # Pipeline math execution
    features = extract_turnaround_features(financials, market_quote=quote)
    damage_info = evaluate_historical_damage(financials)
    lifecycle_info = evaluate_lifecycle_state(features)
    model_output = predict_turnaround_probabilities(features)

    stage_label = classify_turnaround_stage(
        historical_damage=damage_info["damage_state"],
        improving_quarters=features.get("improving_quarters", 0),
        cfo_pat_ratio=features.get("cfo_to_pat") or 0.0,
        relapse_flags=1 if model_output["p_relapse"] > 0.6 else 0
    )

    t_score = model_output.get("turnaround_score", 0.0)
    passed = t_score >= 50.0 and model_output.get("p_recovery", 0.0) >= 0.5

    # Wire TurnaroundStateMachine (Relapse-First Institutional Governance)
    from app.services.research.finder_state_machines import TurnaroundStateMachine

    # Extract real price from market quote or fundamentals
    fund_dict = None
    try:
        from app.services.data_ingestion.screener_connector import ScreenerCloudConnector
        fund_dict = ScreenerCloudConnector.get_company_fundamentals(symbol)
    except Exception as err:
        logger.debug("Failed to get fundamentals for %s: %s", symbol, err)

    cp_val = 0.0
    if not is_offline:
        try:
            from app.services.market_data import get_quote
            q = get_quote(symbol)
            if q and hasattr(q, "price") and q.price:
                cp_val = float(q.price)
        except Exception as err:
            logger.debug("Failed to extract current price for %s: %s", symbol, err)
        if cp_val <= 0.0 and fund_dict:
            cp_val = float(fund_dict.get("current_price", 0.0) or 0.0)
    else:
        cp_val = float(features.get("current_price") or (quote.get("price") if isinstance(quote, dict) else 0.0) or (fund_dict.get("current_price") if fund_dict else 0.0) or 0.0)

    # Do not synthesize fake disaster floor if missing
    d_avwap = None
    if fund_dict and fund_dict.get("low_52w"):
        d_avwap = float(fund_dict["low_52w"])
    elif is_offline and cp_val > 0:
        d_avwap = float(features.get("disaster_avwap") or (cp_val * 0.85))

    # Extract real financial metrics from latest observations
    latest_fin = financials[-1] if financials else {}
    cfo_val = float(latest_fin.get("cfo_inr", latest_fin.get("cash_from_ops", 0.0)))
    curr_rev = float(latest_fin.get("revenue_inr", 0.0))
    curr_opm = float(features.get("curr_opm", latest_fin.get("opm_pct", 0.0)))
    ebitda_val = float(curr_rev * (curr_opm / 100.0)) if curr_rev > 0 else float(latest_fin.get("ebitda_inr", 0.0))
    debt_red = bool(features.get("debt_reduction_pct", 0.0) > 0.0)

    # Derive real Piotroski score and prior period delta (DEF-D)
    f_curr = 5 if is_offline else 0
    f_prev = None
    if fund_dict and fund_dict.get("piotroski_score"):
        f_curr = int(fund_dict["piotroski_score"])
        f_prev = int(fund_dict["piotroski_score_prev"]) if fund_dict.get("piotroski_score_prev") is not None else None
    elif len(financials) >= 2:
        from app.services.strategies.forensic_engine import compute_piotroski_fscore
        piot_res = compute_piotroski_fscore(financials)
        if piot_res.get("status") == "success":
            f_curr = int(piot_res.get("f_score", 0))
        if len(financials) >= 3:
            piot_prev_res = compute_piotroski_fscore(financials[:-1])
            if piot_prev_res.get("status") == "success":
                f_prev = int(piot_prev_res.get("f_score", 0))
    relapse_flag = bool(model_output.get("p_relapse", 0.0) > 0.65)

    sm_res = TurnaroundStateMachine.evaluate(
        symbol=symbol,
        current_price=cp_val,
        disaster_avwap=d_avwap,
        piotroski_score=f_curr,
        piotroski_prev=f_prev,
        cfo_cr=cfo_val,
        ebitda_cr=ebitda_val,
        debt_reduction_initiated=debt_red,
        is_relapse_signal=relapse_flag,
    )

    if sm_res["state"] == "RELAPSE":
        passed = False
        damage_info.setdefault("damage_reasons", []).append(
            f"Turnaround Relapse Veto Active: Dominant failure override ({sm_res.get('dominant_override')})"
        )

    # Optical Base Illusion Check: Never buy a turnaround base with negative CFO and rising borrowings
    if cfo_val < 0.0 and not debt_red:
        passed = False
        damage_info.setdefault("damage_reasons", []).append(
            "DISTRIBUTIVE_FINANCING_TRAP: Technical base represents inventory financing, not accumulation (CFO < 0 with increasing borrowings)."
        )

    from app.services.risk.surveillance_gate import evaluate_surveillance_and_cost_gate
    surv = evaluate_surveillance_and_cost_gate(symbol)
    if surv.circuit_band_pct <= 5.0 or surv.hard_gate_status in ("FAIL", "DATA_INSUFFICIENT") or not getattr(surv, "is_cleared_for_trading", True):
        passed = False
        damage_info.setdefault("damage_reasons", []).append(
            f"Regulatory / Circuit Lock Hazard: Circuit band {surv.circuit_band_pct}% <= 5% or surveillance status {surv.hard_gate_status}"
        )

    meta = create_meta_header(source="Turnaround Prediction Engine (E20)")
    if is_heuristic_timeline:
        meta["data_mode"] = "HEURISTIC_CONSTRUCTED"

    results_dict = {
        "symbol": symbol,
        "data_mode": "HEURISTIC_CONSTRUCTED" if is_heuristic_timeline else "EMPIRICAL_TIMELINE",
        "synthetic_prior_periods": is_heuristic_timeline,
        "turnaround_score": t_score,
        "p_recovery": model_output.get("p_recovery", 0.0),
        "p_recovery_4q": model_output.get("p_recovery_4q", 0.0),
        "p_recovery_8q": model_output.get("p_recovery_8q", 0.0),
        "p_recovery_12q": model_output.get("p_recovery_12q", 0.0),
        "p_relapse": model_output.get("p_relapse", 0.0),
        "p_outperformance": model_output.get("p_outperformance", 0.0),
        "value_trap_risk_score": model_output.get("value_trap_risk_score", 0.0),
        "turnaround_stage": stage_label.value,
        "lifecycle_state": lifecycle_info["lifecycle_state"],
        "lifecycle_state_machine": sm_res,
        "is_relapse_active": sm_res["state"] == "RELAPSE",
        "recovery_index": model_output.get("recovery_index", model_output.get("p_recovery", 0.0)),
        "relapse_index": model_output.get("relapse_index", model_output.get("p_relapse", 0.0)),
        "historical_damage_state": damage_info["damage_state"],
        "fundamental_recovery_score": features.get("fundamental_recovery_score", 0.0),
        "frmr_gap_score": features.get("frmr_gap_score", 0.0),
        "improving_quarters": features.get("improving_quarters", 0),
        "cfo_to_pat": features.get("cfo_to_pat", 0.0),
        "shareholder_dilution_risk": "HIGH" if stage_label.value in ["NCLT_DISTRESS", "EARLY_DISTRESS"] else ("MODERATE" if debt_red else "LOW"),
        "capital_structure_warning": "Operational turnaround does not guarantee common equity survival; monitor share dilution, NCLT restructuring, and capital reduction risk.",
    }

    metrics_dict = {
        "score": t_score,
        "turnaround_score": t_score,
        "p_recovery": model_output.get("p_recovery", 0.0),
        "p_recovery_4q": model_output.get("p_recovery_4q", 0.0),
        "p_recovery_8q": model_output.get("p_recovery_8q", 0.0),
        "p_recovery_12q": model_output.get("p_recovery_12q", 0.0),
        "value_trap_risk_score": model_output.get("value_trap_risk_score", 0.0),
    }

    turnaround_warnings = list(damage_info.get("damage_reasons", []))
    turnaround_warnings.append("Operational recovery must be cross-checked against potential common equity dilution and debt-to-equity conversions.")

    return StrategyRunResponse(
        strategy_id="E20",
        strategy_name="Institutional Turnaround Prediction Engine",
        status="production",
        executed_at=get_ist_now_str(),
        symbol=symbol,
        passed_gates=passed,
        results=results_dict,
        metrics=metrics_dict,
        risk_warnings=turnaround_warnings,
        disclaimer="Institutional 2-layer turnaround probability model and expectation gap analysis.",
        meta=meta
    )


def evaluate_asset_monetization_recovery(
    monetization_proceeds_cr: float,
    bank_default_principal_cr: float,
    total_debt_cr: float,
) -> Dict[str, Any]:
    """Computes PSU/distressed asset-monetization debt-recovery ratios to avoid headline over-crediting."""
    proceeds = max(0.0, float(monetization_proceeds_cr or 0.0))
    bank_def = float(bank_default_principal_cr or 0.0)
    tot_debt = float(total_debt_cr or 0.0)

    bank_cov_pct = round((proceeds / bank_def) * 100.0, 2) if bank_def > 0 else None
    total_cov_pct = round((proceeds / tot_debt) * 100.0, 2) if tot_debt > 0 else None
    is_partial_only = (total_cov_pct is not None and total_cov_pct < 25.0) or (bank_cov_pct is not None and bank_cov_pct < 25.0)

    return {
        "monetization_proceeds_cr": round(proceeds, 2),
        "bank_default_coverage_pct": bank_cov_pct,
        "total_debt_coverage_pct": total_cov_pct,
        "is_cosmetic_or_partial_relief": bool(is_partial_only),
        "verdict": "PARTIAL_COSMETIC_DELEVERAGING_ONLY" if is_partial_only else "MATERIAL_SOLVENCY_RECOVERY",
        "rationale": (
            f"Asset monetization (Rs {proceeds:,.0f} Cr) covers {bank_cov_pct if bank_cov_pct is not None else 'N/A'}% of bank defaults "
            f"and {total_cov_pct if total_cov_pct is not None else 'N/A'}% of total debt."
        ),
    }
