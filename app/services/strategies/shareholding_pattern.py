"""Shareholding-Pattern Intelligence Engine (§24).



Tracks FII/DII/Mutual Fund flows, institutional accumulation streaks, retail distribution signals,

free-float index inclusion catalysts, and ownership concentration risks.

"""



import os
import re
from typing import Dict, Any, Optional, List

from datetime import datetime

from app.services.market_data import normalize_symbol, create_meta_header, get_quote

from app.models.schemas import ShareholdingPatternIntelligence





def evaluate_shareholding_pattern(

    symbol: str,

    shareholding_data: Optional[Dict[str, Any]] = None,

    as_of: Optional[datetime] = None

) -> Dict[str, Any]:

    """Evaluates institutional flow momentum, accumulation streaks, and float catalysts."""

    norm_symbol = normalize_symbol(symbol)

    

    if shareholding_data is None or (isinstance(shareholding_data, dict) and len(shareholding_data) > 0):
        caller_dict = dict(shareholding_data) if isinstance(shareholding_data, dict) else None
        _auto_data: Dict[str, Any] = {}
        try:
            from app.services.research_data import ResearchDataStore
            store = ResearchDataStore()
            ow_snaps = store.get_ownership_snapshots(norm_symbol, as_of=as_of, limit=12)
            if ow_snaps:
                # Prefer institutional-complete quarterly snapshots (Screener/NSE XBRL) over partial yfinance rows.
                dedup_by_period: Dict[str, Dict[str, Any]] = {}
                for snap in ow_snaps:
                    p_key = str(snap.get("period_end") or "")
                    has_inst = snap.get("fii_pct") is not None or snap.get("dii_pct") is not None
                    conf_val = float(snap.get("confidence") or 0.0)
                    prev = dedup_by_period.get(p_key)
                    if prev is None:
                        dedup_by_period[p_key] = snap
                    else:
                        prev_has_inst = prev.get("fii_pct") is not None or prev.get("dii_pct") is not None
                        prev_conf = float(prev.get("confidence") or 0.0)
                        if (has_inst and not prev_has_inst) or (has_inst == prev_has_inst and conf_val > prev_conf):
                            dedup_by_period[p_key] = snap
                ordered_snaps = [
                    dedup_by_period[k] for k in sorted(dedup_by_period.keys(), reverse=True)
                ]
                inst_snaps = [
                    s for s in ordered_snaps
                    if s.get("fii_pct") is not None or s.get("dii_pct") is not None
                ]
                trend_snaps = inst_snaps if inst_snaps else ordered_snaps
                latest_ow = trend_snaps[0]
                prior_ow = trend_snaps[1] if len(trend_snaps) >= 2 else None
                fii_cur = latest_ow.get("fii_pct")
                dii_cur = latest_ow.get("dii_pct")
                prom_cur = latest_ow.get("promoter_pct")
                pub_cur = latest_ow.get("public_pct")
                fii_prev = prior_ow.get("fii_pct") if prior_ow else None
                dii_prev = prior_ow.get("dii_pct") if prior_ow else None
                pub_prev = prior_ow.get("public_pct") if prior_ow else None
                fii_qoq = round(float(fii_cur) - float(fii_prev), 2) if (fii_cur is not None and fii_prev is not None) else None
                dii_qoq = round(float(dii_cur) - float(dii_prev), 2) if (dii_cur is not None and dii_prev is not None) else None

                # Count consecutive quarters with positive net institutional (FII + DII) accumulation
                acc_q = 0
                if len(trend_snaps) >= 2:
                    for qi in range(len(trend_snaps) - 1):
                        cur_i = trend_snaps[qi]
                        prv_i = trend_snaps[qi + 1]
                        if cur_i.get("fii_pct") is None and cur_i.get("dii_pct") is None:
                            break
                        cur_tot = float(cur_i.get("fii_pct") or 0.0) + float(cur_i.get("dii_pct") or 0.0)
                        prv_tot = float(prv_i.get("fii_pct") or 0.0) + float(prv_i.get("dii_pct") or 0.0)
                        if cur_tot > prv_tot:
                            acc_q += 1
                        else:
                            break

                retail_tr = "UNKNOWN"
                if pub_cur is not None and pub_prev is not None:
                    retail_tr = "DECREASING" if float(pub_cur) < float(pub_prev) else ("INCREASING" if float(pub_cur) > float(pub_prev) else "FLAT")

                pledge_resolved = next(
                    (s.get("promoter_pledge_pct") for s in ordered_snaps if s.get("promoter_pledge_pct") is not None),
                    None,
                )

                _auto_data.update({
                    "promoter_holding_pct": prom_cur,
                    "promoter_pledge_pct": pledge_resolved,
                    "fii_holding_pct": fii_cur,
                    "fii_qoq_change": fii_qoq,
                    "dii_mf_holding_pct": dii_cur,
                    "dii_qoq_change": dii_qoq,
                    "institutional_accumulation_quarters": acc_q if prior_ow else None,
                    "retail_holding_trend": retail_tr,
                })

            sm_q = store.get_smart_money_holdings_quarters(norm_symbol, as_of=as_of)
            if sm_q.get("current_holders"):
                _auto_data["tracked_holders"] = sm_q["current_holders"]
            if sm_q.get("historical_holders"):
                _auto_data["historical_holders"] = sm_q["historical_holders"]

            db_deals = store.get_bulk_deals(norm_symbol, as_of=as_of, limit=50)
            if db_deals:
                _auto_data["daily_bulk_deals"] = db_deals
        except Exception:
            pass

        try:
            from app.services.db import get_connection
            conn = get_connection()
            sym_clean = norm_symbol.replace(".NS", "").replace(".BO", "")
            row = conn.execute(
                "SELECT fii_holding, dii_holding, market_cap, current_price FROM company_fundamentals WHERE symbol = ? OR symbol = ?",
                (norm_symbol, sym_clean),
            ).fetchone()
            conn.close()
            if row:
                fii_h = float(row[0]) if row[0] is not None else None
                dii_h = float(row[1]) if row[1] is not None else None
                mcap = float(row[2]) if row[2] is not None else None
                if mcap is not None and mcap > 5_000_000.0:
                    mcap = mcap / 1e7
                if _auto_data.get("fii_holding_pct") is None and fii_h is not None:
                    _auto_data["fii_holding_pct"] = fii_h
                if _auto_data.get("dii_mf_holding_pct") is None and dii_h is not None:
                    _auto_data["dii_mf_holding_pct"] = dii_h
                if mcap is not None:
                    _auto_data["free_float_market_cap_cr"] = round(mcap * 0.4, 2)
                if row[3] is not None:
                    _auto_data["current_price"] = float(row[3])
        except Exception:
            pass

        if caller_dict is not None:
            # Merge only keys NOT explicitly passed by caller (preserving test-passed empty lists/zeros)
            if "tracked_holders" not in caller_dict and "public_shareholders_above_1pct" not in caller_dict and "tracked_holders" in _auto_data:
                caller_dict["tracked_holders"] = _auto_data["tracked_holders"]
            if "historical_holders" not in caller_dict and "prior_quarter_holders" not in caller_dict and "historical_holders" in _auto_data:
                caller_dict["historical_holders"] = _auto_data["historical_holders"]
            if "daily_bulk_deals" not in caller_dict and "bulk_deals" not in caller_dict and "daily_bulk_deals" in _auto_data:
                caller_dict["daily_bulk_deals"] = _auto_data["daily_bulk_deals"]
            for opt_k in (
                "promoter_pledge_pct", "fii_qoq_change", "dii_qoq_change",
                "institutional_accumulation_quarters", "retail_holding_trend",
                "free_float_market_cap_cr", "current_price",
            ):
                if caller_dict.get(opt_k) is None and _auto_data.get(opt_k) is not None:
                    caller_dict[opt_k] = _auto_data[opt_k]
            if caller_dict.get("fii_holding_pct") is None and caller_dict.get("fii_holding") is None and _auto_data.get("fii_holding_pct") is not None:
                caller_dict["fii_holding_pct"] = _auto_data["fii_holding_pct"]
            if caller_dict.get("dii_mf_holding_pct") is None and caller_dict.get("dii_holding_pct") is None and caller_dict.get("dii_holding") is None and _auto_data.get("dii_mf_holding_pct") is not None:
                caller_dict["dii_mf_holding_pct"] = _auto_data["dii_mf_holding_pct"]
            shareholding_data = caller_dict
        elif _auto_data and (
            _auto_data.get("fii_holding_pct") is not None
            or _auto_data.get("dii_mf_holding_pct") is not None
            or _auto_data.get("promoter_holding_pct") is not None
            or _auto_data.get("daily_bulk_deals")
            or _auto_data.get("tracked_holders")
        ):
            shareholding_data = _auto_data



    if not shareholding_data:

        return {

            "symbol": norm_symbol,

            "status": "data_insufficient",

            "executed_at": datetime.now().isoformat(),

            "institutional_flow_score": None,

            "accumulation_quarters": None,

            "index_catalyst": "UNASSESSED",

            "pattern_intelligence": None,

            "evidence": ["No institutional shareholding pattern filings observed."],

            "meta": create_meta_header(source="Shareholding Pattern Intelligence Engine (§24)")

        }



    data = shareholding_data

    evidence = []



    # Phase 198 C8: Replace bullish imputation defaults with None-aware logic.

    # Previous: fii_qoq=1.4, dii_qoq=0.9, accumulation_quarters=3 (all bullish).

    # Fix: cap institutional_flow_score at 50.0 when key QoQ/streak data missing.

    fii_raw = data.get("fii_holding_pct")

    fii_pct = float(fii_raw) if fii_raw is not None else 0.0

    fii_qoq_raw = data.get("fii_qoq_change")

    dii_raw = data.get("dii_mf_holding_pct")

    dii_pct = float(dii_raw) if dii_raw is not None else 0.0

    dii_qoq_raw = data.get("dii_qoq_change")

    accum_q_raw = data.get("institutional_accumulation_quarters")

    retail_raw = data.get("retail_holding_trend")

    retail_trend = str(retail_raw).upper() if retail_raw is not None else "UNKNOWN"

    mcap_raw = data.get("free_float_market_cap_cr")

    mcap_crores = float(mcap_raw) if mcap_raw is not None else 0.0

    if mcap_crores > 5_000_000.0:

        mcap_crores = mcap_crores / 1e7



    _shareholding_data_incomplete = (

        fii_raw is None

        or dii_raw is None

        or fii_qoq_raw is None

        or dii_qoq_raw is None

        or accum_q_raw is None

    )



    fii_qoq = float(fii_qoq_raw) if fii_qoq_raw is not None else 0.0

    dii_qoq = float(dii_qoq_raw) if dii_qoq_raw is not None else 0.0

    accumulation_quarters = int(accum_q_raw) if accum_q_raw is not None else 0



    # Institutional Flow Score (0-100)

    fii_score = min(30.0, max(0.0, (fii_qoq + 2.0) * 7.5))

    dii_score = min(30.0, max(0.0, (dii_qoq + 2.0) * 7.5))

    streak_score = min(25.0, accumulation_quarters * 6.25)

    retail_score = 15.0 if retail_trend == "DECREASING" else 0.0



    institutional_flow_score = round(min(100.0, fii_score + dii_score + streak_score + retail_score), 1)
    # Phase 198 C8: Cap score at 50.0 when institutional QoQ/streak data is absent
    if _shareholding_data_incomplete:
        institutional_flow_score = min(institutional_flow_score, 50.0)



    # Free Float Index Inclusion Catalyst Check

    if mcap_crores >= 15000.0:

        index_catalyst = "NIFTY_100_INCLUSION_CANDIDATE"

    elif mcap_crores >= 4000.0:

        index_catalyst = "NIFTY_MIDCAP_150_INCLUSION_CANDIDATE"

    elif mcap_crores >= 1000.0:

        index_catalyst = "NIFTY_SMALLCAP_250_INCLUSION_CANDIDATE"

    else:

        index_catalyst = "MICRO_CAP_EXPANSION"



    concentration_risk = "HIGH" if (fii_pct + dii_pct) > 65.0 or fii_pct > 35.0 else "BALANCED"



    if _shareholding_data_incomplete:
        evidence.append("SHAREHOLDING_DATA_INCOMPLETE: QoQ flow data or streak data absent; institutional_flow_score capped at 50.0.")
    evidence.append(f"Institutional Flow Score: {institutional_flow_score}/100 | Streak: {accumulation_quarters} quarters")

    evidence.append(f"FII: {fii_pct:.1f}% ({fii_qoq:+.1f}% QoQ) | DII/MF: {dii_pct:.1f}% ({dii_qoq:+.1f}% QoQ)")

    evidence.append(f"Retail Holding Trend: {retail_trend} | Float Catalyst: {index_catalyst}")



    # Reporting lag evaluation

    cur_p = data.get("current_price")

    q_end_p = data.get("filing_quarter_end_price") or data.get("quarter_end_price")

    lag_eval = calculate_reporting_lag_risk(cur_p, q_end_p)

    if lag_eval.get("warning"):

        evidence.append(lag_eval["warning"])



    # Smart money clustering evaluation (active co-investors >= 1%)

    holders_list = data.get("tracked_holders") or data.get("public_shareholders_above_1pct") or []

    clustering_eval = detect_smart_money_clustering(holders_list)

    if clustering_eval["is_smart_money_clustered"]:

        evidence.append(f"Smart Money Clustering Confirmed: {clustering_eval['cluster_count']} ace investors present ({', '.join(clustering_eval['tracked_entities'])}).")



    # Phase 178-4: Phantom Superstar Exit Gate — now automatic (previously opt-in only).

    # Detects stealth exits below 1% SEBI disclosure threshold without manual triggering.

    hist_holders_list = data.get("historical_holders") or data.get("prior_quarter_holders") or []

    queried_sup = data.get("queried_superstar") or None

    phantom_eval = detect_phantom_superstar_status(

        symbol=norm_symbol,

        current_holders=holders_list,

        historical_holders=hist_holders_list,

        queried_superstar=queried_sup,

    )

    if phantom_eval["is_phantom_detected"]:

        exited_names = [e["superstar_entity"] for e in phantom_eval["exited_superstars"]]

        evidence.append(

            f"[WARNING: {phantom_eval['verdict_label']}] "

            f"Phantom exit detected for: {', '.join(exited_names)}. "

            f"Conviction haircut: -{phantom_eval['conviction_haircut_pts']:.0f} pts applied."

        )



    # Daily bulk deals tracking (T+0 exchange disclosures)

    bulk_deals_input = data.get("daily_bulk_deals") or data.get("bulk_deals")

    bulk_eval = track_daily_bulk_deals(norm_symbol, raw_deals=bulk_deals_input, as_of=as_of)

    if bulk_eval.get("has_deals") and bulk_eval.get("tracked_smart_money_deals"):

        evidence.extend(bulk_eval["evidence"])



    # Phase 180: Free-Float Squeeze & SME Liquidity Risk Guard

    squeeze_eval = calculate_free_float_squeeze(data)

    sme_eval = evaluate_sme_liquidity_guard(data)

    pref_eval = evaluate_preferential_allotment_quality(data)

    if squeeze_eval.get("is_float_squeezed"):

        evidence.append(f"[CATALYST: {squeeze_eval['squeeze_tier']}] {squeeze_eval['actionable_insight']}")

    if sme_eval.get("is_sme"):

        evidence.append(f"[RISK GUARD: {sme_eval['liquidity_risk_grade']}] {sme_eval['liquidity_warning']}")

    if pref_eval.get("has_preferential_issue"):

        prefix = "CATALYST" if pref_eval.get("is_positive_catalyst") else "CAUTION"

        evidence.append(f"[{prefix}: {pref_eval['subscriber_tier']}] {pref_eval['actionable_insight']}")



    intelligence = ShareholdingPatternIntelligence(

        fii_holding_pct=fii_pct,

        fii_qoq_change=fii_qoq,

        dii_mf_holding_pct=dii_pct,

        dii_qoq_change=dii_qoq,

        institutional_accumulation_quarters=accumulation_quarters,

        retail_holding_trend=retail_trend,

        free_float_index_catalyst=index_catalyst,

        ownership_concentration_risk=concentration_risk

    )



    _inst_tot = round(fii_pct + dii_pct, 2) if (fii_raw is not None or dii_raw is not None) else None
    widely_held_eval = evaluate_widely_held_governance(
        promoter_pct=data.get("promoter_holding_pct") or data.get("promoter_pct"),
        institutional_pct=_inst_tot,
        pledge_pct=data.get("promoter_pledge_pct") or data.get("pledged_pct"),
        adtv_cr=data.get("adtv_cr"),
    )
    _post_q_sells = data.get("subsequent_sell_pcts")
    if _post_q_sells is None and data.get("post_quarter_block_sale_pct") is not None:
        _post_q_sells = [float(data.get("post_quarter_block_sale_pct") or 0.0)]
    mps_eval = (
        reconcile_post_quarter_mps(
            quarterly_promoter_pct=float(data.get("promoter_holding_pct") or data.get("promoter_pct") or 75.0),
            subsequent_sell_pcts=_post_q_sells,
        )
        if (data.get("promoter_holding_pct") is not None or data.get("promoter_pct") is not None)
        else None
    )

    return {

        "symbol": norm_symbol,

        "executed_at": datetime.now().isoformat(),

        "institutional_flow_score": institutional_flow_score,

        "accumulation_quarters": accumulation_quarters,

        "index_catalyst": index_catalyst,

        "pattern_intelligence": intelligence.model_dump(),

        "reporting_lag_analysis": lag_eval,

        "smart_money_clustering": clustering_eval,

        "phantom_superstar_gate": phantom_eval,

        "daily_bulk_deals": bulk_eval,

        "free_float_squeeze": squeeze_eval,

        "sme_liquidity_guard": sme_eval,

        "preferential_allotment_quality": pref_eval,

        "widely_held_governance": widely_held_eval,

        "post_quarter_mps_reconciliation": mps_eval,

        "evidence": evidence,

        "meta": create_meta_header(source="Shareholding Pattern Intelligence Engine (§24)")

    }







