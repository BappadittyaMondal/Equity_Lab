"""Footnote & Related-Party Transaction (RPT) Governance Auditor.

Audits annual report disclosures, Form AOC-2 related party transactions,
promoter share pledging, and auditor report qualifications.
"""

import logging
from typing import Dict, Any, List, Optional
from app.services.market_data import normalize_symbol, create_meta_header, get_ist_now_str

logger = logging.getLogger(__name__)


class FootnoteRPTAuditor:
    """Governance & Financial Footnote Auditor Engine."""

    @classmethod
    def audit_governance_and_footnotes(
        cls,
        symbol: str,
        rpt_data: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Audits Form AOC-2 RPTs, promoter pledging, and auditor notes."""
        norm_sym = normalize_symbol(symbol)
        clean_sym = norm_sym.replace(".NS", "").replace(".BO", "").upper()

        data = rpt_data or {}

        if not data:
            # Never fabricate clean RPT / audit governance when filings are absent
            return {
                "symbol": clean_sym,
                "data_mode": "INSUFFICIENT_DATA",
                "governance_score": None,
                "governance_status": "UNVERIFIED",
                "governance_penalty": 0.0,
                "risk_flags": [
                    "UNVERIFIED_GOVERNANCE: No Form AOC-2 related-party transactions or auditor report footnotes available."
                ],
                "audit_summary": (
                    f"Footnote & Governance Audit UNVERIFIED for {clean_sym}: "
                    "no Form AOC-2 RPT, pledge, or auditor footnote disclosure data supplied or ingested."
                ),
                "executed_at": get_ist_now_str(),
                "meta": create_meta_header(source=f"Footnote & RPT Governance Auditor ({clean_sym}) [UNVERIFIED]"),
            }

        rpt_pct = data.get("rpt_revenue_pct", 0.0)
        pledged_pct = data.get("promoter_pledged_pct", 0.0)
        auditor_qual = data.get("auditor_qualification")
        contingent_pct = data.get("contingent_liabilities_pct_networth", 0.0)

        risk_flags = []
        governance_penalty = 0.0

        if rpt_pct > 15.0:
            governance_penalty -= 15.0
            risk_flags.append(f"High Related Party Transactions: RPT accounts for {rpt_pct:.1f}% of revenue (Threshold: 10%).")
        elif rpt_pct > 10.0:
            governance_penalty -= 8.0
            risk_flags.append(f"Moderate RPT Exposure: RPT accounts for {rpt_pct:.1f}% of revenue.")

        if pledged_pct > 20.0:
            governance_penalty -= 20.0
            risk_flags.append(f"Severe Promoter Pledging: {pledged_pct:.1f}% of promoter holding is pledged.")
        elif pledged_pct > 5.0:
            governance_penalty -= 10.0
            risk_flags.append(f"Promoter Pledging Active: {pledged_pct:.1f}% of promoter holding is pledged.")

        if auditor_qual:
            governance_penalty -= 25.0
            risk_flags.append(f"Auditor Report Qualification: '{auditor_qual}'.")

        if contingent_pct > 25.0:
            governance_penalty -= 12.0
            risk_flags.append(f"High Contingent Liabilities: Represents {contingent_pct:.1f}% of Net Worth.")

        governance_score = max(0.0, min(100.0, 100.0 + governance_penalty))
        governance_status = "PRISTINE" if governance_score >= 90.0 else ("ACCEPTABLE" if governance_score >= 70.0 else "HIGH_RISK")

        return {
            "symbol": clean_sym,
            "governance_score": governance_score,
            "governance_status": governance_status,
            "governance_penalty": governance_penalty,
            "risk_flags": risk_flags,
            "audit_summary": f"Footnote & Governance Audit completed for {clean_sym}. Status: {governance_status} ({governance_score:.0f}/100). {len(risk_flags)} risk flags identified.",
            "executed_at": get_ist_now_str(),
            "meta": create_meta_header(source=f"Footnote & RPT Governance Auditor ({clean_sym})")
        }
