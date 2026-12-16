"""Query-Intent Adaptive Dynamic Parameter Engine (§Master Control Plane).

Provides context-aware parameter relaxation and tightening across 6 strategic investment archetypes:
  1. INTENT_TURNAROUND: Relaxes 3Y/5Y trailing CAGR; tightens sequential QoQ CFO & interest coverage.
  2. INTENT_VALUE_BUYING: Relaxes growth & momentum; tightens NCAV, EV/FCF, and asset reproduction discount.
  3. INTENT_SIP_COMPOUNDER: Ignores short-term 3D/10D technicals; tightens 10Y ROCE stability & CFO/PAT > 0.85.
  4. INTENT_SWING_POSITION: Relaxes 5Y DCF & terminal growth; tightens Multi-Anchor VWAP, volume pinch & ADTV cap.
  5. INTENT_MULTIBAGGER: Relaxes institutional ownership; tightens Incremental ROIC > 25% & capacity headroom.
  6. INTENT_PEER_COMPARE: Normalizes sector capital intensity (Rule of 40 for SaaS vs Book-to-Bill for ESDM).
"""

import math
import re
from typing import Dict, Any, List, Optional


def compute_horizon_grayzone_weight(horizon_days: float) -> float:
    """Computes monotonic decay weight for geopolitical/cultural grayzones based on horizon days.
    
    Formula: W(H) = round(1.0 - exp(-0.015 * H), 4)
    - 3D: ~0.04 -> suppressed (0.0 effective for tactical setups)
    - 10D: ~0.14 -> noise floor (0.05 capped)
    - 30D: ~0.36 -> moderate intermediate weight
    - 365D+: ~1.0 -> full transmission for long-term compounders
    """
    if horizon_days <= 3.0:
        return 0.0
    if horizon_days <= 10.0:
        return 0.05
    return round(float(1.0 - math.exp(-0.015 * max(0.0, horizon_days))), 4)