def calculate_reporting_lag_risk(

    current_price: Optional[float] = None,

    filing_quarter_end_price: Optional[float] = None

) -> Dict[str, Any]:

    """Evaluates the 15-to-21 day BSE/NSE shareholding pattern reporting lag risk.

    

    Prevents the retail trap of buying into stocks that have already rallied > 35%

    between the quarter-end filing cutoff date and public exchange disclosure.

    """

    if current_price is None or filing_quarter_end_price is None or filing_quarter_end_price <= 0:

        return {

            "reporting_lag_assessed": False,

            "post_filing_runup_pct": None,

            "lag_risk_tier": "UNASSESSED",

            "warning": None

        }



    runup_pct = round(((current_price - filing_quarter_end_price) / filing_quarter_end_price) * 100.0, 1)



    if runup_pct >= 50.0:

        lag_risk_tier = "CRITICAL_RUNUP_TRAP"

        warning = f"CRITICAL: Stock has surged +{runup_pct:.1f}% since the quarter-end filing period. High probability of discovery euphoria and impending distribution."

    elif runup_pct >= 35.0:

        lag_risk_tier = "HIGH_DISCOVERY_PREMIUM"

        warning = f"CAUTION: Reporting Lag Trap — Stock has already rallied +{runup_pct:.1f}% since the filing period. Independent fundamental valuation margin of safety is mandatory before following smart money."

    elif runup_pct <= -15.0:

        lag_risk_tier = "PULLBACK_VALUE_WINDOW"

        warning = f"OPPORTUNITY_WINDOW: Stock has corrected {runup_pct:.1f}% since disclosure; smart money entry may offer favorable risk/reward if fundamentals remain intact."

    else:

        lag_risk_tier = "BENIGN"

        warning = None



    return {

        "reporting_lag_assessed": True,

        "post_filing_runup_pct": runup_pct,

        "lag_risk_tier": lag_risk_tier,

        "warning": warning

    }





SUPERSTAR_REGISTRY_VERIFIED_QUARTER = "Q2_FY27"

