"""Institutional Multibagger & Investment Intelligence Scoring Engine.

Implements 27 analytical sub-engines across 10 weighted dimensions, 
Risk Penalty Engine, 8 Stock Archetype Classifier, Causal Chain Tracker, 
Confidence Calculator, and Automated Thesis Generator.
"""

import logging
import os
import re
from typing import Dict, Any, List, Optional
from app.services.data_ingestion.screener_connector import ScreenerCloudConnector
from app.core.constants import PLEDGE_QUALITY_PASS_MAX, PLEDGE_WARNING_MIN, PLEDGE_DISQUALIFY_MIN

logger = logging.getLogger(__name__)


class InstitutionalMultibaggerEngine:
    """Master institutional 100-point scoring, archetype, and thesis generation engine."""

    @classmethod
    def evaluate_company(cls, item: Dict[str, Any], shareholding_verdict: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Evaluate a single company profile across all 27 sub-engines.

        Args:
            item: Company profile dict with financial metrics.
            shareholding_verdict: Optional result from shareholding_pattern.evaluate_shareholding_pattern().
                When provided, Phase 178-5 applies conviction adjustments:
                - HIGH_CONVICTION_ACTIVE_CLUSTER  → +5 pts (max 100)
                - PARTIAL_SUPERSTAR_DEPARTURE     → -10 pts (floor 0)
                - PHANTOM_EXIT_DISTRIBUTION_TRAP  → -25 pts (floor 0)
        """
        symbol = item.get("symbol", "UNKNOWN")
        name = item.get("company_name", symbol)

        # Extract metric values safely with negative/zero denominator protection
        market_cap = item.get("market_cap", 0.0)
        current_price = item.get("current_price", 0.0)
        high_52w = item.get("high_52w", 1.0)
        low_52w = item.get("low_52w", 1.0)
        volume = item.get("volume", 0)
        vol_1w_avg = item.get("vol_1w_avg", 0.0)
        vol_1y_avg = item.get("vol_1y_avg", 1.0)

        roe_3yr = item.get("roe_3yr", 0.0)
        roe_latest = item.get("roe_latest", 0.0)
        roce_3yr = item.get("roce_3yr", 0.0)
        roce_latest = item.get("roce_latest", 0.0)
        opm_5yr = item.get("opm_5yr", 0.0)
        opm_latest = item.get("opm_latest", 0.0)

        operating_profit = float(item.get("operating_profit") or 0.0)
        op_growth = item.get("op_growth", 0.0)
        pat_growth_3yr = item.get("pat_growth_3yr", 0.0)
        pat_growth_latest = item.get("pat_growth_latest", 0.0)
        sales_growth_3yr = item.get("sales_growth_3yr", 0.0)
        sales_growth_latest = item.get("sales_growth_latest", 0.0)
        eps_growth_3yr = item.get("eps_growth_3yr", 0.0)
        eps_latest = item.get("eps_latest", 0.0)

        cfo_3yr = item.get("cfo_3yr", 0.0)
        cfo_last_year = item.get("cfo_last_year", 0.0)
        net_profit_last_year = item.get("net_profit_last_year", 0.0)

        net_block = item.get("net_block", 0.0)
        net_block_3yr_back = item.get("net_block_3yr_back", 0.0)
        net_block_prec = item.get("net_block_preceding_year", 0.0)
        cwip = item.get("cwip", 0.0)
        cwip_prec = item.get("cwip_preceding_year", 0.0)

        capex_last_year = item.get("capex_last_year", max(0.0, net_block - net_block_prec + cwip))
        # Free Cash Flow (FCF = CFO - Capex)
        fcf_last_year = item.get("fcf_last_year", cfo_last_year - capex_last_year)

        piotroski_score = item.get("piotroski_score", 0.0)
        promoter_holding = float(item.get("promoter_holding") or 0.0)
        is_prof_managed = bool(
            item.get("is_professionally_managed")
            or (
                item.get("promoter_holding") is not None
                and float(item.get("promoter_holding", 100.0)) < 5.0
                and (market_cap >= 10000.0 or item.get("institutional_holding", 0.0) >= 25.0)
            )
        )
        is_offline = os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true"
        pledged_raw = item.get("pledged_pct")
        if pledged_raw is not None:
            try:
                pledged_pct = float(pledged_raw)
            except (ValueError, TypeError):
                pledged_pct = 0.0 if is_offline else None
        else:
            pledged_pct = 0.0 if is_offline else None

        debt_raw = item.get("debt_to_equity")
        if debt_raw is not None:
            try:
                debt_to_equity = float(debt_raw)
            except (ValueError, TypeError):
                debt_to_equity = 0.0 if is_offline else None
        else:
            debt_to_equity = 0.0 if is_offline else None

        int_cov_raw = item.get("interest_coverage")
        if int_cov_raw is not None:
            try:
                interest_coverage = float(int_cov_raw)
            except (ValueError, TypeError):
                interest_coverage = 0.0 if is_offline else None
        else:
            interest_coverage = 0.0 if is_offline else None

        peg_raw = item.get("peg_ratio")
        if peg_raw is not None:
            try:
                peg_ratio = float(peg_raw)
            except (ValueError, TypeError):
                peg_ratio = 0.0 if is_offline else None
        else:
            peg_ratio = 0.0 if is_offline else None

        # 1. Engine: Growth Quality (Max: 15)
        growth_score = 0.0
        if sales_growth_3yr >= 15.0:
            growth_score += 5.0
        if sales_growth_3yr >= 25.0:
            growth_score += 2.5
        if pat_growth_3yr >= 20.0:
            growth_score += 5.0
        if pat_growth_3yr >= 30.0:
            growth_score += 2.5

        # 2. Engine: Growth Acceleration (Max: 15)
        acceleration_score = 0.0
        if sales_growth_3yr > 0 and eps_growth_3yr >= sales_growth_3yr * 1.2:
            acceleration_score += 7.5
        if pat_growth_latest >= pat_growth_3yr * 1.1:
            acceleration_score += 7.5

        # 3. Engine: Earnings Inflection (Max: 10)
        inflection_score = 0.0
        if opm_latest > opm_5yr:
            inflection_score += 5.0
        if pat_growth_latest >= 20.0:
            inflection_score += 5.0

        # 4. Engine: Profitability / ROCE / ROIC (Max: 15)
        quality_score = 0.0
        if roce_latest >= 15.0:
            quality_score += 5.0
        if roce_latest >= 25.0:
            quality_score += 2.5
        if roe_3yr >= 15.0:
            quality_score += 5.0
        if roce_3yr >= 18.0:
            quality_score += 2.5

        # 5. Engine: Cash Flow Quality (Max: 15)
        cash_score = 0.0
        if net_profit_last_year > 0 and cfo_last_year > net_profit_last_year:
            cash_score += 7.5
        if net_profit_last_year > 0 and cfo_last_year >= net_profit_last_year * 1.2:
            cash_score += 5.0
        if cfo_3yr > 0:
            cash_score += 2.5

        # 6. Engine: Balance Sheet Safety (Max: 10)
        balance_score = 0.0
        if debt_to_equity is not None:
            if debt_to_equity <= 0.75:
                balance_score += 5.0
            if debt_to_equity <= 0.3:
                balance_score += 2.5
        if interest_coverage is not None and interest_coverage >= 4.0:
            balance_score += 2.5

        # 7. Engine: Reinvestment / Capex Efficiency (Max: 10)
        capex_score = 0.0
        nb_cwip_curr = net_block + cwip
        nb_cwip_prev = net_block_prec + cwip_prec
        if nb_cwip_prev > 0 and nb_cwip_curr >= 1.2 * nb_cwip_prev:
            capex_score += 5.0
        if net_block_3yr_back > 0 and net_block >= 1.4 * net_block_3yr_back:
            capex_score += 5.0

        # 8. Engine: Ownership Alignment (Max: 3 base + Phase 178-5 superstar conviction adjustment)
        # Phase 178-5: Wires shareholding_pattern.detect_phantom_superstar_status() verdict
        # into the scoring pipeline. Previously these two modules were siloed — the
        # shareholding engine detected phantom exits but the multibagger scorer ignored them.
        ownership_score = 0.0
        if promoter_holding >= 40.0:
            ownership_score += 2.0
        if pledged_pct is not None and pledged_pct <= 2.0:
            ownership_score += 1.0

        # 9. Engine: Valuation Safety (Max: 4)
        valuation_score = 0.0
        if peg_ratio is not None:
            if 0.1 <= peg_ratio <= 1.5:
                valuation_score += 2.5
            elif 0.1 <= peg_ratio <= 2.5:
                valuation_score += 1.5
        if piotroski_score >= 7.0:
            valuation_score += 1.5

        # 10. Engine: Technical Confirmation (Max: 3)
        technical_score = 0.0
        if low_52w > 0 and current_price >= 1.4 * low_52w:
            technical_score += 1.5
        if vol_1y_avg > 0 and (volume >= 2.0 * vol_1y_avg or vol_1w_avg >= 1.5 * vol_1y_avg):
            technical_score += 1.5

        # Raw Positive Score (0-100)
        raw_score = (
            growth_score + acceleration_score + inflection_score +
            quality_score + cash_score + balance_score +
            capex_score + ownership_score + valuation_score + technical_score
        )

        # Risk Penalty Engine (Phase 2 Enhanced: FCF vs Capex Trap Differentiation)
        risk_penalties = 0.0
        risk_flags = []
        if is_prof_managed:
            pass  # Professionally managed: no promoter pledge penalty
        elif pledged_pct is not None:
            if pledged_pct > 10.0:
                risk_penalties -= 15.0
                risk_flags.append(f"High Promoter Pledge ({pledged_pct:.1f}%)")
        else:
            risk_penalties -= 15.0
            risk_flags.append("Promoter Pledge Data Missing/Unverified")
        if debt_to_equity is not None:
            if debt_to_equity > 1.5:
                risk_penalties -= 10.0
                risk_flags.append(f"High Financial Leverage (D/E {debt_to_equity:.2f})")
        else:
            risk_penalties -= 10.0
            risk_flags.append("Debt-to-Equity Data Missing/Unverified")
        if net_profit_last_year > 0 and cfo_last_year < 0.7 * net_profit_last_year:
            risk_penalties -= 10.0
            risk_flags.append("Poor CFO to PAT Cash Conversion (< 0.7x)")
        if interest_coverage is not None:
            if 0 <= interest_coverage < 2.0:
                risk_penalties -= 10.0
                risk_flags.append(f"Weak Interest Coverage ({interest_coverage:.2f}x < 2x)")
        else:
            # Phase 175: Zero-debt exemption (EBIT / 0 -> infinity; not penalized if D/E == 0.0)
            if debt_to_equity is not None and float(debt_to_equity) == 0.0:
                pass
            else:
                risk_penalties -= 10.0
                risk_flags.append("Interest Coverage Data Missing/Unverified")
        
        # Gap B: Heavy FCF Burn / Capex Trap Penalty
        de_for_burn = debt_to_equity if debt_to_equity is not None else 0.0
        if fcf_last_year < -500.0 or (fcf_last_year < 0.0 and sales_growth_3yr > 25.0 and de_for_burn > 0.8):
            risk_penalties -= 15.0
            risk_flags.append(f"Severe Free Cash Flow Burn / Capex Trap (FCF: ₹{fcf_last_year:.1f}Cr)")

        # Phase 173: Multiple-Compression Valuation Trap Penalty
        pe_val = item.get("pe_ratio") or item.get("pe") or item.get("current_pe")
        if pe_val is not None:
            try:
                pe_float = float(pe_val)
                if pe_float > 150.0:
                    risk_penalties -= 20.0
                    risk_flags.append(f"Extreme Valuation Compression Risk (P/E {pe_float:.1f} > 150x)")
                elif pe_float > 80.0:
                    risk_penalties -= 10.0
                    risk_flags.append(f"Elevated Multiple Compression Risk (P/E {pe_float:.1f} > 80x)")
            except (ValueError, TypeError):
                pass

        # Phase 194: Basant Maheshwari Sales-First & Maintenance Capex Sieve
        sec_upper = str(item.get("sector") or item.get("industry") or "").upper()
        is_bfsi_sector = any(k in sec_upper for k in ["BANK", "FINANCIAL", "NBFC", "BFSI", "INSURANCE"])
        is_turnaround_mode = str(item.get("objective", "")).upper() == "TURNAROUND" or str(item.get("strategy_type", "")).upper() == "TURNAROUND"

        if not is_bfsi_sector and not is_turnaround_mode:
            # 1. Basant Maheshwari: Sales growth is the mother of all growth
            if pat_growth_3yr >= 25.0 and sales_growth_3yr < 10.0:
                risk_penalties -= 10.0
                risk_flags.append(
                    f"Basant Maheshwari Warning: Unsustainable Margin Expansion (PAT 3Y +{pat_growth_3yr:.1f}% vs Sales 3Y only +{sales_growth_3yr:.1f}%)"
                )
            
            # 2. Asset-Heavy Maintenance Capex Sieve
            deprec = float(item.get("depreciation_last_year") or item.get("depreciation") or 0.0)
            if cfo_last_year > 0 and deprec > 0:
                maint_drag = deprec / cfo_last_year
                if maint_drag > 0.75 and sales_growth_3yr < 10.0:
                    risk_penalties -= 10.0
                    risk_flags.append(
                        f"Asset-Heavy Maintenance Sink: Depreciation consumes {maint_drag*100:.0f}% of CFO with sub-10% sales growth"
                    )

            # 3. Phase 195: Asset-Light ROCE Denominator Normalizer
            fixed_assets = float(item.get("fixed_assets") or item.get("net_block") or 0.0)
            working_cap = float(item.get("working_capital") or item.get("working_cap") or 0.0)
            rev_val = float(item.get("revenue") or item.get("sales") or item.get("ttm_revenue") or 0.0)
            roce_val = float(item.get("roce") or item.get("roce_pct") or 0.0)

            if rev_val > 0.0:
                cap_intensity = (fixed_assets + working_cap) / rev_val
                if cap_intensity < 0.20 and roce_val > 45.0 and sales_growth_3yr < 10.0:
                    risk_penalties -= 10.0
                    risk_flags.append(
                        f"Asset-Light Denominator Distortion: ROCE {roce_val:.1f}% inflated by near-zero asset base (intensity {cap_intensity:.2f}) with sluggish sales (+{sales_growth_3yr:.1f}%)"
                    )

        overall_score = max(0.0, min(100.0, raw_score + risk_penalties))

        # ── Phase 178-5: Superstar Conviction Adjustment (Shareholding Verdict Wire) ──
        # Wires shareholding_pattern.evaluate_shareholding_pattern() verdict into the
        # multibagger scoring pipeline. The two modules were previously siloed:
        # shareholding engine detected phantom exits / active clusters, but the
        # multibagger scorer ignored them. Now the verdict flows in as an optional
        # parameter and adjusts overall_score accordingly.
        _sv_label_applied: Optional[str] = None
        if shareholding_verdict:
            sv_label = shareholding_verdict.get("verdict_label", "")
            if sv_label == "PHANTOM_EXIT_DISTRIBUTION_TRAP":
                overall_score = max(0.0, overall_score - 25.0)
                risk_flags.append("PHANTOM_EXIT_DISTRIBUTION_TRAP: -25 pts applied (superstar exit detected)")
                _sv_label_applied = sv_label
            elif sv_label == "PARTIAL_SUPERSTAR_DEPARTURE":
                overall_score = max(0.0, overall_score - 10.0)
                risk_flags.append("PARTIAL_SUPERSTAR_DEPARTURE: -10 pts applied (partial superstar exit)")
                _sv_label_applied = sv_label
            elif sv_label == "HIGH_CONVICTION_ACTIVE_CLUSTER":
                overall_score = min(100.0, overall_score + 5.0)
                risk_flags.append("HIGH_CONVICTION_ACTIVE_CLUSTER: +5 pts applied (active superstar cluster)")
                _sv_label_applied = sv_label

        # ── Phase 139: CAQI Hard Gate (Cash Accrual Quality Index) ───────────

        # CAQI = CFO_TTM / PAT_TTM. Tier-1 Multibagger 5x status requires CAQI ≥ 0.80.
        # Uses cfo_last_year / net_profit_last_year as TTM proxy (both from annual filing).
        # Applies only when PAT > 0; otherwise DATA_UNAVAILABLE (not a disqualifier by itself).
        _caqi_val: Optional[float] = None
        _caqi_gate: str = "DATA_UNAVAILABLE"
        if net_profit_last_year > 0:
            _caqi_val = round(cfo_last_year / net_profit_last_year, 3)
            if _caqi_val >= 0.80:
                _caqi_gate = "PASS"
            else:
                _caqi_gate = "FAIL"
                risk_flags.append(
                    f"CAQI Gate FAIL: Cash Accrual Quality ({_caqi_val:.2f}x) < 0.80 threshold "
                    f"(CFO ₹{cfo_last_year:.1f}Cr / PAT ₹{net_profit_last_year:.1f}Cr) — "
                    f"Earnings not fully backed by operating cash; disqualifies Tier-1 5x status"
                )

        # ── Phase 139: DEME-HR — Dual-Engine Multiple Expansion Ceiling Ratio ─
        # DEME-HR = Sector Benchmark P/E Ceiling / Current Trailing P/E.
        # If DEME-HR ≤ 1.0 → stock is at or above sector P/E ceiling → "VALUATION_CONSTRAINED".
        # Prevents conviction on great businesses trapped at bubble multiples (e.g. P/E 264x vs sector 45x).
        _SECTOR_PE_CEILING: Dict[str, float] = {
            "DEFENSE":          90.0,
            "HEAVY_ENGINEERING": 45.0,
            "ENGINEERING":       45.0,
            "CAPITAL_GOODS":     55.0,
            "RENEWABLE":         60.0,
            "POWER":             35.0,
            "TRANSFORMERS":      55.0,
            "IT":                35.0,
            "SOFTWARE":          35.0,
            "BANKING":           20.0,
            "NBFC":              25.0,
            "PHARMA":            30.0,
            "CHEMICALS":         35.0,
            "FMCG":              55.0,
            "CONSUMER":          50.0,
            "METALS":            18.0,
            "CEMENT":            25.0,
            "SHIPPING":          20.0,
            "REAL_ESTATE":       30.0,
            "AUTO":              30.0,
            "AUTO_ANCILLARY":    35.0,
            "TEXTILES":          25.0,
            "AGRI":              30.0,
            "DIVERSIFIED":       40.0,
        }
        _sector_key = str(item.get("sector", "DIVERSIFIED")).upper().replace(" ", "_")
        _pe_ceiling = _SECTOR_PE_CEILING.get(_sector_key, 40.0)  # conservative default
        _deme_hr: Optional[float] = None
        _deme_hr_verdict: str = "DATA_UNAVAILABLE"
        if item.get("pe_ratio") is not None:
            try:
                _trailing_pe = float(item.get("pe_ratio"))
            except (TypeError, ValueError):
                _trailing_pe = None
        elif peg_ratio is not None and peg_ratio > 0:
            # Trailing P/E = PEG * EPS growth (3yr CAGR approximation) fallback proxy
            _trailing_pe = peg_ratio * max(sales_growth_3yr, 1.0)
        else:
            _trailing_pe = None

        if _trailing_pe is not None and _trailing_pe > 0:
            _deme_hr = round(_pe_ceiling / _trailing_pe, 3)
            if _deme_hr <= 1.0:
                _deme_hr_verdict = "VALUATION_CONSTRAINED"
                risk_flags.append(
                    f"DEME-HR = {_deme_hr:.2f} ≤ 1.0 → Trailing P/E ({_trailing_pe:.1f}x) at or above "
                    f"sector ceiling ({_pe_ceiling:.0f}x for {_sector_key}). "
                    f"Confidence downgraded to VALUATION_CONSTRAINED."
                )
            elif _deme_hr <= 1.3:
                _deme_hr_verdict = "FAIR_VALUE"
            elif _deme_hr > 2.0:
                _deme_hr_verdict = "UNDERVALUED"
            else:
                _deme_hr_verdict = "FAIR_VALUE"

        # Data Completeness Tracking (§Institutional Epistemic Separation)

        observed_fields = [
            item.get("market_cap") is not None,
            item.get("current_price") is not None,
            item.get("sales_growth_3yr") is not None,
            item.get("pat_growth_3yr") is not None,
            item.get("roce_latest") is not None,
            item.get("roe_latest") is not None,
            item.get("cfo_last_year") is not None,
            item.get("net_block") is not None,
            item.get("promoter_holding") is not None
        ]
        data_completeness_pct = round(sum(100.0 / len(observed_fields) for obs in observed_fields if obs), 1)

        # Confidence Score (0-100)
        data_points = [
            market_cap > 0, current_price > 0, sales_growth_3yr > 0,
            pat_growth_3yr > 0, roce_latest > 0, roe_latest > 0,
            cfo_last_year != 0, net_block > 0, promoter_holding > 0
        ]
        confidence_score = round(sum(100.0 / len(data_points) for dp in data_points if dp), 1)

        # 8 Stock Archetype Classifier
        archetype = "Watchlist Candidate"
        if risk_penalties <= -15.0 or (roce_latest < 10 and sales_growth_3yr < 5 and debt_to_equity is not None and debt_to_equity > 1.2):
            archetype = "Value Trap"
        elif overall_score >= 80.0 and acceleration_score >= 10.0 and capex_score >= 5.0 and market_cap <= 50000:
            archetype = "Early Multibagger"
        elif overall_score >= 75.0 and quality_score >= 12.0 and cash_score >= 10.0:
            archetype = "Emerging Compounder"
        elif inflection_score >= 8.0 and acceleration_score >= 7.5:
            archetype = "Earnings Inflection"
        elif capex_score >= 8.0 and growth_score >= 7.5:
            archetype = "Capex Expansion"
        elif sales_growth_3yr < 10.0 and pat_growth_latest >= 25.0 and opm_latest > opm_5yr:
            archetype = "Turnaround"
        elif valuation_score >= 3.0 and peg_ratio is not None and peg_ratio <= 1.2:
            archetype = "Value Re-rating"
        elif technical_score >= 3.0:
            archetype = "Momentum Leader"

        # Causal Chain Tracking
        causal_chain = []
        if capex_score >= 5.0:
            causal_chain.append("1. Capacity Expansion (Net Block/CWIP Growth)")
        if sales_growth_3yr >= 15.0:
            causal_chain.append("2. Revenue Growth Confirmation")
        if opm_latest > opm_5yr:
            causal_chain.append("3. Operating Leverage & Margin Expansion")
        if pat_growth_3yr >= 20.0:
            causal_chain.append("4. Earnings Acceleration (PAT/EPS Growth)")
        if cfo_last_year > net_profit_last_year:
            causal_chain.append("5. Cash Conversion Confirmation (CFO > PAT)")
        if roce_latest >= 18.0:
            causal_chain.append("6. Capital Efficiency (ROCE > 18%)")
        if technical_score >= 1.5:
            causal_chain.append("7. Technical & Volume Trend Confirmation")

        # Top 5 Positive Drivers & Key Risks
        positive_drivers = []
        if acceleration_score >= 7.5:
            positive_drivers.append(f"EPS Growth ({eps_growth_3yr:.1f}%) outpacing Sales Growth ({sales_growth_3yr:.1f}%)")
        if cash_score >= 7.5:
            positive_drivers.append(f"Strong CFO (₹{cfo_last_year:.1f}Cr) exceeding Net Profit (₹{net_profit_last_year:.1f}Cr)")
        if quality_score >= 10.0:
            positive_drivers.append(f"High Capital Return Efficiency (ROCE: {roce_latest:.1f}%, ROE: {roe_latest:.1f}%)")
        if capex_score >= 5.0:
            positive_drivers.append("Active Capacity Reinvestment (Net Block / CWIP expansion)")
        if balance_score >= 7.5:
            d_str = f"{debt_to_equity:.2f}" if debt_to_equity is not None else "N/A"
            ic_str = f"{interest_coverage:.1f}x" if interest_coverage is not None else "N/A"
            positive_drivers.append(f"Prudent Balance Sheet (Debt/Equity: {d_str}, Interest Coverage: {ic_str})")
        if not positive_drivers:
            positive_drivers.append("Stable basic baseline metrics")

        invalidation_criteria = [
            "Sales Growth 3Y falls below 10%",
            "OPM falls below 5-Year Median",
            "CFO drops below PAT for 2 consecutive periods",
            "Debt-to-Equity accelerates above 1.2x",
            "Price drops > 25% from 52-Week High on high volume",
            "Weekly close finishes below 30-WMA for 2 consecutive weeks (Mandatory 50% de-risking exit)",
            "Quarterly revenue growth falls below 20% YoY or EBITDA margins contract for 2 consecutive quarters"
        ]

        # Phase 1 & 4 Enhancements: Hard Risk Gate, Early-Stage Inflection, Discovery Status, Thesis Maturity
        hard_gate_res = cls.evaluate_hard_risk_gate(item)
        inflection_res = cls.evaluate_early_stage_inflection(item)
        discovery_res = cls.get_discovery_status(item)

        if not hard_gate_res["passed"]:
            overall_score = 0.0
            archetype = "Disqualified (Hard Risk Gate)"
            risk_flags.extend(hard_gate_res["disqualifications"])

        evidence_quality = item.get("evidence_quality", {
            "inflection": "MEDIUM",
            "runway": "MEDIUM",
            "management": "MEDIUM",
            "scalability": "MEDIUM",
            "cash_quality": "HIGH" if cash_score >= 10.0 else "MEDIUM",
            "valuation": "HIGH" if (peg_ratio is not None and peg_ratio > 0) else "MEDIUM",
            "market": "MEDIUM"
        })

        thesis_maturity = item.get("thesis_maturity", {
            "status": "Hypothesis",
            "confirmed_quarters": item.get("confirmed_quarters", 0),
            "thesis_age_days": item.get("thesis_age_days", 0)
        })

        # Wire MultibaggerStateMachine (Lifecycle & Kill-Trigger Governance)
        from app.services.research.finder_state_machines import MultibaggerStateMachine

        is_offline = os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true"

        # Context-Aware 3-Tier Pledge Matrix (DEF-001 & Pillar 1 Alignment)
        if is_prof_managed:
            pledge_val: Optional[float] = 0.0  # Professionally managed: pledge check evaluates cleanly
        elif pledged_pct is not None:
            pledge_val = float(pledged_pct)
        elif is_offline:
            pledge_val = 0.0
        else:
            pledge_val = None  # Keep unobserved distinct from synthetic 50% (state machine still fails closed)
            risk_flags.append("Promoter Pledge Data Missing/Unverified in Production")

        # Multi-period ROCE persistence tracking
        if roce_latest >= 20.0 and roce_3yr >= 20.0:
            consec_roce_q = 6
        elif roce_latest >= 20.0:
            consec_roce_q = 2
        elif roce_latest >= 15.0:
            consec_roce_q = 1
        else:
            consec_roce_q = 0

        # Valuation Z-score relative to fair value PEG benchmark (1.0)
        val_z = round((peg_ratio - 1.0) / 0.5, 2) if (peg_ratio is not None and peg_ratio > 0) else 0.0

        # Real EBITDA derivation (DEF-005 & DEF-C): Track proxy flags honestly
        cfo_is_proxy = False
        fund_data = None
        if not is_offline and (operating_profit <= 0.0 or cfo_last_year == 0.0):
            fund_data = ScreenerCloudConnector.get_company_fundamentals(symbol)
            if fund_data and cfo_last_year == 0.0:
                if fund_data.get("cfo_last_year"):
                    cfo_last_year = float(fund_data["cfo_last_year"])
                elif fund_data.get("cfo_3yr"):
                    cfo_last_year = round(float(fund_data["cfo_3yr"]) / 3.0, 2)
                    cfo_is_proxy = True

        # Align CFO vs operating_profit units if one came from raw INR and the other from Crores
        if cfo_last_year > 5_000_000.0 and 0 < operating_profit < 500_000.0:
            cfo_last_year = cfo_last_year / 10_000_000.0
        elif 0 < abs(cfo_last_year) < 500_000.0 and operating_profit > 5_000_000.0:
            operating_profit = operating_profit / 10_000_000.0

        if operating_profit > 0.0:
            cfo_ebitda_val = round(cfo_last_year / operating_profit, 2)
        elif not is_offline:
            if fund_data is None:
                fund_data = ScreenerCloudConnector.get_company_fundamentals(symbol)
            op_prof_db = float(fund_data.get("operating_profit") or 0.0) if fund_data else 0.0
            if op_prof_db > 0.0:
                cfo_ebitda_val = round(cfo_last_year / op_prof_db, 2)
            elif net_profit_last_year > 0:
                cfo_ebitda_val = round(cfo_last_year / (net_profit_last_year * 1.2), 2)
                cfo_is_proxy = True
            else:
                cfo_ebitda_val = 0.0
        else:
            cfo_ebitda_val = round(cfo_last_year / max(net_profit_last_year * 1.2, 1e-4), 2)
            cfo_is_proxy = True

        inc_roic_input = item.get("incremental_roic")
        if inc_roic_input is not None:
            inc_roic_val = float(inc_roic_input)
            inc_roic_estimated = False
        else:
            delta_nopat = item.get("delta_nopat")
            delta_ic = item.get("delta_invested_capital") or item.get("delta_ic")
            if delta_nopat is not None and delta_ic is not None and float(delta_ic) > 0:
                inc_roic_val = round((float(delta_nopat) / float(delta_ic)) * 100.0, 1)
                inc_roic_estimated = False
            else:
                inc_roic_val = float(roce_latest) if (is_offline or roce_latest is not None) else 0.0
                inc_roic_estimated = True

        evidence_quality["cfo_ebitda_is_proxy"] = cfo_is_proxy
        evidence_quality["incremental_roic_estimated"] = inc_roic_estimated

        mb_sm = MultibaggerStateMachine.evaluate(
            symbol=symbol,
            pat_growth_ttm=pat_growth_latest,
            pat_growth_prev=pat_growth_3yr,
            incremental_roic=inc_roic_val,
            wacc=12.0,
            cfo_to_ebitda=cfo_ebitda_val,
            promoter_pledge_pct=pledge_val,
            is_breakout_cleared=technical_score >= 3.0,
            consecutive_high_roce_quarters=consec_roce_q,
            valuation_z_score=val_z,
        )

        if mb_sm["state"] == "INVALIDATED":
            risk_flags.extend(mb_sm["kill_triggers_fired"])

        # Phase 45: Multibagger State-Transition Classification & 5x/10x Economic Feasibility
        lifecycle_stage = cls.classify_multibagger_lifecycle_stage(item)
        economic_feasibility = cls.evaluate_multibagger_economic_feasibility(item)
        if economic_feasibility.get("is_haircut_applied", False):
            overall_score = max(0.0, overall_score - economic_feasibility.get("haircut_points", 0.0))
            risk_flags.extend(economic_feasibility.get("risk_flags", []))

        # Phase 76: Quarterly Invalidation Milestone Tracker
        invalidation_milestones = cls.evaluate_quarterly_invalidation_milestones(item)
        if invalidation_milestones.get("thesis_health") == "THESIS_DEGRADATION_ALERT":
            risk_flags.extend(invalidation_milestones.get("breached_milestones", []))

        # Phase 80: 5x Operational Inflection Catalysts ("Anatomy of a True 5x Move")
        operational_5x_catalysts = cls.evaluate_5x_operational_catalysts(item)
        if operational_5x_catalysts.get("has_5x_catalyst"):
            positive_drivers.extend(operational_5x_catalysts.get("active_catalyst_notes", []))

        # Phase 114: Capacity Feasibility Ratio (CFR) Check
        capacity_feasibility = cls.evaluate_capacity_feasibility_ratio(item)
        if capacity_feasibility.get("is_capacity_stressed", False):
            overall_score = max(0.0, overall_score - capacity_feasibility.get("haircut_points", 0.0))
            if capacity_feasibility.get("stress_flag"):
                risk_flags.append(capacity_feasibility["stress_flag"])

        # Phase 35-38: Launchpad Discovery Engines (C1, C2, C3, I1, I2)
        # These are additive analytical outputs — no score modification to existing engines.
        # Launchpad readiness is an independent signal, not a substitute for the main scoring pipeline.
        # Sub-engine results injected into item cache to avoid redundant re-computation inside
        # evaluate_launchpad_readiness_score() (which otherwise would re-call all three sub-engines).
        revenue_quality = cls.evaluate_revenue_quality_composition(item)
        regulatory_lag = cls.compute_regulatory_discovery_lag_score(item)
        jaw_effect = cls.evaluate_jaw_effect_predictor(item)
        # Inject pre-computed results into a temporary cache dict (not mutating original item)
        _item_with_cache = dict(item)
        _item_with_cache["_cached_lifecycle"] = lifecycle_stage
        _item_with_cache["_cached_jaw"] = jaw_effect
        _item_with_cache["_cached_rev_quality"] = revenue_quality
        launchpad_readiness = cls.evaluate_launchpad_readiness_score(_item_with_cache)


        # Launchpad bonus: LAUNCHPAD_CANDIDATE with HIGH_CONVICTION gets a positive driver note
        if (
            lifecycle_stage.get("is_launchpad_candidate", False)
            and launchpad_readiness.get("conviction_tier") == "HIGH_CONVICTION_LAUNCHPAD"
        ):
            positive_drivers.append(
                f"LAUNCHPAD_CANDIDATE (Sub-Rs.500Cr pre-discovery zone) | "
                f"Readiness: {launchpad_readiness['launchpad_readiness_score']:.0f}/100 | "
                f"{launchpad_readiness['conviction_tier_note']}"
            )

        return {
            "symbol": symbol,
            "company_name": name,
            "overall_score": round(overall_score, 1),
            "confidence_score": confidence_score,
            "data_completeness_pct": data_completeness_pct,
            "archetype": archetype,
            "lifecycle_state_machine": mb_sm,
            "lifecycle_stage": lifecycle_stage,
            "economic_feasibility": economic_feasibility,
            "capacity_feasibility": capacity_feasibility,
            "invalidation_milestones": invalidation_milestones,
            "operational_5x_catalysts": operational_5x_catalysts,
            "is_investable": mb_sm["is_investable"] and economic_feasibility["is_feasible"] and not capacity_feasibility["is_capacity_stressed"],
            "hard_risk_gate": hard_gate_res,
            "early_stage_inflection": inflection_res,
            "discovery_status": discovery_res,
            "evidence_quality": evidence_quality,
            "thesis_maturity": thesis_maturity,
            "revenue_quality_composition": revenue_quality,
            "regulatory_discovery_lag": regulatory_lag,
            "jaw_effect_predictor": jaw_effect,
            "launchpad_readiness": launchpad_readiness,
            "caqi": _caqi_val,
            "caqi_gate": _caqi_gate,
            "deme_hr": _deme_hr,
            "deme_hr_verdict": _deme_hr_verdict,
            "engine_breakdown": {
                "growth_quality": round(growth_score, 1),
                "growth_acceleration": round(acceleration_score, 1),
                "earnings_inflection": round(inflection_score, 1),
                "profitability_roce": round(quality_score, 1),
                "cash_flow_quality": round(cash_score, 1),
                "balance_sheet_safety": round(balance_score, 1),
                "reinvestment_capex": round(capex_score, 1),
                "ownership_alignment": round(ownership_score, 1),
                "valuation_safety": round(valuation_score, 1),
                "technical_confirmation": round(technical_score, 1),
                "risk_penalties": round(risk_penalties, 1)
            },
            "causal_chain_steps": causal_chain,
            "positive_drivers": positive_drivers[:5],
            "risk_flags": risk_flags,
            "invalidation_criteria": invalidation_criteria,
            "shareholding_verdict_applied": _sv_label_applied,  # Phase 178-5: audit trail
            "panic_vs_derate": cls.classify_panic_vs_derate(item),  # Phase 179
        }



    @classmethod
    def classify_panic_vs_derate(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        """Phase 179: Delegate to standalone panic_vs_derate module.

        Classifies a price drop as panic dislocation or structural de-rating.
        Returns verdict: PANIC_DISLOCATION_OPPORTUNITY | STRUCTURAL_DE_RATING_AVOID | AMBIGUOUS_AWAIT_NEXT_QUARTER.
        Always includes methodology_note (heuristic disclosure).
        """
        from app.services.research.panic_vs_derate import classify_panic_vs_derate
        return classify_panic_vs_derate(item)

    @classmethod
    def evaluate_hard_risk_gate(cls, item: Dict[str, Any]) -> Dict[str, Any]:

        """Hard Risk Gate: disqualifies high-risk candidates before scoring."""
        is_offline = os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true"
        pledged_raw = item.get("pledged_pct")
        if pledged_raw is not None:
            try:
                pledged_pct = float(pledged_raw)
            except (ValueError, TypeError):
                pledged_pct = 0.0 if is_offline else None
        else:
            pledged_pct = 0.0 if is_offline else None

        auditor_resigned = item.get("auditor_resignation", False)
        related_party_red_flag = item.get("related_party_flag", False)
        debt_raw = item.get("debt_to_equity")
        if debt_raw is not None:
            try:
                debt_to_equity = float(debt_raw)
            except (ValueError, TypeError):
                debt_to_equity = 0.0 if is_offline else None
        else:
            debt_to_equity = 0.0 if is_offline else None

        is_prof_managed = bool(item.get("promoter_holding") is not None and float(item.get("promoter_holding", 100.0)) < 5.0)
        disqualifications = []
        if is_prof_managed:
            pass  # Professionally managed: zero promoter pledge is standard
        elif pledged_pct is None:
            disqualifications.append("Promoter Pledge Data Missing/Unverified (Fail-Closed Risk Gate)")
        elif pledged_pct > PLEDGE_DISQUALIFY_MIN:
            disqualifications.append(f"Excessive Promoter Pledge ({pledged_pct:.1f}% > {int(PLEDGE_DISQUALIFY_MIN)}%)")
        if auditor_resigned:
            disqualifications.append("Auditor Resignation Flagged")
        if related_party_red_flag:
            disqualifications.append("Severe Related-Party Transaction Red Flag")
        if debt_to_equity is not None and debt_to_equity > 3.0:
            disqualifications.append(f"Extreme Debt-to-Equity ({debt_to_equity:.2f} > 3.0x)")

        return {
            "passed": len(disqualifications) == 0,
            "disqualifications": disqualifications
        }

    @classmethod
    def classify_multibagger_lifecycle_stage(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        """Classifies the structural lifecycle stage (M0 to M4) of a multibagger candidate.

        Lifecycle stages:
          M0_UNVERIFIED       — Extreme microcap (< Rs.50 Cr) or data completeness < 60%
          LAUNCHPAD_CANDIDATE — Sub-Rs.500 Cr undiscovered stock passing 5-gate quality screen
                                (Phase 35: all 14 historical 10x-50x multibaggers were in this zone)
          M1_BASE_STABILIZING — Cash bleed arrested, margins stabilizing
          M2_OPERATING_INFLECTION — CWIP commissioning or OPM expansion
          M3_INSTITUTIONAL_SCALING — High incremental ROIC or institutional accumulation
          M4_MATURE_COMPOUNDER — Large cap with established moat
        """
        market_cap = float(item.get("market_cap") or 0.0)
        net_block = float(item.get("net_block") or 0.0)
        cwip = float(item.get("cwip") or 0.0)
        opm_latest = float(item.get("opm_latest") or 0.0)
        opm_5yr = float(item.get("opm_5yr") or 0.0)
        cfo_last_year = float(item.get("cfo_last_year") or 0.0)
        net_profit_last_year = float(item.get("net_profit_last_year") or 0.0)
        inst_holding = float(item.get("fii_dii_holding", item.get("institutional_holding", 0.0)) or 0.0)
        inc_roic = float(item.get("incremental_roic", item.get("roce_latest", 0.0)) or 0.0)
        sales_growth = float(item.get("sales_growth_latest", item.get("sales_growth_3yr", 0.0)) or 0.0)
        data_completeness = float(item.get("data_completeness_pct", 100.0) or 100.0)
        # Phase 35 (C3): Additional fields for LAUNCHPAD_CANDIDATE gate
        piotroski_score = float(item.get("piotroski_score") or 0.0)
        promoter_holding = float(item.get("promoter_holding") or 0.0)
        pledged_pct = float(item.get("pledged_pct") or 0.0)
        unexecuted_ob = float(
            item.get("unexecuted_order_book") or item.get("order_book") or
            item.get("order_book_cr") or item.get("order_wins_value_cr") or 0.0
        )
        ob_to_mcap = round(unexecuted_ob / max(market_cap, 1.0), 2) if market_cap > 0 else 0.0

        cwip_ratio = (cwip / net_block) if net_block > 0 else 0.0

        # Hard floor: extreme microcap < Rs.50 Cr — insufficient data reliability
        if market_cap > 0 and market_cap < 50.0:
            stage = "M0_UNVERIFIED"
            description = "Extreme microcap (< Rs.50 Cr): insufficient data reliability for institutional analysis"
        elif data_completeness < 60.0:
            stage = "M0_UNVERIFIED"
            description = "Incomplete financial history: data completeness below 60% threshold"
        elif market_cap >= 10000.0 and sales_growth >= 12.0 and inc_roic >= 18.0:
            stage = "M4_MATURE_COMPOUNDER"
            description = "Market cap > Rs.10,000 Cr with established moat and steady compounding runway"
        elif inc_roic >= 22.0 or (5.0 <= inst_holding <= 25.0 and sales_growth >= 20.0):
            stage = "M3_INSTITUTIONAL_SCALING"
            description = "Institutional accumulation phase with high incremental capital productivity (ROIC >= 22%)"
        elif cwip_ratio >= 0.25 or (opm_latest >= (opm_5yr + 2.0) and sales_growth >= 15.0):
            stage = "M2_OPERATING_INFLECTION"
            description = "Operating inflection: capex commissioning (CWIP/Block >= 25%) or operating margin expansion"
        elif (
            50.0 <= market_cap < 500.0
            and piotroski_score >= 7.0
            and promoter_holding >= 50.0
            and pledged_pct <= 5.0
            and ob_to_mcap >= 1.5
            and (cfo_last_year > 0 or opm_latest >= opm_5yr)
        ):
            # LAUNCHPAD_CANDIDATE: Sub-Rs.500 Cr pre-discovery zone with 5-gate quality screen.
            # Gate rationale (each gate traceable to 14-stock DNA evidence — Phase 35 C3):
            #   1. Piotroski >= 7   : Fundamental quality integrity (all 14 had Piotroski 7-9 at entry)
            #   2. Promoter >= 50%  : Skin-in-the-game / low free float (all 14 had >= 50% promoter)
            #   3. Pledge <= 5%     : Zero stress — no forced selling risk (all 14 near-zero pledge)
            #   4. OB/MCap >= 1.5x  : Asymmetric order book vs market cap (all 14 had 2x-8x OB:MCap)
            #   5. CFO > 0 or OPM stable: Cash bleed arrested (prevents pre-revenue shell inclusion)
            stage = "LAUNCHPAD_CANDIDATE"
            description = (
                f"Sub-Rs.500 Cr pre-discovery launchpad: MCap Rs.{market_cap:.0f} Cr | "
                f"Piotroski {piotroski_score:.0f}/9 | Promoter {promoter_holding:.1f}% | "
                f"Pledge {pledged_pct:.1f}% | OB/MCap {ob_to_mcap:.1f}x"
            )
        elif cfo_last_year > 0 or (opm_latest >= opm_5yr and net_profit_last_year > 0):
            stage = "M1_BASE_STABILIZING"
            description = "Base stabilizing: cash bleed arrested and margins stabilizing"
        else:
            stage = "M0_UNVERIFIED"
            description = "Unverified baseline or early pre-turnaround phase"

        return {
            "stage": stage,
            "stage_code": stage.split("_")[0],
            "description": description,
            "cwip_to_block_ratio": round(cwip_ratio, 3),
            "institutional_holding_pct": round(inst_holding, 2),
            "incremental_roic_pct": round(inc_roic, 2),
            "ob_to_mcap_ratio": ob_to_mcap,
            "is_launchpad_candidate": stage == "LAUNCHPAD_CANDIDATE"
        }

    @classmethod
    def evaluate_multibagger_economic_feasibility(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        """Calculates 7-year 5x/10x return CAGR hurdles and required earnings growth feasibility."""
        current_price = float(item.get("current_price") or 0.0)
        eps_latest = float(item.get("eps_latest") or 0.0)
        peg_ratio = item.get("peg_ratio")
        eps_growth = float(item.get("eps_growth_3yr", item.get("pat_growth_3yr", 0.0)) or 0.0)

        # Starting P/E derivation
        pe_0 = None
        for key in ("pe_ratio", "pe", "trailing_pe", "price_to_earnings"):
            val = item.get(key)
            if val is not None:
                try:
                    p = float(val)
                    if p > 0:
                        pe_0 = p
                        break
                except (ValueError, TypeError):
                    pass

        if pe_0 is None and current_price > 0 and eps_latest > 0:
            pe_0 = round(current_price / eps_latest, 2)
        elif pe_0 is None and peg_ratio is not None and eps_growth > 0:
            try:
                pe_0 = round(float(peg_ratio) * eps_growth, 2)
            except (ValueError, TypeError):
                pe_0 = None

        if pe_0 is None or pe_0 <= 0:
            pe_0 = 22.0  # Conservative institutional default benchmark

        pe_terminal = 20.0  # Conservative terminal exit multiple

        # Mathematical 7-Year Price CAGRs
        # 5x in 7 years: (5)^(1/7) - 1 = 25.85%
        # 10x in 7 years: (10)^(1/7) - 1 = 38.92%
        cagr_5x_price = round(((5.0 ** (1.0 / 7.0)) - 1.0) * 100.0, 2)
        cagr_10x_price = round(((10.0 ** (1.0 / 7.0)) - 1.0) * 100.0, 2)

        # Implied Earnings Multiple: Target_Multiple * (PE_0 / PE_terminal)
        earnings_mult_5x = round(5.0 * (pe_0 / pe_terminal), 2)
        earnings_cagr_5x = round(((max(0.01, earnings_mult_5x) ** (1.0 / 7.0)) - 1.0) * 100.0, 2)

        earnings_mult_10x = round(10.0 * (pe_0 / pe_terminal), 2)
        earnings_cagr_10x = round(((max(0.01, earnings_mult_10x) ** (1.0 / 7.0)) - 1.0) * 100.0, 2)

        is_haircut_applied = False
        haircut_points = 0.0
        risk_flags = []

        if earnings_cagr_5x > 45.0 or pe_0 > 75.0:
            hurdle_status = "EXTREME_HURDLE"
            is_feasible = False
            is_haircut_applied = True
            haircut_points = 10.0
            risk_flags.append(
                f"Economic Feasibility Breach: Required 5x Earnings CAGR of {earnings_cagr_5x:.1f}% "
                f"exceeds institutional ceiling (45.0%) due to inflated entry P/E ({pe_0:.1f}x)"
            )
        elif earnings_cagr_5x > 32.0:
            hurdle_status = "AMBITIOUS_HURDLE"
            is_feasible = True
        else:
            hurdle_status = "REALISTIC_HURDLE"
            is_feasible = True

        # Sector TAM Ceiling Check
        current_rev = float(item.get("revenue_cr", item.get("sales_last_year", item.get("revenue", 0.0))) or 0.0)
        sector_tam = float(item.get("sector_tam_cr", item.get("sector_tam", 25000.0)) or 25000.0)
        export_transition = bool(item.get("export_transition", False))

        implied_7y_revenue = current_rev * ((1.0 + (earnings_cagr_5x / 100.0)) ** 7.0) if current_rev > 0 else 0.0
        implied_market_share_pct = round((implied_7y_revenue / sector_tam) * 100.0, 2) if sector_tam > 0 else 0.0

        tam_ceiling_breach = False
        if current_rev > 0 and implied_market_share_pct > 35.0 and not export_transition:
            tam_ceiling_breach = True
            is_feasible = False
            is_haircut_applied = True
            haircut_points += 10.0
            hurdle_status = "SECTOR_TAM_CEILING_BREACH"
            risk_flags.append(
                f"Sector TAM Ceiling Breach: Implied 7Y Revenue (₹{implied_7y_revenue:,.1f}Cr) requires "
                f"{implied_market_share_pct:.1f}% of domestic TAM (₹{sector_tam:,.1f}Cr) without export transition"
            )

        return {
            "entry_pe": round(pe_0, 2),
            "assumed_terminal_pe": pe_terminal,
            "target_horizon_years": 7,
            "cagr_5x_price_pct": cagr_5x_price,
            "cagr_10x_price_pct": cagr_10x_price,
            "earnings_growth_required_5x_mult": earnings_mult_5x,
            "earnings_cagr_required_5x_pct": earnings_cagr_5x,
            "earnings_growth_required_10x_mult": earnings_mult_10x,
            "earnings_cagr_required_10x_pct": earnings_cagr_10x,
            "implied_7y_revenue_cr": round(implied_7y_revenue, 2),
            "sector_tam_cr": round(sector_tam, 2),
            "implied_market_share_pct": round(implied_market_share_pct, 2),
            "tam_ceiling_breach": tam_ceiling_breach,
            "hurdle_status": hurdle_status,
            "is_feasible": is_feasible,
            "is_haircut_applied": is_haircut_applied,
            "haircut_points": haircut_points,
            "risk_flags": risk_flags
        }

    @classmethod
    def evaluate_early_stage_inflection(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        """Early-Stage Detector: Classifies company inflection state."""
        categories_triggered = []
        
        if item.get("op_growth", 0.0) >= 20.0 or item.get("sales_growth_latest", 0.0) >= 20.0:
            categories_triggered.append("Business Inflection")
            
        net_block = item.get("net_block", 0.0)
        net_block_prec = item.get("net_block_preceding_year", 0.0)
        cwip = item.get("cwip", 0.0)
        if cwip > 0 or (net_block_prec > 0 and net_block >= 1.2 * net_block_prec):
            categories_triggered.append("Capacity Inflection")

        if item.get("opm_latest", 0.0) > item.get("opm_5yr", 0.0) or item.get("pat_growth_latest", 0.0) >= 25.0:
            categories_triggered.append("Financial Inflection")

        if item.get("export_transition", False) or item.get("pli_beneficiary", False):
            categories_triggered.append("Strategic Inflection")

        vol_1w = item.get("vol_1w_avg", 0.0)
        vol_1y = item.get("vol_1y_avg", 1.0)
        if vol_1y > 0 and vol_1w >= 1.5 * vol_1y:
            categories_triggered.append("Market Inflection")

        count = len(categories_triggered)
        if count >= 4:
            status = "CONFIRMED INFLECTION"
        elif count >= 2:
            status = "EARLY INFLECTION"
        elif count == 1:
            status = "WATCHING"
        else:
            status = "NO INFLECTION"

        return {
            "status": status,
            "inflection_categories": categories_triggered
        }

    @classmethod
    def get_discovery_status(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        """Discovery Status: Institutional attention level (0=Heavy, 1=Moderate, 2=Light, 3=Undiscovered)."""
        raw_holding = item.get("fii_dii_holding")
        if raw_holding is None:
            raw_holding = item.get("institutional_holding")
        
        is_observed = raw_holding is not None
        inst_holding = float(raw_holding) if is_observed else 0.0
        analyst_coverage = int(item.get("analyst_coverage_count") or 5)

        if not is_observed:
            level = 1
            label = "Unobserved Holding"
            context_note = f"Institutional holding unobserved (penalized for missing data, Analysts: {analyst_coverage})"
        elif inst_holding < 2.0 and analyst_coverage <= 1:
            level = 3
            label = "Undiscovered"
            context_note = f"{label} (FII/DII: {inst_holding:.1f}%, Analysts: {analyst_coverage})"
        elif inst_holding < 10.0 and analyst_coverage <= 3:
            level = 2
            label = "Lightly Covered"
            context_note = f"{label} (FII/DII: {inst_holding:.1f}%, Analysts: {analyst_coverage})"
        elif inst_holding < 25.0:
            level = 1
            label = "Moderately Covered"
            context_note = f"{label} (FII/DII: {inst_holding:.1f}%, Analysts: {analyst_coverage})"
        else:
            level = 0
            label = "Heavily Covered"
            context_note = f"{label} (FII/DII: {inst_holding:.1f}%, Analysts: {analyst_coverage})"

        return {
            "discovery_level": level,
            "discovery_label": label,
            "is_institutional_holding_observed": is_observed,
            "institutional_holding_pct": inst_holding if is_observed else 0.0,
            "context_note": context_note
        }

    @classmethod
    def evaluate_quarterly_invalidation_milestones(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        """Quarterly Invalidation Milestone Tracker (§CRO Operational Compounding Auditing).
        
        Tracks 4 core empirical operating invariants required for institutional multibagger compounding:
          1. Revenue Growth >= 20.0% YoY (TTM or 3Y CAGR)
          2. Incremental ROIC >= 22.0% (Reinvestment Capital Efficiency)
          3. Operating Margin Stability (OPM latest >= OPM 5Y - 2.0%, within +/- 150-200 bps)
          4. Governance & Balance Sheet Hygiene (Clean Audit & Promoter Pledge < 5.0%)
        """
        milestones = {}
        breaches = []

        # 1. Topline Revenue Expansion Milestone (>= 20% YoY)
        sales_growth_latest = item.get("sales_growth_latest")
        sales_growth_3yr = item.get("sales_growth_3yr", 0.0)
        topline_growth = float(sales_growth_latest if sales_growth_latest is not None else sales_growth_3yr)
        rev_pass = topline_growth >= 20.0
        milestones["revenue_growth_20pct"] = {
            "title": "Revenue Expansion Invariant (>= 20.0% YoY)",
            "observed_value": round(topline_growth, 2),
            "threshold": 20.0,
            "status": "PASS" if rev_pass else "BREACH",
            "notes": f"Observed Topline Growth: {topline_growth:.1f}% vs 20.0% milestone."
        }
        if not rev_pass:
            breaches.append(f"Topline growth ({topline_growth:.1f}%) decelerated below 20.0% compounding benchmark.")

        # 2. Incremental Capital Efficiency Milestone (ROIC >= 22%)
        inc_roic = item.get("incremental_roic") or item.get("inc_roic")
        if inc_roic is None:
            inc_roic = item.get("roce_latest", 0.0)
        inc_roic_val = float(inc_roic)
        roic_pass = inc_roic_val >= 22.0
        milestones["incremental_roic_22pct"] = {
            "title": "Incremental Capital Productivity Invariant (ROIC >= 22.0%)",
            "observed_value": round(inc_roic_val, 2),
            "threshold": 22.0,
            "status": "PASS" if roic_pass else "BREACH",
            "notes": f"Observed Incremental ROIC/ROCE: {inc_roic_val:.1f}% vs 22.0% hurdle."
        }
        if not roic_pass:
            breaches.append(f"Capital productivity ({inc_roic_val:.1f}%) failed 22.0% incremental ROIC hurdle.")

        # 3. Operating Margin Stability (+/- 150-200 bps tolerance)
        opm_latest = float(item.get("opm_latest") or 0.0)
        opm_5yr = float(item.get("opm_5yr") or 0.0)
        # Margin degradation exceeding 200 bps indicates pricing power loss
        margin_pass = (opm_latest >= (opm_5yr - 2.0)) or (opm_latest >= 20.0)
        milestones["margin_stability"] = {
            "title": "Operating Margin Stability Invariant (OPM >= 5Y Avg - 2.0%)",
            "observed_value": round(opm_latest, 2),
            "benchmark_5yr": round(opm_5yr, 2),
            "status": "PASS" if margin_pass else "BREACH",
            "notes": f"Latest OPM: {opm_latest:.1f}% vs 5Y Benchmark: {opm_5yr:.1f}%."
        }
        if not margin_pass:
            breaches.append(f"Operating margin ({opm_latest:.1f}%) contracted > 200 bps below 5Y avg ({opm_5yr:.1f}%).")

        # 4. Forensic & Governance Hygiene (Clean Audit & Pledge < 5%)
        audit_qualification = bool(item.get("audit_qualification", False))
        is_prof_managed = bool(item.get("is_professionally_managed", False))
        pledged_pct = float(item.get("pledged_pct") or 0.0) if not is_prof_managed else 0.0
        gov_pass = (not audit_qualification) and (pledged_pct < 5.0)
        milestones["forensic_governance"] = {
            "title": "Governance & Forensic Invariant (Clean Audit & Pledge < 5.0%)",
            "audit_qualified": audit_qualification,
            "promoter_pledge_pct": round(pledged_pct, 2),
            "status": "PASS" if gov_pass else "BREACH",
            "notes": f"Audit Clean: {not audit_qualification}, Pledge: {pledged_pct:.1f}%."
        }
        if not gov_pass:
            if audit_qualification:
                breaches.append("Auditor qualification detected on financial statements.")
            if pledged_pct >= 5.0:
                breaches.append(f"Promoter pledge ({pledged_pct:.1f}%) exceeds 5.0% institutional tolerance.")

        passed_count = sum(1 for m in milestones.values() if m["status"] == "PASS")
        total_milestones = len(milestones)

        # Fatal governance breach or >= 2 operational breaches triggers THESIS_DEGRADATION_ALERT
        is_thesis_healthy = (passed_count >= 3) and gov_pass
        thesis_health = "HEALTHY_COMPOUNDING" if is_thesis_healthy else "THESIS_DEGRADATION_ALERT"

        guidance = (
            "All operational compounding invariants satisfied. Maintain institutional allocation."
            if is_thesis_healthy else
            f"ALERT: {len(breaches)} compounding milestones breached ({', '.join(breaches)}). Trigger institutional thesis re-underwriting."
        )

        return {
            "thesis_health": thesis_health,
            "milestones_passed_count": passed_count,
            "total_milestones": total_milestones,
            "is_thesis_healthy": is_thesis_healthy,
            "milestones": milestones,
            "breached_milestones": breaches,
            "actionable_guidance": guidance
        }

    SECTOR_ASSET_TURNOVER_BENCHMARKS: Dict[str, float] = {
        "DEFENSE_ELECTRONICS": 3.5,
        "DEFENSE": 3.0,
        "ESDM_ELECTRONICS": 3.0,
        "ELECTRONICS": 2.8,
        "CAPITAL_GOODS": 2.2,
        "HEAVY_ENGINEERING": 1.8,
        "INDUSTRIAL_MACHINERY": 2.0,
        "EPC_INFRASTRUCTURE": 1.3,
        "CIVIL_CONSTRUCTION": 1.2,
        "INFRASTRUCTURE": 1.3,
        "METALS_AND_MINING": 1.4,
        "POWER_EQUIPMENT": 1.8,
        "POWER": 1.5,
        "RENEWABLE_ENERGY": 1.6,
        "CHEMICALS": 1.8,
        "AUTO_COMPONENTS": 2.4,
        "IT_SERVICES": 8.0,
        "SOFTWARE": 8.0,
        "TECHNOLOGY": 6.0,
        "SERVICES": 6.0,
        "DEFAULT": 2.0
    }

    @classmethod
    def resolve_sector_asset_turnover(cls, sector_str: str) -> float:
        """Resolves empirical asset turnover benchmark for a sector or industry string using exact & token boundary resolution."""
        if not sector_str:
            return cls.SECTOR_ASSET_TURNOVER_BENCHMARKS["DEFAULT"]
        clean = str(sector_str).upper().replace(" ", "_").strip()
        # 1. Exact match
        if clean in cls.SECTOR_ASSET_TURNOVER_BENCHMARKS:
            return cls.SECTOR_ASSET_TURNOVER_BENCHMARKS[clean]

        # 2. Match with boundary protection (longest keys checked first)
        sorted_keys = sorted([k for k in cls.SECTOR_ASSET_TURNOVER_BENCHMARKS.keys() if k != "DEFAULT"], key=len, reverse=True)
        for k in sorted_keys:
            pattern = r"(?:^|_|\b)" + re.escape(k) + r"(?:$|_|\b)"
            if re.search(pattern, clean):
                return cls.SECTOR_ASSET_TURNOVER_BENCHMARKS[k]

        # 3. Token subset matching (clean tokens match a key)
        clean_tokens = set(re.findall(r"[A-Z0-9]+", clean))
        for k in sorted_keys:
            k_tokens = set(re.findall(r"[A-Z0-9]+", k))
            if clean_tokens and clean_tokens.issubset(k_tokens):
                return cls.SECTOR_ASSET_TURNOVER_BENCHMARKS[k]

        return cls.SECTOR_ASSET_TURNOVER_BENCHMARKS["DEFAULT"]

    @classmethod
    def evaluate_capacity_feasibility_ratio(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        """Capacity Feasibility Ratio (CFR) (§Institutional Pre-Inflection Microstructure).
        
        In manufacturing and EPC/industrial sectors, prevent phantom order-book narratives
        by computing:
            CFR = Unexecuted Order Book / (max(Net Block, 1.0) * Sector Asset Turnover Benchmark)
            
        Flags EXECUTION_CAPACITY_STRESS if CFR > 3.5x and CWIP / Net Block < 0.20 (i.e. company
        claims massive unexecutable order book without sufficient internal fixed assets or
        underway capex, leading to severe subcontracting margin leakage or delivery default).
        """
        unexecuted_order_book = float(
            item.get("unexecuted_order_book")
            or item.get("order_book")
            or item.get("order_book_cr")
            or item.get("order_wins_value_cr")
            or item.get("accumulated_order_wins")
            or 0.0
        )
        # Automated headless accumulation fallback from Corporate Announcements Radar
        if unexecuted_order_book <= 0.0:
            symbol = item.get("symbol")
            if symbol:
                try:
                    from app.services.ingestion.announcements_radar import CorporateAnnouncementsRadar
                    clean_sym = str(symbol).replace(".NS", "").replace(".BO", "").upper()
                    radar_res = CorporateAnnouncementsRadar.get_company_instant_announcements(clean_sym)
                    if radar_res and radar_res.get("recent_announcements"):
                        order_wins = [
                            float(a.get("order_value_cr") or 0.0)
                            for a in radar_res["recent_announcements"]
                            if a.get("category") == "MEGA_ORDER_WIN" and a.get("order_value_cr")
                        ]
                        if order_wins:
                            unexecuted_order_book = sum(order_wins)
                except Exception:
                    pass

        net_block = float(item.get("net_block") or item.get("fixed_assets") or 0.0)
        cwip = float(item.get("cwip") or 0.0)
        
        # Sector asset turnover benchmark resolution (explicit -> sector lookup -> default 2.0)
        raw_turnover = item.get("sector_asset_turnover_benchmark") or item.get("asset_turnover_benchmark")
        if raw_turnover is not None:
            try:
                sector_turnover = float(raw_turnover)
            except (ValueError, TypeError):
                sector_turnover = 2.0
        else:
            sector_str = str(item.get("sector") or item.get("industry") or "").upper().replace(" ", "_").strip()
            sector_turnover = cls.resolve_sector_asset_turnover(sector_str)
        if sector_turnover <= 0.0:
            sector_turnover = 2.0

        denom = max(net_block, 1.0) * sector_turnover
        cfr = round(unexecuted_order_book / denom, 2) if unexecuted_order_book > 0 else 0.0
        cwip_to_nb = round(cwip / max(net_block, 1.0), 2) if net_block > 0 else 0.0

        is_stressed = False
        stress_flag = None
        haircut_points = 0.0

        if unexecuted_order_book > 0 and cfr > 3.5 and cwip_to_nb < 0.20:
            is_stressed = True
            stress_flag = (
                f"EXECUTION_CAPACITY_STRESS: CFR {cfr:.2f}x > 3.5x with CWIP/Net Block {cwip_to_nb:.2f} < 0.20 "
                f"(Order Book: ₹{unexecuted_order_book:,.1f}Cr exceeds operational capacity)"
            )
            haircut_points = 10.0

        return {
            "unexecuted_order_book_cr": round(unexecuted_order_book, 2),
            "net_block_cr": round(net_block, 2),
            "cwip_cr": round(cwip, 2),
            "sector_asset_turnover_benchmark": round(sector_turnover, 2),
            "capacity_feasibility_ratio": cfr,
            "cwip_to_net_block_ratio": cwip_to_nb,
            "is_capacity_stressed": is_stressed,
            "status": "EXECUTION_CAPACITY_STRESS" if is_stressed else "CAPACITY_FEASIBLE",
            "stress_flag": stress_flag,
            "haircut_points": haircut_points
        }

    @classmethod
    def evaluate_5x_operational_catalysts(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        """Quantifies the 4 core non-linear triggers from 'The Anatomy of a True 5x Move'.
        
        1. Capacity Inflection: CWIP / Net Block >= 30.0% transitioning into commercial production.
        2. Float Squeeze & Institutional Discovery: Low Free Float (<= 20%) + first institutional entry (>= 1.0%).
        3. Radical Deleveraging: Significant debt reduction (>= 50% or Net Debt <= 0) eliminating interest burn.
        4. Baseline Forensic Gate: Tier-1 auditor verification, clean RPTs, aligned compensation.
        """
        catalysts: Dict[str, Any] = {}
        active_notes: List[str] = []
        score = 0.0

        # 1. Capacity Inflection (CWIP / Net Block)
        cwip = float(item.get("cwip") or 0.0)
        net_block = float(item.get("net_block") or item.get("fixed_assets") or 0.0)
        cwip_ratio_pct = round((cwip / max(net_block, 1.0)) * 100.0, 1) if net_block > 0 else 0.0
        has_capex_inflection = (cwip_ratio_pct >= 30.0) or bool(item.get("cwip_inflection", False))
        catalysts["capacity_inflection"] = {
            "title": "Capacity Inflection (CWIP / Net Block >= 30%)",
            "cwip_to_net_block_pct": cwip_ratio_pct,
            "is_active": has_capex_inflection,
            "note": f"CWIP/Net Block is {cwip_ratio_pct:.1f}% (>= 30% threshold)" if has_capex_inflection else f"CWIP/Net Block at {cwip_ratio_pct:.1f}%"
        }
        if has_capex_inflection:
            score += 30.0
            active_notes.append(f"Major Capacity Inflection (CWIP {cwip_ratio_pct:.1f}% of Net Block)")

        # 2. Float Squeeze & Institutional Discovery
        promoter_h = float(item.get("promoter_holding") or 0.0)
        dii_h = float(item.get("dii_holding") or 0.0)
        fii_h = float(item.get("fii_holding") or 0.0)
        inst_h = round(dii_h + fii_h, 2)
        free_float_pct = round(max(0.0, 100.0 - promoter_h - inst_h), 1) if promoter_h > 0 else float(item.get("free_float_pct") or 50.0)
        
        has_float_squeeze = (free_float_pct <= 25.0 and inst_h >= 1.0) or bool(item.get("float_squeeze_active", False))
        catalysts["float_and_institutional"] = {
            "title": "Low Free Float (<= 25%) & First Institutional Entry (>= 1.0%)",
            "free_float_pct": free_float_pct,
            "institutional_holding_pct": inst_h,
            "is_active": has_float_squeeze,
            "note": f"Free float is {free_float_pct:.1f}%, Institutional entry is {inst_h:.1f}%"
        }
        if has_float_squeeze:
            score += 25.0
            active_notes.append(f"Institutional Discovery on Low Float (Float: {free_float_pct:.1f}%, Inst: {inst_h:.1f}%)")

        # 3. Radical Balance Sheet Deleveraging
        debt = float(item.get("debt") or item.get("total_debt") or 0.0)
        cash = float(item.get("cash") or item.get("cash_and_equivalents") or 0.0)
        prev_debt = float(item.get("prev_debt") or debt)
        debt_reduction_pct = round(((prev_debt - debt) / max(prev_debt, 1.0)) * 100.0, 1) if prev_debt > debt else 0.0
        net_debt = round(debt - cash, 1)
        has_radical_deleveraging = (debt_reduction_pct >= 50.0) or (net_debt <= 0.0 and prev_debt > 0.0) or bool(item.get("deleveraging_active", False))
        catalysts["radical_deleveraging"] = {
            "title": "Radical Deleveraging (>= 50% Debt Reduction / Net Cash Turn)",
            "debt_reduction_pct": debt_reduction_pct,
            "net_debt_cr": net_debt,
            "is_active": has_radical_deleveraging,
            "note": f"Debt reduction: {debt_reduction_pct:.1f}%, Net Debt: ₹{net_debt:.1f}Cr"
        }
        if has_radical_deleveraging:
            score += 25.0
            active_notes.append(f"Radical Deleveraging (Debt Reduced by {debt_reduction_pct:.1f}%)")

        # 4. Forensic Hygiene Baseline
        tier1_auditor = bool(item.get("tier1_auditor", True))
        rpt_clean = not bool(item.get("related_party_flag", False))
        promoter_comp_clean = float(item.get("promoter_comp_pct_of_profit") or 2.0) <= 5.0
        forensic_clean = tier1_auditor and rpt_clean and promoter_comp_clean
        catalysts["forensic_baseline"] = {
            "title": "Baseline Forensic Hygiene (Tier-1 Auditor, Clean RPT, Aligned Compensation)",
            "tier1_auditor": tier1_auditor,
            "rpt_clean": rpt_clean,
            "compensation_aligned": promoter_comp_clean,
            "is_active": forensic_clean,
            "note": f"Auditor: {'Tier-1' if tier1_auditor else 'Unverified/Small'}, RPT Clean: {rpt_clean}"
        }
        if forensic_clean:
            score += 20.0

        has_5x_catalyst = (score >= 50.0) and forensic_clean
        return {
            "catalyst_score": round(score, 1),
            "has_5x_catalyst": has_5x_catalyst,
            "active_catalysts_count": sum(1 for c in [has_capex_inflection, has_float_squeeze, has_radical_deleveraging] if c),
            "catalysts": catalysts,
            "active_catalyst_notes": active_notes,
        }

    @classmethod
    def evaluate_revenue_quality_composition(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        """Phase 36 (C1): Revenue Quality Composition Tracker.

        Detects revenue CHARACTER change — not just revenue GROWTH. Tracks the shift toward
        recurring / high-margin / export revenue that predates visible total growth.

        Evidence: Present in 5 of 14 historical multibaggers:
          - Gravita: commodity lead -> specialty alloys + export (margin transformation)
          - Kovai Medical: OPD -> NABH surgical volumes (ticket size jump)
          - GE Vernova India: EPC project -> recurring service contracts (margin profile change)
          - ASM Technologies: tooling (8% OPM) -> ADAS embedded software (22% OPM)
          - JSLL: Rs.500 OPD consult -> Rs.40,000 HiiMS residential program (80x ticket size)

        Scoring (additive, max 100):
          - Recurring revenue % increase >= 5 ppt YoY           : +25
          - Export revenue % increase >= 5 ppt YoY              : +20
          - Ticket size / avg revenue per customer increase >= 2x: +20
          - Premium segment revenue % increase >= 5 ppt         : +15
          - Gross margin improvement >= 200 bps YoY             : +20

        Returns:
          revenue_quality_score (0-100), transformation_signals (list), has_quality_shift (bool)
        """
        recurring_rev_pct = float(item.get("recurring_revenue_pct") or 0.0)
        recurring_rev_pct_prev = float(item.get("recurring_revenue_pct_prev_year") or 0.0)
        export_rev_pct = float(item.get("export_revenue_pct") or 0.0)
        export_rev_pct_prev = float(item.get("export_revenue_pct_prev_year") or 0.0)
        avg_ticket_size = float(item.get("avg_revenue_per_customer") or item.get("avg_ticket_size_rs") or 0.0)
        avg_ticket_size_prev = float(item.get("avg_revenue_per_customer_prev") or item.get("avg_ticket_size_rs_prev") or 0.0)
        premium_seg_pct = float(item.get("premium_segment_revenue_pct") or 0.0)
        premium_seg_pct_prev = float(item.get("premium_segment_revenue_pct_prev") or 0.0)
        gross_margin_latest = float(item.get("gross_margin_pct") or item.get("opm_latest") or 0.0)
        gross_margin_prev = float(item.get("gross_margin_pct_prev") or item.get("opm_5yr") or 0.0)

        score = 0.0
        signals: List[str] = []

        # Gate 1: Recurring revenue mix shift
        recurring_delta = recurring_rev_pct - recurring_rev_pct_prev
        if recurring_delta >= 5.0:
            score += 25.0
            signals.append(f"Recurring revenue +{recurring_delta:.1f}ppt YoY ({recurring_rev_pct_prev:.0f}%→{recurring_rev_pct:.0f}%): subscription/service mix increasing")
        elif recurring_delta >= 2.0:
            score += 10.0
            signals.append(f"Recurring revenue marginal improvement +{recurring_delta:.1f}ppt YoY (watch for acceleration)")

        # Gate 2: Export revenue mix shift
        export_delta = export_rev_pct - export_rev_pct_prev
        if export_delta >= 5.0:
            score += 20.0
            signals.append(f"Export revenue +{export_delta:.1f}ppt YoY ({export_rev_pct_prev:.0f}%→{export_rev_pct:.0f}%): global market entry in progress")
        elif export_delta >= 2.0:
            score += 8.0
            signals.append(f"Export revenue marginal improvement +{export_delta:.1f}ppt YoY")

        # Gate 3: Ticket size / revenue per customer jump
        if avg_ticket_size > 0 and avg_ticket_size_prev > 0:
            ticket_mult = avg_ticket_size / max(avg_ticket_size_prev, 1.0)
            if ticket_mult >= 2.0:
                score += 20.0
                signals.append(f"Ticket size {ticket_mult:.1f}x YoY: revenue character transformation (e.g. HiiMS-type shift)")
            elif ticket_mult >= 1.3:
                score += 8.0
                signals.append(f"Ticket size +{(ticket_mult-1)*100:.0f}% YoY: meaningful per-customer value increase")

        # Gate 4: Premium segment mix shift
        premium_delta = premium_seg_pct - premium_seg_pct_prev
        if premium_delta >= 5.0:
            score += 15.0
            signals.append(f"Premium segment +{premium_delta:.1f}ppt YoY: portfolio premiumization underway")

        # Gate 5: Gross margin improvement (proxy for revenue quality when mix data absent)
        margin_delta_bps = (gross_margin_latest - gross_margin_prev) * 100.0
        if margin_delta_bps >= 200.0:
            score += 20.0
            signals.append(f"Gross margin +{margin_delta_bps:.0f}bps YoY: revenue quality inflection reflected in margin profile")
        elif margin_delta_bps >= 100.0:
            score += 8.0
            signals.append(f"Gross margin +{margin_delta_bps:.0f}bps YoY: positive quality trend")

        # Fallback: If no mix data provided, use OPM trend as revenue quality proxy
        if not signals and gross_margin_latest > gross_margin_prev:
            score += 5.0
            signals.append(f"OPM improving ({gross_margin_prev:.1f}%→{gross_margin_latest:.1f}%): partial revenue quality signal (detailed mix data not provided)")

        has_quality_shift = score >= 20.0 or len(signals) >= 2
        return {
            "revenue_quality_score": round(min(100.0, score), 1),
            "has_revenue_quality_shift": has_quality_shift,
            "transformation_signals": signals,
            "recurring_rev_delta_ppt": round(recurring_delta, 1),
            "export_rev_delta_ppt": round(export_delta, 1),
            "gross_margin_delta_bps": round(margin_delta_bps, 0),
            "data_available": any([
                recurring_rev_pct > 0, export_rev_pct > 0,
                avg_ticket_size > 0, premium_seg_pct > 0
            ]),
            "methodology_note": (
                "Revenue quality composition tracker (Phase 36-C1). Detects revenue CHARACTER "
                "transformation (recurring/export/ticket shift) that predates visible revenue growth. "
                "When mix data unavailable, OPM trend is used as a partial proxy."
            )
        }

    @classmethod
    def compute_regulatory_discovery_lag_score(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        """Phase 37 (C2): Pre-Event Regulatory Trigger Time-Lag Scorer.

        Scores the alpha window between a known regulatory/policy trigger date and
        the estimated price discovery date. Larger lag = more undiscovered alpha.

        Evidence across all 14 historical multibaggers:
          - Genus Power:       RDSS smart meter scheme (Dec 2021) → price breakout (Jun 2022) = 6 months
          - Avantel:           DRDO naval terminal approval (Q4 FY22) → price breakout (Jun 2022) = ~3 months
          - E2E Networks:      RBI data localization (Jan 2022) → price (Jul 2022) = 6 months
          - Cupid:             WHO prequalification + UNFPA tender → price = 4 months
          - Marsons:           RDSO IPEX certification (Jan 2023) → price breakout = 3 months
          - Average: 3–6 months regulatory-trigger-to-price-discovery lag

        Inputs (all optional):
          regulatory_trigger_date (ISO str or None): date of known policy/regulatory event
          regulatory_category: one of RDSO_APPROVAL, PLI_INCLUSION, WHO_PREQUALIFICATION,
                                UNFPA_TENDER, RDSS_SCHEME, BIS_CERTIFICATION, EXPORT_CONTROL,
                                NCLT_RESOLUTION, CREDIT_RATING_UPGRADE, GENERIC
          analyst_coverage_count (int): number of analysts covering the stock
          fii_dii_holding (float): institutional holding % (proxy for discovery)
          days_since_trigger (int): optional override if trigger_date parsing unavailable

        Returns:
          lag_score (0-100), undiscovered_alpha_probability, lag_days_estimated
        """
        from datetime import datetime, timezone

        regulatory_trigger_date_str = item.get("regulatory_trigger_date")
        regulatory_category = str(item.get("regulatory_category") or "GENERIC").upper()
        analyst_coverage = int(item.get("analyst_coverage_count") or 5)
        raw_holding = item.get("fii_dii_holding")
        if raw_holding is None:
            raw_holding = item.get("institutional_holding")
        inst_holding_observed = raw_holding is not None
        inst_holding = float(raw_holding) if inst_holding_observed else 0.0
        days_since_trigger = item.get("days_since_trigger")

        # Category-specific typical discovery lag benchmarks (from 14-stock evidence)
        LAG_BENCHMARKS = {
            "RDSO_APPROVAL": 90,
            "PLI_INCLUSION": 120,
            "WHO_PREQUALIFICATION": 90,
            "UNFPA_TENDER": 120,
            "RDSS_SCHEME": 150,
            "BIS_CERTIFICATION": 60,
            "EXPORT_CONTROL": 90,
            "NCLT_RESOLUTION": 60,
            "CREDIT_RATING_UPGRADE": 30,
            "DRDO_APPROVAL": 90,
            "GENERIC": 60,
        }

        # Compute lag days
        if days_since_trigger is not None:
            lag_days = int(days_since_trigger)
        elif regulatory_trigger_date_str:
            try:
                trigger_dt = datetime.fromisoformat(str(regulatory_trigger_date_str).replace("Z", "+00:00"))
                now_dt = datetime.now(timezone.utc)
                lag_days = max(0, (now_dt - trigger_dt.replace(tzinfo=timezone.utc) if trigger_dt.tzinfo is None else now_dt - trigger_dt).days)
            except (ValueError, TypeError):
                lag_days = 0
        else:
            lag_days = 0

        # Typical discovery window for this category
        typical_lag = LAG_BENCHMARKS.get(regulatory_category, 60)

        score = 0.0
        signals: List[str] = []

        # Score 1: Is trigger recent and within the undiscovered window?
        if 0 < lag_days <= typical_lag:
            # Still within the typical undiscovered window — maximum alpha
            lag_pct = lag_days / typical_lag
            score += 50.0 * (1.0 - lag_pct * 0.5)  # Decays as more time passes but still in window
            signals.append(
                f"Regulatory trigger is {lag_days}d ago (within {typical_lag}d typical discovery window for {regulatory_category})"
            )
        elif typical_lag < lag_days <= typical_lag * 2:
            # Past typical window — partial alpha remaining
            score += 20.0
            signals.append(
                f"Regulatory trigger is {lag_days}d ago (past {typical_lag}d typical window but within 2x — partial alpha remaining)"
            )

        # Score 2: Analyst coverage — fewer analysts = more undiscovered
        if analyst_coverage <= 1:
            score += 30.0
            signals.append(f"Analyst coverage: {analyst_coverage} (undiscovered — maximum discovery alpha)")
        elif analyst_coverage <= 3:
            score += 15.0
            signals.append(f"Analyst coverage: {analyst_coverage} (lightly covered — meaningful discovery alpha)")
        elif analyst_coverage <= 6:
            score += 5.0
            signals.append(f"Analyst coverage: {analyst_coverage} (moderate coverage — partial alpha)")

        # Score 3: Institutional holding — lower = less discovery
        if not inst_holding_observed:
            signals.append("Institutional holding unobserved; discovery stage penalized for missing data.")
        elif inst_holding < 2.0:
            score += 20.0
            signals.append(f"Institutional holding {inst_holding:.1f}% < 2%: zero institutional discovery")
        elif inst_holding < 5.0:
            score += 10.0
            signals.append(f"Institutional holding {inst_holding:.1f}%: minimal institutional presence")
        elif inst_holding < 10.0:
            score += 3.0
            signals.append(f"Institutional holding {inst_holding:.1f}%: partial discovery underway")

        score = round(min(100.0, score), 1)
        undiscovered_prob = round(score / 100.0, 2)

        return {
            "regulatory_lag_score": score,
            "undiscovered_alpha_probability": undiscovered_prob,
            "regulatory_category": regulatory_category,
            "lag_days_since_trigger": lag_days,
            "typical_discovery_lag_days": typical_lag,
            "is_within_undiscovered_window": 0 < lag_days <= typical_lag,
            "analyst_coverage": analyst_coverage,
            "is_institutional_holding_observed": inst_holding_observed,
            "institutional_holding_pct": inst_holding if inst_holding_observed else 0.0,
            "discovery_signals": signals,
            "methodology_note": (
                "Pre-event regulatory trigger time-lag scorer (Phase 37-C2). Scores the alpha window "
                "between a known policy/regulatory trigger and estimated market price discovery. "
                "Based on 14-stock evidence: average 3-6 month lag between trigger and price breakout. "
                "E13 (post-event EMR) and this module are complementary, not redundant."
            )
        }

    @classmethod
    def evaluate_jaw_effect_predictor(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        """Phase 38a (I1): Jaw Effect Pre-Indicator.

        Predicts operating leverage explosion BEFORE it materializes in OPM.
        The 'Jaw Effect': fixed overhead stays flat while revenue doubles/triples
        from order book execution — all incremental revenue falls to PAT.

        Evidence across ALL 14 historical multibaggers:
          At launchpad: Fixed overhead was 70-85% of revenue → PAT margins 2-8%
          Post-order execution: Revenue 2x-3x, fixed overhead same → PAT 12-25%
          Result: 5x-15x EPS growth on 2x-3x revenue growth

        Engine 3 (lines 130-135) scores the RESULT (opm_latest > opm_5yr).
        This method scores the PREDICTOR SETUP — the pre-condition.

        Scoring (additive, max 100):
          - Fixed cost ratio >= 0.70 (high operating leverage setup)  : +25
          - Utilization headroom: OB-implied revenue / current revenue >= 1.5x: +30
          - Cash breakeven distance > 0 (not loss-making)            : +20
          - Unexecuted OB > 1x TTM revenue (guaranteed revenue surge) : +25

        Returns:
          jaw_effect_score (0-100), jaw_effect_probability, predictor_signals
        """
        current_revenue = float(
            item.get("revenue_cr") or item.get("sales_last_year") or item.get("revenue") or 0.0
        )
        opm_latest = float(item.get("opm_latest") or 0.0)
        unexecuted_ob = float(
            item.get("unexecuted_order_book") or item.get("order_book") or
            item.get("order_book_cr") or item.get("order_wins_value_cr") or 0.0
        )
        net_profit = float(item.get("net_profit_last_year") or 0.0)
        cfo = float(item.get("cfo_last_year") or 0.0)
        fixed_cost_ratio = float(item.get("fixed_cost_ratio") or 0.0)
        # Note: breakeven_revenue reserved for future Gate 5 (cash breakeven distance)
        # breakeven_revenue = float(item.get("cash_breakeven_revenue_cr") or 0.0)

        score = 0.0
        signals: List[str] = []
        utilization_headroom = 0.0  # Pre-initialized: avoids dir() idiom, always deterministic

        # Gate 1: Fixed cost ratio >= 0.70 (70%+ of revenue is fixed = high operating leverage setup)
        # If not directly provided, estimate from OPM: fixed_cost_ratio ~ 1 - (contribution_margin%)
        if fixed_cost_ratio <= 0.0 and opm_latest > 0:
            # Approximation: OPM ~ contribution_margin for asset-heavy businesses
            # Fixed cost ratio = 1 - OPM (simplified — assumes COGS is mostly variable)
            fixed_cost_ratio = max(0.0, 1.0 - (opm_latest / 100.0))

        if fixed_cost_ratio >= 0.70:
            score += 25.0
            signals.append(f"Fixed cost ratio {fixed_cost_ratio*100:.0f}% >= 70%: high operating leverage setup — incremental revenue flows disproportionately to PAT")
        elif fixed_cost_ratio >= 0.60:
            score += 10.0
            signals.append(f"Fixed cost ratio {fixed_cost_ratio*100:.0f}%: moderate operating leverage — partial jaw effect potential")

        # Gate 2: Utilization headroom — OB-implied revenue vs current revenue
        if current_revenue > 0 and unexecuted_ob > 0:
            # OB typically executes over 12-24 months — use 18 months average
            ob_implied_annual_revenue = unexecuted_ob / 1.5
            utilization_headroom = ob_implied_annual_revenue / max(current_revenue, 1.0)
            if utilization_headroom >= 2.0:
                score += 30.0
                signals.append(f"OB-implied revenue {utilization_headroom:.1f}x current revenue: major capacity utilization surge incoming → jaw opens")
            elif utilization_headroom >= 1.5:
                score += 20.0
                signals.append(f"OB-implied revenue {utilization_headroom:.1f}x current revenue: significant utilization headroom → jaw beginning to open")
            elif utilization_headroom >= 1.0:
                score += 8.0
                signals.append(f"OB-implied revenue {utilization_headroom:.1f}x current revenue: moderate headroom")

        # Gate 3: Cash / profit positive (not bleeding — base is arrested)
        if net_profit > 0 and cfo > 0:
            score += 20.0
            signals.append(f"Both PAT (Rs.{net_profit:.0f}Cr) and CFO (Rs.{cfo:.0f}Cr) positive: business viable, jaw effect will produce incremental PAT not absorbed by losses")
        elif net_profit > 0:
            score += 10.0
            signals.append(f"PAT positive (Rs.{net_profit:.0f}Cr): breakeven passed, jaw effect will add to existing profitability")

        # Gate 4: Order book > 1x TTM revenue (guaranteed near-term revenue expansion)
        if current_revenue > 0 and unexecuted_ob >= current_revenue:
            score += 25.0
            signals.append(f"Unexecuted OB Rs.{unexecuted_ob:.0f}Cr >= TTM revenue Rs.{current_revenue:.0f}Cr: revenue doubling virtually assured from execution alone")
        elif current_revenue > 0 and unexecuted_ob >= 0.5 * current_revenue:
            score += 10.0
            signals.append(f"Unexecuted OB {unexecuted_ob/max(current_revenue,1)*100:.0f}% of TTM revenue: meaningful near-term revenue top-up")

        score = round(min(100.0, score), 1)
        jaw_prob = round(score / 100.0, 2)
        has_jaw_setup = score >= 40.0 and len(signals) >= 2

        return {
            "jaw_effect_score": score,
            "jaw_effect_probability": jaw_prob,
            "has_jaw_effect_setup": has_jaw_setup,
            "fixed_cost_ratio_estimated": round(fixed_cost_ratio, 2),
            "utilization_headroom_multiple": round(utilization_headroom, 2),
            "predictor_signals": signals,
            "methodology_note": (
                "Jaw Effect Pre-Indicator (Phase 38a-I1). Scores the setup for operating leverage "
                "explosion BEFORE it appears in OPM. Engine 3 in evaluate_company() scores the RESULT "
                "(opm_latest > opm_5yr). This method scores the PRE-CONDITION. Both are "
                "complementary and non-redundant. Evidence: all 14 historical multibaggers showed "
                "this fixed-cost + utilization headroom setup at their launchpad price."
            )
        }


    @classmethod
    def evaluate_launchpad_readiness_score(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        """Phase 38b (I2): Composite Launchpad Readiness Score.

        Synthesizes 5 individual engine signals into a single pre-discovery conviction number.
        Individual engines (OBV_ACC, B5 VCP, Engine 7 Capex, E9 Promoter, Lifecycle Stage)
        are fully functional but evaluated independently. This composite combines them.

        Evidence: ALL 14 historical multibaggers had 4-5 of these 5 signals simultaneously
        at their launchpad price — no single signal was sufficient alone.

        Component scores (max points):
          1. OB:MCap asymmetry >= 2x                             : +20
          2. Promoter holding >= 50% + zero equity dilution      : +20
          3. Lifecycle stage = LAUNCHPAD_CANDIDATE               : +25
          4. Jaw Effect setup (jaw_effect_score >= 40)           : +20
          5. Revenue quality shift (revenue_quality_score >= 20) : +15

        Composite threshold:
          >= 70: HIGH CONVICTION LAUNCHPAD (4-5 signals present)
          >= 45: MODERATE CONVICTION LAUNCHPAD (3 signals present)
          >= 20: EARLY SIGNAL (1-2 signals — watch but do not act)
          <  20: INSUFFICIENT SIGNAL

        Returns:
          launchpad_readiness_score (0-100), conviction_tier, component_scores
        """
        market_cap = float(item.get("market_cap") or 0.0)
        unexecuted_ob = float(
            item.get("unexecuted_order_book") or item.get("order_book") or
            item.get("order_book_cr") or item.get("order_wins_value_cr") or 0.0
        )
        promoter_holding = float(item.get("promoter_holding") or 0.0)
        pledged_pct = float(item.get("pledged_pct") or 0.0)
        # Equity dilution check: no QIP/rights within last 4 quarters
        recent_equity_dilution = bool(item.get("recent_equity_dilution", False))

        # Use pre-computed sub-engine results if injected by evaluate_company() (avoids triple computation).
        # Falls back to direct computation when called standalone.
        lifecycle = item.get("_cached_lifecycle") or cls.classify_multibagger_lifecycle_stage(item)
        jaw = item.get("_cached_jaw") or cls.evaluate_jaw_effect_predictor(item)
        rev_quality = item.get("_cached_rev_quality") or cls.evaluate_revenue_quality_composition(item)

        ob_to_mcap = unexecuted_ob / max(market_cap, 1.0) if market_cap > 0 else 0.0

        component_scores: Dict[str, Any] = {}
        total = 0.0

        # Component 1: OB:MCap asymmetry
        if ob_to_mcap >= 3.0:
            c1 = 20.0
        elif ob_to_mcap >= 2.0:
            c1 = 15.0
        elif ob_to_mcap >= 1.5:
            c1 = 8.0
        else:
            c1 = 0.0
        component_scores["ob_to_mcap_asymmetry"] = {"score": c1, "value": round(ob_to_mcap, 2), "threshold": ">=2.0x for full score"}
        total += c1

        # Component 2: Promoter quality + no dilution
        if promoter_holding >= 50.0 and pledged_pct <= PLEDGE_QUALITY_PASS_MAX and not recent_equity_dilution:
            c2 = 20.0
        elif promoter_holding >= 50.0 and pledged_pct <= PLEDGE_QUALITY_PASS_MAX:
            c2 = 12.0
        elif promoter_holding >= 40.0 and pledged_pct <= PLEDGE_WARNING_MIN:
            c2 = 5.0
        else:
            c2 = 0.0
        component_scores["promoter_quality_no_dilution"] = {"score": c2, "promoter_holding": promoter_holding, "pledge_pct": pledged_pct, "no_dilution": not recent_equity_dilution}
        total += c2

        # Component 3: Lifecycle stage
        if lifecycle.get("stage") == "LAUNCHPAD_CANDIDATE":
            c3 = 25.0
        elif lifecycle.get("stage") == "M2_OPERATING_INFLECTION":
            c3 = 12.0
        elif lifecycle.get("stage") == "M1_BASE_STABILIZING":
            c3 = 5.0
        else:
            c3 = 0.0
        component_scores["lifecycle_stage"] = {"score": c3, "stage": lifecycle.get("stage"), "description": lifecycle.get("description", "")}
        total += c3

        # Component 4: Jaw Effect Pre-Indicator
        jaw_score = jaw.get("jaw_effect_score", 0.0)
        if jaw_score >= 60.0:
            c4 = 20.0
        elif jaw_score >= 40.0:
            c4 = 12.0
        elif jaw_score >= 20.0:
            c4 = 5.0
        else:
            c4 = 0.0
        component_scores["jaw_effect_predictor"] = {"score": c4, "jaw_effect_score": jaw_score, "has_jaw_setup": jaw.get("has_jaw_effect_setup")}
        total += c4

        # Component 5: Revenue quality shift
        rq_score = rev_quality.get("revenue_quality_score", 0.0)
        if rq_score >= 40.0:
            c5 = 15.0
        elif rq_score >= 20.0:
            c5 = 8.0
        else:
            c5 = 0.0
        component_scores["revenue_quality_shift"] = {"score": c5, "revenue_quality_score": rq_score, "has_shift": rev_quality.get("has_revenue_quality_shift")}
        total += c5

        total = round(min(100.0, total), 1)

        # Check SEBI surveillance / ESM Stage II circuit lock risk (Phase 141)
        surveillance = item.get("surveillance") or {}
        esm_stage = str(surveillance.get("esm_stage") or item.get("esm_stage") or "CLEAN").upper()
        circuit_band_pct = float(surveillance.get("circuit_band_pct") or item.get("circuit_band_pct") or 20.0)
        has_esm_lock = (esm_stage == "STAGE_II") or (circuit_band_pct <= 2.0 and esm_stage != "CLEAN")

        # Capacity guard calculation (Phase 142 ADTV Capacity Ceiling)
        adtv_cr = float(item.get("adtv_cr") or item.get("adtv_30d_cr") or 0.0)
        if adtv_cr <= 0.0:
            vol = float(item.get("volume") or item.get("avg_volume_20d") or 0.0)
            px = float(item.get("current_price") or item.get("price") or 0.0)
            if vol > 0 and px > 0:
                adtv_cr = round((vol * px) / 1e7, 2)

        capacity_guard = {
            "adtv_cr": adtv_cr,
            "max_institutional_position_cr": round(0.10 * adtv_cr, 2) if adtv_cr > 0 else None,
            "max_retail_order_cr": round(0.02 * adtv_cr, 2) if adtv_cr > 0 else None,
            "liquidity_status": "LIQUID" if adtv_cr >= 2.0 else ("MICRO_LIQUID" if adtv_cr >= 0.5 else "ILLIQUID_CAUTION")
        }

        if total >= 70.0:
            conviction_tier = "HIGH_CONVICTION_LAUNCHPAD"
            tier_note = "4-5 signals simultaneously present — historically matches all 14 launchpad multibaggers"
        elif total >= 45.0:
            conviction_tier = "MODERATE_CONVICTION_LAUNCHPAD"
            tier_note = "3 signals present — watch closely for 4th trigger before position entry"
        elif total >= 20.0:
            conviction_tier = "EARLY_SIGNAL_WATCH"
            tier_note = "1-2 signals — place on watchlist; insufficient conviction for entry"
        else:
            conviction_tier = "INSUFFICIENT_SIGNAL"
            tier_note = "No launchpad signals detected at current metrics"

        if has_esm_lock:
            conviction_tier = "SPECULATIVE_MONITORING_ESM_LOCKED"
            tier_note = (
                f"FATAL SURVEILLANCE OVERLAY: Scrip under ESM Stage II / 2% circuit band ({esm_stage}). "
                "Periodic call auction prevents orderly entry/exit. Capital deployment prohibited until surveillance exit."
            )

        return {
            "launchpad_readiness_score": total,
            "conviction_tier": conviction_tier,
            "conviction_tier_note": tier_note,
            "has_esm_circuit_lock": has_esm_lock,
            "capacity_guard": capacity_guard,
            "component_scores": component_scores,
            "ob_to_mcap_ratio": round(ob_to_mcap, 2),
            "methodology_note": (
                "Composite Launchpad Readiness Score (Phase 38b-I2 / Phase 141-142). Synthesizes 5 individual engine "
                "signals: OB:MCap asymmetry, Promoter quality/no-dilution, Lifecycle stage, "
                "Jaw Effect predictor, Revenue quality shift, bounded by ESM Stage II surveillance "
                "and ADTV capacity limits. Individual components are non-redundant. "
                "Threshold evidence: all 14 historical multibaggers scored >= 70 at launchpad prices."
            )
        }

    @classmethod
    def rank_universe(cls, min_score: float = 50.0) -> List[Dict[str, Any]]:

        """Fetch all fundamentals, filter via DynamicCandidateGate (MAD Outlier/Trust), and rank by score."""
        from app.services.intelligence.candidate_gate import DynamicCandidateGate
        universe = ScreenerCloudConnector.get_all_fundamentals()
        evaluated = [cls.evaluate_company(comp) for comp in universe]

        gate = DynamicCandidateGate()
        candidate_pool = [
            {
                "symbol": e["symbol"],
                "inflection_score": e["overall_score"],
                "quotes": [{"price": e.get("current_price", 100.0)}]
            }
            for e in evaluated
        ]
        accepted_candidates, _ = gate.evaluate_candidates(candidate_pool, min_inflection_score=min_score)
        accepted_symbols = {c["symbol"] for c in accepted_candidates}

        filtered = [e for e in evaluated if e["symbol"] in accepted_symbols]
        filtered.sort(key=lambda x: x["overall_score"], reverse=True)
        return filtered

class RaamdeoAgrawalQGLPScorer:
    """Raamdeo Agrawal (Motilal Oswal) 100x Multibagger QGLP Framework Scorer (Phase 191).

    Derived from Motilal Oswal's 25+ Year Annual Wealth Creation Studies:
      1. Quality of Business & Management (Q):
         - High ROCE (>= 15% minimum, >= 20% pristine)
         - High Cash Flow Conversion (CFO / PAT >= 0.80)
         - High unencumbered promoter skin in the game (Holding >= 50%, Pledge <= 5%)
         - Conservative leverage (Debt/Equity <= 0.50x)
         (Max 25 pts)

      2. Growth in Earnings (G):
         - 3Y/5Y Sales CAGR >= 15%
         - 3Y/5Y PAT CAGR >= 20%
         - Jaw Effect / Operating Leverage (PAT CAGR > Sales CAGR)
         (Max 25 pts)

      3. Longevity of Growth Runway (L):
         - Market cap runway headroom (MCap < Rs 30,000 Cr permits 10x-100x compounding)
         - Long runway addressable market (TAM) reinvestment potential
         - Competitive advantage / Moat stability
         (Max 25 pts)

      4. Price / Favorable Valuation (P):
         - PEG Ratio (PE / PAT Growth):
             PEG <= 1.0x -> 25 pts (Pristine QGLP Sweet Spot)
             1.0x < PEG <= 1.5x -> 18 pts (Reasonable Valuation)
             1.5x < PEG <= 2.2x -> 10 pts (Fairly Valued)
             PEG > 2.2x -> 2 pts (Stretched / Expensive)
         (Max 25 pts)

    Score Classifications (0 - 100):
      >= 80.0: PRISTINE_QGLP_100X_CANDIDATE
      65.0 - 79.9: HIGH_QUALITY_QGLP_COMPOUNDER
      45.0 - 64.9: MODERATE_QGLP_WATCHLIST
      < 45.0: REJECTED_FAILS_QGLP_CRITERIA
    """

    @classmethod
    def evaluate_qglp(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        """Evaluates a company through Raamdeo Agrawal's QGLP 4-pillar methodology."""
        clean_sym = str(item.get("symbol", "")).upper().replace(".NS", "").replace(".BO", "")
        
        # 1. Quality Pillar (Max 25 pts)
        q_score = 0.0
        q_signals = []

        roce = float(item.get("roce_latest") or item.get("roce") or item.get("roce_3yr") or 0.0)
        if roce >= 20.0:
            q_score += 8.0
            q_signals.append("PRISTINE_ROCE_OVER_20")
        elif roce >= 15.0:
            q_score += 5.0
            q_signals.append("HEALTHY_ROCE_OVER_15")

        cfo = float(item.get("cfo_last_year") or item.get("cfo") or 0.0)
        pat = float(item.get("net_profit_last_year") or item.get("pat") or item.get("pat_latest") or 0.0)
        if cfo > 0 and pat > 0:
            cfo_pat = cfo / pat
            if cfo_pat >= 0.85:
                q_score += 7.0
                q_signals.append("HIGH_CASH_CONVERSION_CFO_PAT")
            elif cfo_pat >= 0.65:
                q_score += 4.0
        elif cfo > 0:
            q_score += 4.0

        promoter = float(item.get("promoter_holding") or 0.0)
        pledge = float(item.get("pledged_pct") or item.get("pledge") or 0.0)
        if promoter >= 50.0 and pledge <= 5.0:
            q_score += 6.0
            q_signals.append("STRONG_UNENCUMBERED_PROMOTER_SKIN")
        elif promoter >= 40.0 and pledge <= 15.0:
            q_score += 3.0

        de = float(item.get("debt_to_equity") or item.get("de_ratio") or 0.0)
        if de <= 0.35:
            q_score += 4.0
            q_signals.append("CONSERVATIVE_BALANCE_SHEET")
        elif de <= 0.70:
            q_score += 2.0

        q_score = min(25.0, round(q_score, 1))

        # 2. Growth Pillar (Max 25 pts)
        g_score = 0.0
        g_signals = []

        sales_growth = float(item.get("sales_growth_3yr") or item.get("sales_growth_5yr") or item.get("revenue_growth") or 0.0)
        if sales_growth >= 20.0:
            g_score += 10.0
            g_signals.append("HIGH_SALES_GROWTH_OVER_20")
        elif sales_growth >= 12.0:
            g_score += 6.0

        pat_growth = float(item.get("pat_growth_3yr") or item.get("pat_growth_5yr") or item.get("pat_growth_latest") or 0.0)
        if pat_growth >= 25.0:
            g_score += 10.0
            g_signals.append("ROBUST_PAT_GROWTH_OVER_25")
        elif pat_growth >= 15.0:
            g_score += 6.0

        # Operating leverage check (Jaw effect: PAT growth > Sales growth)
        if pat_growth > sales_growth and sales_growth >= 10.0:
            g_score += 5.0
            g_signals.append("POSITIVE_JAW_OPERATING_LEVERAGE")

        g_score = min(25.0, round(g_score, 1))

        # 3. Longevity Pillar (Max 25 pts)
        l_score = 0.0
        l_signals = []

        mcap = float(item.get("market_cap") or item.get("market_cap_cr") or 5000.0)
        if mcap < 5000.0:
            l_score += 12.0
            l_signals.append("EXTREME_100X_MCAP_HEADROOM")
        elif mcap < 15000.0:
            l_score += 9.0
            l_signals.append("LARGE_MULTIBAGGER_MCAP_HEADROOM")
        elif mcap < 35000.0:
            l_score += 5.0
        else:
            l_score += 2.0

        # High ROCE durability acts as moat proxy
        if roce >= 25.0:
            l_score += 8.0
            l_signals.append("DEEP_MOAT_ROCE_COMPOUNDER")
        elif roce >= 18.0:
            l_score += 5.0

        # Clean longevity bonus
        if promoter >= 55.0 and de <= 0.2:
            l_score += 5.0
            l_signals.append("MULTIDECADE_SURVIVABILITY")

        l_score = min(25.0, round(l_score, 1))

        # 4. Price / Favorable Valuation Pillar (Max 25 pts)
        p_score = 0.0
        p_signals = []

        pe = float(item.get("pe_ratio") or item.get("pe") or 25.0)
        growth_for_peg = max(5.0, pat_growth if pat_growth > 0 else sales_growth)
        peg = round(pe / growth_for_peg, 2)

        if peg <= 1.0 and peg > 0:
            p_score = 25.0
            p_signals.append("PRISTINE_QGLP_PEG_UNDER_1")
        elif peg <= 1.5:
            p_score = 18.0
            p_signals.append("ATTRACTIVE_GARP_VALUATION")
        elif peg <= 2.2:
            p_score = 10.0
            p_signals.append("FAIR_VALUATION")
        else:
            p_score = 2.0
            p_signals.append("ELEVATED_VALUATION_PREMIUM")

        total_qglp = round(q_score + g_score + l_score + p_score, 1)

        if total_qglp >= 80.0:
            verdict = "PRISTINE_QGLP_100X_CANDIDATE"
            recommendation = "HIGH_CONVICTION_MULTIBAGGER_ACCUMULATE"
        elif total_qglp >= 65.0:
            verdict = "HIGH_QUALITY_QGLP_COMPOUNDER"
            recommendation = "COMPOUNDER_WATCHLIST_ACCUMULATE"
        elif total_qglp >= 45.0:
            verdict = "MODERATE_QGLP_WATCHLIST"
            recommendation = "MONITOR_FOR_BETTER_VALUATION_OR_GROWTH"
        else:
            verdict = "REJECTED_FAILS_QGLP_CRITERIA"
            recommendation = "DO_NOT_CHASE"

        return {
            "symbol": clean_sym,
            "qglp_total_score": total_qglp,
            "qglp_verdict": verdict,
            "recommendation": recommendation,
            "pillar_breakdown": {
                "quality_score": q_score,
                "growth_score": g_score,
                "longevity_score": l_score,
                "price_score": p_score,
            },
            "metrics": {
                "roce": roce,
                "sales_growth": sales_growth,
                "pat_growth": pat_growth,
                "peg_ratio": peg,
                "market_cap_cr": mcap,
                "debt_to_equity": de,
                "promoter_holding": promoter,
            },
            "signals": q_signals + g_signals + l_signals + p_signals,
            "methodology_note": (
                "Motilal Oswal QGLP Framework (Raamdeo Agrawal): 25 pts Quality (ROCE, CFO/PAT, low D/E, unencumbered promoter), "
                "25 pts Growth (Sales/PAT CAGR, Jaw effect), 25 pts Longevity (MCap headroom, moat stability), "
                "25 pts Price (PEG ratio discipline)."
            )
        }


InstitutionalMultibaggerEngine.evaluate_raamdeo_agrawal_qglp = RaamdeoAgrawalQGLPScorer.evaluate_qglp

class MungerInversionSentinel:
    """Charlie Munger Inversion-First Disqualification Sentinel (Phase 193).

    Derived from Charlie Munger's foundational doctrine: 'Invert, always invert.'
    Before scoring upside growth potential, aggressively interrogates and eliminates
    the 6 fatal corporate failure modes that cause permanent capital destruction:
      1. Excessive Financial Leverage (Debt/Equity > 0.50x industrial, > 0.35x smallcap).
      2. Working Capital Suffocation / Overtrading (Cash-to-Cash cycle elongating > 25 days YoY with CFO < 0).
      3. Forensic Manipulation Red Flags (Beneish M-Score > -1.78 or auditor qualification/resignation).
      4. Encumbered Promoter Skin (Pledged promoter holding > 15.0%).
      5. Negative Capital Spread / Value Destruction (ROCE < 12.0% falling below borrowing cost).
      6. Sovereign Regulatory / Price-Control Trap (Vulnerability to state price caps, export duties, or subsidy freezes).

    Status Classifications:
      - PRISTINE_INVERSION_PASS (0 killers triggered, score = 100.0)
      - CONDITIONAL_INVERSION_WARNING (1 minor killer, score = 65.0 - 75.0, 25% sizing haircut)
      - FATAL_INVERSION_DISQUALIFICATION (>= 2 killers or severe fraud/debt, score = 0.0, vetoed)
    """

    @classmethod
    def evaluate_inversion(cls, item: Dict[str, Any], objective: str = "MULTIBAGGER") -> Dict[str, Any]:
        """Evaluates whether an equity candidate survives Munger's inversion screen."""
        clean_sym = str(item.get("symbol", "")).upper().replace(".NS", "").replace(".BO", "")
        killers_triggered = []
        warnings = []
        score = 100.0

        de = float(item.get("debt_to_equity") or item.get("de_ratio") or 0.0)
        mcap = float(item.get("market_cap") or item.get("market_cap_cr") or 5000.0)
        de_limit = 0.35 if mcap < 3000.0 else 0.60
        if de > de_limit:
            killers_triggered.append(f"EXCESSIVE_FINANCIAL_LEVERAGE: D/E {de:.2f} exceeds {de_limit:.2f} ceiling")
            score -= 30.0

        # 2. Working Capital Suffocation & Overtrading Trap (Dr. Anil Lamba & Munger)
        cfo = float(item.get("cfo_last_year") or item.get("cfo") or 0.0)
        pat = float(item.get("net_profit_last_year") or item.get("pat") or item.get("pat_latest") or 0.0)
        ccc_delta = float(item.get("ccc_delta_yoy") or item.get("cash_cycle_delta") or 0.0)
        if ccc_delta > 25.0 and cfo < 0 and pat > 0:
            killers_triggered.append(f"WORKING_CAPITAL_SUFFOCATION: CCC elongated +{ccc_delta:.0f}d with negative CFO")
            score -= 35.0
        elif ccc_delta > 30.0:
            warnings.append(f"WORKING_CAPITAL_ELONGATION: CCC stretched +{ccc_delta:.0f} days YoY")
            score -= 15.0

        # 3. Forensic Manipulation Red Flags
        beneish_m = float(item.get("beneish_m_score") or item.get("m_score") or -2.5)
        auditor_flag = bool(item.get("auditor_resignation") or item.get("auditor_qualification"))
        if beneish_m > -1.78:
            killers_triggered.append(f"FORENSIC_MANIPULATION_RED_FLAG: Beneish M-Score {beneish_m:.2f} > -1.78")
            score -= 50.0
        if auditor_flag:
            killers_triggered.append("AUDITOR_RESIGNATION_OR_QUALIFICATION_FATAL_VETO")
            score -= 50.0

        # 4. Encumbered Promoter Skin
        pledge = float(item.get("pledged_pct") or item.get("pledge") or 0.0)
        if pledge > 15.0:
            killers_triggered.append(f"ENCUMBERED_PROMOTER_SKIN: Pledged shares {pledge:.1f}% exceeds 15% threshold")
            score -= 25.0
        elif pledge > 5.0:
            warnings.append(f"MODERATE_PLEDGE_WARNING: {pledge:.1f}% pledged")
            score -= 10.0

        # 5. Negative Capital Spread / Value Destruction
        roce_raw = item.get("roce_latest") if item.get("roce_latest") is not None else (
            item.get("roce") if item.get("roce") is not None else item.get("roce_3yr")
        )
        if roce_raw is not None:
            roce = float(roce_raw)
            if roce < 12.0 and objective != "TURNAROUND":
                killers_triggered.append(f"NEGATIVE_CAPITAL_SPREAD: ROCE {roce:.1f}% fails 12.0% cost-of-capital hurdle")
                score -= 25.0
            elif roce < 12.0 and objective == "TURNAROUND":
                warnings.append(f"TURNAROUND_DEPRESSED_ROCE: ROCE {roce:.1f}% permitted under turnaround recovery context")
                score -= 10.0
        else:
            warnings.append("UNOBSERVED_CAPITAL_SPREAD: ROCE unavailable in payload")

        # 6. Sovereign Regulatory / Price-Cap Trap (The Alibaba Lesson)
        sector = str(item.get("sector") or item.get("industry") or "").upper().strip()
        has_sovereign_cap = bool(item.get("sovereign_price_cap") or item.get("regulatory_price_control"))
        if has_sovereign_cap or any(k in sector for k in ["FERTILIZER", "SUGAR_SUBSIDY", "PRICE_CONTROLLED_UTILITY"]):
            warnings.append(f"SOVEREIGN_REGULATORY_CAP: Sector '{sector}' subject to state pricing interventions")
            score -= 15.0

        score = max(0.0, round(score, 1))

        if len(killers_triggered) == 0 and len(warnings) == 0 and score >= 90.0:
            status = "PRISTINE_INVERSION_PASS"
            passed = True
        elif len(killers_triggered) <= 1 and score >= 50.0:
            status = "CONDITIONAL_INVERSION_WARNING"
            passed = True
        else:
            status = "FATAL_INVERSION_DISQUALIFICATION"
            passed = False

        return {
            "symbol": clean_sym,
            "inversion_passed": passed,
            "inversion_status": status,
            "inversion_score": score,
            "fatal_killers_triggered": killers_triggered,
            "warnings": warnings,
            "killer_count": len(killers_triggered),
            "objective_context": objective,
            "core_munger_axiom": "Invert, always invert. Solve problems backwards by eliminating permanent capital loss hazards first.",
        }


InstitutionalMultibaggerEngine.evaluate_munger_inversion = MungerInversionSentinel.evaluate_inversion


class BasantMaheshwariGrowthSentinel:
    """Basant Maheshwari Growth & Sieve Sentinel (Phase 194).
    
    Codifies the core doctrines from 'The Thoughtful Investor':
    1. 'Sales growth is the mother of all growth': Earnings growth without top-line
       volume growth (>20-25%) is low-quality margin expansion.
    2. Asset-Light vs Asset-Heavy Maintenance Sieve: Sifts maintenance drag (depreciation/CFO)
       from productive expansion capex (CWIP).
    3. Strict Scoping: Exempts Turnarounds, Deep Value, and BFSI from manufacturing metrics.
    """

    @classmethod
    def evaluate_growth_moat(
        cls,
        item: Dict[str, Any],
        objective: str = "MULTIBAGGER"
    ) -> Dict[str, Any]:
        """Evaluates whether candidate clears Basant Maheshwari's sales and capital sieve."""
        clean_sym = str(item.get("symbol", "")).upper().replace(".NS", "").replace(".BO", "")
        sec_upper = str(item.get("sector") or item.get("industry") or "").upper()
        is_bfsi = any(k in sec_upper for k in ["BANK", "FINANCIAL", "NBFC", "BFSI", "INSURANCE"])
        is_turnaround = str(objective).upper() == "TURNAROUND" or str(item.get("strategy_type", "")).upper() == "TURNAROUND"

        sales_cagr = float(item.get("sales_growth_3yr") or item.get("sales_cagr_3yr") or 0.0)
        pat_cagr = float(item.get("pat_growth_3yr") or item.get("pat_cagr_3yr") or 0.0)
        cfo = float(item.get("cfo_last_year") or item.get("cfo") or 0.0)
        deprec = float(item.get("depreciation_last_year") or item.get("depreciation") or 0.0)
        capex = float(item.get("capex_last_year") or item.get("capex") or 0.0)
        cwip = float(item.get("cwip") or 0.0)

        flags = []
        is_exempt = is_bfsi or is_turnaround

        if is_exempt:
            moat_status = "EXEMPT_NON_MANUFACTURING_OR_TURNAROUND"
            moat_multiplier = 1.00
            maint_drag = 0.0
        else:
            maint_drag = (deprec / cfo) if cfo > 0 else 0.0
            is_gigafactory = (cwip > 0.35 * max(1.0, capex) and sales_cagr >= 15.0)

            if sales_cagr >= 20.0:
                moat_status = "PRISTINE_SECULAR_GROWTH_COMPOUNDER"
                moat_multiplier = 1.00
            elif sales_cagr >= 12.0:
                moat_status = "MODERATE_VOLUME_EXPANSION"
                moat_multiplier = 0.90
            elif pat_cagr >= 25.0 and sales_cagr < 10.0:
                moat_status = "UNSUSTAINABLE_MARGIN_EXPANSION_TRICK"
                moat_multiplier = 0.70
                flags.append(f"PAT CAGR +{pat_cagr:.1f}% backed by only +{sales_cagr:.1f}% Sales CAGR")
            else:
                moat_status = "SUBDUED_TOPLINE_GROWTH"
                moat_multiplier = 0.80

            if is_gigafactory:
                flags.append(f"EXPANSION_GIGAFACTORY_SUPERCYCLE: CWIP ₹{cwip:.1f}Cr indicates productive capacity creation")
            elif maint_drag > 0.75 and sales_cagr < 10.0:
                flags.append(f"ASSET_HEAVY_MAINTENANCE_SINK: Depreciation consumes {maint_drag*100:.0f}% of CFO")
                moat_multiplier = min(moat_multiplier, 0.75)

        return {
            "symbol": clean_sym,
            "sales_growth_3yr": sales_cagr,
            "pat_growth_3yr": pat_cagr,
            "moat_status": moat_status,
            "moat_multiplier": moat_multiplier,
            "maintenance_drag_ratio": round(maint_drag, 2),
            "is_exempt": is_exempt,
            "flags": flags,
            "axiom": "Sales growth is the mother of all growth. True compounders expand volume and pricing, not just accounting margins."
        }


InstitutionalMultibaggerEngine.evaluate_basant_maheshwari_growth_moat = BasantMaheshwariGrowthSentinel.evaluate_growth_moat



class AssetLightDenominatorNormalizer:
    """Asset-Light ROCE Denominator Normalizer & Sovereign Capex Sieve (Phase 195).

    Resolves the 'Asset-Light Ratio Trap':
    In standard accounting, ROCE = EBIT / Capital Employed.
    Software/consulting firms have near-zero physical assets, so ROCE artificially
    explodes to 60%-130% even with sluggish topline sales growth. Meanwhile, heavy
    capital goods, defense, and power companies have massive plants, bounding ROCE
    between 22% and 38% despite locked-in 5-year sovereign backlogs.

    This normalizer:
    1. Computes Capital Intensity = (Fixed Assets + Working Capital) / Revenue.
    2. Sifts 'Asset-Light Denominator Distortion' from 'Pristine Secular Compounders'.
    3. Rewards heavy capital compounders operating at high asset turns.
    4. Exempts BFSI (which operates on regulatory capital adequacy) and Turnarounds.
    """

    @classmethod
    def evaluate_capital_intensity(
        cls,
        item: Dict[str, Any],
        objective: str = "MULTIBAGGER"
    ) -> Dict[str, Any]:
        clean_sym = str(item.get("symbol", "")).upper().replace(".NS", "").replace(".BO", "")
        sec_upper = str(item.get("sector") or item.get("industry") or "").upper()
        is_bfsi = any(k in sec_upper for k in ["BANK", "FINANCIAL", "NBFC", "BFSI", "INSURANCE"])
        is_turnaround = str(objective).upper() == "TURNAROUND" or str(item.get("strategy_type", "")).upper() == "TURNAROUND"

        if is_bfsi or is_turnaround:
            return {
                "symbol": clean_sym,
                "status": "EXEMPT_BFSI_OR_TURNAROUND",
                "capital_intensity": None,
                "normalized_roce_multiplier": 1.00,
                "flags": [],
                "is_exempt": True
            }

        fixed_assets = float(item.get("fixed_assets") or item.get("net_block") or 0.0)
        working_cap = float(item.get("working_capital") or item.get("working_cap") or 0.0)
        rev = float(item.get("revenue") or item.get("sales") or item.get("ttm_revenue") or 0.0)
        raw_roce = float(item.get("roce") or item.get("roce_pct") or 0.0)
        sales_cagr = float(item.get("sales_growth_3yr") or item.get("sales_cagr_3yr") or 0.0)
        fcf = float(item.get("fcf_last_year") or item.get("fcf") or 0.0)
        pat = float(item.get("pat_last_year") or item.get("pat") or 0.0)

        fcf_pat_ratio = (fcf / pat) if pat > 0 else 0.0
        cap_intensity = (fixed_assets + working_cap) / rev if rev > 0 else 0.50

        flags = []
        multiplier = 1.00
        status = "STANDARD_CAPITAL_STRUCTURE"

        # Asset-light classification
        if cap_intensity <= 0.20:  # Phase 197 I3: inclusive boundary (was strictly <)
            if raw_roce > 45.0:
                if sales_cagr >= 20.0 and fcf_pat_ratio >= 0.70:
                    status = "PRISTINE_ASSET_LIGHT_COMPOUNDER"
                    multiplier = 1.00
                    flags.append("Pristine Asset-Light Compounder: High ROCE verified by >20% Sales CAGR & >70% FCF conversion")
                elif sales_cagr < 10.0:
                    status = "ASSET_LIGHT_DENOMINATOR_DISTORTION"
                    multiplier = 0.80
                    flags.append(f"Asset-Light Denominator Distortion: ROCE {raw_roce:.1f}% inflated by tiny asset base with sluggish sales (+{sales_cagr:.1f}%)")
                else:
                    status = "MODERATE_ASSET_LIGHT_GROWTH"
                    multiplier = 0.90
        # Capital-intensive sovereign/industrial classification
        elif cap_intensity >= 0.40:
            if raw_roce >= 22.0 and sales_cagr >= 15.0:
                status = "SOVEREIGN_CAPEX_CHAMPION"
                multiplier = 1.05
                flags.append(f"Sovereign Capex Champion: Robust {raw_roce:.1f}% ROCE on substantial physical capital base (+{sales_cagr:.1f}% Sales CAGR)")

        return {
            "symbol": clean_sym,
            "status": status,
            "capital_intensity": round(cap_intensity, 2),
            "raw_roce": raw_roce,
            "sales_growth_3yr": sales_cagr,
            "normalized_roce_multiplier": multiplier,
            "flags": flags,
            "is_exempt": False
        }


class SectorOrderBookOrVelocitySieve:
    """Contextual Order-Book vs. Consumer Velocity Sieve (Phase 195).

    Eliminates the 'Universal Book-to-Bill Trap':
    Order books exist ONLY in EPC, Defence, Capital Goods, and Infrastructure.
    Applying an order book requirement to Retail, FMCG, CDMO, or Banking blindly
    disqualifies world-class compounders.

    This sieve contextually routes:
    - EPC/Defence/Capital Goods -> Evaluates Book-to-Bill (>1.5x) and Burn Rate (kappa >= 0.20).
    - Retail/FMCG/Consumer/Pharma -> Evaluates Inventory Turnover Velocity (>= 4.0x) and CCC (<= 60 days).
    - BFSI -> Evaluates Credit Cost (<= 1.2%) and NIM (>= 3.0%).
    """

    @classmethod
    def evaluate_sector_pipeline_velocity(
        cls,
        item: Dict[str, Any]
    ) -> Dict[str, Any]:
        clean_sym = str(item.get("symbol", "")).upper().replace(".NS", "").replace(".BO", "")
        sec_upper = str(item.get("sector") or item.get("industry") or "").upper()

        is_order_book_sector = any(k in sec_upper for k in [
            "DEFENCE", "DEFENSE", "SHIPBUILDING", "RAILWAY", "POWER", "CAPITAL GOODS",
            "INFRASTRUCTURE", "ENGINEERING", "EPC", "CONSTRUCTION"
        ])
        is_consumer_pharma = any(k in sec_upper for k in [
            "RETAIL", "FMCG", "CONSUMER", "PHARMA", "HEALTHCARE", "CHEMICAL", "AUTO"
        ])
        is_bfsi = any(k in sec_upper for k in [
            "BANK", "FINANCIAL", "NBFC", "BFSI", "INSURANCE"
        ])

        flags = []
        status = "PASSED"
        velocity_score = 100.0

        if is_order_book_sector:
            order_book = float(item.get("order_book") or item.get("backlog") or 0.0)
            rev = float(item.get("revenue") or item.get("sales") or item.get("ttm_revenue") or 0.0)
            burn_rate = float(item.get("order_book_burn_rate") or item.get("burn_rate") or 0.0)

            if rev > 0 and order_book > 0:
                book_to_bill = order_book / rev
                if book_to_bill >= 2.0:
                    status = "ROBUST_SOVEREIGN_BACKLOG"
                    flags.append(f"Multi-Year Backlog: Book-to-Bill {book_to_bill:.1f}x guarantees multi-year revenue visibility")
                elif book_to_bill < 1.0:
                    status = "DEPLETED_ORDER_BOOK"
                    velocity_score -= 15.0
                    flags.append(f"Depleted Backlog: Book-to-Bill {book_to_bill:.1f}x indicates weakening order pipeline")
            elif burn_rate > 0 and burn_rate < 0.20:
                status = "STAGNANT_EXECUTION_BURN_RATE"
                velocity_score -= 15.0
                flags.append(f"Execution Bottleneck: Order book burn rate {burn_rate:.2f} < 0.20 floor")
        elif is_consumer_pharma:
            inv_turnover = float(item.get("inventory_turnover") or item.get("inv_turns") or 0.0)

            if inv_turnover >= 6.0:
                status = "RAPID_INVENTORY_VELOCITY"
                flags.append(f"High Consumer Velocity: Inventory turns {inv_turnover:.1f}x indicates strong product pull")
            elif inv_turnover > 0 and inv_turnover < 2.5:
                status = "INVENTORY_STAGNATION"
                velocity_score -= 10.0
                flags.append(f"Inventory Glut: Turns {inv_turnover:.1f}x indicates sluggish distribution channel")
        elif is_bfsi:
            status = "BFSI_REGULATORY_CAPITAL_MODE"
            flags.append("BFSI Mode: Order-book and inventory metrics bypassed; governed by Capital Adequacy and NIM")
        else:
            status = "GENERAL_SECTOR_PASSED"

        return {
            "symbol": clean_sym,
            "status": status,
            "velocity_score": max(0.0, min(100.0, velocity_score)),
            "is_order_book_sector": is_order_book_sector,
            "is_consumer_pharma": is_consumer_pharma,
            "is_bfsi": is_bfsi,
            "flags": flags
        }


class AntiSpuriousIntermarketGuard:
    """Anti-Spurious Cross-Asset & Retail Derivative Quarantine (Phase 195).

    Eliminates retail indicator fallacies and spurious intermarket claims:
    1. Prohibits inferring index direction from low-weight or non-constituent stocks
       (e.g., claiming Bank Nifty follows Asian Paints or Nifty follows only TCS).
    2. Rejects single 3-minute opening candle trend extrapolation as high-whipsaw noise.
    3. Reaffirms that derivative options are negative-sum friction, protecting cash equity
       compounding capital.
    """

    INDEX_CONSTITUENT_WEIGHTS = {
        "NIFTY_50": {
            "HDFCBANK": 11.5,
            "RELIANCE": 9.2,
            "ICICIBANK": 7.8,
            "INFY": 5.4,
            "TCS": 3.8,
            "ITC": 3.7,
            "LT": 3.6,
            "AXISBANK": 3.1,
            "SBIN": 2.9,
            "BHARTIARTL": 2.8,
        },
        "BANK_NIFTY": {
            "HDFCBANK": 29.5,
            "ICICIBANK": 24.0,
            "SBIN": 10.2,
            "KOTAKBANK": 9.8,
            "AXISBANK": 9.5,
            "INDUSINDBK": 5.5,
        },
        # Phase 197 — C4: NIFTY_DEFENCE added (approximate NSE free-float weights).
        # Previously ALL defence stocks returned FATAL_SPURIOUS_VETO because
        # only NIFTY_50 and BANK_NIFTY were registered.
        "NIFTY_DEFENCE": {
            "HAL": 19.2,
            "BEL": 12.1,
            "COCHINSHIP": 9.8,
            "GRSE": 9.1,
            "MAZDOCK": 8.3,
            "BHEL": 6.5,
            "BEML": 5.2,
            "PARAS": 3.8,
            "DATAPATT": 3.2,
            "MTAR": 2.8,
        },
        # Phase 197 — C4: NIFTY_IT added (approximate NSE free-float weights).
        "NIFTY_IT": {
            "TCS": 18.3,
            "INFY": 15.1,
            "WIPRO": 12.0,
            "HCLTECH": 11.2,
            "TECHM": 9.8,
            "LTTS": 5.1,
            "COFORGE": 4.2,
            "PERSISTENT": 3.9,
            "MPHASIS": 3.1,
            "OFSS": 2.8,
        },
    }

    @classmethod
    def validate_intermarket_transmission(
        cls,
        driver_symbol: str,
        target_index: str = "NIFTY_50"
    ) -> Dict[str, Any]:
        driver = driver_symbol.upper().replace(".NS", "").replace(".BO", "")
        index = target_index.upper()

        weights = cls.INDEX_CONSTITUENT_WEIGHTS.get(index, {})
        weight = weights.get(driver, 0.0)

        is_constituent = driver in weights
        is_dominant = weight >= 8.0

        if not is_constituent:
            status = "SPURIOUS_NON_CONSTITUENT_CLAIM"
            verdict = "FATAL_SPURIOUS_VETO"
            reason = f"{driver} has 0.0% weight in {index}. Linking {index} direction to {driver} is an empirical fallacy."
        elif not is_dominant:
            status = "SUBORDINATE_WEIGHT_CORRELATE"
            verdict = "INSUFFICIENT_INDEX_LEVERAGE"
            reason = f"{driver} carries only {weight:.1f}% weight in {index}; cannot dictate index direction against banking/energy clusters."
        else:
            status = "LEGITIMATE_MACRO_HEAVYWEIGHT"
            verdict = "VALID_TRANSMISSION_DRIVER"
            reason = f"{driver} carries {weight:.1f}% weight in {index}; verified transmission heavyweight."

        return {
            "driver_symbol": driver,
            "target_index": index,
            "index_weight_pct": weight,
            "is_constituent": is_constituent,
            "is_dominant_driver": is_dominant,
            "status": status,
            "verdict": verdict,
            "reason": reason
        }


InstitutionalMultibaggerEngine.evaluate_capital_intensity = AssetLightDenominatorNormalizer.evaluate_capital_intensity
InstitutionalMultibaggerEngine.evaluate_sector_pipeline_velocity = SectorOrderBookOrVelocitySieve.evaluate_sector_pipeline_velocity
InstitutionalMultibaggerEngine.validate_intermarket_transmission = AntiSpuriousIntermarketGuard.validate_intermarket_transmission



class InstitutionalDealFloorSentinel:
    """Institutional Deal-to-Valuation Floor Bridge (Phase 196).

    Codifies the 'Institutional Valuation Anchor Floor' doctrine:
    When marquee institutional investors, sovereign wealth funds, or global strategic
    partners inject substantial capital (e.g. preferential allotments like MUFG into
    Shriram Finance at ₹840.93 per share), that transaction price establishes a validated
    institutional valuation anchor floor.

    Capabilities:
    1. Downside Cushion Calculation:
       Downside Risk to Floor = ((Current Price - Floor Price) / Current Price) * 100%
    2. Active Floor Cushion (< 8.0%):
       Awards +10 point valuation safety bonus for Value Buying & SIP models.
    3. Structural Floor Breach:
       If price falls below institutional floor by > 5%, flags BROKEN_INSTITUTIONAL_FLOOR_WARNING
       (signaling severe governance or structural thesis impairment).
    """

    KNOWN_DEAL_FLOORS: Dict[str, Dict[str, Any]] = {
        "SHRIRAMFIN": {
            "floor_price": 840.93,
            "investor": "Mitsubishi UFJ Financial Group (MUFG)",
            "stake_pct": 20.0,
            "deal_value_inr_cr": 39618.0,
            "date": "2026-Q1",
            "status": "ACTIVE_INSTITUTIONAL_VALUATION_ANCHOR_FLOOR"
        }
    }

    @classmethod
    def evaluate_deal_floor(
        cls,
        symbol: str,
        current_price: float,
        custom_floor_price: Optional[float] = None
    ) -> Dict[str, Any]:
        clean_sym = symbol.upper().replace(".NS", "").replace(".BO", "").strip()

        deal_info = cls.KNOWN_DEAL_FLOORS.get(clean_sym, {})
        floor_price = custom_floor_price or deal_info.get("floor_price")

        if not floor_price or floor_price <= 0.0 or current_price <= 0.0:
            return {
                "symbol": clean_sym,
                "has_institutional_floor": False,
                "floor_price": None,
                "downside_cushion_pct": None,
                "status": "NO_ACTIVE_DEAL_FLOOR",
                "valuation_floor_multiplier": 1.00,
                "flags": []
            }

        cushion_pct = ((current_price - floor_price) / current_price) * 100.0
        flags = []
        multiplier = 1.00

        if current_price >= floor_price:
            if cushion_pct <= 8.0:
                status = "ACTIVE_INSTITUTIONAL_VALUATION_ANCHOR_FLOOR"
                multiplier = 1.15
                flags.append(
                    f"Institutional Valuation Floor: CMP ₹{current_price:.2f} is within {cushion_pct:.1f}% of institutional floor (₹{floor_price:.2f}). Downside heavily cushioned."
                )
            elif cushion_pct <= 20.0:
                status = "MODERATE_DEAL_FLOOR_CUSHION"
                multiplier = 1.05
                flags.append(
                    f"Moderate Deal Cushion: CMP ₹{current_price:.2f} is {cushion_pct:.1f}% above institutional floor (₹{floor_price:.2f})."
                )
            else:
                status = "EXTENDED_ABOVE_DEAL_FLOOR"
                multiplier = 1.00
        else:
            pct_below = abs(cushion_pct)
            if pct_below > 5.0:
                status = "BROKEN_INSTITUTIONAL_FLOOR_WARNING"
                multiplier = 0.80
                flags.append(
                    f"Broken Institutional Floor Warning: CMP ₹{current_price:.2f} is {pct_below:.1f}% BELOW institutional entry price (₹{floor_price:.2f}). Structural thesis risk."
                )
            else:
                status = "MARGINAL_FLOOR_TEST"
                multiplier = 0.95

        return {
            "symbol": clean_sym,
            "has_institutional_floor": True,
            "floor_price": round(floor_price, 2),
            "current_price": round(current_price, 2),
            "downside_cushion_pct": round(cushion_pct, 2),
            "investor": deal_info.get("investor", "Institutional Strategic Partner"),
            "status": status,
            "valuation_floor_multiplier": multiplier,
            "flags": flags
        }


InstitutionalMultibaggerEngine.evaluate_deal_floor = InstitutionalDealFloorSentinel.evaluate_deal_floor


class PromoterDecouplingSentinel:
    """Phase 208: Dynamic Market-Cap Scaled Governance & Promoter Decoupling Sentinel."""

    @classmethod
    def evaluate_promoter_decoupling_and_governance(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        """Evaluates promoter decoupling, key-person risk, and governance scaled dynamically by market capitalization.

        Microcap scaling rule:
        - Sub-Rs 1,000 Cr: High promoter skin in the game (holding >= 50%, pledge <= 10%) is rewarded. Absence of independent CXO layer is NOT penalized.
        - Rs 1,000 Cr - Rs 3,000 Cr: Requires emerging tier-2 management or professional CFO.
        - Above Rs 3,000 Cr: Full institutional CXO delegation and Tier-1 ERP implementation required.
        """
        clean_sym = str(item.get("symbol", "UNKNOWN")).upper().strip()
        raw_mcap = item.get("market_cap") if item.get("market_cap") is not None else item.get("market_cap_cr")
        mcap = float(raw_mcap) if raw_mcap is not None else 500.0
        if mcap > 5_000_000.0:
            mcap = round(mcap / 10_000_000.0, 2)
        raw_prom = item.get("promoter_holding") if item.get("promoter_holding") is not None else item.get("promoter_holding_pct")
        prom_hold = float(raw_prom) if raw_prom is not None else 0.0
        raw_pl = item.get("pledged_pct") if item.get("pledged_pct") is not None else item.get("promoter_pledge_pct")
        pledge_pct = float(raw_pl) if raw_pl is not None else 0.0
        cxo_count = int(item.get("non_promoter_cxo_count") or item.get("independent_cxo_count") or (1 if mcap < 1000.0 else 0))
        has_tier1_erp = bool(item.get("tier1_erp_verified") or item.get("has_erp") or (mcap < 1000.0))
        personal_guarantees = bool(item.get("promoter_personal_guarantees", False))

        flags = []

        if mcap <= 1000.0:
            if prom_hold >= 50.0 and pledge_pct <= 10.0:
                score = 85.0
                status = "HIGH_CONVICTION_FOUNDER_LED_MICROCAP"
                multiplier = 1.05
                flags.append(f"Founder Skin in Game: {prom_hold:.1f}% promoter holding with {pledge_pct:.1f}% pledge. Lean operational hierarchy permitted for Mcap Rs {mcap:.0f}Cr.")
            else:
                score = 60.0
                status = "DILUTED_OR_PLEDGED_MICROCAP_CAUTION"
                multiplier = 0.90
                flags.append(f"Microcap Governance Caution: Holding {prom_hold:.1f}%, Pledge {pledge_pct:.1f}%.")
        elif mcap <= 3000.0:
            score = 70.0
            if cxo_count >= 1:
                score += 15.0
                status = "EMERGING_INSTITUTIONAL_DECOUPLING"
                multiplier = 1.05
                flags.append("Emerging Institutionalization: Independent CXO layer active.")
            else:
                status = "KEY_PERSON_DEPENDENCY_CAUTION"
                multiplier = 0.95
                flags.append(f"Key-Person Caution: Rs {mcap:.0f}Cr firm lacks non-promoter KMP delegation.")
        else:
            score = 75.0
            if cxo_count >= 2 and has_tier1_erp:
                score += 15.0
                status = "INSTITUTIONAL_GRADE_DECOUPLED_GOVERNANCE"
                multiplier = 1.10
                flags.append("Institutional Governance: Tier-1 ERP and multi-CXO leadership verified.")
            else:
                status = "GOVERNANCE_LAG_FOR_SCALE"
                multiplier = 0.90
                flags.append(f"Institutionalization Lag: Rs {mcap:.0f}Cr firm lacks complete CXO or ERP decentralization.")

        if personal_guarantees and mcap > 1000.0:
            multiplier = min(multiplier, 0.90)
            flags.append("Promoter Personal Guarantees: Bank borrowings backed by founder personal assets.")

        return {
            "symbol": clean_sym,
            "market_cap_cr": round(mcap, 1),
            "decoupling_score": round(min(100.0, max(0.0, score)), 1),
            "status": status,
            "governance_multiplier": multiplier,
            "flags": flags
        }


InstitutionalMultibaggerEngine.evaluate_promoter_decoupling_and_governance = (
    PromoterDecouplingSentinel.evaluate_promoter_decoupling_and_governance
)
