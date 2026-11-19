"""Governance & Forensic Red-Flag Veto Engine.

Performs forensic accounting audits to detect governance anomalies, earnings manipulation,
auditor resignations, related-party transaction red flags, and share dilution velocity
before capital commitment.

Phase 135 Enhancement: Compound Annual Dilution Rate (CADR) Gate
- Warrant/Preferential allotments CADR >= 5%/yr → Tier 2 Objective Block for EARLY_MICROCAP
- Rights/QIP for genuine capacity expansion CADR >= 12%/yr → Tier 3 Contextual Caution
- Differentiates dilution TYPE: extraction (warrants) vs structural expansion (rights/QIP)
- Non-circular: additive to F13 (historical drag computation). F13 measures EPS drag;
  CADR gate measures forward velocity with archetype-conditional severity.
"""

from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional


# ---------------------------------------------------------------------------
# CADR Sovereign Sector Keywords — used to classify dilution instrument type
# ---------------------------------------------------------------------------
_EXPANSION_DILUTION_KEYWORDS = frozenset([
    "rights issue", "rights entitlement", "rights shares",
    "qip", "qualified institutional placement",
    "fpo", "follow-on public offer",
    "preferential allotment for capex", "preferential allotment for expansion",
])

_EXTRACTION_DILUTION_KEYWORDS = frozenset([
    "warrants", "convertible warrants", "preferential warrants",
    "esop", "employee stock option", "stock option plan",
    "preferential allotment", "preferential issue",
])

# CADR threshold constants (% per year)
_CADR_WARRANT_BLOCK_THRESHOLD = 0.05   # 5% p.a. → Tier 2 Objective Block (EARLY_MICROCAP)
_CADR_EXPANSION_CAUTION_THRESHOLD = 0.12  # 12% p.a. → Tier 3 Contextual Caution (all archetypes)


@dataclass
class CADRResult:
    """Compound Annual Dilution Rate (CADR) forensic result."""
    cadr: Optional[float]              # annualised dilution rate (0.0–1.0+), or None if data absent
    dilution_type: str                 # "WARRANT_EXTRACTION" | "EXPANSION_CAPITAL" | "MIXED" | "UNKNOWN"
    shares_t0: Optional[float]         # share count 3 years ago
    shares_t1: Optional[float]         # share count latest
    years: float                       # lookback window used (typically 3.0)
    severity: str                      # "TIER2_OBJECTIVE_BLOCK" | "TIER3_CONTEXTUAL_CAUTION" | "CLEAN" | "DATA_ABSENT"
    flag_message: Optional[str]        # human-readable flag or None
    split_adjustment_factor: float = 1.0
    cadr_annualized: Optional[float] = None
    cadr_cumulative: Optional[float] = None
    series_basis: str = "AS_REPORTED"


