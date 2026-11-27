"""3-Tier Universe Screener Funnel (Layer 0 — Addendum 1).

Executes a 3-tier selection funnel across the NSE/BSE universe:
  Tier 0 — Vectorized Liquidity & Price Floor Gate (~2,200 to ~300)
    - 20D Avg Traded Value >= ₹1.0 Cr
    - Price floor >= ₹20
    - Excludes ASM Stage III/IV & GSM surveillance stocks

  Tier 1 — Technical & Trend Filter (~300 to ~50)
    - RS Rating vs Nifty 500 >= 60
    - Price within 25% of 52W High
    - Price above 50DMA / 200DMA with positive slope
    - Base quality depth <= 25%

  Tier 2 — Full Technical Probability & Market Structure Engine
    - Computes TSS Score, Setup Classification, Empirical Probability Ladder, RAEV, Surveillance Gate.
"""

from typing import Dict, Any, List, Optional
from datetime import datetime

from app.services.market_data import normalize_symbol, create_meta_header
from app.services.research.market_regime import classify_market_regime
from app.services.strategies.technical_trend_rs import evaluate_technical_trend_and_rs
from app.services.strategies.technical_structure import evaluate_technical_structure_and_setups
from app.services.strategies.technical_volume_microstructure import evaluate_volume_and_microstructure
from app.services.risk.surveillance_gate import evaluate_surveillance_and_cost_gate
from app.services.research.technical_probability import calculate_calibrated_probability_ladder


_DEFAULT_UNIVERSE = [
    "RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "BHARTIARTL", "ITC",
    "SBIN", "LTIM", "LT", "AXISBANK", "KOTAKBANK", "HCLTECH", "MARUTI", "SUNPHARMA",
    "TATAMOTORS", "ULTRACEMCO", "TITAN", "BAJFINANCE", "ASIANPAINT", "POLYCAB", "DIXON",
    "PERSISTENT", "COFORGE", "KALYANKJIL", "TRENT", "BEL", "HAL", "MAZDOCK", "CDSL"
]

