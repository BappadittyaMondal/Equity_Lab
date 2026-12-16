"""Promoter & Insider Behaviour Signals Engine (§22 & §23).

Evaluates promoter skin-in-the-game, SAST disclosures, pledge trends, bulk/block deals,
ESOP alignment, buying into price weakness, and consolidated governance red flags.
"""

from typing import Dict, Any, Optional
from datetime import datetime
from app.services.market_data import normalize_symbol, create_meta_header
from app.models.schemas import InsiderConvictionSignal, GovernanceRedFlagChecklist
from app.core.constants import PLEDGE_WARNING_MIN, PLEDGE_DISQUALIFY_MIN, PLEDGE_VETO_THRESHOLD


def evaluate_promoter_behaviour(
    symbol: str,
    promoter_data: Optional[Dict[str, Any]] = None,
    as_of: Optional[datetime] = None
) -> Dict[str, Any]:
    """Evaluates promoter/insider conviction signals and governance checklist."""
    norm_symbol = normalize_symbol(symbol)
    has_explicit_input = promoter_data is not None
    data = promoter_data or {}
    evidence = []
    red_flags = []
    data_mode = "EXPLICIT_INPUT" if has_explicit_input else "DATA_INSUFFICIENT"

    if promoter_data is None:
        # Query live DB ownership/fundamentals before falling back to honest unverified state
        try:
            from app.services.research_data import ResearchDataStore
            from app.services.db import get_connection
            sym_clean = norm_symbol.replace(".NS", "").replace(".BO", "")
            conn = get_connection()
            try:
                fund_row = conn.execute(
                    "SELECT promoter_holding, pledged_pct, piotroski_score FROM company_fundamentals WHERE symbol = ? OR symbol = ?",
                    (norm_symbol, sym_clean),
                ).fetchone()
            finally:
                conn.close()
            own_snaps = []
            try:
                _, _, _, _, own_snaps, _ = ResearchDataStore().get_timeline(norm_symbol, as_of=as_of)
            except Exception:
                own_snaps = []
            latest_own = own_snaps[-1] if own_snaps else None
            db_prom = getattr(latest_own, "promoter_pct", None) if latest_own else None
            db_pledge = getattr(latest_own, "promoter_pledge_pct", None) if latest_own else None
            if db_prom is None and fund_row is not None and fund_row[0] is not None:
                db_prom = float(fund_row[0])
            if db_pledge is None and fund_row is not None and fund_row[1] is not None:
                db_pledge = float(fund_row[1])
            db_piotroski = int(float(fund_row[2])) if (fund_row is not None and fund_row[2] is not None) else None
            if db_prom is not None or db_pledge is not None:
                promoter_data = {
                    "promoter_holding_pct": db_prom if db_prom is not None else 50.0,
                    "promoter_pledge_pct": db_pledge,
                    "promoter_pledge_trend": "ZERO" if db_pledge == 0.0 else "STABLE",
                    "piotroski_f_score": db_piotroski,
                }
                data = promoter_data
                data_mode = "OBSERVED_DB"
                evidence.append("Loaded observed promoter/ownership snapshot from database")
        except Exception:
            pass

    # 1. Promoter Buying / Selling & SAST Signals
    audit_observed = False
    litigation_observed = False
    if promoter_data is not None:
        net_buy_shares = float(data.get("promoter_net_transaction_30d", 0.0))
        raw_pledge = data.get("promoter_pledge_pct")
        pledge_pct = float(raw_pledge) if raw_pledge is not None else None
        pledge_trend = str(data.get("promoter_pledge_trend", "STABLE")).upper()
        buying_into_weakness = bool(data.get("buying_into_weakness_flag", False))
        bulk_conviction = str(data.get("bulk_block_deal_conviction", "NEUTRAL")).upper()
        esop_grade = str(data.get("esop_alignment_grade", "NEUTRAL")).upper()
        comp_ratio = float(data.get("promoter_comp_ratio", 0.0))
        audit_observed = has_explicit_input or ("auditor_changes_3y" in data)
        litigation_observed = has_explicit_input or ("nclt_insolvency_flag" in data or "sebi_ban_flag" in data)
        auditor_changes = int(data.get("auditor_changes_3y", 0))
        cfo_changes = int(data.get("cfo_cs_changes_3y", 0))
        raw_rpt = data.get("related_party_trans_pct_revenue")
        related_party_pct = float(raw_rpt) if raw_rpt is not None else None
        raw_beneish = data.get("beneish_m_score")
        beneish_m = float(raw_beneish) if raw_beneish is not None else None
        raw_altman = data.get("altman_z_score")
        altman_z = float(raw_altman) if raw_altman is not None else None
        raw_piotroski = data.get("piotroski_f_score")
        piotroski_f = int(raw_piotroski) if raw_piotroski is not None else None
        raw_mohanram = data.get("mohanram_g_score")
        mohanram_g = int(raw_mohanram) if raw_mohanram is not None else None
        promoter_holding_pct = float(data.get("promoter_holding_pct", 50.0))
        is_insolvent_or_court = bool(data.get("nclt_insolvency_flag", False) or data.get("sebi_ban_flag", False))
    else:
        # Unobserved symbol fallback — honest fail-closed unverified stance (zero hardcoded benchmarks)
        net_buy_shares = 0.0
        pledge_pct = None
        pledge_trend = "UNKNOWN"
        buying_into_weakness = False
        bulk_conviction = "NEUTRAL"
        esop_grade = "UNKNOWN"
        comp_ratio = 0.0
        auditor_changes = 0
        cfo_changes = 0
        related_party_pct = None
        beneish_m = None
        altman_z = None
        piotroski_f = None
        mohanram_g = None
        promoter_holding_pct = float(data.get("promoter_holding_pct", 50.0)) if data else 50.0
        is_insolvent_or_court = False
        evidence.append("Promoter transaction and governance disclosures unobserved — honest UNVERIFIED baseline assigned")

    # Calculate Insider Conviction Score (0-100)
    net_buy_score = min(30.0, max(0.0, (net_buy_shares / 100000.0) * 10.0)) if net_buy_shares > 0 else 0.0
    if pledge_pct is not None:
        pledge_score = 30.0 if pledge_pct < PLEDGE_WARNING_MIN and pledge_trend in ["DECREASING", "ZERO"] else (15.0 if pledge_pct < PLEDGE_DISQUALIFY_MIN else 0.0)
    else:
        pledge_score = 15.0  # Neutral unobserved baseline with Amber cap
    weakness_bonus = 15.0 if buying_into_weakness and net_buy_shares > 0 else 0.0
    esop_score = 15.0 if esop_grade == "ALIGNED" else 5.0
    bulk_score = 10.0 if bulk_conviction == "ACCUMULATION" else 0.0

    insider_conviction_score = round(min(100.0, net_buy_score + pledge_score + weakness_bonus + esop_score + bulk_score), 1)

    # Heroic Promoter Trap Demasking (Zee Paradigm):
    is_heroic_promoter_trap = (promoter_holding_pct < 15.0 and pledge_pct is not None and pledge_pct > PLEDGE_DISQUALIFY_MIN) or is_insolvent_or_court
    if is_heroic_promoter_trap and net_buy_shares > 0:
        red_flags.append("CRITICAL: Heroic Promoter Trap — Insider buying under low equity (<15%) or insolvency indicates survival/control retention gamble, not growth conviction.")
        insider_conviction_score = min(25.0, insider_conviction_score * 0.3)

    # Governance Checklist Hard Veto checks
    if pledge_pct is not None and pledge_pct > PLEDGE_VETO_THRESHOLD:
        red_flags.append(f"CRITICAL: Promoter Pledge {pledge_pct:.1f}% > {int(PLEDGE_VETO_THRESHOLD)}% threshold")
    if auditor_changes > 1:
        red_flags.append(f"WARNING: Frequent Auditor Changes ({auditor_changes} in 3y)")
    if cfo_changes > 2:
        red_flags.append(f"WARNING: Frequent CFO/CS Resignations ({cfo_changes} in 3y)")
    if related_party_pct is not None and related_party_pct > 15.0:
        red_flags.append(f"WARNING: High Related-Party Transactions ({related_party_pct:.1f}% of revenue)")
    if beneish_m is not None and beneish_m > -1.78:
        red_flags.append(f"CRITICAL: Beneish M-Score {beneish_m:.2f} > -1.78 (Manipulation Risk)")
    if altman_z is not None and altman_z < 1.81:
        red_flags.append(f"CRITICAL: Altman Z-Score {altman_z:.2f} < 1.81 (Distress Zone)")

    if any("CRITICAL" in rf for rf in red_flags):
        hard_gate_status = "FAIL"
    elif promoter_data is None or pledge_pct is None or not audit_observed or related_party_pct is None:
        hard_gate_status = "AMBER"
    else:
        hard_gate_status = "AMBER" if red_flags else "PASS"

    evidence.append(f"Insider Conviction Score: {insider_conviction_score}/100 | Net Buy: {net_buy_shares:+.0f} shares")
    pledge_disp = f"{pledge_pct:.1f}%" if pledge_pct is not None else "UNOBSERVED"
    evidence.append(f"Pledge: {pledge_disp} ({pledge_trend}) | Buying Into Weakness: {buying_into_weakness}")
    beneish_disp = f"{beneish_m:.2f}" if beneish_m is not None else "UNOBSERVED"
    altman_disp = f"{altman_z:.2f}" if altman_z is not None else "UNOBSERVED"
    piotroski_disp = f"{piotroski_f}/9" if piotroski_f is not None else "UNOBSERVED"
    evidence.append(f"Forensic Hygiene: Beneish M={beneish_disp} | Altman Z={altman_disp} | Piotroski F={piotroski_disp}")

    insider_signal = InsiderConvictionSignal(
        promoter_net_transaction_30d=net_buy_shares,
        promoter_pledge_pct=pledge_pct,
        promoter_pledge_trend=pledge_trend,
        bulk_block_deal_conviction=bulk_conviction,
        esop_alignment_grade=esop_grade,
        promoter_comp_ratio=comp_ratio,
        buying_into_weakness_flag=buying_into_weakness,
        insider_conviction_score=insider_conviction_score
    )

    audit_integrity_str = ("WARNING" if auditor_changes > 0 else "CLEAN") if audit_observed else "DATA_UNVERIFIED"
    litigation_risk_str = ("HIGH" if is_insolvent_or_court else "LOW") if litigation_observed else "DATA_UNVERIFIED"

    governance_checklist = GovernanceRedFlagChecklist(
        ownership_pledge_risk="HIGH" if (pledge_pct is not None and pledge_pct > 30.0) else ("DATA_UNVERIFIED" if pledge_pct is None else "LOW"),
        audit_integrity=audit_integrity_str,
        related_party_risk="HIGH" if (related_party_pct and related_party_pct > 15.0) else ("ARM_LENGTH" if related_party_pct is not None else "DATA_UNVERIFIED"),
        regulatory_litigation_risk=litigation_risk_str,
        beneish_m_score=beneish_m,
        altman_z_score=altman_z,
        piotroski_f_score=piotroski_f,
        mohanram_g_score=mohanram_g,
        hard_gate_status=hard_gate_status
    )

    return {
        "symbol": norm_symbol,
        "executed_at": datetime.now().isoformat(),
        "data_mode": data_mode,
        "insider_conviction_score": insider_conviction_score,
        "hard_gate_status": hard_gate_status,
        "related_party_pct": related_party_pct,
        "promoter_pledge_pct": pledge_pct,
        "red_flags": red_flags,
        "insider_signal": insider_signal.model_dump(),
        "governance_checklist": governance_checklist.model_dump(),
        "evidence": evidence,
        "meta": create_meta_header(source="Promoter & Insider Behaviour Engine (§22, §23)")
    }
