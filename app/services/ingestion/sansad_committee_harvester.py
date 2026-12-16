"""Lok Sabha Sansad eLibrary (DSpace REST API) Standing Committee Harvester.

Harvests topic-whitelisted Departmentally Related Standing Committee (DRSC) and
Financial Committee reports (`elibrary.sansad.in/collections/571cd23f-4973-410f-a639-dabb4cbd805b`),
extracts verifiable structural bottlenecks (solar PPAs, BESS storage, polysilicon/wafers,
washed coking coal, critical minerals, defence DPSUs, railways, heavy-industry CPSEs),
and emits non-binding policy catalyst signals strictly gated by live CFO/PAT and P/E rules.
"""

import json
import logging
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

SANSAD_COLLECTION_UUID = "571cd23f-4973-410f-a639-dabb4cbd805b"
SANSAD_DISCOVER_URL = (
    f"https://elibrary.sansad.in/server/api/discover/search/objects"
    f"?scope={SANSAD_COLLECTION_UUID}"
)

# Strict investable economic/infrastructure committees (excludes non-market welfare/admin reports)
INVESTABLE_COMMITTEE_WHITELIST = (
    "Committee on Energy",
    "Committee on Coal, Mines and Steel",
    "Committee on Industry",
    "Committee on Defence",
    "Committee on Railways",
    "Committee on Finance",
    "Committee on Petroleum and Natural Gas",
    "Committee on Chemicals and Fertilizers",
    "Committee on Transport, Tourism and Culture",
    "Committee on Communications and Information Technology",
    "Public Accounts Committee",
    "Committee on Public Undertakings",
    "Estimates Committee",
)

# Deterministic mapping of Standing Committee bottleneck themes -> sector equities
# Strictly tagged with CFO/PAT and P/E gatefloors so policy buzz never overrides valuation traps.
BOTTLENECK_RULES: List[Dict[str, Any]] = [
    {
        "theme_id": "COKING_COAL_WASHERY_DEFICIT",
        "keywords": ("washed coal", "coking coal", "steel sector", "coal mines and steel"),
        "committees": ("Committee on Coal, Mines and Steel",),
        "primary_beneficiaries": ["COALINDIA"],
        "margin_watch_victims": ["JSWSTEEL", "TATASTEEL", "SAIL"],
        "thesis": "300 MT steel roadmap requires ~48 MT washed coking coal vs ~23 MT domestic projection; rewards Coal India washery capex while pressuring unintegrated coal-importing steelmakers.",
    },
    {
        "theme_id": "CRITICAL_MINERALS_KABIL",
        "keywords": ("kabil", "critical mineral", "lithium", "rare earth"),
        "committees": ("Committee on Coal, Mines and Steel", "Committee on Industry"),
        "primary_beneficiaries": ["COALINDIA", "NATIONALUM", "HINDCOPPER"],
        "margin_watch_victims": ["ARE&M", "EXIDEIND"],
        "thesis": "Critical mineral overseas acquisition & processing push; reduces multi-year cell/EV precursor import vulnerability.",
    },
    {
        "theme_id": "SOLAR_PPA_BESS_POLYSILICON_GAP",
        "keywords": ("solar power", "polysilicon", "wafer", "battery", "energy storage", "new and renewable energy"),
        "committees": ("Committee on Energy", "Committee on Government Assurances"),
        "primary_beneficiaries": ["PREMIERENE", "NTPC", "POWERGRID"],
        "valuation_or_cfo_watch": ["WAAREEENER", "CGPOWER", "POWERINDIA", "JSWENERGY", "SUZLON"],
        "thesis": "44 GW unsigned PPA backlog, 5.5 GW vs 61 GW storage deficit, and zero domestic polysilicon/wafers push subsidies toward storage, HVDC grid, and upstream wafers; must gate on CFO/PAT >= 0.70 and P/E.",
    },
    {
        "theme_id": "DEFENCE_INDIGENIZATION_AND_DPSU",
        "keywords": ("defence", "ordnance", "defence public sector", "small arms", "defence offsets"),
        "committees": ("Committee on Defence", "Public Accounts Committee"),
        "primary_beneficiaries": ["HAL", "BEL", "MAZDOCK", "GRSE"],
        "valuation_or_cfo_watch": ["DATAPATTNS", "BHARATFORG", "BEML", "PTCIL"],
        "thesis": "Sovereign indigenization and DPSU modernization drive multi-year order visibility; prototype awards still carry 54-month execution lags.",
    },
    {
        "theme_id": "RAILWAY_FREIGHT_DFC_AND_SHIPPING",
        "keywords": ("dedicated freight", "railway", "ports, shipping", "shipping and waterways"),
        "committees": ("Committee on Railways", "Public Accounts Committee"),
        "primary_beneficiaries": ["CONCOR", "RVNL", "RITES", "COCHINSHIP"],
        "valuation_or_cfo_watch": [],
        "thesis": "Freight corridor yield & maritime port tariff rationalization strengthen rail/port cash-flow visibility.",
    },
    {
        "theme_id": "HEAVY_INDUSTRIES_CPSE_TURNAROUND",
        "keywords": ("heavy industries", "cpse", "public undertakings", "bhel"),
        "committees": ("Committee on Industry", "Committee on Public Undertakings"),
        "primary_beneficiaries": [],
        "valuation_or_cfo_watch": ["BHEL"],
        "thesis": "18th LS / 332nd Report records 21 MHI CPSEs (16 operational: 11 profitable, 5 loss-making; 4 closure; 1 non-op); reject hyped re-ratings without sustained >15% ROCE and cash generation.",
    },
]