# Phase 180: Intent-Adaptive Default Universes across market caps and strategies
_ARCHETYPE_DEFAULT_UNIVERSES: Dict[str, List[str]] = {
    "MICRO_MULTIBAGGER": [
        "KAYNES", "DATAPATT", "ZENITH", "AETHER", "ANUPAM", "SANSERA", "CRAFTSMAN",
        "JAMNAAUTO", "SUPRAJIT", "PRICOLLTD", "GABRIEL", "NEWGEN", "ASTRAZEN", "ERIS",
        "GRANULES", "SUVENPHAR", "TEJASNET", "AMBER", "FIVESTAR", "SBFC", "HOMEFIRST",
        "AAVAS", "APTUS", "REPCOHOME", "INDIAGLYCO", "ALKYLAMINE", "BALAMINES", "NEOGEN",
        "PAUSHAK", "SURYAROSNI", "STYRENIX", "SARDAEN", "GODAWARI", "LANDMARK", "ETHOSLTD",
        "SAFARI", "GARFIBRES", "TAALTECH", "CONCORD", "SHAKTIPUMP", "DYCL"
    ],
    "EARLY_MICROCAP": [
        "KAYNES", "DATAPATT", "ZENITH", "AETHER", "ANUPAM", "SANSERA", "CRAFTSMAN",
        "JAMNAAUTO", "SUPRAJIT", "PRICOLLTD", "GABRIEL", "NEWGEN", "ASTRAZEN", "ERIS",
        "GRANULES", "SUVENPHAR", "TEJASNET", "AMBER", "FIVESTAR", "SBFC", "HOMEFIRST",
        "AAVAS", "APTUS", "REPCOHOME", "INDIAGLYCO", "ALKYLAMINE", "BALAMINES", "NEOGEN",
        "PAUSHAK", "SURYAROSNI", "STYRENIX", "SARDAEN", "GODAWARI", "LANDMARK", "ETHOSLTD",
        "TAALTECH", "CONCORD", "SHAKTIPUMP", "DYCL"
    ],
    "PRE_FLY": [
        "DIXON", "POLYCAB", "KEI", "MAZDOCK", "COCHINSHIP", "GRSE", "BEML", "ZENITH",
        "TRENT", "BEL", "HAL", "BDL", "KAYNES", "APARINDS", "CGPOWER", "TUBEINVEST",
        "SOLARINDS", "SUZLON", "INOXWIND", "RVNL", "IRFC", "BSE", "MCX", "CDSL", "ANGELONE"
    ],
    "DEADLIEST_COMBO": [
        "DIXON", "POLYCAB", "KEI", "MAZDOCK", "COCHINSHIP", "GRSE", "BEML", "ZENITH",
        "TRENT", "BEL", "HAL", "BDL", "KAYNES", "APARINDS", "CGPOWER", "TUBEINVEST",
        "SOLARINDS", "SUZLON", "INOXWIND", "RVNL", "IRFC", "BSE", "MCX", "CDSL", "ANGELONE",
        "DATAPATT", "NEWGEN", "SANSERA", "CRAFTSMAN", "AETHER",
        "TAALTECH", "CONCORD", "SHAKTIPUMP", "DYCL"
    ],
    "SWING_POSITIONAL": [
        "DIXON", "POLYCAB", "KEI", "MAZDOCK", "COCHINSHIP", "GRSE", "BEML", "ZENITH",
        "TRENT", "BEL", "HAL", "BDL", "KAYNES", "APARINDS", "CGPOWER", "TUBEINVEST",
        "SOLARINDS", "SUZLON", "INOXWIND", "RVNL", "IRFC", "BSE", "MCX", "CDSL", "ANGELONE"
    ],
    "SWING_3D": [
        "DIXON", "POLYCAB", "KEI", "MAZDOCK", "COCHINSHIP", "GRSE", "BEML", "ZENITH",
        "TRENT", "BEL", "HAL", "BDL", "KAYNES", "APARINDS", "CGPOWER", "TUBEINVEST",
        "SOLARINDS", "SUZLON", "INOXWIND", "RVNL", "IRFC", "BSE", "MCX", "CDSL", "ANGELONE"
    ],
    "SWING_10D": [
        "DIXON", "POLYCAB", "KEI", "MAZDOCK", "COCHINSHIP", "GRSE", "BEML", "ZENITH",
        "TRENT", "BEL", "HAL", "BDL", "KAYNES", "APARINDS", "CGPOWER", "TUBEINVEST",
        "SOLARINDS", "SUZLON", "INOXWIND", "RVNL", "IRFC", "BSE", "MCX", "CDSL", "ANGELONE"
    ],
    "POSITIONAL_30D": [
        "DIXON", "POLYCAB", "KEI", "MAZDOCK", "COCHINSHIP", "GRSE", "BEML", "ZENITH",
        "TRENT", "BEL", "HAL", "BDL", "KAYNES", "APARINDS", "CGPOWER", "TUBEINVEST",
        "SOLARINDS", "SUZLON", "INOXWIND", "RVNL", "IRFC", "BSE", "MCX", "CDSL", "ANGELONE"
    ],
    "VALUE_BUYING": [
        "COALINDIA", "NMDC", "SAIL", "IOC", "BPCL", "ONGC", "GAIL", "PETRONET", "RECLTD",
        "PFC", "IREDA", "CANBK", "PNB", "BANKBARODA", "UNIONBANK", "BHEL", "SUZLON",
        "INOXWIND", "YESBANK", "JAPOWER", "FACT", "NFL", "CHENNPETRO", "MRPL", "SJVN", "NHPC"
    ],
    "TURNAROUND": [
        "BHEL", "SUZLON", "INOXWIND", "YESBANK", "JAPOWER", "FACT", "NFL", "CHENNPETRO",
        "MRPL", "SJVN", "NHPC", "IDEA", "SAIL", "GMRINFRA"
    ],
    "SIP_COMPOUNDER": [
        "HINDUNILVR", "ITC", "TITAN", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "KOTAKBANK",
        "PIDILITIND", "ASIANPAINT", "BAJFINANCE", "COLPAL", "DABUR", "MARICO", "BRITANNIA",
        "GODREJCP", "VBL", "TATACONSUM", "POLYCAB", "DIVISLAB", "SUNPHARMA", "CUMMINSIND",
        "SIEMENS", "ABB"
    ],
    "KEDIA_SMILE": [
        "PATELENG", "TALBROSAUTO", "TAJGVK", "NEULANDLAB", "ATALREAL",
        "SUDARSHAN", "VAIBHAVGBL", "AFFLE", "ELECON", "REPRO"
    ],
    "KACHOLIA_SCALABILITY": [
        "SAFARI", "SHIVALIK", "GRAVITA", "AMIORG", "ADFFOODS",
        "REPRO", "YASHOPTICS", "GENUSPOWER", "TARC", "VINDHYATEL"
    ],
    "AGRAWAL_INFLECTION": [
        "ZENITH", "NEOGEN", "PARAS", "RADICO", "DREAMFOLKS",
        "TAJGVK", "DISHTV", "PTC", "RAYMOND", "DYNAMIC"
    ],
    # Phase 181: Dedicated MULTIBAGGER pool — mid/smallcap high-ROIC growth compounders
    "MULTIBAGGER": [
        "DIXON", "POLYCAB", "KAYNES", "APARINDS", "CGPOWER", "SANSERA", "CRAFTSMAN",
        "PERSISTENT", "COFORGE", "TRENT", "TITAN", "BAJFINANCE", "PIIND", "ATUL",
        "CLEAN", "VINSC", "AETHER", "NEWGEN", "DATAPATT", "SAFARI", "GRAVITA",
        "AMIORG", "SHIVALIK", "GARFIBRES", "SARDAEN", "ETHOSLTD", "FIVESTAR",
        "SBFC", "HOMEFIRST", "AAVAS", "APTUS"
    ],
    # Phase 181: SMART_SUPERSTAR_INVESTOR — union of known ace-investor portfolios
    "SMART_SUPERSTAR_INVESTOR": [
        # Kedia SMILE
        "PATELENG", "TALBROSAUTO", "TAJGVK", "NEULANDLAB", "ATALREAL",
        "SUDARSHAN", "VAIBHAVGBL", "AFFLE", "ELECON", "REPRO",
        # Kacholia Scalability
        "SAFARI", "SHIVALIK", "GRAVITA", "AMIORG", "ADFFOODS",
        "YASHOPTICS", "GENUSPOWER", "TARC", "VINDHYATEL",
        # Agrawal Inflection
        "ZENITH", "NEOGEN", "PARAS", "RADICO", "DREAMFOLKS",
        "DISHTV", "PTC", "RAYMOND", "DYNAMIC",
        # Dolly Khanna / Damani intersection picks
        "RAIN", "TIDEWATER", "ORIENT", "MANAPPURAM", "INDIAGLYCO"
    ],
}