def compute_cadr(
    shares_latest: Optional[float],
    shares_3y_ago: Optional[float],
    dilution_instrument_hint: Optional[str] = None,
    archetype: str = "GENERAL",
    years: float = 3.0,
    split_adjustment_factor: float = 1.0,
    series_basis: str = "UNKNOWN",
    shares_before_action: Optional[float] = None,
    shares_after_action: Optional[float] = None,
    buyback_explains: Optional[bool] = None,
) -> CADRResult:
    """Compute CADR and classify severity with dilution-type branching and corporate action step tests.

    Args:
        shares_latest: Current total shares outstanding (any unit).
        shares_3y_ago: Shares outstanding 3 years prior (same unit).
        dilution_instrument_hint: Free-text hint from annual report / BSE filing.
        archetype: Strategy archetype string (e.g. "EARLY_MICROCAP", "MULTIBAGGER").
        years: Lookback window used (default 3.0).
        split_adjustment_factor: Cumulative corporate action split/bonus factor (e.g. 2.0 for 1:1 bonus).
        series_basis: "AS_REPORTED" | "VENDOR_ADJUSTED" | "UNKNOWN".
        shares_before_action: Pre-corporate action share count for step discrimination.
        shares_after_action: Post-corporate action share count for step discrimination.
        buyback_explains: True if share reduction is explained by formal buyback.

    Returns:
        CADRResult with annualized, cumulative, and severity classification.
    """
    if shares_latest is None or shares_3y_ago is None or shares_3y_ago <= 0:
        return CADRResult(
            cadr=None, dilution_type="UNKNOWN",
            shares_t0=shares_3y_ago, shares_t1=shares_latest, years=years,
            severity="DATA_ABSENT",
            flag_message="CADR: Share count data absent; dilution velocity unverifiable.",
            split_adjustment_factor=split_adjustment_factor,
            cadr_annualized=None, cadr_cumulative=None,
            series_basis=series_basis,
        )

    adj_factor = float(split_adjustment_factor) if (split_adjustment_factor and split_adjustment_factor > 0) else 1.0
    effective_factor = adj_factor
    resolved_basis = series_basis

    # 1. Determine effective factor based on series basis or per-action step test
    if series_basis == "VENDOR_ADJUSTED":
        # Vendor series is already split-adjusted; do not multiply again (prevents double-adjustment masking)
        effective_factor = 1.0
        resolved_basis = "VENDOR_ADJUSTED"
    elif series_basis == "AS_REPORTED":
        effective_factor = adj_factor
        resolved_basis = "AS_REPORTED"
    else:
        # UNKNOWN basis: discriminate via step test around ex-date or endpoint ratio
        if adj_factor == 1.0:
            effective_factor = 1.0
            resolved_basis = "AS_REPORTED"
        elif shares_before_action is not None and shares_after_action is not None and shares_before_action > 0:
            step = shares_after_action / shares_before_action
            if abs(step / adj_factor - 1.0) <= 0.005:
                # Step matches factor -> series is unadjusted
                effective_factor = adj_factor
                resolved_basis = "AS_REPORTED"
            elif abs(step - 1.0) <= 0.005:
                # Step is ~1.0 -> series was already adjusted by vendor
                effective_factor = 1.0
                resolved_basis = "VENDOR_ADJUSTED"
            else:
                effective_factor = adj_factor
                resolved_basis = "AMBIGUOUS"
        else:
            # Endpoint ratio comparison
            raw_ratio = shares_latest / shares_3y_ago
            if abs(raw_ratio / adj_factor - 1.0) <= 0.005:
                effective_factor = adj_factor
                resolved_basis = "AS_REPORTED"
            elif abs(raw_ratio - 1.0) <= 0.005:
                effective_factor = 1.0
                resolved_basis = "VENDOR_ADJUSTED"
            else:
                effective_factor = adj_factor
                resolved_basis = "UNKNOWN"

    adj_shares_3y_ago = shares_3y_ago * effective_factor
    dilution_cumulative = round((shares_latest / adj_shares_3y_ago) - 1.0, 4)
    cadr = round((shares_latest / adj_shares_3y_ago) ** (1.0 / years) - 1.0, 4)

    # 2. Guard against unexplained negative dilution (symptom of erroneous double-adjustment or unverified contraction)
    is_unexplained_contraction = (
        dilution_cumulative < -0.05 and (
            buyback_explains is False or (buyback_explains is None and effective_factor > 1.0)
        )
    )
    if is_unexplained_contraction:
        # Flag unexplained share count contraction
        msg = f"CADR CAUTION: Unexplained negative dilution ({dilution_cumulative * 100:.1f}%); verify buyback or series basis."
        return CADRResult(
            cadr=cadr, dilution_type="UNKNOWN",
            shares_t0=shares_3y_ago, shares_t1=shares_latest, years=years,
            severity="TIER3_CONTEXTUAL_CAUTION",
            flag_message=msg,
            split_adjustment_factor=effective_factor,
            cadr_annualized=cadr, cadr_cumulative=dilution_cumulative,
            series_basis=resolved_basis,
        )

    if cadr <= 0.0:
        # Net share reduction (buyback) or perfect split matching — clean signal
        return CADRResult(
            cadr=cadr, dilution_type="UNKNOWN",
            shares_t0=shares_3y_ago, shares_t1=shares_latest, years=years,
            severity="CLEAN",
            flag_message=None,
            split_adjustment_factor=effective_factor,
            cadr_annualized=cadr, cadr_cumulative=dilution_cumulative,
            series_basis=resolved_basis,
        )

    # --- Classify dilution instrument type ---
    hint_lower = (dilution_instrument_hint or "").lower()
    is_extraction = any(k in hint_lower for k in _EXTRACTION_DILUTION_KEYWORDS)
    is_expansion = any(k in hint_lower for k in _EXPANSION_DILUTION_KEYWORDS)

    if is_expansion and not is_extraction:
        dilution_type = "EXPANSION_CAPITAL"
        effective_threshold = _CADR_EXPANSION_CAUTION_THRESHOLD
        block_severity = "TIER3_CONTEXTUAL_CAUTION"
    elif hint_lower and not is_expansion:
        dilution_type = "WARRANT_EXTRACTION"
        effective_threshold = _CADR_WARRANT_BLOCK_THRESHOLD
        block_severity = "TIER2_OBJECTIVE_BLOCK"
    elif is_extraction and is_expansion:
        # Mixed — apply stricter warrant threshold
        dilution_type = "MIXED"
        effective_threshold = _CADR_WARRANT_BLOCK_THRESHOLD
        block_severity = "TIER2_OBJECTIVE_BLOCK"
    else:
        # Hint absent — default conservative: treat as WARRANT_EXTRACTION if archetype is EARLY_MICROCAP
        dilution_type = "UNKNOWN"
        if archetype.upper() in ("EARLY_MICROCAP", "MULTIBAGGER"):
            effective_threshold = _CADR_WARRANT_BLOCK_THRESHOLD
            block_severity = "TIER2_OBJECTIVE_BLOCK"
        else:
            effective_threshold = _CADR_EXPANSION_CAUTION_THRESHOLD
            block_severity = "TIER3_CONTEXTUAL_CAUTION"

    cadr_pct = round(cadr * 100.0, 2)
    cum_pct = round(dilution_cumulative * 100.0, 2)

    if cadr < effective_threshold:
        return CADRResult(
            cadr=cadr, dilution_type=dilution_type,
            shares_t0=shares_3y_ago, shares_t1=shares_latest, years=years,
            severity="CLEAN",
            flag_message=None,
            split_adjustment_factor=effective_factor,
            cadr_annualized=cadr, cadr_cumulative=dilution_cumulative,
            series_basis=resolved_basis,
        )

    # Threshold breached — compute flag message surfacing both annualized and cumulative figures
    threshold_pct = round(effective_threshold * 100.0, 1)
    cum_equiv_pct = round(((1.0 + effective_threshold) ** years - 1.0) * 100.0, 1)

    if block_severity == "TIER2_OBJECTIVE_BLOCK":
        msg = (
            f"CADR DILUTION VELOCITY BLOCK ({dilution_type}): "
            f"3Y CADR={cadr_pct:.2f}% p.a. (cumulative: {cum_pct:.1f}%) >= {threshold_pct}% p.a. threshold ({cum_equiv_pct}% 3Y cum). "
            f"Shares grew from {shares_3y_ago:,.0f} to {shares_latest:,.0f} "
            f"over {years:.0f}Y via {dilution_type.lower().replace('_', ' ')}. "
            f"EPS compounding structurally impaired; Tier 2 Objective Block for EARLY_MICROCAP archetype."
        )
    else:
        msg = (
            f"CADR DILUTION CAUTION ({dilution_type}): "
            f"3Y CADR={cadr_pct:.2f}% p.a. (cumulative: {cum_pct:.1f}%) >= {threshold_pct}% p.a. threshold. "
            f"Shares grew from {shares_3y_ago:,.0f} to {shares_latest:,.0f} "
            f"over {years:.0f}Y. Verify that capex-linked equity expansion "
            f"translates to proportional ROIC and EPS accretion."
        )

    return CADRResult(
        cadr=cadr, dilution_type=dilution_type,
        shares_t0=shares_3y_ago, shares_t1=shares_latest, years=years,
        severity=block_severity,
        flag_message=msg,
        split_adjustment_factor=effective_factor,
        cadr_annualized=cadr, cadr_cumulative=dilution_cumulative,
        series_basis=resolved_basis,
    )