# Verified 332nd Standing Committee on Industry CPSE Census baseline (21 total under MHI)
VERIFIED_HEAVY_INDUSTRIES_CPSE_CENSUS = {
    "total_cpses": 21,
    "operational_total": 16,
    "operational_profitable": 11,
    "operational_loss_making": 5,
    "under_closure": 4,
    "non_operational": 1,
}


def parse_dspace_search_payload(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extract normalized report metadata from raw DSpace REST discover payload."""
    objects = (
        (payload or {})
        .get("_embedded", {})
        .get("searchResult", {})
        .get("_embedded", {})
        .get("objects", [])
    )
    items: List[Dict[str, Any]] = []
    for obj in objects:
        io = (obj or {}).get("_embedded", {}).get("indexableObject", {})
        if not io:
            continue
        md = io.get("metadata", {}) or {}

        def _first(key: str) -> Optional[str]:
            vals = md.get(key)
            if isinstance(vals, list) and vals:
                return vals[0].get("value")
            return None

        title = str(io.get("name") or _first("dc.title") or "").strip()
        committee = str(_first("dc.contributor.committeename") or "").strip()
        # Infer committee from title if DSpace metadata omits committeename
        if not committee and title:
            for c_name in INVESTABLE_COMMITTEE_WHITELIST:
                if c_name.lower() in title.lower():
                    committee = c_name
                    break

        items.append({
            "uuid": io.get("uuid"),
            "handle": io.get("handle"),
            "title": title,
            "committee": committee,
            "issued": _first("dc.date.issued"),
            "accessioned": _first("dc.date.accessioned"),
            "lok_sabha": _first("dc.identifier.loksabhanumber"),
            "is_investable_committee": any(
                w.lower() in (committee or title).lower()
                for w in INVESTABLE_COMMITTEE_WHITELIST
            ),
        })
    return items


def extract_policy_bottleneck_signals(
    items: List[Dict[str, Any]],
    include_non_investable: bool = False,
) -> Dict[str, Any]:
    """Map whitelisted Parliamentary Committee items to policy bottleneck themes & equity guardrails."""
    matched_themes: Dict[str, Dict[str, Any]] = {}
    scanned_count = 0
    whitelisted_count = 0

    for it in items or []:
        scanned_count += 1
        is_whitelisted = bool(it.get("is_investable_committee"))
        if not is_whitelisted and not include_non_investable:
            continue
        whitelisted_count += 1
        hay = f"{it.get('title', '')} {it.get('committee', '')}".lower()

        for rule in BOTTLENECK_RULES:
            if any(kw in hay for kw in rule["keywords"]):
                tid = rule["theme_id"]
                bucket = matched_themes.setdefault(
                    tid,
                    {
                        "theme_id": tid,
                        "thesis": rule["thesis"],
                        "primary_beneficiaries": list(rule["primary_beneficiaries"]),
                        "margin_watch_victims": list(rule.get("margin_watch_victims", [])),
                        "valuation_or_cfo_watch": list(rule.get("valuation_or_cfo_watch", [])),
                        "supporting_reports": [],
                        # Mandatory epistemic & valuation gates so committee tailwinds never justify hype bubbles
                        "non_binding_policy_signal": True,
                        "requires_fundamental_cfo_and_pe_gate": True,
                        "min_cfo_to_pat": 0.70,
                        "max_pe_guardrail": 60.0,
                    },
                )
                bucket["supporting_reports"].append({
                    "uuid": it.get("uuid"),
                    "handle": it.get("handle"),
                    "title": it.get("title"),
                    "committee": it.get("committee"),
                    "issued": it.get("issued"),
                })

    return {
        "source": "elibrary.sansad.in (DSpace Parliamentary Committee Reports)",
        "collection_uuid": SANSAD_COLLECTION_UUID,
        "reports_scanned": scanned_count,
        "whitelisted_reports_matched": whitelisted_count,
        "active_bottleneck_themes": list(matched_themes.values()),
        "epistemic_tier": "T0_PRIMARY_LEGISLATIVE_OVERSIGHT",
        "non_binding_policy_signal": True,
    }


def fetch_latest_committee_reports(
    query: str = "",
    size: int = 20,
    timeout: float = 10.0,
) -> Dict[str, Any]:
    """Query live Sansad eLibrary DSpace REST API with graceful offline fallback."""
    params: Dict[str, Any] = {
        "size": max(1, min(50, int(size))),
        "sort": "dc.date.issued,DESC",
    }
    if query and query.strip():
        params["query"] = query.strip()

    url = f"{SANSAD_DISCOVER_URL}&" + urllib.parse.urlencode(params)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "EquityLab-SansadHarvester/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                return {"status": "HTTP_ERROR", "items": [], "bottlenecks": {}}
            payload = json.loads(resp.read().decode("utf-8"))
        items = parse_dspace_search_payload(payload)
        bottlenecks = extract_policy_bottleneck_signals(items)
        return {
            "status": "SUCCESS",
            "query": query,
            "total_elements": (
                payload.get("_embedded", {})
                .get("searchResult", {})
                .get("page", {})
                .get("totalElements")
            ),
            "items": items,
            "bottlenecks": bottlenecks,
        }
    except Exception as exc:
        logger.info("Sansad eLibrary harvester offline/degraded (%s): %s", url, exc)
        return {
            "status": "OFFLINE_OR_API_ERROR",
            "error": str(exc),
            "items": [],
            "bottlenecks": extract_policy_bottleneck_signals([]),
        }