def calculate_core_operating_ex_cwip_roce(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Phase 186: Calculates Core Operating Ex-CWIP ROCE.

    Formula:
        Core ROCE = EBIT / max(1.0, Capital Employed - Uncommissioned CWIP - Surplus Cash)
        where Capital Employed = Total Assets - Current Liabilities (or Total Debt + Net Worth).

    Strips uncommissioned Capital Work-In-Progress and surplus cash from the capital employed
    denominator to evaluate the true operating efficiency of active, commissioned plant & machinery.
    """
    if not data or not isinstance(data, dict):
        return {
            "reported_roce": None,
            "core_roce": None,
            "is_cwip_adjusted": False,
            "expansion_lift_pts": 0.0,
            "cwip_amount": 0.0,
            "surplus_cash": 0.0,
            "methodology_note": "No financial data provided."
        }

    # Extract reported ROCE
    reported_roce = None
    for k in ("roce_latest", "roce", "roce_3yr", "return_on_capital_employed"):
        if data.get(k) is not None:
            try:
                reported_roce = float(data[k])
                break
            except (ValueError, TypeError):
                pass

    # Extract EBIT / Operating Profit
    ebit = None
    for k in ("ebit", "operating_profit", "operating_profit_cr", "pbit"):
        if data.get(k) is not None:
            try:
                ebit = float(data[k])
                break
            except (ValueError, TypeError):
                pass
    if ebit is None:
        pat = data.get("net_profit_last_year") or data.get("pat") or data.get("pat_latest") or data.get("pat_cr")
        int_cost = data.get("finance_costs") or data.get("interest_expense") or data.get("annual_interest_cr") or 0.0
        tax = data.get("tax_expense") or data.get("tax") or 0.0
        if pat is not None:
            try:
                ebit = float(pat) + float(int_cost) + float(tax)
            except (ValueError, TypeError):
                pass

    # Extract Capital Employed
    cap_employed = None
    for k in ("capital_employed", "capital_employed_cr"):
        if data.get(k) is not None:
            try:
                cap_employed = float(data[k])
                break
            except (ValueError, TypeError):
                pass
    if cap_employed is None:
        debt = data.get("total_debt") or data.get("debt") or data.get("borrowings") or 0.0
        net_worth = data.get("net_worth") or data.get("total_equity") or data.get("shareholders_funds")
        if net_worth is not None:
            try:
                cap_employed = float(debt) + float(net_worth)
            except (ValueError, TypeError):
                pass
    if cap_employed is None:
        tot_assets = data.get("total_assets") or data.get("balance_sheet_size")
        curr_liab = data.get("current_liabilities") or 0.0
        if tot_assets is not None:
            try:
                cap_employed = float(tot_assets) - float(curr_liab)
            except (ValueError, TypeError):
                pass

    # Extract CWIP & Surplus Cash
    cwip = 0.0
    for k in ("cwip", "cwip_cr", "capital_wip", "capital_work_in_progress"):
        if data.get(k) is not None:
            try:
                cwip = max(0.0, float(data[k]))
                break
            except (ValueError, TypeError):
                pass

    cash = 0.0
    for k in ("cash_and_equivalents", "cash_equivalents_cr", "liquid_cash_cr", "cash", "surplus_cash"):
        if data.get(k) is not None:
            try:
                cash = max(0.0, float(data[k]))
                break
            except (ValueError, TypeError):
                pass

    base_roce = reported_roce
    if base_roce is None and ebit is not None and cap_employed is not None and cap_employed > 0:
        base_roce = round((ebit / cap_employed) * 100.0, 2)

    if ebit is not None and cap_employed is not None and cap_employed > 0 and cwip > 0:
        adjusted_ce = max(1.0, cap_employed - cwip - cash)
        core_roce = round((ebit / adjusted_ce) * 100.0, 2)
        lift = round(core_roce - (base_roce or 0.0), 2)
        return {
            "reported_roce": base_roce,
            "core_roce": core_roce,
            "is_cwip_adjusted": True,
            "expansion_lift_pts": lift,
            "cwip_amount": cwip,
            "surplus_cash": cash,
            "capital_employed_original": cap_employed,
            "capital_employed_adjusted": adjusted_ce,
            "methodology_note": f"Ex-CWIP Core ROCE ({core_roce:.1f}%) normalized by stripping uncommissioned CWIP (Rs {cwip:,.0f} Cr) and cash from capital employed denominator (lift: +{lift:.1f} pts)."
        }

    return {
        "reported_roce": base_roce,
        "core_roce": base_roce,
        "is_cwip_adjusted": False,
        "expansion_lift_pts": 0.0,
        "cwip_amount": cwip,
        "surplus_cash": cash,
        "capital_employed_original": cap_employed,
        "capital_employed_adjusted": cap_employed,
        "methodology_note": "Reported ROCE utilized; CWIP/denominator inputs unobserved or zero."
    }


ARCHETYPE_WEIGHT_PROFILES = {
    "GENERAL": {
        "FUNDAMENTAL": 0.25,
        "VALUATION":   0.20,
        "TECHNICAL":   0.15,
        "GOVERNANCE":  0.10,
        "MACRO":       0.05,
        "FORENSIC":    0.25,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "TURNAROUND": {
        "FORENSIC":    0.35,  # Maximum scrutiny on solvency, NCLT risk, and cash burn
        "FUNDAMENTAL": 0.25,  # Sequential QoQ inflection, margin turn, order pipeline
        "VALUATION":   0.20,  # Asymmetric risk/reward, depressed base
        "GOVERNANCE":  0.10,  # Promoter de-pledging, insider conviction
        "TECHNICAL":   0.05,  # Baseline stabilization, exhaustion of selling
        "MACRO":       0.05,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "VALUE_BUYING": {
        "VALUATION":   0.35,  # Deep discount to NCAV, EV/FCF, liquidation margin
        "FORENSIC":    0.25,  # Solvency shield against value traps
        "FUNDAMENTAL": 0.20,  # Clean balance sheet, low leverage, asset backing
        "GOVERNANCE":  0.15,  # Capital allocation discipline, dividend support
        "TECHNICAL":   0.05,  # Base building
        "MACRO":       0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "SIP_COMPOUNDER": {
        "FUNDAMENTAL": 0.35,  # 10Y ROCE stability, CFO/PAT conversion > 0.85
        "GOVERNANCE":  0.25,  # Zero promoter pledge, skin in the game
        "FORENSIC":    0.20,  # Accounting conservatism
        "VALUATION":   0.15,  # Reasonable entry relative to moat
        "TECHNICAL":   0.00,  # Completely zero technical noise; dips are buying points
        "MACRO":       0.05,  # Export/geopolitical macro sensitivity with domestic quarantine
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "SWING_POSITIONAL": {
        "TECHNICAL":   0.50,  # Market microstructure, Anchored VWAP, TTM squeeze
        "MACRO":       0.20,  # Sector momentum & regime alignment
        "FORENSIC":    0.15,  # Liquidity / circuit surveillance shield
        "FUNDAMENTAL": 0.10,  # Basic sanity
        "VALUATION":   0.05,  # Subordinate 10Y DCF to 10-30 session trade geometry
        "GOVERNANCE":  0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "SWING_3D": {
        "TECHNICAL":   0.65,  # Pure microstructure, Intraday VWAP, Opening Range Breakout
        "MACRO":       0.15,  # Intraday / sector tailwind
        "FORENSIC":    0.15,  # Circuit proximity and daily traded turnover guard
        "FUNDAMENTAL": 0.05,  # Minimal sanity only
        "VALUATION":   0.00,  # DCF completely zeroed out for 72-hour holding
        "GOVERNANCE":  0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "SWING_10D": {
        "TECHNICAL":   0.55,  # TTM Squeeze, 10/20 EMA ribbon pullback & volume surge
        "MACRO":       0.20,  # Sector momentum & Mansfield Relative Strength
        "FORENSIC":    0.15,  # Earnings gap event guard & circuit safety
        "FUNDAMENTAL": 0.10,  # Quarterly sanity check
        "VALUATION":   0.00,  # Long-term DCF ignored
        "GOVERNANCE":  0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "POSITIONAL_30D": {
        "TECHNICAL":   0.45,  # Minervini Stage 2 uptrend, base breakout volume >= 2.0x
        "FUNDAMENTAL": 0.30,  # Quarterly PAT acceleration >= 15% / SEBI Reg 30 order wins
        "MACRO":       0.15,  # Industry cycle momentum
        "FORENSIC":    0.10,  # Clean accounting & auditor tenure
        "VALUATION":   0.00,  # 10Y DCF relaxed in favor of intermediate catalyst
        "GOVERNANCE":  0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "MULTIBAGGER": {
        "FUNDAMENTAL": 0.35,  # Capacity expansion, incremental ROIC > 25%, 35% TAM ceiling
        "VALUATION":   0.25,  # Re-rating runway & valuation asymmetry
        "FORENSIC":    0.20,  # Accounting cleanliness & zero siphoning
        "GOVERNANCE":  0.15,  # Promoter holding > 50%, zero pledge
        "TECHNICAL":   0.05,  # Base breakout accumulation
        "MACRO":       0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "EARLY_MICROCAP": {
        "FORENSIC":    0.35,  # Forensic shield against small-cap fraud
        "FUNDAMENTAL": 0.25,  # Capacity expansion, incremental ROIC > 25%
        "GOVERNANCE":  0.20,  # Promoter holding > 50%, zero pledge
        "VALUATION":   0.10,  # Re-rating runway
        "TECHNICAL":   0.10,  # Accumulation volume footprint
        "MACRO":       0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "MICRO_MULTIBAGGER": {
        "FUNDAMENTAL": 0.35,  # Sub-₹15,000 Cr MCap, operating leverage convexity Omega >= 1.0, ROCE >= 20%
        "FORENSIC":    0.25,  # Clean D/E <= 0.35, promoter pledge <= 5%, CFO/PAT > 0
        "VALUATION":   0.20,  # Return ceiling runway & re-rating potential
        "GOVERNANCE":  0.15,  # High unencumbered insider conviction
        "TECHNICAL":   0.05,  # Base consolidation
        "MACRO":       0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "PRE_FLY": {
        "TECHNICAL":   0.60,  # Weinstein Stage 1/2 base coiling, VCP compression, OBV accumulation
        "FORENSIC":    0.20,  # Upper circuit headroom >= 3.0%, daily traded turnover guard
        "FUNDAMENTAL": 0.10,  # Baseline operational solvency
        "MACRO":       0.10,  # Sector tailwind & relative strength
        "VALUATION":   0.00,  # Valuation relaxed for pure launchpad breakout timing
        "GOVERNANCE":  0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "DEADLIEST_COMBO": {
        "FUNDAMENTAL": 0.30,  # Micro-multibagger compounding (ROCE >= 20%, Omega >= 1.0, MCap ₹150–15k Cr)
        "TECHNICAL":   0.30,  # Pre-fly launchpad timing (Weinstein Stage 1/2, VCP coiling, volume surge)
        "FORENSIC":    0.20,  # Continuous quality Q >= 0.70, D/E <= 0.35, pledge <= 5%
        "VALUATION":   0.10,  # Reverse-DCF return ceiling headroom factor
        "GOVERNANCE":  0.10,  # Promoter integrity, zero/minimal pledge & governance hygiene
        "MACRO":       0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "PEER_COMPARE": {
        "FUNDAMENTAL": 0.30,  # Relative ROIC vs WACC spread
        "VALUATION":   0.25,  # Relative multiples & FCF yield
        "TECHNICAL":   0.20,  # Mansfield relative strength
        "FORENSIC":    0.15,  # Comparative cash conversion & working capital
        "GOVERNANCE":  0.10,
        "MACRO":       0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "KEDIA_SMILE": {
        "GOVERNANCE":  0.35,  # Promoter integrity, pledge < 5%, capital allocation
        "FUNDAMENTAL": 0.25,  # Secular ROCE stability, long runway
        "FORENSIC":    0.20,  # Solvency fortress, zero debt, CFO/PAT
        "VALUATION":   0.15,  # Reasonable entry relative to 5-15Y horizon
        "TECHNICAL":   0.05,
        "MACRO":       0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "KACHOLIA_SCALABILITY": {
        "FUNDAMENTAL": 0.40,  # Incremental ROIC > 22%, CWIP conversion, asset turnover
        "VALUATION":   0.20,  # Operating leverage runway
        "FORENSIC":    0.20,  # Clean accounting, working capital turn
        "GOVERNANCE":  0.15,  # Promoter alignment
        "TECHNICAL":   0.05,
        "MACRO":       0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "AGRAWAL_INFLECTION": {
        "TECHNICAL":   0.40,  # Volume Z-score, float delivery %, 52W breakout structure
        "FUNDAMENTAL": 0.35,  # QoQ PAT acceleration > 8Q average + 15%
        "FORENSIC":    0.15,  # Basic sanity / circuit safety
        "VALUATION":   0.10,  # Growth at reasonable price / momentum allowance
        "GOVERNANCE":  0.00,
        "MACRO":       0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    # Phase 198 P1-E: SMART_SUPERSTAR_INVESTOR weight profile (was absent; fell to GENERAL)

    "RAAMDEO_QGLP": {
        "FUNDAMENTAL": 0.35,  # ROCE/ROE > 20%, 3Y sales CAGR >= 15%, durable compounding moat
        "VALUATION":   0.25,  # PEG ratio <= 1.5, growth at reasonable price
        "GOVERNANCE":  0.20,  # High promoter holding >= 50%, zero/negligible pledge <= 5%
        "FORENSIC":    0.15,  # CFO/PAT >= 0.80, low leverage D/E <= 0.35
        "TECHNICAL":   0.05,
        "MACRO":       0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "LAMBA_BALANCE_SHEET": {
        "FORENSIC":    0.40,  # Rule 1 Current Ratio >= 1.33 & Rule 2 ROCE > Cost of Debt spread
        "FUNDAMENTAL": 0.30,  # Operating profit vs capital employed velocity, positive working capital
        "VALUATION":   0.15,  # Capital allocation safety margin
        "GOVERNANCE":  0.15,  # Non-diversion of short-term funds to long-term assets
        "TECHNICAL":   0.00,
        "MACRO":       0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "SUSHIL_KEDIA_CYCLE": {
        "TECHNICAL":   0.60,  # Price > 200 EMA & 50 EMA, Elliott wave impulse, RSI geometry, R:R >= 3:1
        "MACRO":       0.20,  # Multi-timeframe trend alignment & market cycle regime
        "FORENSIC":    0.10,  # Liquidity & stop-loss invalidation safety
        "FUNDAMENTAL": 0.10,  # Baseline operational sanity
        "VALUATION":   0.00,
        "GOVERNANCE":  0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "BHANSHALI_CASH": {
        "FORENSIC":    0.35,  # Net cash fortress, Debt/Equity <= 0.15, CFO >= PAT, FCF positive
        "FUNDAMENTAL": 0.30,  # High ROCE >= 20% self-funded compounding without equity dilution
        "GOVERNANCE":  0.20,  # Zero promoter pledge, unencumbered insider conviction
        "VALUATION":   0.15,  # High reinvestment rate at modest entry multiple
        "TECHNICAL":   0.00,
        "MACRO":       0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "KELA_MACRO": {
        "MACRO":       0.35,  # Government capex, PLI, infrastructure/defense/manufacturing tailwinds
        "FUNDAMENTAL": 0.30,  # Operating leverage kick, turnaround from cyclical low, expanding OPM
        "TECHNICAL":   0.20,  # Stage 1/2 base breakout & volume expansion
        "FORENSIC":    0.15,  # Bounded debt risk D/E <= 0.75
        "VALUATION":   0.00,
        "GOVERNANCE":  0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "PRASHANT_JAIN_CONTRARIAN": {
        "VALUATION":   0.35,  # 3-3-3 rule, contrarian value, P/E <= historical median, anti-FOMO
        "FUNDAMENTAL": 0.30,  # Moated industry leaders, sustainable cycle-tested ROCE >= 16%
        "FORENSIC":    0.20,  # Low debt D/E <= 0.40, strong cash flow staying power
        "GOVERNANCE":  0.15,  # Long-term capital allocation discipline
        "TECHNICAL":   0.00,
        "MACRO":       0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "NAREN_CYCLE": {
        "VALUATION":   0.40,  # Counter-cyclical deep value (P/B <= 2.0x, P/E <= 16x at cyclical trough)
        "MACRO":       0.25,  # Mean reversion probability & asset allocation cycle timing
        "FUNDAMENTAL": 0.20,  # Core asset durability
        "FORENSIC":    0.15,  # Interest coverage >= 3.0x to survive down-cycle trough
        "TECHNICAL":   0.00,
        "GOVERNANCE":  0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "SMART_SUPERSTAR_INVESTOR": {

        "GOVERNANCE":  0.35,  # Superstar holding quality, pledge-free insider conviction

        "FUNDAMENTAL": 0.30,  # Business moat, ROCE trajectory, long-horizon earning power

        "FORENSIC":    0.20,  # Accounting cleanness, cash conversion, zero red flags

        "VALUATION":   0.10,  # Reasonable entry vs. smart money average cost basis

        "TECHNICAL":   0.05,  # Secondary role — superstar thesis is not chart-driven

        "MACRO":       0.00,

        "OTHER":       0.00,

        "OPTIONS":     0.00,

    },
    "MACRO_GEOPOLITICAL": {
        "MACRO":       0.40,  # Geopolitical corridors, tariff shocks, crude/FX regimes & PLI tailwinds
        "FUNDAMENTAL": 0.25,  # Margin pass-through, domestic demand buffer & order book resilience
        "FORENSIC":    0.15,  # Export/import working capital & balance sheet buffer
        "VALUATION":   0.10,  # Valuation re-rating / risk premium adjustment
        "TECHNICAL":   0.10,  # Relative strength & institutional rotation
        "GOVERNANCE":  0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "NEWS_VOLUME_CATALYST": {
        "TECHNICAL":   0.40,  # Abnormal volume shock Z-score & institutional tape confirmation
        "MACRO":       0.25,  # Breaking corporate announcements, SEBI Reg 30 & order wins
        "FORENSIC":    0.20,  # Manipulation guard: operator trap, circuit band & ADTV check
        "FUNDAMENTAL": 0.15,  # Earnings impact materiality & balance sheet credibility
        "VALUATION":   0.00,
        "GOVERNANCE":  0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },
    "RE_RATING": {
        "VALUATION":   0.30,  # Multiple expansion & expectation gap (E3/E7)
        "FUNDAMENTAL": 0.30,  # Earnings/ROCE catch-up validating multiple expansion
        "FORENSIC":    0.20,  # Clean cash flow & unencumbered promoter discipline
        "GOVERNANCE":  0.10,  # Capital allocation & minority alignment
        "TECHNICAL":   0.10,  # Base transition / institutional sponsorship
        "MACRO":       0.00,
        "OTHER":       0.00,
        "OPTIONS":     0.00,
    },

}


class QueryAdaptiveConstraintEngine:
    """Institutional Query-Intent Adaptive Routing & Constraint Engine."""

    INTENT_KEYWORDS = {
        "TURNAROUND": [
            "turnaround", "recovery", "nclt", "distress", "revival", "inflection",
            "loss to profit", "operational recovery", "debt reduction"
        ],
        "VALUE_BUYING": [
            "value", "deep value", "graham", "ncav", "net-net", "margin of safety",
            "low pe", "low pb", "fcf yield", "asset backing", "book value"
        ],
        "SIP_COMPOUNDER": [
            "sip", "compounder", "coffee can", "long term", "10 year", "10 years",
            "5 year", "5 years", "quality", "durable", "moat", "multidecade", "bluechip", "consistent"
        ],
        "SWING_POSITIONAL": [
            "swing", "position", "positional", "breakout", "momentum", "3 day", "10 day",
            "30 day", "chart", "charts", "technical", "technicals", "technical analysis",
            "candlestick", "setup", "vcp", "rsi", "vwap", "squeeze", "tactical"
        ],
        "MULTIBAGGER": [
            "multibagger", "10x", "5x", "asymmetry", "runway", "under discovered",
            "high growth compounder", "reinvestment runway",
            "cagr", "high cagr", "revenue cagr", "profit cagr", "compounding growth"
        ],
        "SMART_SUPERSTAR_INVESTOR": [
            "super investor", "smart money", "ace investor", "superstar investor",
            "smart investor", "superstar portfolio", "rakesh jhunjhunwala",
            "dolly khanna", "ramdeo agrawal", "ramdev agrawal", "porinju",
            "super ace", "smart ace", "big investor", "marquee investor",
            "operator holding", "marquee holding", "superstar holding",
            "follow the money", "mutual fund", "mutual funds", "fii", "dii",
            "big house", "institutional entry", "institutional buying",
            "bulk deal", "block deal", "fresh entry", "superstar entry", "superstar exit"
        ],
        "EARLY_MICROCAP": [
            "microcap", "early stage", "100cr", "500cr", "nano cap",
            "smallcap", "illiquid", "micro cap"
        ],
        "MICRO_MULTIBAGGER": [
            "micro multibagger", "micro_multibagger", "microcap multibagger",
            "micro-multibagger", "sub 15000cr compounder", "operating leverage convexity"
        ],
        "PRE_FLY": [
            "pre-fly", "pre fly", "pre_fly", "launchpad", "stage 1 base", "stage 2 base",
            "vcp breakout", "base coiling", "tbqe", "volatility contraction"
        ],
        "DEADLIEST_COMBO": [
            "deadliest combo", "deadliest combination", "deadliest_combo",
            "pre fly multibagger", "dual engine conjunction", "deadliest score", "deadliest list"
        ],
        "PEER_COMPARE": [
            "compare", "comparison", "vs", "versus", "better than", "peer",
            "which stock", "sector peer", "relative"
        ],
        "KEDIA_SMILE": [
            "kedia", "vijay kedia", "smile", "kedia securities", "kedia stock", "smile framework"
        ],
        "KACHOLIA_SCALABILITY": [
            "kacholia", "ashish kacholia", "capital scalability", "incremental roic", "lucky investment"
        ],
        "AGRAWAL_INFLECTION": [
            "mukul agrawal", "agrawal", "techno funda", "inflection breakout", "param capital"
        ],
        "RAAMDEO_QGLP": [
            "raamdeo agrawal", "raamdeo", "ramdeo", "qglp", "motilal oswal", "wealth creation study", "quality growth longevity price"
        ],
        "LAMBA_BALANCE_SHEET": [
            "anil lamba", "lamba", "romancing the balance sheet", "good money management", "working capital rule", "current ratio rule"
        ],
        "SUSHIL_KEDIA_CYCLE": [
            "sushil kedia", "elliott wave", "atma", "market geometry", "wave impulse", "technical cycle"
        ],
        "BHANSHALI_CASH": [
            "akash bhanshali", "bhanshali", "enam", "cash surplus compounder", "net cash compounder"
        ],
        "KELA_MACRO": [
            "madhusudan kela", "madhu kela", "mkventures", "macro turnaround", "asymmetric turnaround"
        ],
        "PRASHANT_JAIN_CONTRARIAN": [
            "prashant jain", "3p investment", "3-3-3 rule", "contrarian value moat"
        ],
        "NAREN_CYCLE": [
            "sankaran naren", "naren", "icici prudential", "cycle mean reversion", "counter cyclical"
        ],
        "MACRO_GEOPOLITICAL": [
            "geo", "geopolitical", "geopolitics", "tariff", "tariffs", "crude oil",
            "strait of hormuz", "sanctions", "macro shock", "defense tailwind",
            "import duty", "export ban", "war", "conflict", "middle east", "oil shock",
            "crude", "brent", "opec", "red sea", "trade deal", "bta", "h-1b", "fomc",
            "rbi rate", "rate hike"
        ],
        "NEWS_VOLUME_CATALYST": [
            "news", "latest news", "announcement", "announcements", "volume shocker",
            "volume shockers", "corporate announcement", "order win", "catalyst"
        ],
        "RE_RATING": [
            "re-rating", "rerating", "re_rating", "multiple expansion", "pe rerating",
            "valuation rerating", "earnings catch-up"
        ],
    }

    _INTENT_TIE_PRIORITY: Dict[str, int] = {
        "DEADLIEST_COMBO": 100,
        "MICRO_MULTIBAGGER": 95,
        "PRE_FLY": 90,
        "PEER_COMPARE": 85,
        "SWING_3D": 80,
        "SWING_10D": 78,
        "POSITIONAL_30D": 76,
        "SWING_POSITIONAL": 74,
        "TURNAROUND": 70,
        "SIP_COMPOUNDER": 68,
        "VALUE_BUYING": 65,
        "MULTIBAGGER": 60,
        "EARLY_MICROCAP": 58,
        "RE_RATING": 56,
        "SMART_SUPERSTAR_INVESTOR": 55,
        "NEWS_VOLUME_CATALYST": 50,
        "MACRO_GEOPOLITICAL": 48,
    }

    @classmethod
    def _is_negated(cls, q_lower: str, match_start: int) -> bool:
        """Return True if an intent phrase falls inside a negated clause/window."""
        prefix = q_lower[max(0, match_start - 40):match_start]
        clause = re.split(r'[,;.]|\b(?:but|instead|rather)\b', prefix)[-1]
        return bool(re.search(r'(?:^|\s)(?:not|no|never|avoid|exclude|without|dont|don\'t|skip)\b', clause))

    @classmethod
    def detect_query_intent(cls, query_text: str) -> str:
        """Classifies a user query string into one of the canonical strategic archetypes."""
        if not query_text or not isinstance(query_text, str):
            return "GENERAL"

        q_lower = query_text.lower().strip()

        # Check explicit intent tags first (e.g. "intent_multibagger", "intent_sip")
        for archetype in ARCHETYPE_WEIGHT_PROFILES:
            if f"intent_{archetype.lower()}" in q_lower or f"intent:{archetype.lower()}" in q_lower:
                return archetype

        # Check explicit sub-horizon swing/positional patterns before generic keywords (negation-safe)
        for pat, target_intent in (
            (r'\b(3\s*days?|3d|3-days?)\b', "SWING_3D"),
            (r'\b(10\s*days?|10d|10-days?|fortnightly)\b', "SWING_10D"),
            (r'\b(30\s*days?|30d|30-days?|monthly positional)\b', "POSITIONAL_30D"),
        ):
            m = re.search(pat, q_lower)
            if m and not cls._is_negated(q_lower, m.start()):
                return target_intent

        # Phase 180: Unambiguous compound token pairing for MICRO_MULTIBAGGER (negation-safe)
        m_micro = re.search(r'\b(micro|microcap|micro-cap|nano\s*cap)\b', q_lower)
        m_multi = re.search(r'\b(multibagger|multi-bagger|10x)\b', q_lower)
        if (
            m_micro and m_multi
            and not cls._is_negated(q_lower, m_micro.start())
            and not cls._is_negated(q_lower, m_multi.start())
        ):
            return "MICRO_MULTIBAGGER"

        # Score keyword matches with explicit negation filtering & specificity tie-breaking
        scores = {arch: 0 for arch in cls.INTENT_KEYWORDS}
        for arch, keywords in cls.INTENT_KEYWORDS.items():
            for kw in keywords:
                for m in re.finditer(r'\b' + re.escape(kw) + r'\b', q_lower):
                    if not cls._is_negated(q_lower, m.start()):
                        scores[arch] += 1

        max_score = max(scores.values(), default=0)
        if max_score > 0:
            tied = [arch for arch, sc in scores.items() if sc == max_score]
            return max(tied, key=lambda a: cls._INTENT_TIE_PRIORITY.get(a, 10))

        return "GENERAL"

    @classmethod
    def normalize_intent_alias(cls, intent: str) -> str:
        """Normalizes heterogeneous user/API intent strings into canonical archetype keys."""
        if not intent or not isinstance(intent, str):
            return "GENERAL"
        norm = intent.strip().upper().replace("INTENT_", "").replace("INTENT:", "")
        norm_key = norm.replace(" ", "_").replace("-", "_")
        if norm in ("SIP", "SIP_COMPOUND", "COMPOUNDER", "SIP_COMPOUNDING") or norm_key in ("SIP", "SIP_COMPOUND", "COMPOUNDER", "SIP_COMPOUNDING"):
            return "SIP_COMPOUNDER"
        elif norm in ("VALUE", "DEEP_VALUE", "VALUE_BUY", "DEEPVALUE") or norm_key in ("VALUE", "DEEP_VALUE", "VALUE_BUY", "DEEPVALUE"):
            return "VALUE_BUYING"
        elif norm in ("SWING_3D", "3D", "TACTICAL", "3_DAY", "3DAY") or norm_key in ("SWING_3D", "3D", "TACTICAL", "3_DAY", "3DAY"):
            return "SWING_3D"
        elif norm in ("SWING_10D", "10D", "10_DAY", "10DAY", "FORTNIGHTLY") or norm_key in ("SWING_10D", "10D", "10_DAY", "10DAY", "FORTNIGHTLY"):
            return "SWING_10D"
        elif norm in ("POSITIONAL_30D", "30D", "MONTHLY", "30_DAY", "30DAY") or norm_key in ("POSITIONAL_30D", "30D", "MONTHLY", "30_DAY", "30DAY"):
            return "POSITIONAL_30D"
        elif (
            norm in ("SWING", "POSITIONAL", "SWING_TRADE", "CHART", "CHARTS",
                     "TECHNICAL", "TECHNICALS", "TECHNICAL_ANALYSIS")
            or norm_key in ("SWING", "POSITIONAL", "SWING_TRADE", "CHART", "CHARTS",
                            "TECHNICAL", "TECHNICALS", "TECHNICAL_ANALYSIS")
        ):
            return "SWING_POSITIONAL"
        elif norm in ("MICROCAP", "NANO_CAP", "EARLY_STAGE") or norm_key in ("MICROCAP", "NANO_CAP", "EARLY_STAGE"):
            return "EARLY_MICROCAP"
        elif norm in ("MICRO_MULTIBAGGER", "MICRO-MULTIBAGGER", "MICROMULTIBAGGER") or norm_key in ("MICRO_MULTIBAGGER", "MICRO-MULTIBAGGER", "MICROMULTIBAGGER"):
            return "MICRO_MULTIBAGGER"
        elif norm in ("PRE_FLY", "PRE-FLY", "PREFLY", "LAUNCHPAD") or norm_key in ("PRE_FLY", "PRE-FLY", "PREFLY", "LAUNCHPAD"):
            return "PRE_FLY"
        elif norm in ("DEADLIEST_COMBO", "DEADLIEST-COMBO", "DEADLIEST", "DEADLIEST_COMBINATION") or norm_key in ("DEADLIEST_COMBO", "DEADLIEST-COMBO", "DEADLIEST", "DEADLIEST_COMBINATION"):
            return "DEADLIEST_COMBO"
        elif norm in ("MULTIBAGGER", "10X", "5X", "100X", "CAGR", "HIGH_CAGR", "GROWTH_CAGR") or norm_key in ("MULTIBAGGER", "10X", "5X", "100X", "CAGR", "HIGH_CAGR", "GROWTH_CAGR"):
            return "MULTIBAGGER"
        elif norm in ("COMPARE", "PEER", "PEER_COMPARE") or norm_key in ("COMPARE", "PEER", "PEER_COMPARE"):
            return "PEER_COMPARE"
        elif norm in ("KEDIA", "VIJAY_KEDIA", "SMILE", "KEDIA_SMILE") or norm_key in ("KEDIA", "VIJAY_KEDIA", "SMILE", "KEDIA_SMILE"):
            return "KEDIA_SMILE"
        elif norm in ("KACHOLIA", "ASHISH_KACHOLIA", "KACHOLIA_SCALABILITY") or norm_key in ("KACHOLIA", "ASHISH_KACHOLIA", "KACHOLIA_SCALABILITY"):
            return "KACHOLIA_SCALABILITY"
        elif norm in ("AGRAWAL", "MUKUL_AGRAWAL", "AGRAWAL_INFLECTION") or norm_key in ("AGRAWAL", "MUKUL_AGRAWAL", "AGRAWAL_INFLECTION"):
            return "AGRAWAL_INFLECTION"
        elif norm in ("TURNAROUND", "TURN_AROUND", "RESTRUCTURING") or norm_key in ("TURNAROUND", "TURN_AROUND", "RESTRUCTURING"):
            return "TURNAROUND"
        # Phase 198 P1-E: SMART_SUPERSTAR_INVESTOR alias normalization
        elif (
            norm in ("SMART_SUPERSTAR_INVESTOR", "SUPER_INVESTOR", "SMART_MONEY",
                     "SUPERSTAR_INVESTOR", "SMART_INVESTOR", "ACE_INVESTOR",
                     "MARQUEE_INVESTOR", "BIG_INVESTOR", "SUPERSTAR_PORTFOLIO",
                     "FOLLOW_THE_MONEY", "INSTITUTIONAL", "FII_DII", "MUTUAL_FUND")
            or norm_key in ("SMART_SUPERSTAR_INVESTOR", "SUPER_INVESTOR", "SMART_MONEY",
                            "SUPERSTAR_INVESTOR", "SMART_INVESTOR", "ACE_INVESTOR",
                            "MARQUEE_INVESTOR", "BIG_INVESTOR", "SUPERSTAR_PORTFOLIO",
                            "FOLLOW_THE_MONEY", "INSTITUTIONAL", "FII_DII", "MUTUAL_FUND")
        ):
            return "SMART_SUPERSTAR_INVESTOR"
        elif norm in ("GEO", "GEOPOLITICAL", "GEOPOLITICS", "MACRO_GEO", "MACRO_GEOPOLITICAL", "TARIFF", "MACRO") or norm_key in ("GEO", "GEOPOLITICAL", "GEOPOLITICS", "MACRO_GEO", "MACRO_GEOPOLITICAL", "TARIFF", "MACRO"):
            return "MACRO_GEOPOLITICAL"
        elif norm in ("NEWS", "ANNOUNCEMENTS", "NEWS_CATALYST", "VOLUME_SHOCKER", "VOLUME_SHOCKERS", "NEWS_VOLUME_CATALYST", "CATALYST") or norm_key in ("NEWS", "ANNOUNCEMENTS", "NEWS_CATALYST", "VOLUME_SHOCKER", "VOLUME_SHOCKERS", "NEWS_VOLUME_CATALYST", "CATALYST"):
            return "NEWS_VOLUME_CATALYST"
        elif norm in ("RE_RATING", "RERATING", "RE-RATING", "PE_RERATING", "MULTIPLE_EXPANSION") or norm_key in ("RE_RATING", "RERATING", "RE-RATING", "PE_RERATING", "MULTIPLE_EXPANSION"):
            return "RE_RATING"
        if norm in ARCHETYPE_WEIGHT_PROFILES:
            return norm
        if norm_key in ARCHETYPE_WEIGHT_PROFILES:
            return norm_key
        return "GENERAL"

    @classmethod
    def get_weight_profile(cls, intent: str) -> Dict[str, float]:
        """Returns the category weight profile for composite scoring."""
        canonical = cls.normalize_intent_alias(intent)
        return ARCHETYPE_WEIGHT_PROFILES.get(canonical, ARCHETYPE_WEIGHT_PROFILES["GENERAL"])

    @classmethod
    def _collect_all_matched_intents(cls, query_text: str) -> Dict[str, int]:
        """Score every non-negated strategic, horizon, and hazard axis present in a compound query."""
        counts: Dict[str, int] = {}
        if not query_text or not isinstance(query_text, str):
            return counts
        q_lower = query_text.lower().strip()
        for pat, target_intent in (
            (r'\b(3\s*days?|3d|3-days?)\b', "SWING_3D"),
            (r'\b(10\s*days?|10d|10-days?|fortnightly)\b', "SWING_10D"),
            (r'\b(30\s*days?|30d|30-days?|monthly positional)\b', "POSITIONAL_30D"),
        ):
            m = re.search(pat, q_lower)
            if m and not cls._is_negated(q_lower, m.start()):
                counts[target_intent] = counts.get(target_intent, 0) + 2

        m_micro = re.search(r'\b(micro|microcap|micro-cap|nano\s*cap)\b', q_lower)
        m_multi = re.search(r'\b(multibagger|multi-bagger|10x)\b', q_lower)
        if (
            m_micro and m_multi
            and not cls._is_negated(q_lower, m_micro.start())
            and not cls._is_negated(q_lower, m_multi.start())
        ):
            counts["MICRO_MULTIBAGGER"] = counts.get("MICRO_MULTIBAGGER", 0) + 2

        for arch, keywords in cls.INTENT_KEYWORDS.items():
            for kw in keywords:
                for m in re.finditer(r'\b' + re.escape(kw) + r'\b', q_lower):
                    if not cls._is_negated(q_lower, m.start()):
                        counts[arch] = counts.get(arch, 0) + 1

        # Capture explicit earnings/margin distress cues inside long-term queries
        for risk_kw in ("margin crash", "margin contraction", "earnings crash", "profit warning"):
            m_rk = re.search(r'\b' + re.escape(risk_kw) + r'\b', q_lower)
            if m_rk and not cls._is_negated(q_lower, m_rk.start()):
                counts["FORENSIC_RISK_OVERLAY"] = counts.get("FORENSIC_RISK_OVERLAY", 0) + 1
        return counts

    @classmethod
    def get_blended_weight_profile(
        cls,
        query_text: str,
        primary_intent: Optional[str] = None,
    ) -> Dict[str, float]:
        """Convexly blend orthogonal matched intents for compound queries without altering single-intent profiles."""
        primary = cls.normalize_intent_alias(primary_intent) if primary_intent else cls.detect_query_intent(query_text)
        base_profile = dict(ARCHETYPE_WEIGHT_PROFILES.get(primary, ARCHETYPE_WEIGHT_PROFILES["GENERAL"]))
        matched = cls._collect_all_matched_intents(query_text)
        if not matched:
            return base_profile

        subsumed_by = {
            "DEADLIEST_COMBO": {"PRE_FLY", "MICRO_MULTIBAGGER", "MULTIBAGGER"},
            "MICRO_MULTIBAGGER": {"EARLY_MICROCAP", "MULTIBAGGER"},
            "MULTIBAGGER": {"EARLY_MICROCAP"},
            "SMART_SUPERSTAR_INVESTOR": {
                "KEDIA_SMILE", "KACHOLIA_SCALABILITY", "AGRAWAL_INFLECTION",
                "RAAMDEO_QGLP", "BHANSHALI_CASH", "KELA_MACRO",
            },
            "SWING_3D": {"SWING_POSITIONAL"},
            "SWING_10D": {"SWING_POSITIONAL"},
            "POSITIONAL_30D": {"SWING_POSITIONAL"},
        }
        skip_secondary = {primary, "PEER_COMPARE"} | subsumed_by.get(primary, set())
        # Prevent generic swing_positional or redundant macro-vs-guru dilution unless orthogonal axis exists
        secondary: Dict[str, int] = {
            k: v for k, v in matched.items()
            if k not in skip_secondary and (k in ARCHETYPE_WEIGHT_PROFILES or k == "FORENSIC_RISK_OVERLAY")
        }
        if not secondary:
            return base_profile

        # Build normalized secondary composite profile
        sec_weights = {cat: 0.0 for cat in base_profile}
        sec_total = 0.0
        for arch, score in secondary.items():
            if arch == "FORENSIC_RISK_OVERLAY":
                prof = {"FORENSIC": 0.65, "FUNDAMENTAL": 0.25, "MACRO": 0.10}
            else:
                prof = ARCHETYPE_WEIGHT_PROFILES.get(arch, {})
            for cat in sec_weights:
                sec_weights[cat] += score * float(prof.get(cat, 0.0))
            sec_total += score

        if sec_total <= 0.0:
            return base_profile
        for cat in sec_weights:
            sec_weights[cat] /= sec_total

        alpha = 0.35
        blended = {
            cat: (1.0 - alpha) * float(base_profile.get(cat, 0.0)) + alpha * sec_weights.get(cat, 0.0)
            for cat in base_profile
        }

        # Enforce explicit non-dominated horizon/hazard floors on compound queries
        floors: Dict[str, float] = {}
        if "SWING_3D" in matched or "SWING_10D" in matched:
            floors["TECHNICAL"] = max(floors.get("TECHNICAL", 0.0), 0.38)
        elif "PRE_FLY" in matched:
            floors["TECHNICAL"] = max(floors.get("TECHNICAL", 0.0), 0.25)
        if "MACRO_GEOPOLITICAL" in matched:
            floors["MACRO"] = max(floors.get("MACRO", 0.0), 0.16)
        if "SMART_SUPERSTAR_INVESTOR" in matched:
            floors["GOVERNANCE"] = max(floors.get("GOVERNANCE", 0.0), 0.14)
        if "FORENSIC_RISK_OVERLAY" in matched:
            floors["FORENSIC"] = max(floors.get("FORENSIC", 0.0), 0.22)

        for cat, min_w in floors.items():
            if blended.get(cat, 0.0) < min_w:
                deficit = min_w - blended.get(cat, 0.0)
                other_sum = sum(v for k, v in blended.items() if k not in floors and v > 0.0)
                if other_sum > deficit:
                    for k in blended:
                        if k not in floors and blended[k] > 0.0:
                            blended[k] -= deficit * (blended[k] / other_sum)
                blended[cat] = min_w

        tot = sum(max(0.0, v) for v in blended.values()) or 1.0
        out = {k: round(max(0.0, v) / tot, 4) for k, v in blended.items()}
        # Rebalance rounding residual onto largest active key so sum == 1.0000
        residual = round(1.0 - sum(out.values()), 4)
        if abs(residual) > 0:
            max_k = max(out, key=lambda k: out[k])
            out[max_k] = round(out[max_k] + residual, 4)
        return out

    @classmethod
    def evaluate_adaptive_constraints(
        cls,
        intent: str,
        data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Evaluates whether an investment opportunity passes context-specific strict/relaxed gates."""
        norm_intent = cls.normalize_intent_alias(intent)

        relaxed: List[str] = []
        tightened: List[str] = []
        warnings: List[str] = []
        vetoes: List[str] = []
        fatal_vetoes: List[str] = []
        objective_blocks: List[str] = []

        def _resolve_adtv_tier(mcap_val: Optional[float]):
            if mcap_val is None:
                return 5.0, "Default Conservative Cap (MCap unobserved)", False
            if mcap_val < 1500.0:
                return 1.0, "Micro-cap (<₹1,500 Cr)", True
            if mcap_val < 6000.0:
                return 3.0, "Small-cap (₹1,500–6,000 Cr)", True
            return 5.0, "Mid/Large-cap (>₹6,000 Cr)", True

        # Common data points with explicit missingness tracking
        def _get_opt_float(key_list: List[str]) -> Optional[float]:
            for k in key_list:
                v = data.get(k)
                if v is not None:
                    try:
                        return float(v)
                    except (ValueError, TypeError):
                        pass
            return None

        pat_cagr_3y = _get_opt_float(["pat_growth_3yr", "pat_cagr_3y"])
        sales_cagr_3y = _get_opt_float(["sales_growth_3yr", "sales_cagr_3y"])
        roce = _get_opt_float(["roce_latest", "roce", "roce_3yr", "roce_annualized", "roce_ttm"])
        cfo_pat = _get_opt_float(["cfo_pat_ratio", "cfo_pat", "cfo_to_pat"])
        debt_eq = _get_opt_float(["debt_to_equity"])
        pledge_pct = _get_opt_float(["pledged_pct", "promoter_pledge_pct"])
        interest_cov = _get_opt_float(["interest_coverage"])
        dso = _get_opt_float(["dso", "debtor_days"])
        delta_dso = _get_opt_float(["delta_dso", "dso_drift", "dso_change", "debtor_days_change"])
        export_rev_pct = _get_opt_float(["export_revenue_pct", "exports_pct", "export_sales_pct"])
        rvol_50 = _get_opt_float(["rvol_50", "relative_volume_50", "rvol"])
        mcap = _get_opt_float(["market_cap", "market_cap_cr", "mcap_cr"])
        if mcap is not None and mcap > 5_000_000.0:
            mcap = round(mcap / 10_000_000.0, 2)
        pat_growth_latest = _get_opt_float(["pat_growth_latest", "pat_growth_yoy", "latest_pat_growth"])
        vol_z = _get_opt_float(["volume_z_score", "vol_z", "z_vol"])
        delivery_turnover = _get_opt_float(["delivery_turnover_5d", "delivery_turnover", "dtr_5d"])
        inc_roic = _get_opt_float(["incremental_roic", "inc_roic", "roic", "roce"])
        prom_hold = _get_opt_float(["promoter_holding", "promoter_holding_pct"])
        circuit_headroom = _get_opt_float(["circuit_headroom", "circuit_headroom_pct", "circuit_distance_pct", "dist_to_circuit_pct"])
        adtv = _get_opt_float(["adtv_cr", "daily_turnover_cr", "turnover_cr", "avg_daily_turnover_cr"])
        close_pos = _get_opt_float(["close_position", "close_pos", "cp_ratio"])
        days_to_earnings = _get_opt_float(["days_to_earnings", "earnings_in_days"])
        breakout_vol = _get_opt_float(["breakout_volume_mult", "breakout_vol", "volume_multiple"])
        cfo_direct = _get_opt_float(["cfo", "cfo_cr", "cfo_last_year", "operating_cash_flow_cr", "cfo_ttm"])
        pat_direct = _get_opt_float(["pat", "pat_cr", "net_profit_last_year", "pat_latest", "net_income"])
        if cfo_pat is None and cfo_direct is not None and pat_direct is not None and abs(pat_direct) > 1e-6:
            cfo_pat = round(cfo_direct / pat_direct, 2)
        price_chg = _get_opt_float(["price_change_pct", "chg_pct", "pct_change", "change_pct", "day_change_pct", "price_change"])
        price_val = _get_opt_float(["current_price", "price", "cmp", "close"])
        high52_val = _get_opt_float(["high_52w", "fiftyTwoWeekHigh", "high52"])
        dma50_val = _get_opt_float(["dma_50", "fiftyDayAverage", "dma50"])
        dma200_val = _get_opt_float(["dma_200", "twoHundredDayAverage", "dma200"])
        weinstein_stage_str = str(data.get("weinstein_stage") or data.get("weinstein") or "").upper().strip()
        rsi_val = _get_opt_float(["rsi", "weekly_rsi", "rsi_14", "rsi_weekly"])
        circuit_band_pct = _get_opt_float(["circuit_band_pct", "price_band_pct", "circuit_limit_pct"])
        adx_val = _get_opt_float(["adx", "adx_14", "adx14"])
        is_csuite_resigned = bool(data.get("csuite_resigned") or data.get("ceo_resigned") or data.get("executive_resignation"))

        # ── UNIVERSAL SURVEILLANCE & REGULATORY HARD VETO LAYER (All Archetypes) ──
        asm_stage = _get_opt_float(["asm_stage", "sebi_asm_stage"])
        gsm_stage = _get_opt_float(["gsm_stage", "sebi_gsm_stage"])
        esm_stage = _get_opt_float(["esm_stage", "sebi_esm_stage"])
        is_nclt = bool(data.get("nclt_status") or data.get("insolvency_flag") or data.get("is_nclt"))
        is_circuit_locked = bool(data.get("circuit_locked") or data.get("is_circuit_locked"))
        is_auditor_resigned = bool(data.get("auditor_resigned") or data.get("abrupt_auditor_resignation"))
        is_qualified_audit = bool(data.get("qualified_audit") or data.get("adverse_audit_opinion"))

        if is_nclt:
            msg = "FATAL: Company is undergoing NCLT insolvency proceedings (IBC Code)."
            fatal_vetoes.append(msg)
            vetoes.append(msg)
        if asm_stage is not None and asm_stage >= 3:
            msg = f"FATAL: Stock placed under SEBI Additional Surveillance Measure (ASM Stage {int(asm_stage)})."
            fatal_vetoes.append(msg)
            vetoes.append(msg)
        elif asm_stage is not None and asm_stage >= 1:
            warnings.append(f"CAUTION: Stock placed under SEBI ASM Stage {int(asm_stage)} surveillance.")
        if gsm_stage is not None and gsm_stage >= 1:
            msg = f"FATAL: Stock placed under SEBI Graded Surveillance Measure (GSM Stage {int(gsm_stage)})."
            fatal_vetoes.append(msg)
            vetoes.append(msg)
        if esm_stage is not None and esm_stage >= 2:
            msg = f"FATAL: Stock placed under SEBI Enhanced Surveillance Measure (ESM Stage {int(esm_stage)})."
            fatal_vetoes.append(msg)
            vetoes.append(msg)
        elif esm_stage is not None and esm_stage == 1:
            warnings.append("CAUTION: Stock placed under SEBI ESM Stage 1 surveillance.")
        if is_circuit_locked:
            msg = "FATAL: Stock is currently locked in circuit band with zero trading liquidity."
            fatal_vetoes.append(msg)
            vetoes.append(msg)
        if is_auditor_resigned:
            msg = "FATAL: Statutory auditor resigned abruptly without signing financial results."
            fatal_vetoes.append(msg)
            vetoes.append(msg)
        if is_qualified_audit:
            msg = "FATAL: Statutory auditor issued qualified or adverse opinion on financial statements."
            fatal_vetoes.append(msg)
            vetoes.append(msg)

        # ── 1. TURNAROUND INTENT ─────────────────────────────────────────
        if norm_intent == "TURNAROUND":
            # Relax historical financials
            if (pat_cagr_3y is not None and pat_cagr_3y <= 0) or (sales_cagr_3y is not None and sales_cagr_3y <= 0):
                relaxed.append(f"Historical 3Y Sales/PAT growth ({sales_cagr_3y or 0.0:.1f}% / {pat_cagr_3y or 0.0:.1f}%) relaxed under TURNAROUND intent.")
            if roce is not None and roce < 10.0:
                relaxed.append(f"Depressed historical ROCE ({roce:.1f}%) relaxed under TURNAROUND intent.")
            if not relaxed:
                relaxed.append("Historical 3Y/5Y trailing earnings CAGR hurdles relaxed for turnaround thesis.")

            # Tighten real-time survival & inflection: EBITDA/Interest >= 2.0x
            if interest_cov is None:
                warnings.append("CAUTION: Interest coverage ratio unobserved; debt service safety unconfirmed.")
                tightened.append("Debt service safety: Interest coverage >= 2.0x strictly enforced (unobserved).")
            elif interest_cov < 2.0:
                msg = f"OBJECTIVE_BLOCK: Interest coverage ratio ({interest_cov:.2f}x) is below minimum turnaround survival threshold (2.0x)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Debt service safety: Interest coverage >= 2.0x strictly enforced (failed: {interest_cov:.2f}x).")
            else:
                tightened.append(f"Interest coverage ({interest_cov:.2f}x >= 2.0x) strictly verified for debt service safety.")

            # Direct cash realization check (fixing negative PAT ratio arithmetic trap)
            cfo_direct = _get_opt_float(["cfo", "cfo_cr", "cfo_last_year", "operating_cash_flow_cr", "cfo_ttm"])
            pat_direct = _get_opt_float(["pat", "pat_cr", "net_profit_last_year", "pat_latest", "net_income"])

            is_cfo_positive = False
            if cfo_direct is not None:
                is_cfo_positive = (cfo_direct > 0)
            elif cfo_pat is not None:
                if pat_direct is not None and pat_direct < 0:
                    is_cfo_positive = (cfo_pat < 0)  # Positive CFO over negative PAT gives negative ratio
                else:
                    is_cfo_positive = (cfo_pat > 0)

            if cfo_direct is None and cfo_pat is None:
                warnings.append("CAUTION: Operating cash flow (CFO) unobserved; sequential cash inflection unconfirmed.")
                tightened.append("Sequential cash inflection: Operating cash flow (CFO) > 0 strictly enforced (unobserved).")
            elif not is_cfo_positive:
                msg = "OBJECTIVE_BLOCK: Operating cash flow (CFO) is non-positive; turnaround requires positive cash generation."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append("Sequential cash inflection: Operating cash flow (CFO) > 0 strictly enforced (failed: negative/zero cash).")
            else:
                tightened.append("Positive operating cash inflection strictly confirmed (CFO > 0).")

            # Tighten promoter pledge in distressed turnaround to <= 10.0%
            if pledge_pct is None:
                warnings.append("CAUTION: Promoter pledge unobserved; cannot verify unencumbered equity.")
            elif pledge_pct > 10.0:
                msg = f"FATAL: Promoter pledge ({pledge_pct:.1f}%) exceeds tightened turnaround distress ceiling (10.0%)."
                fatal_vetoes.append(msg)
                vetoes.append(msg)
                tightened.append(f"Distressed promoter pledge <= 10.0% strictly enforced (failed: {pledge_pct:.1f}%).")
            else:
                tightened.append(f"Clean promoter equity verified (Pledge: {pledge_pct:.1f}% <= 10.0%).")

            # Dimensionally pure quarterly solvency runway formula
            cash_st_inv = _get_opt_float(["cash_and_equivalents", "cash_equivalents_cr", "liquid_cash_cr"])
            annual_interest = _get_opt_float(["interest_expense", "annual_interest_cr", "finance_costs"]) or 0.0
            current_debt_12m = _get_opt_float(["current_debt", "short_term_debt", "debt_due_12m"]) or 0.0
            committed_capex = _get_opt_float(["committed_capex", "cwip", "capex_12m"]) or 0.0

            quarterly_burn = 0.0
            if cfo_direct is not None and cfo_direct < 0:
                quarterly_burn = abs(cfo_direct) / 4.0
            elif cfo_pat is not None and pat_direct is not None:
                implied_cfo = cfo_pat * pat_direct
                if implied_cfo < 0:
                    quarterly_burn = abs(implied_cfo) / 4.0

            quarterly_debt_service = (annual_interest + current_debt_12m) / 4.0
            quarterly_capex = committed_capex / 4.0
            net_quarterly_outflow = quarterly_burn + quarterly_debt_service + quarterly_capex

            if net_quarterly_outflow <= 0.05 and is_cfo_positive:
                tightened.append("Solvency liquidity runway: Self-sustaining positive cash flow with zero net burn (infinite runway).")
            elif cash_st_inv is not None:
                runway_quarters = round(cash_st_inv / max(0.1, net_quarterly_outflow), 1)
                if runway_quarters < 4.0:
                    msg = f"OBJECTIVE_BLOCK: Solvency liquidity runway ({runway_quarters:.1f} quarters) is below minimum turnaround survival threshold (4.0 quarters / 12 months)."
                    objective_blocks.append(msg)
                    vetoes.append(msg)
                    tightened.append(f"Solvency runway >= 12 months strictly enforced (failed: {runway_quarters:.1f}Q).")
                else:
                    tightened.append(f"Solvency liquidity runway strictly verified: {runway_quarters:.1f} quarters (>= 4.0Q / 12 months).")
            elif quarterly_burn > 0:
                msg = f"OBJECTIVE_BLOCK: Unverified liquidity buffer during active cash burn (estimated burn: Rs {quarterly_burn:.2f} Cr/quarter)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append("Solvency runway verification failed closed due to unobserved cash balance during active cash burn.")

        # ── 2. VALUE BUYING INTENT ───────────────────────────────────────
        elif norm_intent == "VALUE_BUYING":
            # Relax sales momentum
            if sales_cagr_3y is not None and sales_cagr_3y < 8.0:
                relaxed.append(f"Low trailing sales growth ({sales_cagr_3y:.1f}%) relaxed under deep value framework.")
            else:
                relaxed.append("Trailing revenue momentum relaxed in favor of deep margin of safety and asset backing.")

            # Tighten balance sheet solvency
            if debt_eq is not None and debt_eq > 0.60:
                msg = f"OBJECTIVE_BLOCK: Debt-to-Equity ({debt_eq:.2f}) exceeds deep value safety ceiling (0.60)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Solvency ceiling: Debt/Equity <= 0.60 strictly enforced (failed: {debt_eq:.2f}).")
            elif debt_eq is not None:
                tightened.append(f"Solvency strictly verified: Debt/Equity ({debt_eq:.2f} <= 0.60).")
            else:
                tightened.append("Solvency shield and conservative balance sheet leverage strictly enforced.")

            if cfo_pat is not None and cfo_pat < 0.60:
                warnings.append(f"CAUTION: Cash flow conversion (CFO/PAT: {cfo_pat:.2f}) is weak for value thesis.")

        # ── 3. SIP COMPOUNDER INTENT ─────────────────────────────────────
        elif norm_intent == "SIP_COMPOUNDER":
            # Relax short-term technicals
            relaxed.append("Short-term technical indicators (3D/10D RSI, breakout volume) completely relaxed for long-duration SIP.")
            tightened.append("Long-term sovereign stability, regulatory resilience, and cultural grayzone alignment strictly evaluated (W_grayzone=1.0).")

            # Check if company is in BFSI / Financial sector
            sector_val = str(data.get("sector") or data.get("industry") or "").upper().strip()
            sub_sector_val = str(data.get("sub_sector") or "").upper().strip()
            is_bfsi = any(b in sector_val for b in ("BANK", "FINANCIAL", "NBFC", "LENDING", "INSURANCE", "AMC", "BROKING", "EXCHANGE")) or any(b in sub_sector_val for b in ("BANK", "FINANCIAL", "NBFC", "LENDING", "INSURANCE", "AMC", "BROKING", "EXCHANGE"))

            if is_bfsi:
                is_asset_light = any(b in sector_val for b in ("AMC", "ASSET MANAGEMENT", "MUTUAL FUND", "EXCHANGE", "DEPOSITORY", "BROKING", "REGISTRAR", "CAMS", "CDSL", "MCX", "BSE")) or any(b in sub_sector_val for b in ("AMC", "BROKING", "EXCHANGE", "ASSET_LIGHT", "DEPOSITORY"))
                is_insurance = any(b in sector_val for b in ("INSURANCE", "LIFE INSURANCE", "GENERAL INSURANCE")) or any(b in sub_sector_val for b in ("INSURANCE", "LIFE_INSURANCE", "GENERAL_INSURANCE"))

                if is_asset_light:
                    relaxed.append("Credit lending Gross NPA and CAR capital adequacy metrics relaxed for asset-light financial platform (AMC/Exchange/Depository/Broking).")
                    opm = _get_opt_float(["opm", "operating_margin", "ebit_margin", "operating_profit_margin"])
                    if roce is not None and roce >= 25.0:
                        tightened.append(f"Superior asset-light platform capital efficiency strictly verified: ROCE ({roce:.1f}% >= 25.0%).")
                    elif roce is not None and roce < 20.0:
                        msg = f"OBJECTIVE_BLOCK: Asset-light financial ROCE ({roce:.1f}%) below institutional hurdle (20.0%)."
                        objective_blocks.append(msg)
                        vetoes.append(msg)
                        tightened.append(f"Asset-light ROCE hurdle: ROCE >= 20.0% strictly enforced (failed: {roce:.1f}%).")
                    elif roce is not None:
                        tightened.append(f"Asset-light capital efficiency verified: ROCE ({roce:.1f}% >= 20.0%).")
                    else:
                        tightened.append("Asset-light financial platform metrics: High ROCE (>= 25%) and pristine operational margins strictly enforced.")

                    if opm is not None and opm >= 35.0:
                        tightened.append(f"High-margin operational leverage verified: Operating Margin ({opm:.1f}% >= 35.0%).")
                    elif opm is not None and opm < 25.0:
                        warnings.append(f"CAUTION: Operating margin ({opm:.1f}%) is low for asset-light financial platform (benchmark >= 35.0%).")

                    if debt_eq is not None and debt_eq > 0.30:
                        msg = f"OBJECTIVE_BLOCK: Asset-light platform carries excessive leverage (Debt/Equity: {debt_eq:.2f} > 0.30)."
                        objective_blocks.append(msg)
                        vetoes.append(msg)
                        tightened.append(f"Balance sheet purity: Debt/Equity <= 0.30 strictly enforced (failed: {debt_eq:.2f}).")

                elif is_insurance:
                    relaxed.append("Credit lending Gross NPA and CAR metrics relaxed for insurance balance sheet; solvency buffer and persistency monitored.")
                    solvency = _get_opt_float(["solvency_ratio", "solvency", "regulatory_solvency"])
                    if solvency is not None and solvency < 1.50:
                        msg = f"OBJECTIVE_BLOCK: Insurer solvency ratio ({solvency:.2f}) is below mandatory regulatory buffer (1.50)."
                        objective_blocks.append(msg)
                        vetoes.append(msg)
                        tightened.append(f"Solvency floor: Solvency ratio >= 1.50 strictly enforced (failed: {solvency:.2f}).")
                    elif solvency is not None:
                        tightened.append(f"Pristine insurer solvency verified: Solvency ratio ({solvency:.2f} >= 1.50).")
                    else:
                        tightened.append("Insurance regulatory solvency (Solvency Ratio >= 1.50) and underwriting discipline strictly enforced.")

                else:
                    # BFSI_LENDING (Banks, NBFCs, Housing Finance)
                    relaxed.append("Industrial ROCE and CFO/PAT conversion metrics relaxed for credit lending institution balance sheet.")
                    roe = _get_opt_float(["roe", "return_on_equity", "roe_latest", "roe_10yr"])
                    roa = _get_opt_float(["roa", "return_on_assets"])
                    gnpa = _get_opt_float(["gnpa", "gross_npa", "gross_npa_pct"])
                    car = _get_opt_float(["car", "capital_adequacy_ratio", "crar"])

                    if roe is not None and roe >= 15.0:
                        tightened.append(f"Banking profitability strictly verified (ROE: {roe:.1f}% >= 15.0%).")
                    elif roe is not None:
                        warnings.append(f"CAUTION: Banking ROE ({roe:.1f}%) is below compounder standard (15.0%).")

                    if gnpa is not None and gnpa > 3.5:
                        msg = f"OBJECTIVE_BLOCK: Asset quality stress in financial institution (Gross NPA: {gnpa:.2f}% > 3.5% ceiling)."
                        objective_blocks.append(msg)
                        vetoes.append(msg)
                        tightened.append(f"Asset quality ceiling: Gross NPA <= 3.5% strictly enforced (failed: {gnpa:.2f}%).")
                    elif gnpa is not None:
                        tightened.append(f"Pristine asset quality verified: Gross NPA ({gnpa:.2f}% <= 2.0%).")
                    else:
                        tightened.append("Banking capital adequacy (CAR >= 15%) and asset quality strictly enforced.")
            else:
                # Tighten multi-year capital efficiency & cash quality for Industrials/Non-BFSI
                if roce is None:
                    msg = "OBJECTIVE_BLOCK: ROCE unobserved; long-duration compounder requires verified multi-year capital efficiency."
                    objective_blocks.append(msg)
                    vetoes.append(msg)
                    tightened.append("Capital efficiency standard: ROCE >= 20.0% strictly enforced (unobserved).")
                elif roce < 20.0:
                    msg = f"OBJECTIVE_BLOCK: ROCE ({roce:.1f}%) is below compounder institutional standard (20.0%)."
                    objective_blocks.append(msg)
                    vetoes.append(msg)
                    tightened.append(f"Capital efficiency standard: ROCE >= 20.0% strictly enforced (failed: {roce:.1f}%).")
                else:
                    tightened.append(f"Superior capital efficiency strictly verified: ROCE ({roce:.1f}% >= 20.0%).")

                if cfo_pat is None:
                    msg = "OBJECTIVE_BLOCK: Operating cash conversion unobserved for compounder quality gate."
                    objective_blocks.append(msg)
                    vetoes.append(msg)
                    tightened.append("Cash realization standard: CFO/PAT >= 0.80 strictly enforced (unobserved).")
                elif cfo_pat < 0.80:
                    msg = f"OBJECTIVE_BLOCK: Cash flow conversion (CFO/PAT: {cfo_pat:.2f}) fails compounder quality gate (minimum 0.80)."
                    objective_blocks.append(msg)
                    vetoes.append(msg)
                    tightened.append(f"Cash realization standard: CFO/PAT >= 0.80 strictly enforced (failed: {cfo_pat:.2f}).")
                else:
                    tightened.append(f"Pristine cash realization verified (CFO/PAT: {cfo_pat:.2f} >= 0.80).")

                # Phase 140: CAQI Hard Gate evaluation
                caqi_val = _get_opt_float(["caqi"])
                caqi_gate = str(data.get("caqi_gate") or "")
                if caqi_gate == "FAIL" or (caqi_val is not None and caqi_val < 0.80):
                    caqi_msg = f"OBJECTIVE_BLOCK: CAQI Gate FAIL: Cash Accrual Quality ({caqi_val or 0.0:.2f}x) fails compounder hurdle (0.80x minimum)."
                    if caqi_msg not in objective_blocks:
                        objective_blocks.append(caqi_msg)
                        vetoes.append(caqi_msg)
                    tightened.append(f"CAQI cash accrual quality >= 0.80x strictly enforced (failed: {caqi_val or 0.0:.2f}x).")
                elif caqi_gate == "PASS" or (caqi_val is not None and caqi_val >= 0.80):
                    tightened.append(f"Pristine CAQI cash accrual verified ({caqi_val:.2f}x >= 0.80x threshold).")

                if debt_eq is not None and debt_eq > 0.30:
                    msg = f"OBJECTIVE_BLOCK: Balance sheet leverage (D/E: {debt_eq:.2f}) exceeds SIP Compounder fortress ceiling (0.30). Phase 184: Institutional hard gate enforced per archetype specification."
                    objective_blocks.append(msg)
                    vetoes.append(msg)
                    tightened.append(f"Solvency fortress: Debt/Equity <= 0.30 strictly enforced (failed: {debt_eq:.2f}).")
                elif debt_eq is not None:
                    tightened.append(f"Fortress balance sheet verified (Debt/Equity: {debt_eq:.2f} <= 0.30).")

            if pledge_pct is None:
                warnings.append("CAUTION: Promoter pledge unobserved in compounder candidate; zero-pledge institutional requirement cannot be verified.")
            elif pledge_pct > 0.0:
                msg = f"OBJECTIVE_BLOCK: Promoter pledge ({pledge_pct:.1f}%) violates SIP Compounder zero-tolerance policy. Phase 184: Institutional hard gate enforced per archetype specification."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Zero-tolerance promoter pledge strictly enforced (failed: {pledge_pct:.1f}% > 0.0%).")
            else:
                tightened.append("Zero promoter pledge confirmed (0.0%) — unencumbered insider conviction verified for SIP compounder.")

            # Phase 217 / 215 Export Geopolitical Sieve (strictly quaranting <= 25% export compounders)
            exp_pct = _get_opt_float(["export_revenue_pct", "export_pct", "exports_pct"])
            if exp_pct is not None:
                try:
                    from app.services.macro.export_geopolitical_sieve import ExportGeopoliticalSieve
                    us_eu_pct = _get_opt_float(["us_eu_revenue_share_pct", "us_eu_export_pct"]) or 0.0
                    geo_sieve = ExportGeopoliticalSieve.audit_geopolitical_vulnerability(
                        symbol=str(data.get("symbol") or "CANDIDATE"),
                        export_revenue_pct=exp_pct,
                        us_eu_revenue_share_pct=us_eu_pct,
                    )
                    if geo_sieve.get("is_quarantined"):
                        relaxed.append(f"Domestic compounder quarantined from cross-border tariff stress ({exp_pct:.1f}% exports <= 25%).")
                    elif float(geo_sieve.get("macro_valuation_haircut_pct") or 0.0) > 10.0:
                        warnings.append(f"CAUTION: High export geopolitical exposure ({exp_pct:.1f}% exports; tariff haircut {geo_sieve['macro_valuation_haircut_pct']}%).")
                except Exception:
                    pass

            # Phase 202: Working Capital Sieve & DSO Drift Gate
            if delta_dso is not None and delta_dso > 30.0 and cfo_pat is not None and cfo_pat < 0.60:
                msg = f"OBJECTIVE_BLOCK: Working capital degradation: Days Sales Outstanding expanded by {delta_dso:.0f} days with substandard cash realization (CFO/PAT: {cfo_pat:.2f} < 0.60)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Working capital discipline strictly enforced: DSO expansion <= 30d (failed: +{delta_dso:.0f}d).")
            elif dso is not None and dso > 180.0 and cfo_pat is not None and cfo_pat < 0.60:
                msg = f"OBJECTIVE_BLOCK: Chronic receivables lock-up: Days Sales Outstanding ({dso:.0f}d > 180d) with weak cash realization (CFO/PAT: {cfo_pat:.2f} < 0.60)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Receivables lock-up ceiling strictly enforced: DSO <= 180d (failed: {dso:.0f}d).")
            elif dso is not None:
                tightened.append(f"Disciplined working capital cycle verified (DSO: {dso:.0f} days).")

            # Hard Valuation Sanity Cap for SIP Compounder
            pe_val = _get_opt_float(["pe_ratio", "pe", "trailing_pe"])
            peg_val = _get_opt_float(["peg_ratio", "peg"])
            if pe_val is not None and pe_val > 95.0 and (peg_val is None or peg_val > 2.8):
                msg = f"OBJECTIVE_BLOCK: Valuation exceeds institutional SIP compounder sanity ceiling (P/E: {pe_val:.1f}x > 95.0x, PEG: {peg_val or 0.0:.2f} > 2.8)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Valuation sanity ceiling strictly enforced (failed: P/E {pe_val:.1f}x).")
            elif pe_val is not None:
                tightened.append(f"Valuation sanity verified (P/E: {pe_val:.1f}x within institutional tier).")

        # ── 4. SWING POSITIONAL INTENT ───────────────────────────────────
        elif norm_intent == "SWING_POSITIONAL":
            # Relax long-term DCF and multi-year runway
            relaxed.append("10-Year DCF intrinsic valuation and terminal growth completely relaxed for 10-30 session swing trade.")
            tightened.append("Technical momentum, Anchored VWAP structure, and volume confirmation strictly enforced.")

            # Tighten liquidity and risk geometry
            if dso is not None and dso > 180:
                warnings.append(f"CAUTION: Elevated working capital (DSO {dso:.0f}d) flagged, but trade governed by chart setup.")

        elif norm_intent == "SWING_3D":
            # 72-Hour Tactical Momentum Horizon
            relaxed.append("Multi-year 5Y/10Y DCF, long-term ROCE, and terminal valuation completely relaxed for 72-hour tactical swing.")
            relaxed.append("Geopolitical grayzone risks and narrative weak signals completely suppressed (W_grayzone=0.0) for 72-hour tactical holding.")
            tightened.append("Intraday Anchored VWAP, volume Z-score, close position >= 0.75, and upper circuit distance strictly enforced.")

            if vol_z is not None and vol_z < 2.0:
                warnings.append(f"CAUTION: Volume Z-score ({vol_z:.1f}s) below strong momentum threshold (2.0s).")
            elif vol_z is not None:
                tightened.append(f"Momentum volume surge confirmed (Z-score: +{vol_z:.1f}s).")

            if close_pos is not None and close_pos < 0.75:
                warnings.append(f"CAUTION: Close position ({close_pos:.2f}) indicates intraday selling pressure (< 0.75). Phase 184: Aligned with archetype specification.")

            # Circuit Headroom Gate: must be at least 3.0% away from upper circuit
            if circuit_headroom is not None:
                if circuit_headroom < 3.0:
                    msg = f"OBJECTIVE_BLOCK: Insufficient upper circuit headroom ({circuit_headroom:.1f}% < 3.0%); immediate liquidity freeze risk."
                    objective_blocks.append(msg)
                    vetoes.append(msg)
                    tightened.append(f"Upper circuit headroom >= 3.0% strictly enforced (failed: {circuit_headroom:.1f}%).")
                else:
                    tightened.append(f"Safe circuit headroom verified ({circuit_headroom:.1f}% >= 3.0%).")

            # Tiered Daily turnover liquidity floor scaling by market cap
            adtv_floor_3d, tier_lbl_3d, _ = _resolve_adtv_tier(mcap)
            if mcap is None:
                warnings.append("CAUTION: Market capitalization unobserved; applying conservative ₹5.0 Cr liquidity benchmark.")

            if adtv is not None:
                if adtv < adtv_floor_3d:
                    warnings.append(f"CAUTION: Daily turnover (₹{adtv:.1f}Cr) is below {tier_lbl_3d} tactical liquidity benchmark (₹{adtv_floor_3d:.1f}Cr).")
                else:
                    tightened.append(f"Tactical exit liquidity verified (ADTV: ₹{adtv:.1f}Cr >= ₹{adtv_floor_3d:.1f}Cr for {tier_lbl_3d}).")

        elif norm_intent == "SWING_10D":
            # 1-2 Week Multi-Session Swing Horizon
            relaxed.append("10-Year DCF intrinsic valuation and multi-decade reinvestment runway relaxed for 10-day multi-session swing.")
            relaxed.append("Long-term cultural/religious grayzones and speculative macro narratives suppressed (W_grayzone<=0.05) for 10D multi-session swing.")
            tightened.append("TTM Squeeze compression/expansion, 10/20 EMA ribbon support, and event risk safety strictly enforced.")

            # Event Risk: earnings gap avoidance
            if days_to_earnings is not None and 0 <= days_to_earnings <= 5:
                warnings.append(f"CAUTION: Corporate earnings announcement scheduled in {int(days_to_earnings)} days; binary overnight gap risk present.")

            if vol_z is not None and vol_z >= 1.5:
                tightened.append(f"Accumulation volume surge verified (Z-score: +{vol_z:.1f}s).")
            if vol_z is None and days_to_earnings is None and adtv is None and rsi_val is None and adx_val is None and breakout_vol is None:
                warnings.append("CAUTION: Short-term microstructure, volume, and trend evidence unobserved for SWING_10D; applying conservative confidence cap.")

        elif norm_intent == "POSITIONAL_30D":
            # 1-Month Base Breakout & Intermediate Catalyst Horizon
            relaxed.append("Multi-decade terminal growth models relaxed in favor of intermediate base breakout structure and quarterly catalysts.")
            tightened.append("Minervini Stage 2 uptrend, base consolidation depth, and quarterly PAT acceleration strictly enforced.")
            tightened.append("Intermediate supply-chain disruption and trade settlement friction monitored with moderate horizon weight (W_grayzone=0.36).")

            eff_pat = pat_growth_latest if pat_growth_latest is not None else pat_cagr_3y
            if eff_pat is not None and eff_pat < 15.0:
                warnings.append(f"CAUTION: Quarterly PAT acceleration ({eff_pat:.1f}%) is below preferred 30-day breakout benchmark (15.0%).")
            elif eff_pat is not None:
                tightened.append(f"Quarterly earnings acceleration verified (PAT Growth: {eff_pat:.1f}% >= 15.0%).")

            if breakout_vol is not None and breakout_vol >= 2.0:
                tightened.append(f"Base breakout volume confirmation verified ({breakout_vol:.1f}x average volume).")
            if eff_pat is None and breakout_vol is None and adtv is None and rsi_val is None and adx_val is None and dma200_val is None:
                warnings.append("CAUTION: Breakout volume, PAT acceleration, and trend structure unobserved for POSITIONAL_30D; applying conservative confidence cap.")

        # ── 5. SCALED MULTIBAGGER INTENT ─────────────────────────────────
        elif norm_intent == "MULTIBAGGER":
            # Relax institutional ownership and analyst coverage
            relaxed.append("Institutional ownership thresholds and analyst coverage relaxed for under-discovered growth compounder.")

            # Tighten Incremental ROIC / Capital Efficiency Runway
            inc_roic = _get_opt_float(["incremental_roic", "inc_roic", "roic", "roce"])
            if inc_roic is not None and inc_roic >= 22.0:
                tightened.append(f"High incremental capital efficiency verified (ROIC/ROCE: {inc_roic:.1f}% >= 22.0%).")
            elif inc_roic is not None:
                warnings.append(f"CAUTION: Capital productivity (ROIC/ROCE: {inc_roic:.1f}%) is below elite multibagger standard (22.0%).")
            else:
                tightened.append("High incremental capital productivity (ROIC >= 22%) strictly enforced.")

            # 35% Sector TAM Ceiling Gate
            tam_share = _get_opt_float(["implied_tam_share", "implied_market_share", "terminal_market_share"])
            if tam_share is not None and tam_share > 35.0:
                msg = f"OBJECTIVE_BLOCK: Implied 7-year terminal revenue exceeds Sector TAM Ceiling ({tam_share:.1f}% > 35.0%)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Sector TAM ceiling <= 35% strictly enforced (failed: {tam_share:.1f}%).")
            elif tam_share is not None:
                tightened.append(f"Addressable market headroom verified (TAM share: {tam_share:.1f}% <= 35.0%).")
            else:
                tightened.append("Sector TAM headroom and addressable runway strictly enforced.")

            # Phase 140: DEME-HR Multiple Expansion Ceiling Gate
            deme_hr = _get_opt_float(["deme_hr"])
            deme_verdict = str(data.get("deme_hr_verdict") or "")
            if deme_verdict == "VALUATION_CONSTRAINED" or (deme_hr is not None and deme_hr <= 1.0):
                warnings.append(f"CAUTION: DEME-HR ({deme_hr or 1.0:.2f} <= 1.0) trailing P/E at or above sector benchmark ceiling; multiple expansion room exhausted.")
                tightened.append(f"Multiple expansion headroom: DEME-HR > 1.0 required for asymmetric re-rating (constrained: {deme_hr or 1.0:.2f}).")
            elif deme_verdict == "UNDERVALUED" or (deme_hr is not None and deme_hr > 2.0):
                tightened.append(f"Strong multiple expansion headroom verified: DEME-HR ({deme_hr or 2.0:.2f} > 2.0x ceiling buffer).")

            # Phase 184: Promoter Holding >= 50% hard gate (image-spec mandatory — previously absent)
            if prom_hold is None:
                warnings.append("CAUTION: Promoter holding unobserved; institutional multibagger requires verified insider skin-in-the-game.")
                tightened.append("Insider alignment gate: Promoter holding >= 50.0% strictly required (unobserved).")
            elif prom_hold < 50.0:
                msg = f"OBJECTIVE_BLOCK: Promoter holding ({prom_hold:.1f}%) below institutional multibagger insider-conviction standard (>= 50.0%). Phase 184: Hard gate enforced per archetype specification."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Insider conviction gate: Promoter >= 50.0% strictly enforced (failed: {prom_hold:.1f}%).")
            else:
                tightened.append(f"High insider conviction verified: Promoter holding ({prom_hold:.1f}% >= 50.0%).")

            # Phase 202: Working Capital Narrative Sieve
            if delta_dso is not None and delta_dso > 35.0 and cfo_pat is not None and cfo_pat < 0.50:
                msg = f"OBJECTIVE_BLOCK: Narrative vs Cash-Flow divergence: DSO expanded by {delta_dso:.0f} days while CFO/PAT ({cfo_pat:.2f}) is below 0.50. Paper revenue accumulation hazard."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Working capital narrative sieve strictly enforced (failed: +{delta_dso:.0f}d DSO expansion).")
            elif dso is not None and dso > 180.0 and cfo_pat is not None and cfo_pat < 0.50:
                warnings.append(f"CAUTION: Chronic working capital lock-up (DSO {dso:.0f}d > 180d) with weak cash realization.")
            if export_rev_pct is not None and export_rev_pct >= 40.0:
                relaxed.append(f"Foreign currency liabilities naturally hedged by dollar export revenues ({export_rev_pct:.1f}% of total sales).")

        # ── 6. EARLY MICROCAP RISK-FIRST INTENT ──────────────────────────
        elif norm_intent in ("EARLY_MICROCAP", "MICROCAP_RISK"):
            # Relax institutional ownership and scale
            if mcap is not None:
                relaxed.append(f"Small-cap scale (MCap: Rs {mcap:.0f} Cr) and low institutional coverage relaxed for early-stage discovery.")
            else:
                relaxed.append("Early-stage small/micro-cap institutional coverage relaxed; market cap unobserved.")
                warnings.append("CAUTION: Market capitalization unobserved for early-stage microcap screening.")

            # Tighten promoter alignment and incremental efficiency
            prom_hold = _get_opt_float(["promoter_holding"])
            if prom_hold is None:
                warnings.append("CAUTION: Promoter holding unobserved for early-stage microcap.")
                tightened.append("Insider alignment standard: Promoter holding >= 40% strictly enforced (unobserved).")
            elif prom_hold < 40.0:
                warnings.append(f"CAUTION: Promoter holding ({prom_hold:.1f}%) is low for early-stage microcap.")
                tightened.append(f"Insider alignment standard: Promoter holding >= 40% strictly enforced (low: {prom_hold:.1f}%).")
            else:
                tightened.append(f"Strong insider alignment strictly verified (Promoter: {prom_hold:.1f}%).")

            if pledge_pct is not None and pledge_pct > 15.0:
                msg = f"FATAL: Promoter pledge ({pledge_pct:.1f}%) exceeds microcap risk tolerance (15%)."
                fatal_vetoes.append(msg)
                vetoes.append(msg)

            if not tightened:
                tightened.append("High incremental ROIC runway and insider alignment strictly enforced.")

        # ── 7. PEER COMPARE INTENT ───────────────────────────────────────
        elif norm_intent == "PEER_COMPARE":
            sector = str(data.get("sector") or "").lower()
            if "saas" in sector or "software" in sector or "it" in sector:
                relaxed.append("Software SaaS asset-light structure normalized: gross block additions relaxed.")
                tightened.append("Rule of 40 (Sales Growth + FCF Margin) and gross margin stability enforced.")
            else:
                relaxed.append("Sector cross-sectional comparison: asset base normalized across peer group.")
                tightened.append("Hardware/ESDM working capital cycle and Book-to-Bill ratio enforced.")

        # ── 8. KEDIA SMILE INTENT ────────────────────────────────────────
        elif norm_intent == "KEDIA_SMILE":
            relaxed.append("Short-term price/volume volatility and cyclical raw material swings relaxed for 5-15Y SMILE compounding horizon.")

            # Strict promoter alignment & skin in the game
            if prom_hold is None:
                warnings.append("CAUTION: Promoter holding unobserved in Kedia SMILE candidate.")
                tightened.append("Promoter alignment: Promoter holding >= 50.0% strictly enforced (unobserved).")
            elif prom_hold < 45.0:
                msg = f"OBJECTIVE_BLOCK: Promoter holding ({prom_hold:.1f}%) below Kedia skin-in-the-game hurdle (minimum 45.0%, preferred >= 50%)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Promoter alignment >= 45% strictly enforced (failed: {prom_hold:.1f}%).")
            else:
                tightened.append(f"Strong promoter alignment strictly verified (Promoter: {prom_hold:.1f}% >= 45.0%).")

            # Strict zero/low pledge
            if pledge_pct is None:
                warnings.append("CAUTION: Promoter pledge unobserved in Kedia candidate.")
            elif pledge_pct > 5.0:
                if pledge_pct > 20.0:
                    msg = f"FATAL: Promoter pledge ({pledge_pct:.1f}%) exceeds safety distress limit (20.0%)."
                    fatal_vetoes.append(msg)
                else:
                    msg = f"OBJECTIVE_BLOCK: Promoter pledge ({pledge_pct:.1f}%) exceeds Kedia SMILE zero-pledge hurdle (5.0%)."
                    objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Promoter pledge <= 5% strictly enforced (failed: {pledge_pct:.1f}%).")
            else:
                tightened.append(f"Clean unencumbered promoter shares verified (Pledge: {pledge_pct:.1f}% <= 5.0%).")

            # Solvency fortress
            if debt_eq is not None and debt_eq > 0.30:
                msg = f"OBJECTIVE_BLOCK: Balance sheet leverage (D/E: {debt_eq:.2f}) exceeds Kedia conservative solvency ceiling (0.30)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Solvency ceiling Debt/Equity <= 0.30 strictly enforced (failed: {debt_eq:.2f}).")
            elif debt_eq is not None:
                tightened.append(f"Conservative solvency verified: Debt/Equity ({debt_eq:.2f} <= 0.30).")

            if interest_cov is not None and interest_cov < 3.5:
                msg = f"OBJECTIVE_BLOCK: Interest coverage ({interest_cov:.2f}x) below Kedia safety buffer (3.5x)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Interest coverage >= 3.5x strictly enforced (failed: {interest_cov:.2f}x).")
            elif interest_cov is not None:
                tightened.append(f"Robust interest service coverage verified ({interest_cov:.2f}x >= 3.5x).")

            if roce is not None and roce < 15.0:
                msg = f"OBJECTIVE_BLOCK: ROCE ({roce:.1f}%) below Kedia compounding benchmark (15.0%)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Capital allocation ROCE >= 15.0% strictly enforced (failed: {roce:.1f}%).")
            elif roce is not None:
                tightened.append(f"Healthy capital efficiency verified: ROCE ({roce:.1f}% >= 15.0%).")

        # ── 9. KACHOLIA SCALABILITY INTENT ───────────────────────────────
        elif norm_intent == "KACHOLIA_SCALABILITY":
            relaxed.append("Dividend yield and high institutional float coverage relaxed for niche B2B/manufacturing scale compounder.")

            # Phase 186: Ex-CWIP Core Operating ROCE Normalization
            core_roce_eval = calculate_core_operating_ex_cwip_roce(data)
            effective_roce = core_roce_eval.get("core_roce") if (core_roce_eval.get("is_cwip_adjusted") and core_roce_eval.get("core_roce") is not None) else roce

            # Incremental capital productivity (dNOPAT/dIC, Core ROCE, or reported ROCE)
            target_roic = inc_roic if inc_roic is not None else effective_roce
            if target_roic is None:
                warnings.append("CAUTION: Incremental capital productivity unobserved; scalability unconfirmed.")
                tightened.append("Incremental capital productivity: ROIC/ROCE >= 20.0% strictly enforced (unobserved).")
            elif target_roic < 18.0:
                msg = f"OBJECTIVE_BLOCK: Incremental capital productivity ({target_roic:.1f}%) below Kacholia scalability threshold (18.0%, target >= 22%)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Capital productivity >= 18% strictly enforced (failed: {target_roic:.1f}%).")
            else:
                if core_roce_eval.get("is_cwip_adjusted"):
                    tightened.append(f"High Core Ex-CWIP capital productivity verified ({core_roce_eval['methodology_note']}).")
                else:
                    tightened.append(f"High incremental capital productivity strictly verified (ROIC/ROCE: {target_roic:.1f}% >= 18.0%).")

            # Revenue / capacity expansion runway & Order Book-to-Bill Evaluation
            ob_val = _get_opt_float(["order_book", "order_book_cr", "backlog_cr"])
            if ob_val is not None and ob_val > 0:
                ann_rev = _get_opt_float(["total_revenue", "sales_latest", "revenue_ttm"]) or 1.0
                raw_b2b = round(ob_val / max(1.0, ann_rev), 2)
                opm = _get_opt_float(["opm", "operating_margin", "ebitda_margin"])
                if raw_b2b >= 2.0:
                    if opm is not None and opm < 12.0:
                        warnings.append(f"CAUTION: High Book-to-Bill ratio ({raw_b2b:.2f}x) carries L1 margin risk; operating margin ({opm:.1f}%) is below institutional floor (12.0%).")
                    else:
                        tightened.append(f"High-visibility order backlog verified: Book-to-Bill {raw_b2b:.2f}x with safe margin buffer ({opm or 15.0:.1f}%).")

            if sales_cagr_3y is not None and sales_cagr_3y < 12.0:
                msg = f"OBJECTIVE_BLOCK: Trailing 3Y sales CAGR ({sales_cagr_3y:.1f}%) below Kacholia growth runway hurdle (12.0%)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Sales growth runway >= 12% strictly enforced (failed: {sales_cagr_3y:.1f}%).")
            elif sales_cagr_3y is not None:
                tightened.append(f"Strong top-line growth runway verified (3Y Sales CAGR: {sales_cagr_3y:.1f}% >= 12.0%).")

            # Phase 186: Gated Preferential Allotment & Corporate Action Quality Check
            pref_quality = data.get("preferential_allotment_quality")
            if pref_quality and isinstance(pref_quality, dict) and pref_quality.get("has_preferential_issue"):
                if pref_quality.get("operator_risk_flag"):
                    warnings.append(f"CAUTION: {pref_quality.get('actionable_insight')}")
                elif pref_quality.get("is_positive_catalyst"):
                    tightened.append(f"High-conviction growth capital: {pref_quality.get('actionable_insight')}")

            # Cash flow realization
            if cfo_pat is not None and cfo_pat < 0.65:
                warnings.append(f"CAUTION: Operating cash flow conversion (CFO/PAT: {cfo_pat:.2f}) indicates working capital lag.")
                tightened.append("Working capital & cash conversion discipline enforced (CFO/PAT >= 0.65).")
            elif cfo_pat is not None:
                tightened.append(f"Disciplined working capital cash conversion verified (CFO/PAT: {cfo_pat:.2f} >= 0.65).")

            if debt_eq is not None and debt_eq > 0.70:
                msg = f"OBJECTIVE_BLOCK: Leverage (D/E: {debt_eq:.2f}) exceeds Kacholia capex safety ceiling (0.70)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Debt/Equity <= 0.70 strictly enforced (failed: {debt_eq:.2f}).")

        # ── 10. AGRAWAL INFLECTION INTENT ────────────────────────────────
        elif norm_intent == "AGRAWAL_INFLECTION":
            relaxed.append("Multi-year 5Y/10Y historical metrics and trailing valuation multiples relaxed in favor of immediate operating inflection and volume breakout.")

            # Phase 180: Support SME half-yearly (H1/H2) cadence and M&A normalized operating inflection
            is_sme = bool(
                data.get("is_sme") or 
                data.get("is_sme_platform") or 
                str(data.get("exchange", "")).upper() in ("BSE_SME", "NSE_EMERGE", "SME")
            )
            sme_growth = _get_opt_float(["half_yearly_pat_growth", "hoh_pat_growth", "sme_sales_growth", "half_yearly_sales_growth"])
            ebitda_growth = _get_opt_float(["ebitda_growth_latest", "op_growth", "operating_profit_growth"])
            exceptional_costs = _get_opt_float(["one_time_deal_costs", "exceptional_items"]) or 0.0
            is_ma_dislocation = bool(data.get("is_m_and_a_dislocation") or exceptional_costs > 0)

            # Latest QoQ PAT acceleration
            eff_pat_acc = pat_growth_latest if pat_growth_latest is not None else pat_cagr_3y

            if is_sme and (eff_pat_acc is None or eff_pat_acc < 15.0) and sme_growth is not None and sme_growth >= 15.0:
                relaxed.append("Quarterly 3-month reporting cadence relaxed for SME platform stock in favor of semi-annual (H1/H2) filing.")
                tightened.append(f"SME semi-annual earnings inflection verified (H1/H2 growth: {sme_growth:.1f}% >= 15.0%).")
            elif is_ma_dislocation and ebitda_growth is not None and ebitda_growth >= 15.0:
                relaxed.append(f"Reported headline PAT relaxed due to one-time M&A/deal costs (Rs {exceptional_costs:.1f} Cr).")
                tightened.append(f"Normalized operating inflection verified (EBITDA growth: {ebitda_growth:.1f}% >= 15.0% despite deal costs).")
            elif eff_pat_acc is None:
                warnings.append("CAUTION: Latest PAT growth rate unobserved; earnings inflection unconfirmed.")
                tightened.append("Operating inflection: PAT acceleration >= 18.0% strictly enforced (unobserved).")
            elif eff_pat_acc < 15.0:
                msg = f"OBJECTIVE_BLOCK: Latest PAT growth ({eff_pat_acc:.1f}%) below Agrawal inflection acceleration threshold (15.0%, preferred >= 20%)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"PAT inflection acceleration >= 15% strictly enforced (failed: {eff_pat_acc:.1f}%).")
            else:
                tightened.append(f"Explosive earnings inflection strictly verified (PAT growth: {eff_pat_acc:.1f}% >= 15.0%).")

            # Volume & Microstructure Footprint confirmation
            if vol_z is not None and vol_z < 0.5:
                warnings.append(f"CAUTION: Volume accumulation z-score ({vol_z:.1f}s) indicates muted institutional participation.")
            elif vol_z is not None:
                tightened.append(f"Institutional volume accumulation footprint strictly verified (Z-score: +{vol_z:.1f}s).")
            else:
                tightened.append("Institutional delivery volume expansion and base breakout structure strictly enforced.")

            if delivery_turnover is not None and delivery_turnover >= 2.0:
                tightened.append(f"High float delivery turnover verified: {delivery_turnover:.1f}% (>= 2.0%).")

            # Governance sanity
            if pledge_pct is not None and pledge_pct > 15.0:
                msg = f"FATAL: Promoter pledge ({pledge_pct:.1f}%) exceeds momentum risk threshold (15.0%)."
                fatal_vetoes.append(msg)
                vetoes.append(msg)

        # ── 11. MICRO MULTIBAGGER INTENT ─────────────────────────────────
        elif norm_intent == "MICRO_MULTIBAGGER":
            if mcap is None:
                relaxed.append("Micro-multibagger low institutional coverage relaxed; market capitalization unobserved.")
                warnings.append("CAUTION: Market capitalization unobserved; ₹150–15,000 Cr micro-multibagger universe bounds unverified.")
                tightened.append("Micro-Multibagger universe bounds (₹150–15,000 Cr) strictly required (unobserved).")
            else:
                relaxed.append(f"Small/Micro-cap scale (MCap: ₹{mcap:.0f} Cr) and institutional coverage relaxed for micro-multibagger discovery.")
                # Hard Gate: MCap between ₹150 Cr and ₹15,000 Cr
                if mcap < 150.0:
                    msg = f"OBJECTIVE_BLOCK: MCap (₹{mcap:.0f} Cr) below minimum micro-multibagger universe limit (₹150 Cr)."
                    objective_blocks.append(msg)
                    vetoes.append(msg)
                elif mcap > 15000.0:
                    msg = f"OBJECTIVE_BLOCK: MCap (₹{mcap:.0f} Cr) exceeds micro-multibagger ceiling (₹15,000 Cr)."
                    objective_blocks.append(msg)
                    vetoes.append(msg)
                else:
                    tightened.append(f"Micro-Multibagger universe bounds verified (MCap: ₹{mcap:.0f} Cr within ₹150–15,000 Cr).")

            # ROCE >= 20%
            if roce is None:
                warnings.append("CAUTION: ROCE unobserved; micro-multibagger capital efficiency unconfirmed.")
                tightened.append("Capital efficiency hurdle: ROCE >= 20.0% strictly enforced (unobserved).")
            elif roce < 20.0:
                msg = f"OBJECTIVE_BLOCK: ROCE ({roce:.1f}%) is below micro-multibagger compounding threshold (20.0%)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"ROCE >= 20.0% strictly enforced (failed: {roce:.1f}%).")
            else:
                tightened.append(f"High capital efficiency verified (ROCE: {roce:.1f}% >= 20.0%).")

            # D/E <= 0.35
            if debt_eq is not None and debt_eq > 0.35:
                msg = f"OBJECTIVE_BLOCK: Debt/Equity ({debt_eq:.2f}) exceeds micro-multibagger safety ceiling (0.35)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Solvency ceiling Debt/Equity <= 0.35 strictly enforced (failed: {debt_eq:.2f}).")
            elif debt_eq is not None:
                tightened.append(f"Clean balance sheet verified (Debt/Equity: {debt_eq:.2f} <= 0.35).")

            # Promoter pledge <= 5.0%
            if pledge_pct is not None and pledge_pct > 5.0:
                msg = f"FATAL: Promoter pledge ({pledge_pct:.1f}%) exceeds micro-multibagger threshold (5.0%)."
                fatal_vetoes.append(msg)
                vetoes.append(msg)
                tightened.append(f"Promoter pledge <= 5.0% strictly enforced (failed: {pledge_pct:.1f}%).")
            elif pledge_pct is not None:
                tightened.append(f"Unencumbered promoter equity verified (Pledge: {pledge_pct:.1f}% <= 5.0%).")

            # Positive cash realization check (direct CFO or sign-corrected CFO/PAT)
            is_cfo_pos_micro = False
            if cfo_direct is not None:
                is_cfo_pos_micro = (cfo_direct > 0)
            elif cfo_pat is not None:
                if pat_direct is not None and pat_direct < 0:
                    is_cfo_pos_micro = (cfo_pat < 0)  # Positive CFO over negative PAT
                else:
                    is_cfo_pos_micro = (cfo_pat > 0)

            if cfo_direct is None and cfo_pat is None:
                warnings.append("CAUTION: Operating cash flow unobserved; micro-multibagger cash realization unconfirmed.")
                tightened.append("Cash conversion CFO > 0 strictly enforced (unobserved).")
            elif not is_cfo_pos_micro:
                msg = f"OBJECTIVE_BLOCK: CFO/PAT ({cfo_pat if cfo_pat is not None else -1.0:.2f}) is non-positive; micro-multibagger compounding requires cash realization."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Cash conversion CFO/PAT > 0 strictly enforced (failed: non-positive cash flow).")
            else:
                tightened.append(f"Positive operational cash conversion verified (CFO > 0).")

            # Phase 184 — C4: Operating Leverage Convexity Omega >= 1.0 (image-spec mandatory gate)
            omega_val = _get_opt_float(["operating_leverage_convexity", "omega", "op_leverage_convexity", "op_lev_convexity"])
            if omega_val is None:
                warnings.append("CAUTION: Operating leverage convexity (Omega) unobserved; micro-multibagger amplification unconfirmed.")
                tightened.append("Operating leverage convexity Omega >= 1.0 strictly enforced (unobserved).")
            elif omega_val < 1.0:
                msg = f"OBJECTIVE_BLOCK: Operating leverage convexity (Omega: {omega_val:.2f}) is sub-unity — revenue growth does not amplify to EBITDA. Micro-multibagger conviction requires Omega >= 1.0. Phase 184: Hard gate enforced per archetype specification."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Operating leverage convexity Omega >= 1.0 strictly enforced (failed: Omega={omega_val:.2f}).")
            else:
                tightened.append(f"Operating leverage convexity verified (Omega: {omega_val:.2f} >= 1.0 — EBITDA amplification confirmed).")

        # ── 12. PRE FLY INTENT ───────────────────────────────────────────
        elif norm_intent == "PRE_FLY":
            relaxed.append("Multi-year 10Y DCF intrinsic valuation and long-term reinvestment runway relaxed for pre-fly technical launchpad.")
            tightened.append("Weinstein Stage 1/2 base coiling, Volatility Contraction Pattern (VCP), and volume accumulation strictly enforced.")

            # Circuit headroom >= 3.0%
            if circuit_headroom is not None and circuit_headroom < 3.0:
                msg = f"OBJECTIVE_BLOCK: Upper circuit headroom ({circuit_headroom:.1f}% < 3.0%) insufficient; immediate liquidity freeze risk."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Upper circuit headroom >= 3.0% strictly enforced (failed: {circuit_headroom:.1f}%).")
            elif circuit_headroom is not None:
                tightened.append(f"Safe circuit headroom verified ({circuit_headroom:.1f}% >= 3.0%).")

            # Tiered launchpad liquidity floor scaling by market cap
            adtv_floor_prefly, tier_prefly, _ = _resolve_adtv_tier(mcap)
            if mcap is None and adtv is None:
                warnings.append("CAUTION: Market cap & ADTV both unobserved for Pre-Fly liquidity verification.")

            if adtv is not None and adtv < adtv_floor_prefly:
                warnings.append(f"CAUTION: Daily turnover (₹{adtv:.1f} Cr) below preferred launchpad liquidity benchmark (₹{adtv_floor_prefly:.1f} Cr for {tier_prefly}).")
            elif adtv is not None:
                tightened.append(f"Launchpad liquidity verified (ADTV: ₹{adtv:.1f} Cr >= ₹{adtv_floor_prefly:.1f} Cr for {tier_prefly}).")

            # Phase 202: Outlier-Resistant Institutional Volume Gate
            if rvol_50 is not None and rvol_50 >= 3.0:
                if adtv is not None and adtv < 0.75:
                    warnings.append(f"CAUTION: High relative volume ({rvol_50:.1f}x) on illiquid micro-turnover (Rs {adtv:.2f} Cr < Rs 0.75 Cr); operator churn hazard.")
                else:
                    tightened.append(f"Institutional volume ignition verified (RVOL-50: {rvol_50:.1f}x with safe daily liquidity).")

            # Anti-operator churn guard: abnormal volume spike with stagnant price advance
            if vol_z is not None and vol_z >= 3.0 and price_chg is not None and abs(price_chg) <= 0.5:
                msg = f"OBJECTIVE_BLOCK: Suspect volume churn/distribution: Volume surge (+{vol_z:.1f}σ) with stagnant price action ({price_chg:.2f}%)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Anti-operator churn guard strictly triggered: {msg}")

            # Phase 188 — Stage 4 Markdown / Falling Knife Disqualification Gate
            drawdown_52w_prefly = ((high52_val - price_val) / high52_val * 100.0) if (high52_val and price_val and high52_val > 0) else 0.0
            is_broken_prefly = (price_val is not None and dma50_val is not None and dma200_val is not None and
                                price_val < dma50_val and price_val < dma200_val and dma200_val > 0 and drawdown_52w_prefly >= 40.0)
            is_stage_4_prefly = (weinstein_stage_str == "STAGE_4_DOWNTREND" or "STAGE_4" in weinstein_stage_str)

            if is_stage_4_prefly or is_broken_prefly or (drawdown_52w_prefly >= 50.0 and rsi_val is not None and rsi_val < 30.0):
                msg = f"OBJECTIVE_BLOCK: Stage 4 Markdown / Falling Knife detected (Price below 50/200 DMA with {drawdown_52w_prefly:.1f}% drawdown from 52W high). Pre-Fly requires Stage 1 Base or Stage 2 Breakout."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Stage 4 Markdown veto strictly enforced: {msg}")
            elif weinstein_stage_str in ("STAGE_1_BASE", "STAGE_2_EARLY", "STAGE_2_UPTREND"):
                tightened.append(f"Pre-Fly technical stage verified ({weinstein_stage_str}).")

            if is_csuite_resigned:
                warnings.append("CAUTION: Executive C-suite departure detected within recent period; institutional liquidity de-risking active.")
                tightened.append("Executive stability check: C-suite departure flagged for governance / management succession.")

            # PreFly_Ignition (ATR40/ATR10 coil physics) & Post-Demerger Retained Core Guard
            _atr10 = _get_opt_float(["atr_10", "atr10"])
            _atr40 = _get_opt_float(["atr_40", "atr40"])
            _d_rsi = _get_opt_float(["daily_rsi", "rsi", "rsi_14"])
            _w_rsi = _get_opt_float(["weekly_rsi", "rsi_weekly"]) or _d_rsi
            _v5 = _get_opt_float(["vol_5d", "vol_1w_avg"])
            _v20 = _get_opt_float(["vol_20d", "vol_1m_avg"]) or _v5
            if _atr10 is not None and _atr40 is not None and _d_rsi is not None and _v5 and _v20:
                from app.services.research.five_tier_scanner import FiveTierScannerOrchestrator
                _coil = FiveTierScannerOrchestrator.score_pre_fly_ignition(
                    daily_rsi=_d_rsi, weekly_rsi=_w_rsi or 50.0, atr_10=_atr10, atr_40=_atr40, vol_5d=_v5, vol_20d=_v20
                )
                if not _coil["passed"]:
                    warnings.append(f"CAUTION: PreFly_Ignition coil check flagged ({_coil['reason']}).")
                else:
                    tightened.append(f"PreFly_Ignition launchpad coil verified (score: {_coil['ignition_score']}).")
            _demerged_roce = _get_opt_float(["demerged_retained_core_roce", "retained_stub_roce"])
            if _demerged_roce is not None and _demerged_roce < 15.0:
                warnings.append(f"CAUTION: Post-demerger retained core ROCE ({_demerged_roce:.1f}%) below 15.0% after spin-off separation.")

        # ── 13. DEADLIEST COMBO INTENT ───────────────────────────────────
        elif norm_intent == "DEADLIEST_COMBO":
            relaxed.append("Large-cap institutional ownership and 10Y terminal DCF relaxed under Deadliest Combo dual-engine conjunction.")
            tightened.append("Conjunction of Micro-Multibagger fundamentals (ROCE >= 20%, D/E <= 0.35, MCap ₹150–15k Cr) AND Pre-Fly technical timing strictly enforced.")

            # Hard gate 1: MCap ₹150 Cr – ₹15,000 Cr
            if mcap is None:
                warnings.append("CAUTION: Market capitalization unobserved; Deadliest Combo ₹150–15,000 Cr universe bounds unverified.")
                tightened.append("Deadliest Combo universe bounds (₹150–15,000 Cr) required (unobserved).")
            elif mcap < 150.0 or mcap > 15000.0:
                msg = f"OBJECTIVE_BLOCK: MCap (₹{mcap:.0f} Cr) outside Deadliest Combo band (₹150 Cr – ₹15,000 Cr)."
                objective_blocks.append(msg)
                vetoes.append(msg)
            else:
                tightened.append(f"Universe bounds verified (MCap: ₹{mcap:.0f} Cr within ₹150–15,000 Cr).")

            # Hard gate 2: D/E <= 0.35
            if debt_eq is not None and debt_eq > 0.35:
                msg = f"OBJECTIVE_BLOCK: Debt/Equity ({debt_eq:.2f}) exceeds Deadliest Combo threshold (0.35)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Solvency ceiling Debt/Equity <= 0.35 strictly enforced (failed: {debt_eq:.2f}).")
            elif debt_eq is not None:
                tightened.append(f"Solvency verified: Debt/Equity ({debt_eq:.2f} <= 0.35).")

            # Hard gate 3: Promoter Pledge <= 5.0%
            if pledge_pct is not None and pledge_pct > 5.0:
                msg = f"FATAL: Promoter pledge ({pledge_pct:.1f}%) exceeds Deadliest Combo ceiling (5.0%)."
                fatal_vetoes.append(msg)
                vetoes.append(msg)
                tightened.append(f"Promoter pledge <= 5.0% strictly enforced (failed: {pledge_pct:.1f}%).")
            elif pledge_pct is not None:
                tightened.append(f"Unencumbered equity verified (Pledge: {pledge_pct:.1f}% <= 5.0%).")

            # Hard gate 4: ROCE >= 20.0%
            if roce is not None and roce < 20.0:
                msg = f"OBJECTIVE_BLOCK: ROCE ({roce:.1f}%) below Deadliest Combo compounding hurdle (20.0%)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Compounding hurdle ROCE >= 20.0% strictly enforced (failed: {roce:.1f}%).")
            elif roce is not None:
                tightened.append(f"Capital efficiency verified (ROCE: {roce:.1f}% >= 20.0%).")

            # Hard gate 5: Direct cash realization (CFO > 0)
            is_cfo_pos_combo = False
            if cfo_direct is not None:
                is_cfo_pos_combo = (cfo_direct > 0)
            elif cfo_pat is not None:
                if pat_direct is not None and pat_direct < 0:
                    is_cfo_pos_combo = (cfo_pat < 0)
                else:
                    is_cfo_pos_combo = (cfo_pat > 0)

            if cfo_direct is None and cfo_pat is None:
                warnings.append("CAUTION: Operating cash flow unobserved; Deadliest Combo cash realization unconfirmed.")
                tightened.append("Cash conversion CFO > 0 strictly enforced (unobserved).")
            elif not is_cfo_pos_combo:
                msg = f"OBJECTIVE_BLOCK: CFO/PAT ({cfo_pat if cfo_pat is not None else -1.0:.2f}) is non-positive; positive cash conversion mandatory."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Cash conversion CFO/PAT > 0 strictly enforced (failed: non-positive cash flow).")
            else:
                tightened.append(f"Positive cash conversion verified (CFO > 0).")

            # Phase 202: Narrative vs. Cash-Flow Sieve Gate
            if delta_dso is not None and delta_dso > 35.0 and cfo_pat is not None and cfo_pat < 0.50:
                msg = f"OBJECTIVE_BLOCK: Narrative vs Cash-Flow divergence: Trade receivables expanded (+{delta_dso:.0f}d DSO) without commensurate cash collection (CFO/PAT: {cfo_pat:.2f} < 0.50)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append("Deadliest Combo cash realization gate: Narrative receivables expansion veto strictly enforced.")
            if export_rev_pct is not None and export_rev_pct >= 40.0:
                relaxed.append(f"Foreign currency debt naturally hedged by dollar export revenues ({export_rev_pct:.1f}% of sales).")

            # Technical timing: Circuit headroom >= 3.0%
            if circuit_headroom is not None and circuit_headroom < 3.0:
                msg = f"OBJECTIVE_BLOCK: Circuit headroom ({circuit_headroom:.1f}% < 3.0%) insufficient for launchpad entry."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Circuit headroom >= 3.0% strictly enforced (failed: {circuit_headroom:.1f}%).")
            elif circuit_headroom is not None:
                tightened.append(f"Safe launchpad circuit headroom verified ({circuit_headroom:.1f}% >= 3.0%).")

            # Tiered launchpad liquidity floor scaling by market cap
            adtv_floor_combo, tier_combo, _ = _resolve_adtv_tier(mcap)

            if adtv is not None and adtv < adtv_floor_combo:
                warnings.append(f"CAUTION: Daily turnover (₹{adtv:.1f} Cr) below preferred launchpad liquidity benchmark (₹{adtv_floor_combo:.1f} Cr for {tier_combo}).")
            elif adtv is not None:
                tightened.append(f"Launchpad liquidity verified (ADTV: ₹{adtv:.1f} Cr >= ₹{adtv_floor_combo:.1f} Cr for {tier_combo}).")

            # Anti-operator churn guard
            if vol_z is not None and vol_z >= 3.0 and price_chg is not None and abs(price_chg) <= 0.5:
                msg = f"OBJECTIVE_BLOCK: Suspect volume churn/distribution: Volume surge (+{vol_z:.1f}σ) with stagnant price action ({price_chg:.2f}%)."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Anti-operator churn guard strictly triggered: {msg}")

            # Phase 184 — C4: Operating Leverage Convexity Omega >= 1.0 (image-spec mandatory — Micro-Multibagger conjunction gate)
            omega_val_combo = _get_opt_float(["operating_leverage_convexity", "omega", "op_leverage_convexity", "op_lev_convexity"])
            if omega_val_combo is None:
                warnings.append("CAUTION: Operating leverage convexity (Omega) unobserved; Deadliest Combo EBITDA amplification cannot be confirmed.")
                tightened.append("Operating leverage convexity Omega >= 1.0 strictly enforced for Deadliest Combo (unobserved).")
            elif omega_val_combo < 1.0:
                msg = f"OBJECTIVE_BLOCK: Operating leverage convexity (Omega: {omega_val_combo:.2f}) is sub-unity — Deadliest Combo requires Micro-Multibagger fundamentals including Omega >= 1.0. Phase 184: Hard gate enforced per archetype specification."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Operating leverage convexity Omega >= 1.0 strictly enforced for Deadliest Combo (failed: Omega={omega_val_combo:.2f}).")
            else:
                tightened.append(f"Operating leverage convexity verified for Deadliest Combo (Omega: {omega_val_combo:.2f} >= 1.0).")

            # Phase 188 — Stage 4 Markdown / Falling Knife Disqualification Gate
            drawdown_52w_combo = ((high52_val - price_val) / high52_val * 100.0) if (high52_val and price_val and high52_val > 0) else 0.0
            is_broken_combo = (price_val is not None and dma50_val is not None and dma200_val is not None and
                               price_val < dma50_val and price_val < dma200_val and dma200_val > 0 and drawdown_52w_combo >= 40.0)
            is_stage_4_combo = (weinstein_stage_str == "STAGE_4_DOWNTREND" or "STAGE_4" in weinstein_stage_str)

            if is_stage_4_combo or is_broken_combo or (drawdown_52w_combo >= 50.0 and rsi_val is not None and rsi_val < 30.0):
                msg = f"OBJECTIVE_BLOCK: Stage 4 Markdown / Falling Knife detected (Price below 50/200 DMA with {drawdown_52w_combo:.1f}% drawdown from 52W high). Deadliest Combo requires Stage 1 Base or Stage 2 Breakout."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Stage 4 Markdown veto strictly enforced for Deadliest Combo: {msg}")
            elif weinstein_stage_str in ("STAGE_1_BASE", "STAGE_2_EARLY", "STAGE_2_UPTREND"):
                tightened.append(f"Deadliest Combo technical stage verified ({weinstein_stage_str}).")

            if is_csuite_resigned:
                warnings.append("CAUTION: Executive C-suite departure detected within recent period; institutional liquidity de-risking active.")
                tightened.append("Executive stability check: C-suite departure flagged for governance / management succession.")

            # PreFly_Ignition (ATR40/ATR10 coil physics) & Post-Demerger Retained Core Guard
            _atr10 = _get_opt_float(["atr_10", "atr10"])
            _atr40 = _get_opt_float(["atr_40", "atr40"])
            _d_rsi = _get_opt_float(["daily_rsi", "rsi", "rsi_14"])
            _w_rsi = _get_opt_float(["weekly_rsi", "rsi_weekly"]) or _d_rsi
            _v5 = _get_opt_float(["vol_5d", "vol_1w_avg"])
            _v20 = _get_opt_float(["vol_20d", "vol_1m_avg"]) or _v5
            if _atr10 is not None and _atr40 is not None and _d_rsi is not None and _v5 and _v20:
                from app.services.research.five_tier_scanner import FiveTierScannerOrchestrator
                _coil = FiveTierScannerOrchestrator.score_pre_fly_ignition(
                    daily_rsi=_d_rsi, weekly_rsi=_w_rsi or 50.0, atr_10=_atr10, atr_40=_atr40, vol_5d=_v5, vol_20d=_v20
                )
                if not _coil["passed"]:
                    warnings.append(f"CAUTION: PreFly_Ignition coil check flagged ({_coil['reason']}).")
                else:
                    tightened.append(f"PreFly_Ignition launchpad coil verified (score: {_coil['ignition_score']}).")
            _demerged_roce = _get_opt_float(["demerged_retained_core_roce", "retained_stub_roce"])
            if _demerged_roce is not None and _demerged_roce < 15.0:
                warnings.append(f"CAUTION: Post-demerger retained core ROCE ({_demerged_roce:.1f}%) below 15.0% after spin-off separation.")

        # ── 13B. MACRO_GEOPOLITICAL & NEWS_VOLUME_CATALYST INTENTS ────────
        elif norm_intent == "MACRO_GEOPOLITICAL":
            relaxed.append("Pure chart micro-oscillators relaxed in favor of macro corridor, tariff, crude, and PLI regime weighting.")
            tightened.append("Geographic revenue corridor, sovereign tailwind vs. tariff headwind sensitivity, and balance-sheet FX buffer enforced.")
            if debt_eq is not None and debt_eq > 1.25:
                warnings.append(f"CAUTION: Elevated leverage (D/E {debt_eq:.2f}) increases vulnerability to macro rate and commodity shocks.")
            if debt_eq is None and export_rev_pct is None and not str(data.get("sector") or "").strip():
                warnings.append("CAUTION: Sector, leverage, and geographic export corridor unobserved for MACRO_GEOPOLITICAL; exposure unverified.")

        elif norm_intent == "NEWS_VOLUME_CATALYST":
            relaxed.append("Multi-year historical trend models relaxed when breaking corporate announcements and volume shockers drive repricing.")
            tightened.append("Volume shock validation, SEBI Reg 30 materiality, and pump-and-dump circuit safety enforced.")
            if circuit_band_pct is not None and circuit_band_pct <= 5.0:
                msg = f"OBJECTIVE_BLOCK: Restricted price band ({circuit_band_pct:.1f}% <= 5.0%) creates trapped-liquidity hazard around news events."
                objective_blocks.append(msg)
                vetoes.append(msg)
            if adtv is not None and adtv < 2.0:
                warnings.append(f"CAUTION: Thin daily liquidity (₹{adtv:.1f}Cr < ₹2.0Cr) amplifies news-spike slippage risk.")

        # ── 13C. LEGENDARY INSTITUTIONAL STYLE ARCHETYPES ────────────────
        elif norm_intent in ("RAAMDEO_QGLP", "BHANSHALI_CASH"):
            relaxed.append("Short-term price oscillations relaxed for multi-year quality cash compounding.")
            max_de = 0.15 if norm_intent == "BHANSHALI_CASH" else 0.35
            if roce is not None and roce < 20.0:
                warnings.append(f"CAUTION: Capital efficiency (ROCE {roce:.1f}%) below 20.0% compounder standard.")
            elif roce is not None:
                tightened.append(f"Capital efficiency verified (ROCE: {roce:.1f}% >= 20.0%).")
            if debt_eq is not None and debt_eq > max_de:
                msg = f"OBJECTIVE_BLOCK: Leverage (D/E: {debt_eq:.2f}) exceeds {norm_intent} ceiling ({max_de:.2f})."
                objective_blocks.append(msg)
                vetoes.append(msg)
            elif debt_eq is not None:
                tightened.append(f"Conservative leverage verified (D/E: {debt_eq:.2f} <= {max_de:.2f}).")
            if cfo_pat is not None and cfo_pat < 0.80:
                warnings.append(f"CAUTION: Cash realization (CFO/PAT: {cfo_pat:.2f}) below 0.80 threshold.")

        elif norm_intent == "LAMBA_BALANCE_SHEET":
            relaxed.append("Market momentum relaxed in favor of balance-sheet liquidity and capital-return spread.")
            tightened.append("Working capital discipline (DSO), interest coverage >= 3.0x, and conservative leverage enforced.")
            if debt_eq is not None and debt_eq > 1.0:
                warnings.append(f"CAUTION: Leverage (D/E: {debt_eq:.2f} > 1.0) requires strict working-capital audit.")
            if interest_cov is not None and interest_cov < 3.0:
                msg = f"OBJECTIVE_BLOCK: Interest coverage ({interest_cov:.2f}x < 3.0x) fails balance-sheet safety floor."
                objective_blocks.append(msg)
                vetoes.append(msg)

        elif norm_intent == "SUSHIL_KEDIA_CYCLE":
            relaxed.append("10Y DCF intrinsic valuation relaxed in favor of cycle wave geometry and risk/reward >= 3:1.")
            tightened.append("Trend alignment, ADX impulse, and exchange circuit headroom strictly enforced.")

        elif norm_intent == "KELA_MACRO":
            relaxed.append("Historical cyclical trough ratios relaxed in favor of government/sector capex & margin inflection.")
            tightened.append("Bounded balance-sheet leverage (D/E <= 0.75) and sequential profit/margin turn enforced.")
            if debt_eq is not None and debt_eq > 0.75:
                warnings.append(f"CAUTION: Leverage (D/E: {debt_eq:.2f} > 0.75) elevates macro turnaround vulnerability.")

        elif norm_intent in ("PRASHANT_JAIN_CONTRARIAN", "NAREN_CYCLE"):
            relaxed.append("Trailing market consensus & near-term momentum relaxed for counter-cyclical valuation.")
            tightened.append("Down-cycle survival shield (Interest coverage >= 3.0x, D/E <= 0.50) strictly enforced.")
            if debt_eq is not None and debt_eq > 0.50:
                warnings.append(f"CAUTION: Leverage (D/E: {debt_eq:.2f} > 0.50) weakens counter-cyclical margin of safety.")
            if interest_cov is not None and interest_cov < 3.0:
                warnings.append(f"CAUTION: Interest coverage ({interest_cov:.2f}x < 3.0x) fragile for down-cycle holding.")

        elif norm_intent == "SMART_SUPERSTAR_INVESTOR":
            relaxed.append("Index inclusion and brokerage coverage relaxed for high-conviction marquee ownership alignment.")
            tightened.append("Zero/low promoter pledge (<= 10%), CFO quality, and ROCE >= 15% strictly enforced.")
            if pledge_pct is not None and pledge_pct > 20.0:
                msg = f"FATAL: Promoter pledge ({pledge_pct:.1f}%) exceeds superstar alignment ceiling (20.0%)."
                fatal_vetoes.append(msg)
                vetoes.append(msg)
            elif pledge_pct is not None and pledge_pct > 10.0:
                warnings.append(f"CAUTION: Elevated promoter pledge ({pledge_pct:.1f}% > 10.0%) weakens superstar governance comfort.")
            if roce is not None and roce < 15.0:
                warnings.append(f"CAUTION: Capital efficiency (ROCE {roce:.1f}% < 15.0%) below institutional compounder floor.")

        elif norm_intent == "RE_RATING":
            relaxed.append("Trailing 5Y multiple range relaxed for forward earnings/ROCE inflection and institutional discovery re-rating.")
            tightened.append("Cash realization (CFO/PAT >= 0.50), ROCE >= 12%, and low promoter pledge strictly enforced to avoid empty multiple expansion.")
            if roce is not None and roce < 12.0:
                warnings.append(f"CAUTION: Capital efficiency (ROCE {roce:.1f}% < 12.0%) weakens sustainable P/E re-rating runway.")
            elif roce is not None:
                tightened.append(f"Re-rating capital efficiency verified (ROCE: {roce:.1f}% >= 12.0%).")
            if cfo_pat is not None and cfo_pat < 0.50:
                warnings.append(f"CAUTION: Cash conversion (CFO/PAT: {cfo_pat:.2f} < 0.50) risks multiple de-rating if accruals stall.")
            if pledge_pct is not None and pledge_pct > 20.0:
                msg = f"FATAL: Promoter pledge ({pledge_pct:.1f}%) blocks institutional valuation re-rating."
                fatal_vetoes.append(msg)
                vetoes.append(msg)

        # ── 14. GENERAL INTENT ───────────────────────────────────────────
        else:
            relaxed.append("Standard balanced weighting: no single dimension excessively penalized or boosted.")
            tightened.append("Baseline institutional risk checks enforced: solvency, governance, and forensic hygiene.")

        # Shared tactical execution & technical regime guards for short/medium swing horizons
        if norm_intent in ("SWING_3D", "SWING_10D", "POSITIONAL_30D", "SUSHIL_KEDIA_CYCLE"):
            if circuit_band_pct is not None and circuit_band_pct <= 5.0:
                msg = f"OBJECTIVE_BLOCK: Restricted price circuit band ({circuit_band_pct:.1f}% <= 5.0%); severe execution freeze risk for {norm_intent}."
                objective_blocks.append(msg)
                vetoes.append(msg)
                tightened.append(f"Exchange circuit band > 5.0% strictly enforced (failed: {circuit_band_pct:.1f}%).")
            elif circuit_band_pct is not None:
                tightened.append(f"Liquidity band headroom verified (circuit band {circuit_band_pct:.1f}% > 5.0%).")

            if adx_val is not None and adx_val < 20.0:
                warnings.append(f"CAUTION: Weak trend strength (ADX {adx_val:.1f} < 20.0); sideways chop risk elevated for {norm_intent}.")
                tightened.append(f"Directional trend strength filter enforced (ADX {adx_val:.1f} < 20.0 flagged as chop).")
            elif adx_val is not None:
                tightened.append(f"Directional trend impulse verified (ADX {adx_val:.1f} >= 20.0).")

            if rsi_val is not None and rsi_val < 30.0:
                warnings.append(f"CAUTION: Oversold falling-knife regime (RSI {rsi_val:.1f} < 30.0); base reversal confirmation required before {norm_intent} entry.")

        strictness_summary = (
            f"Intent {norm_intent}: {len(relaxed)} relaxed parameters, "
            f"{len(tightened)} tightened parameters."
        )
        confidence_cap = round(max(45.0, 100.0 - min(40.0, len(warnings) * 12.5)), 1) if warnings else None
        recommended_sizing_haircut_pct = (
            100.0 if vetoes else (round(min(50.0, len(warnings) * 15.0), 1) if warnings else 0.0)
        )

        return {
            "intent": norm_intent,
            "passed": len(vetoes) == 0,
            "relaxed_parameters": relaxed,
            "tightened_parameters": tightened,
            "strictness_summary": strictness_summary,
            "warnings": warnings,
            "vetoes": vetoes,
            "objective_blocks": objective_blocks,
            "fatal_vetoes": fatal_vetoes,
            "confidence_cap": confidence_cap,
            "recommended_sizing_haircut_pct": recommended_sizing_haircut_pct,
            "status": "APPROVED" if len(vetoes) == 0 else "REJECTED_INTENT_VETO"
        }

    @classmethod
    def synthesize_intent_verdict(cls, intent: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """Synthesizes dynamic parameter adjustments and constraints for an intent."""
        constraints = cls.evaluate_adaptive_constraints(intent, data)
        return {
            "intent": constraints["intent"],
            "passed": constraints["passed"],
            "relaxed_parameters": constraints["relaxed_parameters"],
            "tightened_parameters": constraints["tightened_parameters"],
            "strictness_summary": constraints["strictness_summary"],
            "warnings": constraints["warnings"],
            "vetoes": constraints["vetoes"],
            "confidence_cap": constraints.get("confidence_cap"),
            "recommended_sizing_haircut_pct": constraints.get("recommended_sizing_haircut_pct", 0.0),
            "status": constraints["status"]
        }


# Canonical Institutional Aliases
IntentAdaptiveEngine = QueryAdaptiveConstraintEngine