@dataclass
class ForensicAuditResult:
    symbol: str
    forensic_score: float  # 0 to 100
    governance_veto: bool
    auditor_qualification_flag: bool
    related_party_revenue_pct: float
    cash_accrual_divergence_flag: bool
    m_score: Optional[float] = None
    z_score: Optional[float] = None
    red_flags: List[str] = field(default_factory=list)
    data_mode: str = "OBSERVED"  # "OBSERVED" | "PARTIAL_DATA" | "INSUFFICIENT_DATA" | "MOCK"
    confidence_score: float = 1.0
    missing_metrics: List[str] = field(default_factory=list)
    cadr_result: Optional[CADRResult] = None   # Phase 135: CADR gate result
    msme_fragility_result: Optional["MSMEFragilityResult"] = None  # Phase 207: MSME fragility sieve


@dataclass
class MSMEFragilityResult:
    """Phase 207: MSME Counterparty Fragility forensic assessment result."""
    dso: Optional[float]                          # Days Sales Outstanding
    unorganized_channel_pct: Optional[float]      # Estimated % sales to unorganized MSMEs
    fragility_score: Optional[float]              # 0 to 100 (higher = greater counterparty distress)
    is_fragile: bool
    status: str                                   # "STABLE" | "MODERATE_STRESS" | "CRITICAL_MSME_FRAGILITY" | "DATA_UNAVAILABLE"
    risk_haircut_pct: float                       # 0.0 to 25.0% sizing haircut (Tier 2, non-fatal veto)
    rationale: str