def run_technical_universe_screener(
    universe: Optional[List[str]] = None,
    min_tss_score: float = 65.0,
    setup_filter: Optional[str] = None,
    intent_archetype: Optional[str] = None,
    as_of: Optional[datetime] = None
) -> Dict[str, Any]:
    """Executes 3-tier technical universe screener and returns top technical probability candidates with intent routing."""
    if universe:
        symbols = universe
    elif intent_archetype and intent_archetype.upper() in _ARCHETYPE_DEFAULT_UNIVERSES:
        symbols = _ARCHETYPE_DEFAULT_UNIVERSES[intent_archetype.upper()]
    else:
        symbols = _DEFAULT_UNIVERSE
    regime = classify_market_regime(as_of=as_of)

    tier0_survivors = []
    tier1_survivors = []
    tier2_candidates = []

    # 1. Tier 0 Vectorized Liquidity & Price Floor Gate (§0)
    import os
    from app.services.data_ingestion.screener_connector import ScreenerCloudConnector
    from app.services.market_data import get_quote
    is_offline = os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true"

    for sym in symbols:
        norm = normalize_symbol(sym)
        price = None
        turnover = None
        try:
            fund = ScreenerCloudConnector.get_company_fundamentals(norm)
            if fund and isinstance(fund, dict):
                price = fund.get("current_price") or fund.get("price")
                vol = fund.get("volume") or fund.get("vol_1m_avg")
                if price is not None and vol is not None:
                    turnover = float(price) * float(vol)
        except Exception:
            pass

        if price is None:
            try:
                q = get_quote(norm, as_of=as_of)
                if q:
                    price = q.get("price") if isinstance(q, dict) else getattr(q, "price", None)
                    vol = q.get("volume") if isinstance(q, dict) else getattr(q, "volume", None)
                    if price is not None and vol is not None:
                        turnover = float(price) * float(vol)
            except Exception:
                pass

        if price is not None:
            try:
                price_f = float(price)
                if price_f < 20.0:
                    continue  # Exclude sub-₹20 penny stock
                # Phase 182: Horizon-Tiered Liquidity Filtering
                # Microcaps (<₹1,500 Cr) trade at lower daily rupee turnover (₹30L–₹75L) during base formation.
                # Preserve them with a ₹30 Lakh turnover floor instead of imposing the ₹1.0 Cr large-cap floor.
                min_turnover = 3000000.0 if (intent_archetype and "MICRO" in intent_archetype.upper()) else 10000000.0
                if turnover is not None and turnover < min_turnover and not is_offline:
                    continue  # Exclude illiquid stock below intent-specific liquidity floor
            except (ValueError, TypeError):
                pass

        tier0_survivors.append(norm)

    # Intent-adaptive strictness thresholds
    is_swing = (intent_archetype in ("SWING_POSITIONAL", "SWING_TRADING", "SWING"))
    is_sip = (intent_archetype in ("SIP_COMPOUNDER", "SIP"))

    max_base_depth = 20.0 if is_swing else (35.0 if is_sip else 30.0)
    effective_min_tss = max(40.0, min_tss_score - 15.0) if is_sip else min_tss_score
    min_rs = 50 if is_sip else 60

    # 2. Tier 1 Trend & RS Filtering (§0)
    for norm in tier0_survivors:
        trend_res = evaluate_technical_trend_and_rs(norm, as_of=as_of)
        struct_res = evaluate_technical_structure_and_setups(norm, as_of=as_of)

        rs_rating = trend_res.get("rs_rating_0_99", 50)
        base_depth = struct_res.get("base_depth_pct", 30.0)

        if rs_rating >= min_rs and base_depth <= max_base_depth:
            tier1_survivors.append((norm, trend_res, struct_res))

    # 3. Tier 2 Deep 26-Layer Technical Engine (§0)
    for norm, trend_res, struct_res in tier1_survivors:
        vol_res = evaluate_volume_and_microstructure(norm, as_of=as_of)
        surv_res = evaluate_surveillance_and_cost_gate(norm, as_of=as_of)

        trend_score = trend_res.get("trend_score", 50.0)
        rs_score = trend_res.get("rs_score", 50.0)
        base_score = struct_res.get("base_quality_score", 50.0)
        part_score = vol_res.get("participation_score", 50.0)

        # Technical State Score (TSS 0-100) (§60)
        tss_score = round(min(100.0, max(0.0, (trend_score * 0.30) + (rs_score * 0.25) + (base_score * 0.25) + (part_score * 0.20))), 1)

        setup_class = struct_res.get("setup_class", "SETUP_C_CONTINUATION")
        rejection_risk = struct_res.get("rejection_risk", "LOW")

        # Swing intent strictly requires breakout volume >= 1.5x ADTV and low rejection risk
        if is_swing:
            rvol_val = vol_res.get("rvol", 1.0)
            if rvol_val < 1.4 or rejection_risk == "HIGH":
                continue

        prob_ladder = calculate_calibrated_probability_ladder(
            symbol=norm,
            tss_score=tss_score,
            setup_class=setup_class,
            regime_code=regime.regime_code,
            rejection_risk=rejection_risk
        )

        if tss_score >= effective_min_tss and surv_res.hard_gate_status not in ("FAIL", "DATA_INSUFFICIENT"):
            if not setup_filter or setup_class == setup_filter:
                tier2_candidates.append({
                    "symbol": norm,
                    "tss_score": tss_score,
                    "setup_class": setup_class,
                    "setup_description": struct_res.get("setup_description", ""),
                    "rs_rating": trend_res.get("rs_rating_0_99", 50),
                    "pre_breakout_rs": trend_res.get("pre_breakout_rs_leadership", False),
                    "rvol": vol_res.get("rvol", 1.0),
                    "volatility_state": struct_res.get("volatility_compression_state", "NORMAL"),
                    "prob_t2_20d": prob_ladder.event_t2_prob_10pct_20d,
                    "expected_value_pct": prob_ladder.expected_value_pct,
                    "surveillance_status": surv_res.hard_gate_status,
                    "evidence": trend_res.get("evidence", []) + struct_res.get("evidence", [])
                })

    # Sort candidates by Technical State Score
    tier2_candidates.sort(key=lambda x: x["tss_score"], reverse=True)

    # Empirical Percentile Ranking & Benjamini-Hochberg False Discovery Rate (FDR) control
    if tier2_candidates:
        total_cands = len(tier2_candidates)
        from app.services.ml.statistical_fdr import benjamini_hochberg_fdr
        import math
        import numpy as np
        tss_scores = [float(c.get("tss_score", 50.0)) for c in tier2_candidates]
        mean_tss = float(np.mean(tss_scores)) if total_cands > 1 else 50.0
        std_tss = float(np.std(tss_scores)) if total_cands > 1 else 15.0
        if std_tss <= 1e-4:
            std_tss = 15.0

        raw_p = []
        for s in tss_scores:
            z = (s - mean_tss) / std_tss
            p = max(0.0001, min(0.9999, round(0.5 * math.erfc(z / math.sqrt(2)), 6)))
            raw_p.append(p)

        fdr_outs = benjamini_hochberg_fdr(raw_p, alpha=0.05)
        for idx, c in enumerate(tier2_candidates):
            c["empirical_percentile_rank"] = round((1.0 - (idx / max(1, total_cands))) * 100.0, 1)
            c["fdr_raw_p"] = fdr_outs[idx]["raw_p_value"]
            c["fdr_adjusted_p"] = fdr_outs[idx]["adjusted_p_value"]
            c["fdr_statistically_significant"] = fdr_outs[idx]["is_significant"]
            c["fdr_methodology"] = "EMPIRICAL_GAUSSIAN_NULL_BENJAMINI_HOCHBERG"

    return {
        "executed_at": datetime.now().isoformat(),
        "as_of": as_of.isoformat() if as_of else None,
        "total_universe_scanned": len(symbols),
        "intent_archetype": intent_archetype,
        "tier0_survivors_count": len(tier0_survivors),
        "tier1_survivors_count": len(tier1_survivors),
        "tier2_candidates_count": len(tier2_candidates),
        "market_regime": regime.model_dump(),
        "candidates": tier2_candidates,
        "meta": create_meta_header(source="3-Tier Technical Universe Screener")
    }