TRACKED_SMART_MONEY_PATTERNS: Dict[str, list[str]] = {

    "VIJAY_KEDIA": ["vijay kedia", "vijay kishanchand kedia", "vijay kishanlal kedia", "kedia securities"],

    "ASHISH_KACHOLIA": ["ashish kacholia", "kacholia ashish", "lucky investment", "lucky securities"],

    "MUKUL_AGRAWAL": ["mukul agrawal", "mukul agarwal", "mukul mahavir agrawal", "param capital"],

    "REKHA_JHUNJHUNWALA": ["rekha jhunjhunwala", "rakesh jhunjhunwala", "rare enterprises"],

    "RAMESH_DAMANI": ["ramesh damani", "ramesh s damani"],

    "SUNIL_SINGHANIA": ["sunil singhania", "abakkus"],

    "DOLLY_KHANNA": ["dolly khanna", "rajiv khanna"],

    "PORINJU_VELIYATH": ["porinju veliyath", "equity intelligence"],

    "NIKHIL_KAMATH": ["nikhil kamath", "kamath associates", "nksquared"],

    "KENNETH_ANDRADE": ["kenneth andrade", "old bridge"],

    "RAAMDEO_AGRAWAL": ["raamdeo agrawal", "ramdeo agarwal", "passion for investing"],

    "RADHAKISHAN_DAMANI": ["radhakishan damani", "rk damani", "bright star investments", "derive trading", "gopikishan damani"],

    "AKASH_BHANSHALI": ["akash bhanshali", "enam holdings", "akash bhanshali group"],

    "MADHUSUDAN_KELA": ["madhusudan kela", "mkventures", "madhu kela"],

    "ASHISH_DHAWAN": ["ashish dhawan", "chrys capital", "chryscapital"],

    "AJAY_UPADHYAYA": ["ajay upadhyaya", "ajay suryakant upadhyaya"],

    "VIKAS_KHEMANI": ["vikas khemani", "carnelian asset", "carnelian structural"],

    "PRASHANT_JAIN_3P": ["prashant jain", "3p investment managers", "3p india equity"],

    "AZIM_PREMJI_FAMILY_OFFICE": ["prazim trading", "hasham investment", "zash traders", "azim premji"],

    "WESTBRIDGE_CAPITAL": ["jwalamukhi investment", "westbridge crossover", "konark trust", "westbridge capital"],

    "FAIRFAX_INDIA_PREM_WATSA": ["fih mauritius", "fairfax india", "hwic asia", "prem watsa"],

    "PULAK_PRASAD_NALANDA": ["nalanda india fund", "nalanda india equity", "pulak prasad"],

    "RAJIV_JAIN_GQG": ["gqg partners", "goldman sachs gqg", "rajiv jain"],

    "SAMIR_ARORA_HELIOS": ["helios capital", "samir arora"],

    "LIC_INDIA": ["life insurance corporation", "lic of india"],

    "SBI_MUTUAL_FUND": ["sbi mutual fund", "sbi mf", "sbi funds management"],

    "HDFC_MUTUAL_FUND": ["hdfc mutual fund", "hdfc trustee", "hdfc mf", "hdfc asset management"],

    "QUANT_MUTUAL_FUND": ["quant mutual fund", "quant money managers", "quant active fund", "quant small cap"],

    "MOTILAL_OSWAL_MUTUAL_FUND": ["motilal oswal mutual fund", "motilal oswal midcap", "motilal oswal small cap", "motilal oswal asset management"],

    "PARAG_PARIKH_PPFAS": ["parag parikh", "ppfas mutual fund", "ppfas asset management"],

    "WHITEOAK_CAPITAL": ["whiteoak capital", "white oak capital", "prashant khemka"],

    "NORGES_BANK": ["norges bank", "government pension fund"],

    "MARQUEE_DOMESTIC_INSTITUTION": ["nippon india", "kotak mutual", "icici prudential", "mirae asset", "uti mutual", "canara robeco"],

    "TEMASEK_HOLDINGS": ["aranda investments", "dunearn investments", "temasek holdings"],

    "WASATCH_ADVISORS": ["wasatch emerging india", "wasatch micro cap", "wasatch advisors"],

    "BAILLIE_GIFFORD": ["baillie gifford", "scottish mortgage"],

    "PGIM_INDIA_MF": ["pgim india mutual fund", "pgim india trustee", "pgim india asset"],
    "BUOYANT_CAPITAL": ["buoyant capital", "jiten doshi"],
    "ALPHA_ALTERNATIVES": ["alpha alternatives"],
    "SAMIT_VARTAK_SAGEONE": ["samit vartak", "sageone flagship", "sageone investment", "sageone"],
    "SOVEREIGN_GLOBAL_FII": ["vanguard", "blackrock", "fidelity"]

}



# Phase 180 / Phase 216: Verified Active Superstar Portfolio Holdings Registry (Q2 FY27 Audit — Ghost Exits Pruned)

SUPERSTAR_PORTFOLIO_REGISTRY: Dict[str, list[str]] = {

    "VIJAY_KEDIA": [

        "PATELENG", "TALBROSAUTO", "TAJGVK", "NEULANDLAB", "ATALREAL",

        "SUDARSHAN", "VAIBHAVGBL", "AFFLE", "ELECON", "IWARE", "ZAGGLE", "WEBELSOLAR"

    ],

    "ASHISH_KACHOLIA": [

        "SAFARI", "SHIVALIK", "GRAVITA", "AMIORG", "ADFFOODS",

        "YASHOPTICS", "TARC", "VINDHYATEL", "ARDEE", "SGFIN", "INDOSMC", "ACLD", "STOVEKRAFT"

    ],

    "MUKUL_AGRAWAL": [

        "ZENITH", "NEOGEN", "PARAS", "RADICO", "DREAMFOLKS",

        "TAJGVK", "DISHTV", "PTC", "RAYMOND", "DYNAMIC", "E2ERAIL", "ESDS", "TEGA", "SARDAEN"

    ],

    "DOLLY_KHANNA": [

        "TIRUMALCHM", "TALBROS", "DEEPAKSP", "MANGCHEFER", "PRAKASH"

    ],

    "RAAMDEO_AGRAWAL": [

        "MOTILALOFS", "MAHSCOOTER", "APARINDS", "MAHABANK", "ZOMATO", "POLYMED"

    ],

    "RADHAKISHAN_DAMANI": [

        "DMART", "VSTIND", "INDIASE", "APLPOLLO", "TRENT", "SUNDRMFAST"

    ],

    "SUNIL_SINGHANIA": [

        "HGINFRA", "ROUTE", "MASTEK", "KPITTECH", "IONEXCHANG", "STYRENIX"

    ],

    "AKASH_BHANSHALI": [

        "GREENLAM", "DBL", "GENUSPOWER", "IDFCFIRSTB", "WELCORP"

    ],

    "MADHUSUDAN_KELA": [

        "MVELECTRO", "EMKAY", "RPTECH", "NIYOGIN", "BOMDYEING"

    ],

    "PULAK_PRASAD_NALANDA": [

        "RATNAMANI", "PAGEIND", "HAVELLS", "BERGEPAINT"

    ],

}





def get_superstar_portfolio_symbols(superstar_name: str) -> list[str]:

    """Returns verified public portfolio holdings for a specified superstar investor."""

    if not superstar_name:

        return []

    matched = match_smart_money_entity(superstar_name)

    if matched and matched in SUPERSTAR_PORTFOLIO_REGISTRY:

        return list(SUPERSTAR_PORTFOLIO_REGISTRY[matched])

    clean = str(superstar_name).upper().strip().replace(" ", "_")

    return list(SUPERSTAR_PORTFOLIO_REGISTRY.get(clean, []))





def match_smart_money_entity(name: str) -> Optional[str]:

    """Matches a client or holder name against tracked ace investors and marquee institutions without collisions."""

    clean_name = re.sub(r"[\.,\(\)\[\]]", " ", str(name or "").lower()).strip()

    clean_name = re.sub(r"\s+", " ", clean_name)

    if not clean_name:

        return None

    # 1. Prevent Grayzone/Operator FPIs from masquerading as bullish smart money

    tri = classify_smart_money_entity(name)

    if tri.get("tier") == "GRAYZONE_FPI_CAUTION":

        return None

    # 2. Match institutional Motilal Oswal Mutual Fund BEFORE individual Raamdeo Agrawal

    if "motilal oswal" in clean_name and any(k in clean_name for k in ("mutual fund", "midcap", "small cap", "asset management", "mf")):

        return "MOTILAL_OSWAL_MUTUAL_FUND"

    if ("raamdeo" in clean_name) or ("ramdeo" in clean_name and "agrawal" in clean_name) or ("motilal oswal" in clean_name):

        return "RAAMDEO_AGRAWAL"

    # 3. Token-safe Vijay Kedia match (handles middle names e.g. Kishanchand/Kishanlal while rejecting Sushil Kedia)

    tokens = set(clean_name.split())

    if ("vijay" in tokens and "kedia" in tokens) or ("kedia securities" in clean_name):

        return "VIJAY_KEDIA"

    if ("ashish" in tokens and "kacholia" in tokens) or ("lucky investment" in clean_name) or ("lucky securities" in clean_name):

        return "ASHISH_KACHOLIA"

    if "mukul" in tokens and ("agrawal" in tokens or "agarwal" in tokens):

        return "MUKUL_AGRAWAL"

    if "sushil" in tokens and "kedia" in tokens:

        return None

    # Scheme-name aware AMC matching when NSE/XBRL prints fund scheme names without "mutual fund"
    for scheme_pat, canon_amc in (
        (r"\bhdfc\b.*\bfund\b", "HDFC_MUTUAL_FUND"),
        (r"\bsbi\b.*\bfund\b", "SBI_MUTUAL_FUND"),
        (r"\bquant\b.*\bfund\b", "QUANT_MUTUAL_FUND"),
        (r"\bpgim india\b.*\bfund\b", "PGIM_INDIA_MF"),
        (r"\bmotilal oswal\b.*\bfund\b", "MOTILAL_OSWAL_MUTUAL_FUND"),
    ):
        if re.search(scheme_pat, clean_name):
            return canon_amc

    # 4. Word-boundary matching against TRACKED_SMART_MONEY_PATTERNS

    for entity, patterns in TRACKED_SMART_MONEY_PATTERNS.items():

        for p in patterns:

            if re.search(r"\b" + re.escape(p) + r"\b", clean_name):

                return entity

    # 5. Fallback to unified Tri-Tier entity classification for newly added DIIs/FIIs/Whales

    if tri.get("matched") and tri.get("canonical_name"):

        return str(tri["canonical_name"])

    return None





def detect_smart_money_clustering(

    tracked_holders: Optional[Any] = None

) -> Dict[str, Any]:

    """Detects multi-investor clustering in public shareholding filings (>1% public shareholders).

    

    When 2 or more legendary investors (e.g. Kedia, Kacholia, Agrawal, Dolly Khanna)

    independently hold or accumulate stakes in the same scrip, conviction multiplier is activated.

    """

    holders = tracked_holders if isinstance(tracked_holders, list) else []



    detected_clusters = set()

    holder_details = []



    for h in holders:

        if isinstance(h, dict):

            name = str(h.get("holder_name") or h.get("name") or "").strip()

            holding_pct = float(h.get("holding_pct") or h.get("stake_pct") or 0.0)

            entity_tag = match_smart_money_entity(name)



            if entity_tag:

                detected_clusters.add(entity_tag)

                holder_details.append({

                    "investor_entity": entity_tag,

                    "disclosed_name": name,

                    "holding_pct": holding_pct,

                    "quarter": h.get("quarter")

                })



    cluster_count = len(detected_clusters)

    is_clustered = cluster_count >= 2



    return {

        "is_smart_money_clustered": is_clustered,

        "cluster_count": cluster_count,

        "tracked_entities": sorted(list(detected_clusters)),

        "holder_details": holder_details,

        "clustering_signal": "HIGH_CONVICTION_CLUSTER" if is_clustered else ("SINGLE_INVESTOR_OBSERVED" if cluster_count == 1 else "NO_ACE_CLUSTER")

    }