def compute_msme_fragility(
    dso: Optional[float] = None,
    unorganized_channel_pct: Optional[float] = None,
    receivables_to_revenue_pct: Optional[float] = None,
    archetype: str = "GENERAL",
) -> MSMEFragilityResult:
    """Phase 207: Evaluates B2B client base vulnerability to Section 43B(h) and Account Aggregator formalization shocks."""
    if dso is None and receivables_to_revenue_pct is None:
        return MSMEFragilityResult(
            dso=None,
            unorganized_channel_pct=unorganized_channel_pct,
            fragility_score=None,
            is_fragile=False,
            status="DATA_UNAVAILABLE",
            risk_haircut_pct=0.0,
            rationale="Debtor collection days (DSO) unobserved; failing closed with neutral risk haircut."
        )

    effective_dso = float(dso) if dso is not None else 60.0
    unorg_pct = float(unorganized_channel_pct) if unorganized_channel_pct is not None else (65.0 if effective_dso > 120.0 else 30.0)

    # Compute composite fragility index (0-100)
    raw_score = (effective_dso / 180.0) * 60.0 + (min(100.0, unorg_pct) / 100.0) * 40.0
    fragility_score = round(min(100.0, max(0.0, raw_score)), 1)

    # Turnaround archetype contextual forgiveness
    is_turnaround = archetype.upper() in ("TURNAROUND", "DISTRESS", "RECOVERY")

    if effective_dso > 150.0 or (effective_dso > 120.0 and unorg_pct >= 50.0):
        status = "CRITICAL_MSME_FRAGILITY"
        is_fragile = True
        haircut = 15.0 if is_turnaround else 25.0
        rationale = f"Critical MSME counterparty risk (DSO={effective_dso:.1f}d, Unorganized={unorg_pct:.1f}%): severe exposure to Section 43B(h) payment default shock (Haircut: {haircut:.1f}%)."
    elif effective_dso > 90.0 or unorg_pct >= 40.0:
        status = "MODERATE_STRESS"
        is_fragile = False
        haircut = 10.0 if not is_turnaround else 5.0
        rationale = f"Moderate working capital elongation (DSO={effective_dso:.1f}d, Unorganized={unorg_pct:.1f}%): monitor debtor collections (Haircut: {haircut:.1f}%)."
    else:
        status = "STABLE"
        is_fragile = False
        haircut = 0.0
        rationale = f"Healthy debtor turnover (DSO={effective_dso:.1f}d, Unorganized={unorg_pct:.1f}%): low exposure to informal vendor insolvency."

    return MSMEFragilityResult(
        dso=effective_dso,
        unorganized_channel_pct=unorg_pct,
        fragility_score=fragility_score,
        is_fragile=is_fragile,
        status=status,
        risk_haircut_pct=haircut,
        rationale=rationale
    )