def detect_phantom_superstar_status(

    symbol: str,

    current_holders: Optional[Any] = None,

    historical_holders: Optional[Any] = None,

    queried_superstar: Optional[str] = None,

) -> Dict[str, Any]:

    """Phase 177: Detects Phantom Superstar Holdings / Stealth Distribution Traps.



    Identifies when an ace investor was historically publicized as a shareholder (or queried

    by user/media) but has quietly trimmed below the 1.0% SEBI mandatory disclosure threshold

    or completely exited, leaving retail investors vulnerable to distribution traps.

    """

    c_holders = current_holders if isinstance(current_holders, list) else []

    h_holders = historical_holders if isinstance(historical_holders, list) else []
    historical_holders_explicitly_empty = isinstance(historical_holders, list) and len(historical_holders) == 0



    # Map current active superstars >= 1.0%

    active_superstars: Dict[str, float] = {}

    for h in c_holders:

        if isinstance(h, dict):

            name = str(h.get("holder_name") or h.get("name") or "").strip()

            pct = float(h.get("holding_pct") or h.get("stake_pct") or 0.0)

            tag = match_smart_money_entity(name)

            if tag and pct >= 1.0:

                active_superstars[tag] = max(active_superstars.get(tag, 0.0), pct)



    # Map historical superstars >= 1.0%

    hist_superstars: Dict[str, float] = {}

    for h in h_holders:

        if isinstance(h, dict):

            name = str(h.get("holder_name") or h.get("name") or "").strip()

            pct = float(h.get("holding_pct") or h.get("stake_pct") or 0.0)

            tag = match_smart_money_entity(name)

            if tag and pct >= 1.0:

                hist_superstars[tag] = max(hist_superstars.get(tag, 0.0), pct)



    exited_superstars: list[Dict[str, Any]] = []



    # Case A: Queried superstar is not actively present in current filings >= 1.0%

    # Phase 198 P1-L: Guard against false phantom when entity NEVER held stock.

    # If last_observed_pct == 0.0 and no historical_holders data at all -> NO_HISTORICAL_HOLDING_RECORD (not PHANTOM).



    if queried_superstar:




        matched_queried = match_smart_money_entity(queried_superstar) or queried_superstar.upper().strip().replace(" ", "_")





        if matched_queried not in active_superstars:



            last_observed_pct = hist_superstars.get(matched_queried, 0.0)



            if last_observed_pct == 0.0 and not h_holders and historical_holders_explicitly_empty:

                # No historical holder data at all — cannot confirm phantom exit (never held)

                exited_superstars.append({

                    "superstar_entity": matched_queried,

                    "current_status": "NO_HISTORICAL_HOLDING_RECORD",

                    "last_observed_pct": 0.0,

                    "is_phantom": False,

                })

            else:

                exited_superstars.append({

                    "superstar_entity": matched_queried,

                    "current_status": "ABSENT_OR_SUB_1_PCT",

                    "last_observed_pct": last_observed_pct,

                    "is_phantom": True,

                })







    # Case B: Historical superstars that vanished from current filings

    for tag, hist_pct in hist_superstars.items():

        if tag not in active_superstars:

            # Check not already recorded via queried_superstar

            if not any(e["superstar_entity"] == tag for e in exited_superstars):

                exited_superstars.append({

                    "superstar_entity": tag,

                    "current_status": "EXITED_BELOW_1_PCT",

                    "historical_pct": hist_pct,

                    "is_phantom": True,

                })



    # Phase 198 P1-L: Only count entries with is_phantom=True
    is_phantom = any(e.get("is_phantom", False) for e in exited_superstars)

    active_count = len(active_superstars)



    if is_phantom and active_count == 0:

        verdict = "PHANTOM_EXIT_DISTRIBUTION_TRAP"

    elif is_phantom and active_count > 0:

        verdict = "PARTIAL_SUPERSTAR_DEPARTURE"

    elif active_count >= 2:

        verdict = "HIGH_CONVICTION_ACTIVE_CLUSTER"

    elif active_count == 1:

        verdict = "VERIFIED_ACTIVE_HOLDING"

    else:

        verdict = "NO_SUPERSTAR_DISCLOSED"



    return {

        "symbol": normalize_symbol(symbol),

        "is_phantom_detected": is_phantom,

        "phantom_superstars_count": len(exited_superstars),

        "exited_superstars": exited_superstars,

        "active_superstars": [{"entity": k, "holding_pct": v} for k, v in active_superstars.items()],

        "active_superstars_count": active_count,

        "conviction_haircut_pts": 25.0 if is_phantom else 0.0,

        "verdict_label": verdict,

    }





def calculate_free_float_squeeze(shareholding_data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:

    """Phase 180: Computes Liquid Retail Float and evaluates institutional float-lockup squeeze.

    

    Formula:

        Strong Hands = Promoter % + FII % + DII % + Superstars (>1%)

        Liquid Retail Float = 100% - Strong Hands

        Squeezed = Liquid Retail Float <= 25.0%

    """

    if not shareholding_data or not isinstance(shareholding_data, dict):

        return {

            "strong_hands_pct": 0.0,

            "liquid_retail_float_pct": 100.0,

            "is_float_squeezed": False,

            "squeeze_tier": "UNASSESSED",

            "actionable_insight": "Shareholding data unobserved; float squeeze uncalculated."

        }



    promoter = float(shareholding_data.get("promoter_holding_pct") or shareholding_data.get("promoter_pct") or 50.0)

    fii = float(shareholding_data.get("fii_holding_pct") or shareholding_data.get("fii_pct") or 0.0)

    dii = float(shareholding_data.get("dii_mf_holding_pct") or shareholding_data.get("dii_pct") or 0.0)

    

    # Calculate superstar holdings from active holders list if available

    superstar = float(shareholding_data.get("superstar_holding_pct") or shareholding_data.get("shark_hni_pct") or 0.0)

    if superstar == 0.0:

        holders = shareholding_data.get("tracked_holders") or shareholding_data.get("public_shareholders_above_1pct") or []

        for h in holders:

            if isinstance(h, dict) and match_smart_money_entity(str(h.get("holder_name") or h.get("name") or "")):

                superstar += float(h.get("holding_pct") or h.get("stake_pct") or 0.0)



    strong_hands = round(min(100.0, max(0.0, promoter + fii + dii + superstar)), 2)

    liquid_retail_float = round(max(0.0, 100.0 - strong_hands), 2)

    is_squeezed = liquid_retail_float <= 25.0



    if liquid_retail_float <= 15.0:

        squeeze_tier = "EXTREME_FLOAT_LOCKUP"

    elif liquid_retail_float <= 25.0:

        squeeze_tier = "HIGH_FLOAT_LOCKUP"

    elif liquid_retail_float <= 40.0:

        squeeze_tier = "MODERATE_FLOAT"

    else:

        squeeze_tier = "DIFFUSE_RETAIL_FLOAT"



    return {

        "strong_hands_pct": strong_hands,

        "liquid_retail_float_pct": liquid_retail_float,

        "is_float_squeezed": is_squeezed,

        "squeeze_tier": squeeze_tier,

        "actionable_insight": (

            f"Liquid retail float is {liquid_retail_float:.1f}% ({squeeze_tier}). "

            f"Strong hands lock up {strong_hands:.1f}% of total supply; "

            + ("high sensitivity to institutional buying surges." if is_squeezed else "plentiful retail float.")

        )

    }





def evaluate_sme_liquidity_guard(item: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:

    """Phase 180: Evaluates SME platform fixed-lot liquidity risk and minimum ticket sizes.

    

    Prevents retail entrapment in illiquid SME counters by computing exact INR order commitment

    and highlighting circuit risk.

    """

    if not item or not isinstance(item, dict):

        return {

            "is_sme": False,

            "lot_size": 1,

            "minimum_ticket_size_inr": 0.0,

            "liquidity_risk_grade": "NORMAL_MAINBOARD_LIQUIDITY",

            "liquidity_warning": "Mainboard listing: Standard 1-share lot size."

        }



    is_sme = bool(

        item.get("is_sme") or 

        item.get("is_sme_platform") or 

        str(item.get("exchange", "")).upper() in ("BSE_SME", "NSE_EMERGE", "SME") or

        str(item.get("series", "")).upper() in ("SM", "ST")

    )

    lot_size = int(item.get("lot_size") or (1000 if is_sme else 1))

    current_price = float(item.get("current_price") or item.get("close") or 0.0)

    ticket_size_inr = round(lot_size * current_price, 2)



    if is_sme:

        liquidity_risk = "HIGH_LIQUIDITY_RISK_SME_LOT"

        note = (

            f"SME Platform Listing: Fixed lot size of {lot_size} shares. "

            f"Minimum trade ticket is ~Rs {ticket_size_inr:,.0f}. "

            "Beware of wide bid-ask spreads and lower-circuit liquidity traps on exit."

        )

    else:

        liquidity_risk = "NORMAL_MAINBOARD_LIQUIDITY"

        note = "Mainboard listing: Standard 1-share lot size with continuous market liquidity."



    return {

        "is_sme": is_sme,

        "lot_size": lot_size,

        "minimum_ticket_size_inr": ticket_size_inr,

        "liquidity_risk_grade": liquidity_risk,

        "liquidity_warning": note,

    }





def evaluate_preferential_allotment_quality(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:

    """Phase 186: Evaluates corporate preferential issue / warrant quality and subscriber tier.



    Prevents operator-driven penny stock gaming by gating preferential allotment score boosts:

    - Tier 1: INSTITUTIONAL_MARQUEE_CO_INVESTMENT (Cat-I/II AIF, Mutual Fund, Marquee Ace Investor) -> +12 to +15 pts.

    - Tier 2: PROMOTER_SKIN_IN_GAME (Promoter infusion at/above SEBI ICDR floor without warrant discount) -> +8 pts.

    - Tier 3: UNVERIFIED_OPERATOR_RISK (Allotted to opaque private corporate bodies / deep discounts) -> Caution / 0 pts.

    """

    if not data or not isinstance(data, dict):

        return {

            "has_preferential_issue": False,

            "subscriber_tier": "NO_RECENT_PREFERENTIAL_ISSUE",

            "score_boost_pts": 0.0,

            "is_positive_catalyst": False,

            "operator_risk_flag": False,

            "actionable_insight": "No recent preferential issue or warrant allotment detected."

        }



    has_pref = bool(

        data.get("has_preferential_issue") or

        data.get("preferential_issue") or

        data.get("warrants_issued") or

        data.get("is_preferential_allotment")

    )

    if not has_pref:

        return {

            "has_preferential_issue": False,

            "subscriber_tier": "NO_RECENT_PREFERENTIAL_ISSUE",

            "score_boost_pts": 0.0,

            "is_positive_catalyst": False,

            "operator_risk_flag": False,

            "actionable_insight": "No recent preferential issue or warrant allotment detected."

        }



    subscribers = data.get("preferential_issue_subscribers") or data.get("allottees") or []

    if isinstance(subscribers, str):

        subscribers = [subscribers]

    subscribers_str = " ".join([str(s).upper() for s in subscribers])



    issue_price = None

    icdr_floor = None

    for k in ("preferential_price", "issue_price", "allotment_price"):

        if data.get(k) is not None:

            try:

                issue_price = float(data[k])

                break

            except (ValueError, TypeError):

                pass

    for k in ("sebi_icdr_floor_price", "icdr_floor_price", "floor_price"):

        if data.get(k) is not None:

            try:

                icdr_floor = float(data[k])

                break

            except (ValueError, TypeError):

                pass



    # Tier 1 keywords: Marquee institutional, mutual fund, known ace investor

    institutional_keywords = (

        "MUTUAL FUND", "MF", "AIF", "CAT II", "CAT I", "FPI", "FII", "INSURANCE",

        "KACHOLIA", "AGRAWAL", "KEDIA", "JHUNJHUNWALA", "DAMANI", "LUCKY", "PARAM",

        "WHITE OAK", "HDFC", "ICICI", "SBI", "NIPPON", "KOTAK", "DSP", "MIRAE"

    )

    is_inst = any(kw in subscribers_str for kw in institutional_keywords) or bool(data.get("has_marquee_subscriber"))

    is_promoter = any(kw in subscribers_str for kw in ("PROMOTER", "FOUNDER", "PROMOTER GROUP")) or bool(data.get("warrants_issued_to_promoter"))



    if is_inst:

        tier = "INSTITUTIONAL_MARQUEE_CO_INVESTMENT"

        boost = 15.0

        is_pos = True

        op_risk = False

        note = f"Preferential allotment endorsed by Tier-1 institutional / marquee investors ({subscribers_str or 'Disclosed Institutions'}). High growth capital conviction (+15 pts)."

    elif is_promoter:

        is_discounted = (issue_price is not None and icdr_floor is not None and issue_price < icdr_floor * 0.98)

        if is_discounted:

            tier = "PROMOTER_DISCOUNTED_WARRANTS"

            boost = 3.0

            is_pos = False

            op_risk = True

            note = f"Promoter warrants issued at discount below SEBI ICDR floor (Rs {issue_price:.1f} < Rs {icdr_floor:.1f}); governance caution flagged."

        else:

            tier = "PROMOTER_SKIN_IN_GAME"

            boost = 8.0

            is_pos = True

            op_risk = False

            note = "Promoters committing personal growth capital at market ICDR valuation. Strong insider conviction (+8 pts)."

    else:

        tier = "UNVERIFIED_OPERATOR_RISK"

        boost = 0.0

        is_pos = False

        op_risk = True

        note = f"Preferential issue allotted to unverified corporate entities ({subscribers_str or 'Undisclosed private bodies'}). Zero score boost to guard against operator pump-and-dump dilution."



    return {

        "has_preferential_issue": True,

        "subscriber_tier": tier,

        "score_boost_pts": boost,

        "is_positive_catalyst": is_pos,

        "operator_risk_flag": op_risk,

        "actionable_insight": note,

        "issue_price": issue_price,

        "icdr_floor_price": icdr_floor

    }





def track_daily_bulk_deals(

    symbol: str,

    raw_deals: Optional[list[Dict[str, Any]]] = None,

    as_of: Optional[datetime] = None

) -> Dict[str, Any]:

    """Tracks daily BSE/NSE Bulk and Block deal disclosures at T+0.

    

    Eliminates the 21-day SEBI Clause 35 reporting lag by tracking large open-market

    transactions on the exact day they execute.

    """

    norm_symbol = normalize_symbol(symbol)

    deals = raw_deals

    if deals is None:

        try:

            from app.services.research_data import ResearchDataStore

            store = ResearchDataStore()

            deals = store.get_bulk_deals(norm_symbol, as_of=as_of, limit=50)

        except Exception:

            deals = []

    elif as_of is not None:

        as_of_str = as_of.isoformat() if isinstance(as_of, datetime) else str(as_of)

        filtered = []

        for d in deals:

            pub_at = str(d.get("published_at") or d.get("deal_date") or "")

            if pub_at and pub_at > as_of_str:

                continue

            filtered.append(d)

        deals = filtered



    if not deals:

        return {

            "symbol": norm_symbol,

            "has_deals": False,

            "total_deals_count": 0,

            "tracked_smart_money_deals": [],

            "tracked_smart_money_count": 0,

            "smart_money_flows": [],

            "net_smart_money_cr": 0.0,

            "net_smart_money_flow_cr": 0.0,

            "activity_tier": "NEUTRAL_OR_UNTRACKED",

            "smart_money_activity_tier": "NEUTRAL_OR_UNTRACKED",

            "latest_deal_date": None,

            "evidence": ["No daily bulk/block deal filings observed."]

        }



    tracked_deals = []

    net_smart_flow = 0.0

    latest_date = None



    for d in deals:

        client = str(d.get("client_name") or "").strip()

        matched = d.get("smart_money_entity") or match_smart_money_entity(client)

        tx_type = str(d.get("transaction_type") or d.get("deal_type") or "BUY").upper()

        val_cr = float(d.get("value_cr") or 0.0)

        if val_cr == 0.0 and d.get("quantity") and d.get("trade_price"):

            val_cr = round((float(d["quantity"]) * float(d["trade_price"])) / 10000000.0, 2)

        d_date = str(d.get("deal_date") or "")

        if not latest_date or (d_date and d_date > latest_date):

            latest_date = d_date



        if matched:

            deal_record = {

                "deal_date": d_date,

                "client_name": client,

                "smart_money_entity": matched,

                "smart_entity": matched,

                "transaction_type": tx_type,

                "deal_type": tx_type,

                "value_cr": val_cr,

                "trade_price": float(d.get("trade_price") or 0.0)

            }

            tracked_deals.append(deal_record)

            if tx_type == "BUY":

                net_smart_flow += val_cr

            else:

                net_smart_flow -= val_cr



    net_smart_flow = round(net_smart_flow, 2)



    if net_smart_flow >= 5.0:

        activity_tier = "STRONG_NET_ACCUMULATION"

    elif net_smart_flow > 0.0:

        activity_tier = "MODERATE_ACCUMULATION"

    elif net_smart_flow <= -5.0:

        activity_tier = "HEAVY_DISTRIBUTION"

    elif net_smart_flow < 0.0:

        activity_tier = "MODERATE_DISTRIBUTION"

    else:

        activity_tier = "NEUTRAL_OR_UNTRACKED"



    evidence = []

    if tracked_deals:

        evidence.append(

            f"Daily Bulk Deals (T+0): Net Smart Money Flow of Rs {net_smart_flow:+.2f} Cr across {len(tracked_deals)} transactions ({activity_tier})."

        )

    else:

        evidence.append(f"Daily Bulk Deals (T+0): {len(deals)} transactions observed; zero ace super-investor concentration.")



    return {

        "symbol": norm_symbol,

        "has_deals": len(deals) > 0,

        "total_deals_count": len(deals),

        "tracked_smart_money_deals": tracked_deals,

        "tracked_smart_money_count": len(tracked_deals),

        "smart_money_flows": tracked_deals,

        "net_smart_money_cr": net_smart_flow,

        "net_smart_money_flow_cr": net_smart_flow,

        "activity_tier": activity_tier,

        "smart_money_activity_tier": activity_tier,

        "latest_deal_date": latest_date,

        "evidence": evidence

    }



# ═════════════════════════════════════════════════════════════════════════════
# PHASE 188 / 205: TRI-TIER SMART MONEY RADAR & DEAL RECONSTRUCTION ENGINE
# ═════════════════════════════════════════════════════════════════════════════

TRI_TIER_SMART_MONEY_REGISTRY: Dict[str, Dict[str, List[str]]] = {
    "GRAYZONE_FPI_CAUTION": {
        "ELARA_INDIA_OPPORTUNITIES": ["elara india opportunities", "elara capital mauritius"],
        "ALBULA_INVESTMENT_FUND": ["albula investment fund"],
        "CRESTA_FUND": ["cresta fund ltd", "cresta fund"],
        "APMS_INVESTMENT_FUND": ["apms investment fund"],
        "CRAFT_EMERGING_MARKET_FUND": ["craft emerging market fund"],
        "MINERVA_VENTURES_FUND": ["minerva ventures fund"],
    },
    "DOMESTIC_DII": {
        "SBI_MUTUAL_FUND": ["sbi mutual fund", "sbi funds management", "sbi magnum", "sbi small cap fund", "sbi fund"],
        "HDFC_MUTUAL_FUND": ["hdfc mutual fund", "hdfc asset management", "hdfc trustee", "hdfc small cap", "hdfc large", "hdfc mid cap", "hdfc fund"],
        "ICICI_PRU_MUTUAL_FUND": ["icici prudential mutual fund", "icici pru amc", "icici prudential trust", "icici prudential fund", "icici pru fund"],
        "NIPPON_INDIA_MUTUAL_FUND": ["nippon india mutual fund", "nippon life india", "nippon india small cap", "nippon india fund"],
        "KOTAK_MAHINDRA_MUTUAL_FUND": ["kotak mahindra mutual fund", "kotak amc", "kotak funds", "kotak mahindra trustee", "kotak fund"],
        "QUANT_MUTUAL_FUND": ["quant mutual fund", "quant money managers", "quant active fund", "quant small cap", "quant fund"],
        "PARAG_PARIKH_PPFAS": ["parag parikh", "ppfas mutual fund", "ppfas asset management", "ppfas fund"],
        "AXIS_MUTUAL_FUND": ["axis mutual fund", "axis asset management"],
        "UTI_MUTUAL_FUND": ["uti mutual fund", "uti asset management"],
        "DSP_MUTUAL_FUND": ["dsp mutual fund", "dsp investment managers"],
        "MIRAE_ASSET_MUTUAL_FUND": ["mirae asset mutual fund", "mirae asset investment"],
        "BANDHAN_MUTUAL_FUND": ["bandhan mutual fund", "idfc mutual fund"],
        "MOTILAL_OSWAL_MUTUAL_FUND": ["motilal oswal mutual fund", "motilal oswal midcap", "motilal oswal small cap", "motilal oswal asset management"],
        "WHITEOAK_CAPITAL": ["whiteoak capital", "white oak capital", "prashant khemka"],
        "CANARA_ROBECO_MF": ["canara robeco mutual fund", "canara robeco asset"],
        "360_ONE_ASSET": ["360 one asset", "360 one focused", "iifl asset management"],
        "EDELWEISS_MF": ["edelweiss mutual fund", "edelweiss asset management"],
        "TATA_MUTUAL_FUND": ["tata mutual fund", "tata asset management"],
        "ADITYA_BIRLA_SUN_LIFE_MF": ["aditya birla sun life mutual fund", "birla sun life trustee"],
        "JM_FINANCIAL_MF": ["jm financial mutual fund", "jm financial asset management"],
        "INVESCO_INDIA_MF": ["invesco mutual fund", "invesco asset management india"],
        "PGIM_INDIA_MF": ["pgim india mutual fund", "pgim india trustee", "pgim india"],
        "BUOYANT_CAPITAL": ["buoyant capital", "jiten doshi"],
        "ALPHA_ALTERNATIVES": ["alpha alternatives"],
        "LIFE_INSURANCE_CORP_LIC": ["life insurance corporation of india", "lic of india", "life insurance corporation"],
        "SBI_LIFE_INSURANCE": ["sbi life insurance"],
        "HDFC_LIFE_INSURANCE": ["hdfc life insurance"],
        "ICICI_PRU_LIFE_INSURANCE": ["icici prudential life insurance"],
        "PRESIDENT_OF_INDIA_SOVEREIGN": ["president of india", "government of india", "ministry of finance"],
    },
    "INDIVIDUAL": {
        "RADHAKISHAN_DAMANI": ["radhakishan damani", "rk damani", "bright star investments", "derive trading", "gopikishan damani"],
        "RAMESH_DAMANI": ["ramesh damani", "ramesh s damani"],
        "ASHISH_KACHOLIA": ["ashish kacholia", "lucky investment managers", "lucky securities"],
        "RAAMDEO_AGRAWAL": ["raamdeo agrawal", "ramdeo agarwal", "motilal oswal financial", "raamdeo agarwal"],
        "MUKUL_AGRAWAL": ["mukul agrawal", "mukul agarwal", "mukul mahavir agrawal", "param capital"],
        "VIJAY_KEDIA": ["vijay kedia", "vijay kishanchand kedia", "vijay kishanlal kedia", "kedia securities"],
        "NIKHIL_KAMATH": ["nikhil kamath", "kamath associates", "nksquared", "gruhas"],
        "SAMIT_VARTAK_SAGEONE": ["samit vartak", "sageone flagship", "sageone investment", "sageone"],
        "AKASH_BHANSHALI": ["akash bhanshali", "enam holdings", "akash bhanshali group"],
        "MADHUSUDAN_KELA": ["madhusudan kela", "mkventures", "madhu kela"],
        "DOLLY_KHANNA": ["dolly khanna", "rajiv khanna"],
        "PORINJU_VELIYATH": ["porinju veliyath", "equity intelligence"],
        "SUNIL_SINGHANIA": ["sunil singhania", "abakkus", "abakkus asset manager", "abakkus growth fund"],
        "NEMISH_SHAH": ["nemish shah"],
        "ANIL_KUMAR_GOEL": ["anil kumar goel", "seema goel"],
        "ASHISH_DHAWAN": ["ashish dhawan", "chrys capital", "chryscapital"],
        "BHAVOOK_TRIPATHI": ["bhavook tripathi"],
        "RAKESH_JHUNJHUNWALA": ["rakesh jhunjhunwala", "rekha jhunjhunwala", "rare enterprises"],
        "KENNETH_ANDRADE": ["kenneth andrade", "old bridge capital"],
        "AJAY_UPADHYAYA": ["ajay upadhyaya", "ajay suryakant upadhyaya"],
        "VIKAS_KHEMANI_CARNELIAN": ["vikas khemani", "carnelian asset", "carnelian structural"],
        "PRASHANT_JAIN_3P": ["prashant jain", "3p investment managers", "3p india equity"],
        "AZIM_PREMJI_FAMILY_OFFICE": ["prazim trading", "hasham investment", "zash traders", "azim premji"],
        "WESTBRIDGE_CAPITAL": ["jwalamukhi investment", "westbridge crossover", "konark trust", "westbridge capital"],
        "FAIRFAX_INDIA_PREM_WATSA": ["fih mauritius", "fairfax india", "hwic asia", "prem watsa"],
        "MOHNISH_PABRAI": ["pabrai investment fund", "dalal street llc", "mohnish pabrai"],
        "MALABAR_INVESTMENTS": ["malabar india fund", "malabar select fund", "sumeet nagar"],
        "AUTHUM_SANJAY_DANGI": ["authum investment", "mentor capital", "sanjay dangi"],
        "ALCHEMY_HIREN_VED": ["alchemy india long term", "alchemy capital", "hiren ved"],
        "MARCELLUS_INVESTMENT": ["marcellus investment", "saurabh mukherjea"],
        "BASANT_MAHESHWARI": ["basant maheshwari", "bm equity fund"],
    },
    "FOREIGN_FII": {
        "PULAK_PRASAD_NALANDA": ["nalanda india fund", "nalanda india equity", "pulak prasad"],
        "RAJIV_JAIN_GQG": ["gqg partners", "goldman sachs gqg", "rajiv jain"],
        "SAMIR_ARORA_HELIOS": ["helios capital", "samir arora"],
        "TEMASEK_HOLDINGS": ["aranda investments", "dunearn investments", "temasek holdings"],
        "CPPIB_CANADA_PENSION": ["canada pension plan investment board", "cppib", "cdpq"],
        "WASATCH_ADVISORS": ["wasatch emerging india", "wasatch micro cap", "wasatch advisors"],
        "BAILLIE_GIFFORD": ["baillie gifford", "scottish mortgage"],
        "STEADVIEW_CAPITAL": ["steadview capital"],
        "GOVERNMENT_OF_SINGAPORE_GIC": ["government of singapore", "gic private limited", "monetary authority of singapore"],
        "NORGES_BANK_GPFG": ["norges bank", "government pension fund global", "gpfg"],
        "ABU_DHABI_INV_AUTHORITY_ADIA": ["abu dhabi investment authority", "adia", "platinum jasmine"],
        "KUWAIT_INVESTMENT_AUTHORITY_KIA": ["kuwait investment authority"],
        "VANGUARD_GROUP": ["vanguard", "vanguard emerging markets", "vanguard total international"],
        "BLACKROCK": ["blackrock", "ishares", "blackrock global"],
        "MORGAN_STANLEY": ["morgan stanley", "morgan stanley asia", "morgan stanley mauritius"],
        "GOLDMAN_SACHS": ["goldman sachs", "goldman sachs investments"],
        "CAPITAL_GROUP": ["capital group", "new world fund", "capital research"],
        "FIDELITY": ["fidelity", "fidelity investments", "fidelity puritan"],
        "NOMURA": ["nomura", "nomura india investment fund"],
        "SOCIETE_GENERALE": ["societe generale"],
        "CLSA": ["clsa", "clsa global markets"],
        "JPMORGAN_AM": ["jpmorgan asset management", "jp morgan funds", "jpmorgan india"],
        "T_ROWE_PRICE": ["t rowe price", "t. rowe price", "t rowe price international"],
    }
}


def classify_smart_money_entity(name: str) -> Dict[str, Any]:
    """Classifies a market participant into Individual Whale, Domestic DII, Foreign FII, or Grayzone Caution."""
    if not name or not isinstance(name, str):
        return {"matched": False, "canonical_name": None, "tier": "UNCLASSIFIED", "confidence": 0.0}

    clean = name.lower().strip()
    clean = re.sub(r"[\.,\(\)\[\]]", " ", clean)
    clean = re.sub(r"\s+", " ", clean).strip()

    # Token-safe Vijay Kedia & Ashish Kacholia match (blocking Sushil Kedia / unrelated Kacholias)
    tokens = set(clean.split())
    if ("vijay" in tokens and "kedia" in tokens) or ("kedia securities" in clean):
        return {
            "matched": True,
            "canonical_name": "VIJAY_KEDIA",
            "display_name": "Vijay Kedia",
            "tier": "INDIVIDUAL",
            "confidence": 0.95,
        }
    if ("ashish" in tokens and "kacholia" in tokens) or ("lucky investment" in clean) or ("lucky securities" in clean):
        return {
            "matched": True,
            "canonical_name": "ASHISH_KACHOLIA",
            "display_name": "Ashish Kacholia",
            "tier": "INDIVIDUAL",
            "confidence": 0.95,
        }

    # Priority matching (Grayzone Caution & Domestic Institutional funds checked BEFORE individual surnames)
    for tier, entities in TRI_TIER_SMART_MONEY_REGISTRY.items():
        for canonical, aliases in entities.items():
            for alias in aliases:
                pattern = r"\b" + re.escape(alias) + r"\b"
                if re.search(pattern, clean):
                    return {
                        "matched": True,
                        "canonical_name": canonical,
                        "display_name": canonical.replace("_", " ").title(),
                        "tier": tier,
                        "confidence": 0.95 if alias in clean else 0.85,
                        "is_caution_fpi": tier == "GRAYZONE_FPI_CAUTION",
                    }

    # Flexible AMC scheme regex matching (e.g., "HDFC Flexi Cap Fund", "Quant Flexi Cap Fund")
    for scheme_pat, canonical in (
        (r"\bhdfc\b.*\bfund\b", "HDFC_MUTUAL_FUND"),
        (r"\bsbi\b.*\bfund\b", "SBI_MUTUAL_FUND"),
        (r"\bicici pru(?:dential)?\b.*\bfund\b", "ICICI_PRU_MUTUAL_FUND"),
        (r"\bnippon\b.*\bfund\b", "NIPPON_INDIA_MUTUAL_FUND"),
        (r"\bkotak\b.*\bfund\b", "KOTAK_MAHINDRA_MUTUAL_FUND"),
        (r"\bquant\b.*\bfund\b", "QUANT_MUTUAL_FUND"),
        (r"\bmotilal oswal\b.*\bfund\b", "MOTILAL_OSWAL_MUTUAL_FUND"),
        (r"\bpgim india\b.*\bfund\b", "PGIM_INDIA_MF"),
    ):
        if re.search(scheme_pat, clean):
            return {
                "matched": True,
                "canonical_name": canonical,
                "display_name": canonical.replace("_", " ").title(),
                "tier": "DOMESTIC_DII",
                "confidence": 0.90,
                "is_caution_fpi": False,
            }

    return {
        "matched": False,
        "canonical_name": None,
        "display_name": None,
        "tier": "RETAIL_OTHER",
        "confidence": 0.0
    }


def _compute_split_bonus_multiplier(symbol: str, deal_date: Optional[str], as_of: Optional[Any] = None) -> float:
    """Compute post-deal corporate action adjustment divisor from stored splits/bonuses."""
    if not deal_date:
        return 1.0
    try:
        from app.services.research_data import ResearchDataStore
        actions = ResearchDataStore().get_corporate_actions(symbol, as_of=as_of)
    except Exception:
        return 1.0
    mult = 1.0
    d_str = str(deal_date)[:10]
    for ca in actions:
        ex_dt = str(ca.get("ex_date") or "")[:10]
        if not ex_dt or ex_dt <= d_str:
            continue
        atype = str(ca.get("action_type") or "").lower()
        num = float(ca.get("ratio_numerator") or 0.0)
        den = float(ca.get("ratio_denominator") or 1.0)
        if atype == "split" and num > 0 and den > 0:
            mult *= (num / den)
        elif atype == "bonus" and num > 0 and den > 0:
            mult *= (1.0 + (num / den))
    return mult if mult > 0 else 1.0


def reconstruct_superstar_transactions(
    symbol: str,
    current_holders: Optional[List[Dict[str, Any]]] = None,
    historical_holders: Optional[List[Dict[str, Any]]] = None,
    bulk_deals: Optional[List[Dict[str, Any]]] = None,
    as_of: Optional[Any] = None,
    current_price: Optional[float] = None,
) -> Dict[str, Any]:
    """Reconstructs exact stock entries, additions, trims, and exits with VWAP deal reconciliation."""
    norm_sym = normalize_symbol(symbol)
    if current_holders is None or historical_holders is None or bulk_deals is None:
        try:
            from app.services.research_data import ResearchDataStore
            store = ResearchDataStore()
            if current_holders is None or historical_holders is None:
                sm_q = store.get_smart_money_holdings_quarters(norm_sym, as_of=as_of)
                if current_holders is None:
                    current_holders = sm_q.get("current_holders") or []
                if historical_holders is None:
                    historical_holders = sm_q.get("historical_holders") or []
            if bulk_deals is None:
                bulk_deals = store.get_bulk_deals(norm_sym, as_of=as_of, limit=100)
        except Exception:
            pass

    if current_price is None:
        try:
            from app.services.data_ingestion.screener_connector import ScreenerCloudConnector
            cf = ScreenerCloudConnector.get_company_fundamentals(norm_sym)
            if cf and cf.get("current_price"):
                current_price = float(cf["current_price"])
        except Exception:
            pass
    if current_price is None:
        try:
            from app.services.research_data import ResearchDataStore
            m_snap = ResearchDataStore().get_market_daily_snapshot(norm_sym)
            if m_snap and m_snap.get("close_price") and float(m_snap["close_price"]) > 0:
                current_price = float(m_snap["close_price"])
        except Exception:
            pass
    if current_price is None and os.getenv("OFFLINE_TEST_MODE", "false").lower() != "true":
        try:
            q_live = get_quote(norm_sym)
            px_live = (q_live.get("price") or q_live.get("close_price")) if isinstance(q_live, dict) else None
            if px_live is not None and float(px_live) > 0:
                current_price = float(px_live)
        except Exception:
            pass

    c_holders = current_holders if isinstance(current_holders, list) else []
    h_holders = historical_holders if isinstance(historical_holders, list) else []
    b_deals = bulk_deals if isinstance(bulk_deals, list) else []

    if as_of is not None:
        as_of_str = as_of.isoformat() if isinstance(as_of, datetime) else str(as_of)
        b_deals = [
            d for d in b_deals
            if not (str(d.get("published_at") or d.get("deal_date") or "") > as_of_str)
        ]

    def _aggregate_holders(rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        agg: Dict[str, Dict[str, Any]] = {}
        for h in rows:
            if not isinstance(h, dict):
                continue
            h_name = str(h.get("holder_name") or h.get("name") or "").strip()
            if not h_name:
                continue
            pct = float(h.get("holding_pct") or h.get("stake_pct") or 0.0)
            shares = int(h.get("shares_count") or h.get("shares_held") or h.get("shares") or 0)
            classified = classify_smart_money_entity(h_name)
            key = classified["canonical_name"] or h_name.upper()
            if key not in agg:
                agg[key] = {
                    "raw_name": h_name,
                    "canonical_name": classified["canonical_name"],
                    "tier": classified["tier"],
                    "pct": pct,
                    "shares": shares,
                    "disclosed_names": [h_name],
                    "tranches_count": 1,
                }
            else:
                agg[key]["pct"] = round(agg[key]["pct"] + pct, 4)
                agg[key]["shares"] += shares
                if h_name not in agg[key]["disclosed_names"]:
                    agg[key]["disclosed_names"].append(h_name)
                agg[key]["tranches_count"] += 1
        return agg

    curr_map = _aggregate_holders(c_holders)
    hist_map = _aggregate_holders(h_holders)

    # Index bulk/block/PIT/MF deals canonically so deals without Q-end filings still surface immediately
    deals_by_key: Dict[str, List[Dict[str, Any]]] = {}
    for d in b_deals:
        if not isinstance(d, dict):
            continue
        client = str(d.get("client_name") or d.get("name") or "").strip()
        if not client:
            continue
        tri_d = classify_smart_money_entity(client)
        d_canon = d.get("smart_money_entity") or tri_d.get("canonical_name") or match_smart_money_entity(client)
        if not d_canon or tri_d.get("is_caution_fpi"):
            continue
        deals_by_key.setdefault(d_canon, []).append(d)

    all_keys = set(curr_map.keys()).union(set(hist_map.keys())).union(set(deals_by_key.keys()))
    reconstructed_events: List[Dict[str, Any]] = []

    for key in sorted(all_keys):
        c_item = curr_map.get(key)
        h_item = hist_map.get(key)
        matched_deals = deals_by_key.get(key, [])

        # Fallback raw substring match if unmapped retail name
        if not matched_deals:
            raw_probe = (c_item["raw_name"] if c_item else (h_item["raw_name"] if h_item else "")).lower()
            for d in b_deals:
                client = str(d.get("client_name") or d.get("name") or "").lower()
                if raw_probe and raw_probe in client:
                    matched_deals.append(d)

        curr_pct = round(c_item["pct"], 2) if c_item else 0.0
        hist_pct = round(h_item["pct"], 2) if h_item else 0.0
        curr_shares = c_item["shares"] if c_item else 0
        hist_shares = h_item["shares"] if h_item else 0
        delta_pct = round(curr_pct - hist_pct, 2)
        delta_shares = curr_shares - hist_shares

        if c_item:
            tier = c_item["tier"]
            raw_name = c_item["raw_name"]
            canon_name = c_item["canonical_name"]
        elif h_item:
            tier = h_item["tier"]
            raw_name = h_item["raw_name"]
            canon_name = h_item["canonical_name"]
        else:
            d0_client = str(matched_deals[0].get("client_name") or key)
            d0_cls = classify_smart_money_entity(d0_client)
            tier = d0_cls.get("tier") or "INDIVIDUAL"
            raw_name = d0_cls.get("display_name") or d0_client
            canon_name = key

        # Classify transaction type cleanly (bulk-only entries also classified!)
        if c_item is None and h_item is None and matched_deals:
            net_qty_signed = 0
            for d in matched_deals:
                q_d = int(float(d.get("quantity") or 0))
                tx_d = str(d.get("transaction_type") or d.get("deal_type") or "BUY").upper()
                net_qty_signed += (-q_d if "SEL" in tx_d else q_d)
            delta_shares = net_qty_signed
            action = "FRESH_ENTRY" if net_qty_signed >= 0 else "EXIT_OR_SUB_1_PCT"
        elif hist_pct < 0.1 and curr_pct >= 1.0:
            action = "FRESH_ENTRY"
        elif curr_pct < 0.1 and hist_pct >= 1.0:
            action = "EXIT_OR_SUB_1_PCT"
        elif delta_pct >= 0.15:
            action = "STAKE_INCREASE"
        elif delta_pct <= -0.15:
            action = "STAKE_TRIM"
        else:
            action = "POSITION_UNCHANGED"

        # Aggregate VWAP price, earliest entry date, latest deal date, total value Cr across tranches
        deal_dates = sorted([str(d.get("deal_date"))[:10] for d in matched_deals if d.get("deal_date")])
        deal_date = deal_dates[-1] if deal_dates else None
        first_deal_date = deal_dates[0] if deal_dates else None
        tot_qty = 0
        tot_weighted_val = 0.0
        tot_val_cr = 0.0
        adj_weighted_val = 0.0
        for d in matched_deals:
            px = float(d.get("trade_price") or d.get("trade_price_inr") or 0.0)
            qty = int(float(d.get("quantity") or 0))
            v_cr = float(d.get("value_cr") or d.get("trade_value_cr") or (round((px * qty) / 1e7, 2) if px > 0 and qty > 0 else 0.0))
            tot_val_cr += v_cr
            if px > 0 and qty > 0:
                tot_qty += qty
                tot_weighted_val += px * qty
                split_div = _compute_split_bonus_multiplier(norm_sym, d.get("deal_date"), as_of=as_of)
                adj_weighted_val += (px / split_div) * qty

        trade_price = round(tot_weighted_val / tot_qty, 2) if tot_qty > 0 else (
            float(matched_deals[0].get("trade_price") or matched_deals[0].get("trade_price_inr") or 0.0) if matched_deals else None
        )
        split_adj_price = round(adj_weighted_val / tot_qty, 2) if tot_qty > 0 else trade_price
        trade_val_cr = round(tot_val_cr, 2) if matched_deals else None
        cmp_vs_exec_pct = (
            round(((float(current_price) - split_adj_price) / split_adj_price) * 100.0, 2)
            if (current_price is not None and current_price > 0 and split_adj_price and split_adj_price > 0)
            else None
        )

        reconstructed_events.append({
            "investor_name": raw_name,
            "canonical_name": canon_name,
            "tier": tier,
            "action": action,
            "current_holding_pct": curr_pct,
            "previous_holding_pct": hist_pct,
            "delta_pct": delta_pct,
            "current_shares": curr_shares,
            "delta_shares": delta_shares,
            "deal_date": deal_date,
            "first_deal_date": first_deal_date,
            "tranches_count": max(
                len(matched_deals),
                c_item["tranches_count"] if c_item else 0,
                h_item["tranches_count"] if h_item else 0,
            ),
            "trade_price_inr": trade_price,
            "split_adjusted_price_inr": split_adj_price,
            "cmp_vs_exec_pct": cmp_vs_exec_pct,
            "trade_value_cr": trade_val_cr,
            "is_phantom_exit_risk": (action == "EXIT_OR_SUB_1_PCT" and hist_pct >= 1.0),
            "sub_1_pct_exit": (action == "EXIT_OR_SUB_1_PCT" and hist_pct >= 1.0),
            "disclosure_note": "Stake fell below mandatory 1% public reporting threshold; investor may have completely exited or trimmed below 1%." if (action == "EXIT_OR_SUB_1_PCT" and hist_pct >= 1.0) else None
        })

    action_rank = {
        "FRESH_ENTRY": 0,
        "EXIT_OR_SUB_1_PCT": 1,
        "STAKE_INCREASE": 2,
        "STAKE_TRIM": 3,
        "POSITION_UNCHANGED": 4,
    }
    tier_rank = {
        "INDIVIDUAL": 0,
        "DOMESTIC_DII": 1,
        "FOREIGN_FII": 2,
        "GRAYZONE_FPI_CAUTION": 3,
        "RETAIL_OTHER": 4,
    }
    reconstructed_events.sort(
        key=lambda e: (
            action_rank.get(str(e.get("action") or ""), 9),
            tier_rank.get(str(e.get("tier") or ""), 9),
            str(e.get("canonical_name") or e.get("investor_name") or ""),
        )
    )

    tier_counts = {
        "INDIVIDUAL": sum(1 for e in reconstructed_events if e["tier"] == "INDIVIDUAL" and (e["current_holding_pct"] > 0 or e["action"] == "FRESH_ENTRY")),
        "DOMESTIC_DII": sum(1 for e in reconstructed_events if e["tier"] == "DOMESTIC_DII" and (e["current_holding_pct"] > 0 or e["action"] == "FRESH_ENTRY")),
        "FOREIGN_FII": sum(1 for e in reconstructed_events if e["tier"] == "FOREIGN_FII" and (e["current_holding_pct"] > 0 or e["action"] == "FRESH_ENTRY")),
    }

    return {
        "symbol": symbol.upper().strip(),
        "total_tracked_investors": len(reconstructed_events),
        "tier_active_counts": tier_counts,
        "events": reconstructed_events,
        "has_recent_fresh_entry": any(e["action"] == "FRESH_ENTRY" for e in reconstructed_events),
        "has_recent_exit": any(e["action"] == "EXIT_OR_SUB_1_PCT" for e in reconstructed_events),
    }


def attribute_smart_money_action(
    symbol: str,
    investor_name: str,
    action: str,
    stock_data: Optional[Dict[str, Any]] = None,
    exec_price_inr: Optional[float] = None,
    cmp_vs_exec_pct: Optional[float] = None,
) -> Dict[str, Any]:
    """Generates forensic reasoning explaining the catalyst/hazards and followability of a smart-money entry or exit."""
    data = stock_data or {}
    pat_growth = float(data.get("pat_growth_latest") or data.get("pat_growth_yoy") or 0.0)
    opm = float(data.get("operating_margin") or data.get("opm") or 14.0)
    opm_prev = float(data.get("operating_margin_prev_yr") or opm)
    pe = float(data.get("pe_ratio") or data.get("pe") or 25.0)
    cwip = float(data.get("cwip") or data.get("cwip_cr") or 0.0)
    cap_emp = float(data.get("capital_employed") or 100.0)
    debt_eq = float(data.get("debt_to_equity") or 0.2)
    runup_15d = float(data.get("runup_15d_pct") or 0.0)

    cfo_raw = data.get("cfo_last_year") if data.get("cfo_last_year") is not None else (data.get("cfo") if data.get("cfo") is not None else data.get("cfo_cr"))
    cfo = float(cfo_raw) if cfo_raw is not None else 0.0
    cfo_observed = cfo_raw is not None
    pledge_raw = data.get("promoter_pledge_pct") if data.get("promoter_pledge_pct") is not None else data.get("pledged_pct")
    pledge = float(pledge_raw) if pledge_raw is not None else 0.0
    bvps_raw = data.get("book_value") if data.get("book_value") is not None else data.get("bvps")
    bvps = float(bvps_raw) if bvps_raw is not None else None
    qualified_audit = bool(data.get("qualified_audit", False))
    net_inst_qoq_raw = data.get("net_fii_dii_qoq_pct")
    net_inst_qoq = float(net_inst_qoq_raw) if net_inst_qoq_raw is not None else None

    if cmp_vs_exec_pct is None:
        cmp_val = data.get("current_price") or data.get("cmp")
        px_ref = exec_price_inr or data.get("split_adjusted_price_inr") or data.get("trade_price_inr")
        if cmp_val and px_ref and float(px_ref) > 0:
            cmp_vs_exec_pct = round(((float(cmp_val) - float(px_ref)) / float(px_ref)) * 100.0, 2)

    clean_action = (action or "").upper().strip()
    catalysts: List[str] = []
    hazards: List[str] = []
    trap_flags: List[str] = []

    if clean_action in ["FRESH_ENTRY", "STAKE_INCREASE", "ACCUMULATION"]:
        if pat_growth >= 25.0:
            catalysts.append(f"Operating Leverage Acceleration: Quarterly PAT surged +{pat_growth:.1f}% YoY.")
        if opm > opm_prev + 1.5:
            catalysts.append(f"Margin Inflection: Operating margin expanded from {opm_prev:.1f}% to {opm:.1f}%.")
        if (cwip / max(1.0, cap_emp)) * 100.0 >= 15.0:
            catalysts.append("Capacity Commercialization Catalyst: Substantial CWIP priming asset-turnover expansion.")
        if debt_eq <= 0.20:
            catalysts.append("Solvency Fortress: Virtually debt-free capital structure provides cycle resilience.")
        if pe <= 20.0 and pat_growth > 15.0:
            catalysts.append("Valuation Dislocation: High growth available at reasonable multiple (PEG < 1.2).")
        if not catalysts:
            catalysts.append("Special Situation / Turnaround Reinvestment: Capital deployed ahead of anticipated sector inflection.")

        # Anti-trap verification on FRESH_ENTRY (blocks blind coattailing of ghost/trap buys)
        if cfo_observed and cfo <= 0.0:
            trap_flags.append(f"NEGATIVE_CFO_ENTRY_TRAP: Reported CFO is Rs {cfo:.1f} Cr despite smart-money buy.")
        if bvps is not None and bvps < 0.0:
            trap_flags.append(f"NEGATIVE_BOOK_VALUE: Book value per share ({bvps:.2f}) is negative.")
        if qualified_audit:
            trap_flags.append("QUALIFIED_AUDIT_RISK: Statutory auditor qualification present.")
        if pledge > 5.0:
            trap_flags.append(f"PROMOTER_PLEDGE_RISK: Promoter pledge {pledge:.1f}% > 5.0% safety ceiling.")
        if net_inst_qoq is not None and net_inst_qoq <= -2.0:
            trap_flags.append(f"AGGREGATE_FII_DII_EXIT: Broad institutional holding fell {net_inst_qoq:+.2f}% QoQ.")
        if cmp_vs_exec_pct is not None and cmp_vs_exec_pct > 50.0:
            trap_flags.append(f"OVEREXTENDED_COST_BASIS: CMP is +{cmp_vs_exec_pct:.1f}% above smart-money execution price.")

        if trap_flags:
            conviction = "LOW"
            follow_status = "FORENSIC_GHOST_TRAP" if any(f.startswith(("NEGATIVE_CFO", "NEGATIVE_BOOK", "QUALIFIED_AUDIT", "PROMOTER_PLEDGE")) for f in trap_flags) else "OVEREXTENDED_DO_NOT_CHASE"
            guidance = "Do NOT chase blindly: forensic/cost-basis trap detected (" + "; ".join(trap_flags[:2]) + ")."
        elif cmp_vs_exec_pct is not None and -25.0 <= cmp_vs_exec_pct <= 5.0:
            conviction = "HIGH"
            follow_status = "FRESH_VALUE_WINDOW"
            guidance = f"Favorable risk/reward: trading {cmp_vs_exec_pct:+.1f}% vs smart-money execution price with clean fundamentals."
        elif cmp_vs_exec_pct is not None and cmp_vs_exec_pct > 25.0:
            conviction = "MEDIUM"
            follow_status = "EXTENDED_WAIT_FOR_PULLBACK"
            guidance = f"Wait for pullback: CMP is +{cmp_vs_exec_pct:.1f}% above smart-money cost basis."
        else:
            conviction = "HIGH"
            follow_status = "FOLLOW_WITH_STAGGERED_ENTRY"
            guidance = "Do not chase if stock is already extended >= 25% from base."

        return {
            "symbol": symbol.upper().strip(),
            "investor_name": investor_name,
            "action": clean_action,
            "thesis_type": "GROWTH_INFLECTION_OR_VALUE_RECOVERY",
            "conviction_level": conviction,
            "follow_status": follow_status,
            "cmp_vs_exec_pct": cmp_vs_exec_pct,
            "trap_flags": trap_flags,
            "primary_catalysts": catalysts,
            "drivers": catalysts,
            "risk_considerations": trap_flags or ["Verify execution consistency across subsequent quarterly filings."],
            "fiduciary_guidance": guidance,
        }
    else:  # EXIT_OR_SUB_1_PCT, STAKE_TRIM, PHANTOM_EXIT
        if pe > 60.0:
            hazards.append(f"Valuation Euphoria De-risking: Multiple expanded to {pe:.1f}x P/E; taking profits into liquidity.")
        if opm < opm_prev - 3.0:
            hazards.append(f"Margin Deterioration: Operating margin compressed from {opm_prev:.1f}% to {opm:.1f}%.")
        if runup_15d >= 25.0:
            hazards.append(f"Exhaustion Climax Distribution: Stock rallied +{runup_15d:.1f}% in 15 sessions; smart money profit harvesting.")
        if cfo <= 0.0:
            hazards.append("Cash Flow Divergence: Negative operating cash flow despite reported accounting profit.")
        if not hazards:
            hazards.append("Portfolio Rebalancing / Capital Reallocation: Trimming to redeploy into higher asymmetric opportunities.")

        return {
            "symbol": symbol.upper().strip(),
            "investor_name": investor_name,
            "action": clean_action,
            "thesis_type": "PROFIT_HARVESTING_OR_RISK_MITIGATION",
            "conviction_level": "HIGH",
            "follow_status": "AVOID_OR_BOOK_PROFITS",
            "cmp_vs_exec_pct": cmp_vs_exec_pct,
            "trap_flags": hazards,
            "primary_catalysts": hazards,
            "drivers": hazards,
            "risk_considerations": ["High probability of retail distribution trap; avoid chasing on lagging headlines."],
            "fiduciary_guidance": "Hard caution: Do not buy into phantom exits where smart money has departed."
        }


def query_superstar_radar(
    tier: Optional[str] = None,
    action: Optional[str] = None,
    sample_records: Optional[List[Dict[str, Any]]] = None
) -> Dict[str, Any]:
    """Filters smart money movements across the 3 canonical tiers: Individual Whales, Domestic DIIs, and Foreign FIIs."""
    records = sample_records or []
    tier_filter = (tier or "ALL").upper().strip()
    action_filter = (action or "ALL").upper().strip()

    filtered = []
    for r in records:
        r_tier = str(r.get("tier") or "").upper()
        r_action = str(r.get("action") or "").upper()

        if tier_filter != "ALL" and r_tier != tier_filter:
            continue
        if action_filter != "ALL" and r_action != action_filter:
            continue
        filtered.append(r)

    return {
        "applied_tier_filter": tier_filter,
        "applied_action_filter": action_filter,
        "matched_count": len(filtered),
        "records": filtered,
        "timestamp": get_ist_now_str() if 'get_ist_now_str' in globals() else "LIVE"
    }


def evaluate_widely_held_governance(
    promoter_pct: Optional[float],
    institutional_pct: Optional[float],
    pledge_pct: Optional[float] = None,
    adtv_cr: Optional[float] = None,
    tier_floor_cr: float = 1.0,
) -> Dict[str, Any]:
    """Formal widely-held MII governance exception blocking retail-dumped shells while admitting SEBI/CERC MIIs."""
    prom = float(promoter_pct) if promoter_pct is not None else 0.0
    inst = float(institutional_pct) if institutional_pct is not None else 0.0
    pledge = float(pledge_pct) if pledge_pct is not None else None
    zero_pledge = pledge == 0.0
    liq_ok = adtv_cr is None or float(adtv_cr) >= float(tier_floor_cr)

    if prom >= 35.0:
        path = "STANDARD_PROMOTER_MAJORITY"
        passed = True
    elif prom >= 30.0 and inst >= 18.0:
        path = "INSTITUTIONAL_CO_GOVERNED"
        passed = True
    elif inst >= 40.0 and zero_pledge and liq_ok:
        path = "WIDELY_HELD_MII_EXCEPTION"
        passed = True
    else:
        path = "FAIL_INSUFFICIENT_SPONSOR_OR_SHELL"
        passed = False

    return {
        "passed": passed,
        "governance_path": path,
        "promoter_pct": prom,
        "institutional_pct": inst,
        "pledge_pct": pledge,
    }


def reconcile_post_quarter_mps(
    quarterly_promoter_pct: float,
    subsequent_sell_pcts: Optional[List[float]] = None,
) -> Dict[str, Any]:
    """Reconcile quarter-end promoter stake (>75%) against post-quarter Reg 29(2)/block reductions for SEBI MPS."""
    q_pct = float(quarterly_promoter_pct)
    sold = sum(max(0.0, float(x)) for x in (subsequent_sell_pcts or []))
    eff_pct = round(max(0.0, q_pct - sold), 2)
    return {
        "quarterly_promoter_pct": q_pct,
        "post_quarter_reduction_pct": round(sold, 2),
        "effective_promoter_pct": eff_pct,
        "mps_compliant_75pct": eff_pct <= 75.0,
    }