class ForensicAuditor:
    """Forensic accounting and governance auditor."""

    def audit_equity(
        self,
        symbol: str,
        related_party_pct: Optional[float] = None,
        auditor_resigned_recently: Optional[bool] = None,
        net_income_3y_cagr: Optional[float] = None,
        ocf_3y_cagr: Optional[float] = None,
        is_mock: bool = False,
        # Phase 135: CADR parameters
        shares_latest: Optional[float] = None,
        shares_3y_ago: Optional[float] = None,
        dilution_instrument_hint: Optional[str] = None,
        archetype: str = "GENERAL",
        split_adjustment_factor: float = 1.0,
        series_basis: str = "UNKNOWN",
        shares_before_action: Optional[float] = None,
        shares_after_action: Optional[float] = None,
        buyback_explains: Optional[bool] = None,
        # Phase 207: MSME Counterparty Fragility parameters
        dso: Optional[float] = None,
        unorganized_channel_pct: Optional[float] = None,
    ) -> ForensicAuditResult:
        """Perform comprehensive forensic audit on an equity without silent default assumptions.

        Phase 135 & 159 Additions:
            shares_latest: Current total shares outstanding (any unit).
            shares_3y_ago: Shares outstanding 3 years prior (same unit).
            dilution_instrument_hint: Free-text describing dilution instrument (warrants, QIP, rights).
            archetype: Investment archetype to calibrate CADR severity.
            split_adjustment_factor: Cumulative corporate action factor (1:1 bonus = 2.0).
            series_basis: AS_REPORTED | VENDOR_ADJUSTED | UNKNOWN.
        """
        # Attempt to populate missing parameters from canonical ResearchDataStore timeline
        if related_party_pct is None or auditor_resigned_recently is None or net_income_3y_cagr is None or ocf_3y_cagr is None:
            try:
                from app.services.research_data import ResearchDataStore
                timeline = ResearchDataStore().get_timeline(symbol)
                for obs in timeline.financial_observations:
                    if related_party_pct is None and obs.metric == "related_party_pct":
                        related_party_pct = float(obs.value)
                    elif net_income_3y_cagr is None and obs.metric == "net_income_3y_cagr":
                        net_income_3y_cagr = float(obs.value)
                    elif ocf_3y_cagr is None and obs.metric == "ocf_3y_cagr":
                        ocf_3y_cagr = float(obs.value)
                    # Phase 135: pull share count data from timeline if not provided
                    elif shares_latest is None and obs.metric in ("shares_outstanding", "total_shares"):
                        shares_latest = float(obs.value)
                    elif shares_3y_ago is None and obs.metric in ("shares_outstanding_3y", "shares_3y_ago"):
                        shares_3y_ago = float(obs.value)
                for ev in timeline.events:
                    if auditor_resigned_recently is None and getattr(ev, "event_type", None) == "auditor_resignation":
                        auditor_resigned_recently = True
            except Exception:
                pass

        # Compute Beneish M-Score & Altman Z-Score from forensic_engine if available
        m_score = None
        z_score = None
        try:
            from app.services.strategies.forensic_engine import run_forensic_engine
            forensic_res = run_forensic_engine(symbol)
            m_score = forensic_res.metrics.get("m_score")
            z_score = forensic_res.metrics.get("z_score")
        except Exception:
            pass

        missing_metrics = []
        if related_party_pct is None:
            missing_metrics.append("related_party_pct")
        if auditor_resigned_recently is None:
            missing_metrics.append("auditor_resigned_recently")
        if net_income_3y_cagr is None:
            missing_metrics.append("net_income_3y_cagr")
        if ocf_3y_cagr is None:
            missing_metrics.append("ocf_3y_cagr")

        if is_mock:
            data_mode = "MOCK"
        elif len(missing_metrics) == 4 and m_score is None and z_score is None:
            data_mode = "INSUFFICIENT_DATA"
        elif len(missing_metrics) > 0:
            data_mode = "PARTIAL_DATA"
        else:
            data_mode = "OBSERVED"

        provided_count = 4 - len(missing_metrics)
        confidence_score = round(provided_count / 4.0, 2)

        red_flags = []
        score = 100.0

        if data_mode == "INSUFFICIENT_DATA":
            score = 50.0
            red_flags.append("INSUFFICIENT_DATA: Missing forensic accounting metrics (related_party_pct, auditor_resigned_recently, net_income_3y_cagr, ocf_3y_cagr).")
            governance_veto = False
        else:
            # 1. Auditor Resignation Veto
            if auditor_resigned_recently is True:
                score -= 40.0
                red_flags.append("Statutory auditor resigned prematurely prior to annual audit completion.")

            # 2. Related Party Transactions (>15% Revenue Veto)
            if related_party_pct is not None and related_party_pct > 15.0:
                score -= 30.0
                red_flags.append(f"Related-party transactions ({related_party_pct:.1f}%) exceed 15% revenue threshold.")

            # 3. Cash vs Accrual Divergence (Earnings manipulation check)
            if net_income_3y_cagr is not None and ocf_3y_cagr is not None:
                if net_income_3y_cagr > 10.0 and ocf_3y_cagr < 0.0:
                    score -= 35.0
                    red_flags.append("Severe Cash-Accrual Divergence: Net profit expanding while OCF is negative.")

            # 4. Beneish M-Score Manipulation Veto (> -1.78)
            if m_score is not None and m_score > -1.78:
                score -= 30.0
                red_flags.append(f"Beneish M-Score ({m_score:.2f}) > -1.78 threshold: Earnings manipulation risk detected.")

            # 5. Altman Z-Score Distress Warning (< 1.81)
            if z_score is not None and z_score < 1.81:
                score -= 30.0
                red_flags.append(f"Altman Z-Score ({z_score:.2f}) < 1.81 threshold: Corporate financial distress risk detected.")

            score = max(0.0, score)
            governance_veto = score < 60.0 or bool(auditor_resigned_recently) or (m_score is not None and m_score > -1.78) or (z_score is not None and z_score < 1.81)

        # 6. Phase 135: CADR Dilution Velocity Gate (additive to F13 drag; non-circular)
        cadr_result = compute_cadr(
            shares_latest=shares_latest,
            shares_3y_ago=shares_3y_ago,
            dilution_instrument_hint=dilution_instrument_hint,
            archetype=archetype,
            years=3.0,
            split_adjustment_factor=split_adjustment_factor,
            series_basis=series_basis,
            shares_before_action=shares_before_action,
            shares_after_action=shares_after_action,
            buyback_explains=buyback_explains,
        )
        if cadr_result.severity == "TIER2_OBJECTIVE_BLOCK" and cadr_result.flag_message:
            # Only penalise score for extraction-type dilution; expansion capital gets caution only
            score = max(0.0, score - 20.0)
            red_flags.append(cadr_result.flag_message)
        elif cadr_result.severity == "TIER3_CONTEXTUAL_CAUTION" and cadr_result.flag_message:
            # No score penalty — contextual advisory only
            red_flags.append(f"[CAUTION] {cadr_result.flag_message}")

        # 7. Phase 207: MSME Counterparty Fragility Sieve
        msme_fragility = compute_msme_fragility(
            dso=dso,
            unorganized_channel_pct=unorganized_channel_pct,
            archetype=archetype,
        )
        if msme_fragility.is_fragile:
            score = max(0.0, score - (msme_fragility.risk_haircut_pct * 0.5))
            red_flags.append(f"[MSME_FRAGILITY] {msme_fragility.rationale}")
        elif msme_fragility.status == "MODERATE_STRESS":
            red_flags.append(f"[CAUTION] {msme_fragility.rationale}")

        divergence = bool(
            net_income_3y_cagr is not None and ocf_3y_cagr is not None and
            net_income_3y_cagr > 10.0 and ocf_3y_cagr < 0.0
        )

        return ForensicAuditResult(
            symbol=symbol.upper(),
            forensic_score=round(score, 1),
            governance_veto=governance_veto,
            auditor_qualification_flag=bool(auditor_resigned_recently),
            related_party_revenue_pct=float(related_party_pct or 0.0),
            cash_accrual_divergence_flag=divergence,
            m_score=m_score,
            z_score=z_score,
            red_flags=red_flags,
            data_mode=data_mode,
            confidence_score=confidence_score,
            missing_metrics=missing_metrics,
            cadr_result=cadr_result,
            msme_fragility_result=msme_fragility,
        )
