"""Live Smart-Money Feed Synchronization Service ('Follow the Money').

Pulls real dated and priced smart-money flows from official Indian public disclosures:
  1. NSE Daily Bulk & Block Deals (`snapshot-capital-market-largedeal` — WATP price, qty, date, client)
  2. Screener.in Quarterly Ownership History (`Promoters`, `FIIs`, `DIIs`, `Public`, `No. of Shareholders`)
  3. NSE XBRL Shareholding Filings (`corporate-share-holdings-master` + `SHP_*.xml` — >1% holders & MFs)
  4. NSE SEBI PIT Reg 7(2) & Conversion Disclosures (`corporates-pit` — date, value, shares, mode)
  5. Monthly Mutual Fund Disclosure Parser (`ingest_mf_monthly_changes` — top scheme net buys/sells)

Persists idempotently into ResearchDataStore (`bulk_block_deals`, `ownership_snapshots`, `smart_money_holdings`).
"""

from __future__ import annotations

import logging
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from calendar import monthrange
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
import json

from app.services.market_data import normalize_symbol
from app.services.research_data import ResearchDataStore

logger = logging.getLogger(__name__)

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

_MONTH_MAP = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}


def _is_offline_test_mode() -> bool:
    return os.getenv("OFFLINE_TEST_MODE", "").strip().lower() == "true"


def _parse_indian_date(raw: Optional[str]) -> str:
    """Normalize DD-Mon-YYYY / YYYY-MM-DD / DD/MM/YYYY / Mon YYYY to YYYY-MM-DD."""
    s = str(raw or "").strip()
    if not s:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")
    s_date = s.split()[0]
    for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s_date, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    m = re.match(r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{4})$", s, re.I)
    if m:
        mon = _MONTH_MAP[m.group(1).upper()]
        yr = int(m.group(2))
        last_day = monthrange(yr, mon)[1]
        return f"{yr:04d}-{mon:02d}-{last_day:02d}"
    return s[:10]


def _parse_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    cleaned = re.sub(r"[,%\s₹]", "", str(val))
    if not cleaned or cleaned in ("-", "--", "NA", "N/A"):
        return default
    try:
        return float(cleaned)
    except ValueError:
        return default


def _parse_int(val: Any, default: int = 0) -> int:
    return int(round(_parse_float(val, float(default))))


def _http_get_bytes(url: str, referer: Optional[str] = None, timeout: float = 12.0) -> bytes:
    headers = dict(_DEFAULT_HEADERS)
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


class SmartMoneySyncService:
    """Unified live smart-money sync pipeline feeding ResearchDataStore."""

    def __init__(self, store: Optional[ResearchDataStore] = None):
        self.store = store or ResearchDataStore()

    def _ensure_company(self, symbol: str, company_name: Optional[str] = None) -> str:
        norm = normalize_symbol(symbol)
        try:
            return self.store.get_company(norm).symbol
        except Exception:
            clean = norm.replace(".NS", "").replace(".BO", "")
            return self.store.upsert_company({
                "symbol": norm,
                "legal_name": (company_name or clean).strip(),
                "sector": None,
                "industry": None,
            }).symbol

    @staticmethod
    def _classify(name: str) -> Tuple[Optional[str], str, bool]:
        from app.services.strategies.shareholding_pattern import (
            classify_smart_money_entity,
            match_smart_money_entity,
        )
        tri = classify_smart_money_entity(name)
        legacy = match_smart_money_entity(name)
        canon = tri.get("canonical_name") or legacy
        tier = str(tri.get("tier") or "RETAIL_OTHER")
        is_caution = bool(tri.get("is_caution_fpi", False) or tier == "GRAYZONE_FPI_CAUTION")
        is_smart = bool((canon is not None) and not is_caution)
        return canon, tier, is_smart

    # ------------------------------------------------------------------
    # 1. NSE Daily Bulk & Block Deals (T+0 / 1-3h delay)
    # ------------------------------------------------------------------
    @staticmethod
    def parse_nse_large_deals_payload(payload: Dict[str, Any], target_symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """Normalize NSE `snapshot-capital-market-largedeal` JSON payload into deal dicts."""
        deals: List[Dict[str, Any]] = []
        clean_filter = (
            normalize_symbol(target_symbol).replace(".NS", "").replace(".BO", "").upper()
            if target_symbol
            else None
        )
        as_on_iso = _parse_indian_date(payload.get("as_on_date"))
        for key, dtype in (("BULK_DEALS_DATA", "BULK"), ("BLOCK_DEALS_DATA", "BLOCK")):
            rows = payload.get(key) or []
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                sym_raw = str(row.get("symbol") or "").strip().upper()
                if not sym_raw or (clean_filter and sym_raw != clean_filter):
                    continue
                client = str(row.get("clientName") or "").strip()
                qty = _parse_float(row.get("qty"))
                price = _parse_float(row.get("watp"))
                if not client or qty <= 0 or price <= 0:
                    continue
                tx_type = str(row.get("buySell") or "BUY").upper().strip()
                if tx_type not in ("BUY", "SELL"):
                    tx_type = "SELL" if "SEL" in tx_type else "BUY"
                deal_dt = _parse_indian_date(row.get("date") or as_on_iso)
                canon, tier, is_smart = SmartMoneySyncService._classify(client)
                deals.append({
                    "symbol": normalize_symbol(sym_raw),
                    "company_name": str(row.get("name") or "").strip(),
                    "deal_date": deal_dt,
                    "deal_type": dtype,
                    "client_name": client,
                    "transaction_type": tx_type,
                    "quantity": qty,
                    "trade_price": price,
                    "value_cr": round((qty * price) / 1e7, 4),
                    "is_smart_money": is_smart,
                    "smart_money_entity": canon,
                    "tier": tier,
                    "published_at": f"{deal_dt}T18:30:00+00:00",
                    "source_name": f"NSE_{dtype}_DEALS",
                    "confidence": 0.96,
                })
        return deals

    def fetch_and_store_nse_large_deals(
        self, target_symbol: Optional[str] = None, smart_money_only: bool = False
    ) -> Dict[str, Any]:
        """Fetch live NSE bulk & block deals and store idempotently into `bulk_block_deals`."""
        if _is_offline_test_mode():
            return {"fetched": 0, "stored": 0, "smart_money_hits": 0, "offline_skipped": True}
        url = "https://www.nseindia.com/api/snapshot-capital-market-largedeal"
        raw_bytes = _http_get_bytes(url, referer="https://www.nseindia.com/market-data/bulk-block-deals")
        payload = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        parsed = self.parse_nse_large_deals_payload(payload, target_symbol=target_symbol)
        stored = 0
        smart_hits = 0
        for d in parsed:
            if smart_money_only and not d["is_smart_money"]:
                continue
            self._ensure_company(d["symbol"], d.get("company_name"))
            res = self.store.add_bulk_deal(d)
            if d["is_smart_money"]:
                smart_hits += 1
            if not res.get("deduplicated"):
                stored += 1
        return {"fetched": len(parsed), "stored": stored, "smart_money_hits": smart_hits, "as_on_date": payload.get("as_on_date")}

    # ------------------------------------------------------------------
    # 2. Screener.in Quarterly Ownership Series (FII / DII / Promoter / Public)
    # ------------------------------------------------------------------
    @staticmethod
    def parse_screener_shareholding_html(html: str, symbol: str) -> List[Dict[str, Any]]:
        """Extract quarterly Promoter / FII / DII / Government / Public series from Screener HTML."""
        idx = html.find('id="shareholding"')
        if idx == -1:
            return []
        sec = html[idx: idx + 12000]
        table_m = re.search(r"<table[^>]*>(.*?)</table>", sec, re.S)
        if not table_m:
            return []
        trs = re.findall(r"<tr[^>]*>(.*?)</tr>", table_m.group(1), re.S)
        quarters: List[str] = []
        series: Dict[str, List[Optional[float]]] = {}
        for tr in trs:
            cells = [
                re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c).replace("&nbsp;", " ").replace("+", "")).strip()
                for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)
            ]
            if not cells:
                continue
            if not quarters and all(re.match(r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{4}$", x, re.I) for x in cells if x):
                quarters = [x for x in cells if x]
                continue
            label = cells[0].lower() if cells[0] else ""
            vals: List[Optional[float]] = []
            for v in cells[1:]:
                if "%" in v or re.match(r"^-?\d[\d,\.]*$", v.replace("%", "").strip()):
                    vals.append(_parse_float(v))
                else:
                    vals.append(None)
            if "promoter" in label:
                series["promoter_pct"] = vals
            elif "fii" in label:
                series["fii_pct"] = vals
            elif "dii" in label:
                series["dii_pct"] = vals
            elif "government" in label or "govt" in label:
                series["govt_pct"] = vals
            elif "public" in label:
                series["public_pct"] = vals

        if not quarters:
            return []

        norm_sym = normalize_symbol(symbol)
        clean_sym = norm_sym.replace(".NS", "").replace(".BO", "")
        snapshots: List[Dict[str, Any]] = []
        for idx_q, q_label in enumerate(quarters):
            p_end = _parse_indian_date(q_label)
            prom = series.get("promoter_pct", [None] * len(quarters))[idx_q] if idx_q < len(series.get("promoter_pct", [])) else None
            if prom is None:
                continue
            fii = series.get("fii_pct", [None] * len(quarters))[idx_q] if idx_q < len(series.get("fii_pct", [])) else None
            dii = series.get("dii_pct", [None] * len(quarters))[idx_q] if idx_q < len(series.get("dii_pct", [])) else None
            pub = series.get("public_pct", [None] * len(quarters))[idx_q] if idx_q < len(series.get("public_pct", [])) else None
            snapshots.append({
                "symbol": norm_sym,
                "period_end": p_end,
                "promoter_pct": round(float(prom), 2),
                "fii_pct": round(float(fii), 2) if fii is not None else None,
                "dii_pct": round(float(dii), 2) if dii is not None else None,
                "mutual_fund_pct": None,
                "insurance_pct": None,
                "public_pct": round(float(pub), 2) if pub is not None else None,
                "aif_pct": None,
                "promoter_pledge_pct": None,
                "published_at": f"{p_end}T23:59:59+00:00",
                "source_name": "SCREENER_QUARTERLY_SHP",
                "source_url": f"https://www.screener.in/company/{clean_sym}/",
                "confidence": 0.94,
            })
        return snapshots

    @staticmethod
    def parse_screener_fundamentals_html(html: str, symbol: str) -> Dict[str, Any]:
        """Extract verified ratios, P&L, cash flows, and BS leverage from already-fetched Screener HTML."""
        norm_sym = normalize_symbol(symbol)
        out: Dict[str, Any] = {"symbol": norm_sym}
        if not html or len(html) < 500:
            return out

        idx_ratios = html.find('id="top-ratios"')
        if idx_ratios != -1:
            ratio_sec = html[idx_ratios: idx_ratios + 6000]
            pairs = re.findall(
                r'<span class="name">(.*?)</span>.*?<span class="(?:nowrap )?value">(.*?)</span>',
                ratio_sec,
                re.S,
            )
            if not pairs:
                pairs = re.findall(
                    r'<span class="name">(.*?)</span>.*?<span class="number">(.*?)</span>',
                    ratio_sec,
                    re.S,
                )
            for k_raw, v_raw in pairs:
                k = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", k_raw)).strip().lower()
                v_clean = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", v_raw)).strip()
                nums = re.findall(r"-?\d[\d,]*\.?\d*", v_clean)
                if not nums:
                    continue
                val = _parse_float(nums[0], -999999999.0)
                if val <= -999999998.0:
                    continue
                if "market cap" in k:
                    out["market_cap"] = val
                elif "current price" in k:
                    out["current_price"] = val
                elif "high / low" in k and len(nums) >= 2:
                    hi = _parse_float(nums[0], -1.0)
                    lo = _parse_float(nums[1], -1.0)
                    if hi > 0:
                        out["high_52w"] = hi
                    if lo > 0:
                        out["low_52w"] = lo
                elif k == "roce":
                    out["roce_latest"] = val
                elif k == "roe":
                    out["roe_latest"] = val
                elif "pledged" in k:
                    out["pledged_pct"] = max(0.0, val)

        def _extract_table_rows(section_id: str) -> Dict[str, List[Optional[float]]]:
            rows_map: Dict[str, List[Optional[float]]] = {}
            s_idx = html.find(f'id="{section_id}"')
            if s_idx == -1:
                return rows_map
            e_idx = html.find("</section>", s_idx)
            sec = html[s_idx: e_idx if e_idx != -1 else s_idx + 18000]
            for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", sec, re.S):
                cells = [
                    re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c).replace("&nbsp;", " ")).strip()
                    for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)
                ]
                if len(cells) < 2 or not cells[0]:
                    continue
                lbl = cells[0].replace("+", "").strip().lower()
                vals: List[Optional[float]] = []
                for c in cells[1:]:
                    c_str = c.replace("%", "").strip()
                    vals.append(_parse_float(c_str, 0.0) if re.match(r"^-?\d[\d,\.]*$", c_str) else None)
                rows_map[lbl] = vals
            return rows_map

        pl_rows = _extract_table_rows("profit-loss")
        for key, target in (
            ("operating profit", "operating_profit"),
            ("opm", "opm_latest"),
            ("net profit", "net_profit_last_year"),
            ("eps in rs", "eps_latest"),
        ):
            for lbl, vals in pl_rows.items():
                if lbl.startswith(key):
                    non_null = [v for v in vals if v is not None]
                    if non_null:
                        out[target] = non_null[-1]
                        if target == "opm_latest" and len(non_null) >= 3:
                            tail5 = non_null[-5:]
                            out["opm_5yr"] = round(sum(tail5) / len(tail5), 2)
                    break

        cf_rows = _extract_table_rows("cash-flow")
        for lbl, vals in cf_rows.items():
            if "cash from operating activity" in lbl:
                non_null = [v for v in vals if v is not None]
                if non_null:
                    out["cfo_last_year"] = non_null[-1]
                    if len(non_null) >= 3:
                        out["cfo_3yr"] = round(sum(non_null[-3:]), 2)
                break

        bs_rows = _extract_table_rows("balance-sheet")
        eq_cap = None
        reserves = None
        borrowings = None
        tot_assets = None
        for lbl, vals in bs_rows.items():
            non_null = [v for v in vals if v is not None]
            if not non_null:
                continue
            if lbl.startswith("equity capital"):
                eq_cap = non_null[-1]
            elif lbl.startswith("reserves"):
                reserves = non_null[-1]
            elif lbl.startswith("borrowings"):
                borrowings = non_null[-1]
            elif lbl.startswith("total assets"):
                tot_assets = non_null[-1]
        if borrowings is not None and eq_cap is not None and reserves is not None:
            nw = eq_cap + reserves
            if nw > 0:
                out["debt_to_equity"] = round(max(0.0, borrowings / nw), 3)
        if tot_assets is not None and tot_assets > 0:
            out["total_assets"] = tot_assets

        shp_snaps = SmartMoneySyncService.parse_screener_shareholding_html(html, symbol)
        if shp_snaps:
            shp_sorted = sorted(shp_snaps, key=lambda x: str(x.get("period_end") or ""))
            latest_shp = shp_sorted[-1]
            if latest_shp.get("promoter_pct") is not None:
                out["promoter_holding"] = float(latest_shp["promoter_pct"])
            if latest_shp.get("fii_pct") is not None:
                out["fii_holding"] = float(latest_shp["fii_pct"])
            if latest_shp.get("dii_pct") is not None:
                out["dii_holding"] = float(latest_shp["dii_pct"])
        return out

    def _upsert_screener_fundamentals(self, parsed: Dict[str, Any]) -> bool:
        """Persist Screener ratios & cash flows into `company_fundamentals`, replacing stale defaults cleanly."""
        if not parsed or len(parsed) <= 1 or not parsed.get("symbol"):
            return False
        sym = parsed["symbol"]
        now_iso = datetime.now(timezone.utc).isoformat()
        with self.store._connect() as conn:
            existing = conn.execute("SELECT * FROM company_fundamentals WHERE symbol = ?", (sym,)).fetchone()
            comp = conn.execute("SELECT legal_name FROM companies WHERE symbol = ?", (sym,)).fetchone()
            comp_name = comp["legal_name"] if comp else sym.replace(".NS", "").replace(".BO", "")
            if existing is None:
                cols = [
                    "symbol", "company_name", "market_cap", "current_price", "volume",
                    "high_52w", "low_52w", "roe_3yr", "roe_latest", "roce_3yr", "roce_latest",
                    "opm_5yr", "opm_latest", "operating_profit", "op_growth", "pat_growth_3yr",
                    "pat_growth_latest", "sales_growth_3yr", "sales_growth_latest", "eps_growth_3yr",
                    "eps_latest", "cfo_3yr", "net_block", "net_block_3yr_back", "net_block_preceding_year",
                    "cwip", "cwip_preceding_year", "cfo_last_year", "net_profit_last_year",
                    "vol_1w_avg", "vol_1m_avg", "vol_1y_avg", "piotroski_score", "promoter_holding",
                    "pledged_pct", "debt_to_equity", "interest_coverage", "peg_ratio", "order_book",
                    "fii_holding", "dii_holding", "total_assets", "dma_50", "dma_200",
                    "shares_count", "shares_count_10yr_back", "updated_at",
                ]
                row_vals: Dict[str, Any] = {c: 0.0 for c in cols}
                row_vals["symbol"] = sym
                row_vals["company_name"] = comp_name
                row_vals["pledged_pct"] = None
                row_vals["updated_at"] = now_iso
                for k, v in parsed.items():
                    if k in row_vals and v is not None:
                        row_vals[k] = v
                if row_vals.get("roce_3yr") == 0.0 and parsed.get("roce_latest") is not None:
                    row_vals["roce_3yr"] = parsed["roce_latest"]
                if row_vals.get("roe_3yr") == 0.0 and parsed.get("roe_latest") is not None:
                    row_vals["roe_3yr"] = parsed["roe_latest"]
                placeholders = ",".join("?" for _ in cols)
                conn.execute(
                    f"INSERT INTO company_fundamentals ({','.join(cols)}) VALUES ({placeholders})",
                    tuple(row_vals[c] for c in cols),
                )
            else:
                updates: Dict[str, Any] = {"updated_at": now_iso}
                updatable = (
                    "market_cap", "current_price", "high_52w", "low_52w", "roce_latest",
                    "roe_latest", "opm_latest", "opm_5yr", "operating_profit", "net_profit_last_year",
                    "eps_latest", "cfo_last_year", "cfo_3yr", "debt_to_equity", "total_assets",
                    "promoter_holding", "fii_holding", "dii_holding", "pledged_pct",
                )
                for field in updatable:
                    val = parsed.get(field)
                    if val is not None:
                        updates[field] = val
                if updates.get("roce_latest") is not None and not existing["roce_3yr"]:
                    updates["roce_3yr"] = updates["roce_latest"]
                if updates.get("roe_latest") is not None and not existing["roe_3yr"]:
                    updates["roe_3yr"] = updates["roe_latest"]
                set_sql = ", ".join(f"{k} = ?" for k in updates.keys())
                conn.execute(
                    f"UPDATE company_fundamentals SET {set_sql} WHERE symbol = ?",
                    tuple(updates.values()) + (sym,),
                )
        return True

    def fetch_and_store_screener_ownership(self, symbol: str, max_quarters: int = 6) -> List[Dict[str, Any]]:
        """Fetch Screener quarterly Promoter/FII/DII snapshots + fundamentals and persist idempotently."""
        if _is_offline_test_mode():
            return []
        clean_sym = normalize_symbol(symbol).replace(".NS", "").replace(".BO", "")
        snaps: List[Dict[str, Any]] = []
        fetched_html = ""
        for suffix in ("consolidated/", ""):
            url = f"https://www.screener.in/company/{urllib.parse.quote(clean_sym)}/{suffix}"
            try:
                html = _http_get_bytes(url, referer="https://www.screener.in/").decode("utf-8", errors="replace")
                if not fetched_html and len(html) > 1000:
                    fetched_html = html
                snaps = self.parse_screener_shareholding_html(html, symbol)
                if snaps:
                    fetched_html = html
                    break
            except Exception as exc:
                logger.debug("Screener ownership fetch attempt failed (%s): %s", url, exc)
        stored: List[Dict[str, Any]] = []
        if snaps or fetched_html:
            self._ensure_company(symbol)
        if fetched_html:
            try:
                parsed_fund = self.parse_screener_fundamentals_html(fetched_html, symbol)
                self._upsert_screener_fundamentals(parsed_fund)
            except Exception as exc:
                logger.debug("Screener fundamentals enrichment skipped for %s: %s", clean_sym, exc)
        for s in snaps[-max_quarters:]:
            self.store.upsert_ownership_snapshot(s)
            stored.append(s)
        return stored

    # ------------------------------------------------------------------
    # 3. NSE XBRL Shareholding Filing Parser (>1% Holders & Mutual Funds)
    # ------------------------------------------------------------------
    @staticmethod
    def parse_nse_shp_xbrl(xml_bytes: bytes, symbol: str, quarter_end: str, published_at: Optional[str] = None) -> List[Dict[str, Any]]:
        """Parse official NSE/BSE SHP XBRL filing to extract named holders, shares, and % stakes."""
        root = ET.fromstring(xml_bytes)
        typed_to_cids: Dict[str, List[str]] = {}
        ctx_meta: Dict[str, Dict[str, str]] = {}

        for ctx in root.findall(".//{*}context"):
            cid = ctx.attrib.get("id")
            if not cid:
                continue
            tm = ctx.find(".//{*}typedMember")
            tm_val = tm[0].text.strip() if (tm is not None and len(tm) > 0 and tm[0].text) else ""
            tm_dim = tm.attrib.get("dimension", "") if tm is not None else ""
            if tm_val:
                typed_to_cids.setdefault(tm_val, []).append(cid)
            inst_el = ctx.find(".//{*}instant")
            end_el = ctx.find(".//{*}endDate")
            ctx_meta[cid] = {
                "dimension": tm_dim,
                "date": (inst_el.text.strip() if inst_el is not None and inst_el.text else (end_el.text.strip() if end_el is not None and end_el.text else quarter_end)),
            }

        by_ctx: Dict[str, Dict[str, str]] = {}
        for elem in root:
            cid = elem.attrib.get("contextRef")
            if cid and elem.text and elem.text.strip():
                tag = elem.tag.split("}")[-1]
                by_ctx.setdefault(cid, {})[tag] = elem.text.strip()

        raw_records: List[Dict[str, Any]] = []
        for tm_val, cids in typed_to_cids.items():
            merged: Dict[str, str] = {}
            dim = ""
            q_dt = quarter_end
            for cid in cids:
                merged.update(by_ctx.get(cid, {}))
                if ctx_meta.get(cid, {}).get("dimension"):
                    dim = ctx_meta[cid]["dimension"]
                if ctx_meta.get(cid, {}).get("date"):
                    q_dt = ctx_meta[cid]["date"]
            holder_name = merged.get("NameOfTheShareholder", "").strip()
            if not holder_name:
                continue
            # Skip individual promoter rows unless explicitly matched as a smart-money institution
            is_promoter_dim = ("promoter" in dim.lower()) or ("promoter" in tm_val.lower())
            shares = _parse_int(merged.get("NumberOfFullyPaidUpEquityShares") or merged.get("NumberOfShares"))
            pct_raw = _parse_float(
                merged.get("ShareholdingAsAPercentageOfTotalNumberOfShares")
                or merged.get("ShareholdingAsAPercentageOfTotalNoOfShares"),
                -1.0,
            )
            if pct_raw < 0 or (shares <= 0 and pct_raw <= 0):
                continue
            canon, tier, is_smart = SmartMoneySyncService._classify(holder_name)
            if is_promoter_dim and not is_smart:
                continue
            raw_records.append({
                "holder_name": holder_name,
                "canonical_name": canon,
                "tier": tier,
                "shares_count": shares,
                "pct_raw": pct_raw,
                "quarter_end": q_dt[:10],
            })

        # XBRL schema encodes percentages as decimal fractions (e.g., 0.0169 == 1.69%)
        scale = 100.0 if raw_records and sum(r["pct_raw"] for r in raw_records) <= 2.5 and max(r["pct_raw"] for r in raw_records) <= 1.0 else 1.0
        norm_sym = normalize_symbol(symbol)
        pub_iso = published_at or f"{quarter_end[:10]}T18:30:00+00:00"

        parsed: List[Dict[str, Any]] = []
        for r in raw_records:
            pct_val = round(r["pct_raw"] * scale, 4)
            if pct_val < 0.05:
                continue
            parsed.append({
                "symbol": norm_sym,
                "quarter_end": r["quarter_end"],
                "holder_name": r["holder_name"],
                "canonical_name": r["canonical_name"],
                "tier": r["tier"],
                "holding_pct": pct_val,
                "shares_count": r["shares_count"],
                "source_name": "NSE_XBRL_SHP",
                "published_at": pub_iso,
            })
        return parsed

    def fetch_and_store_nse_xbrl_holders(self, symbol: str, max_quarters: int = 2) -> Dict[str, Any]:
        """Fetch latest and prior NSE XBRL shareholding filings and persist named holders."""
        if _is_offline_test_mode():
            return {"quarters_synced": 0, "holders_stored": 0, "offline_skipped": True}
        clean_sym = normalize_symbol(symbol).replace(".NS", "").replace(".BO", "").upper()
        master_url = f"https://www.nseindia.com/api/corporate-share-holdings-master?index=equities&symbol={urllib.parse.quote(clean_sym)}"
        raw = _http_get_bytes(master_url, referer="https://www.nseindia.com/")
        filings = json.loads(raw.decode("utf-8", errors="replace"))
        if not isinstance(filings, list) or not filings:
            return {"quarters_synced": 0, "holders_stored": 0}

        seen_dates: set[str] = set()
        selected: List[Dict[str, Any]] = []
        for f in filings:
            q_dt = _parse_indian_date(f.get("date"))
            xbrl = f.get("xbrl")
            if xbrl and q_dt not in seen_dates:
                seen_dates.add(q_dt)
                selected.append(f)
            if len(selected) >= max_quarters:
                break

        holders_stored = 0
        if selected:
            self._ensure_company(symbol, filings[0].get("name"))
        verified_pledge: Optional[float] = None
        for f in selected:
            q_dt = _parse_indian_date(f.get("date"))
            bcast_raw = str(f.get("broadcastDate") or "")
            pub_iso = f"{_parse_indian_date(bcast_raw)}T18:30:00+00:00" if bcast_raw else f"{q_dt}T18:30:00+00:00"
            try:
                xml_bytes = _http_get_bytes(str(f["xbrl"]), referer="https://www.nseindia.com/")
                records = self.parse_nse_shp_xbrl(xml_bytes, symbol=symbol, quarter_end=q_dt, published_at=pub_iso)
                for rec in records:
                    self.store.upsert_smart_money_holding(rec)
                    holders_stored += 1
                pledge_val = self.parse_nse_shp_pledge_pct(xml_bytes)
                if pledge_val is not None:
                    if verified_pledge is None:
                        verified_pledge = pledge_val
                    with self.store._connect() as conn:
                        conn.execute(
                            "UPDATE ownership_snapshots SET promoter_pledge_pct = COALESCE(promoter_pledge_pct, ?) WHERE symbol = ? AND period_end = ?",
                            (pledge_val, normalize_symbol(symbol), q_dt[:10]),
                        )
            except Exception as exc:
                logger.warning("Failed parsing XBRL SHP %s (%s): %s", clean_sym, q_dt, exc)
        if verified_pledge is not None:
            try:
                with self.store._connect() as conn:
                    conn.execute(
                        "UPDATE company_fundamentals SET pledged_pct = ? WHERE symbol = ? AND pledged_pct IS NULL",
                        (verified_pledge, normalize_symbol(symbol)),
                    )
            except Exception:
                pass
        return {"quarters_synced": len(selected), "holders_stored": holders_stored, "verified_pledge_pct": verified_pledge}

    @staticmethod
    def parse_nse_shp_pledge_pct(xml_bytes: bytes) -> Optional[float]:
        """Extract official SEBI/NSE XBRL promoter pledge/encumbrance percentage (`0.0` when explicitly false)."""
        try:
            root = ET.fromstring(xml_bytes)
        except Exception:
            return None
        bool_flags: List[str] = []
        numeric_pct: Optional[float] = None
        for el in root:
            t = el.tag.split("}")[-1].lower()
            txt = (el.text or "").strip().lower()
            if not txt:
                continue
            if "whetheranysharesheldbypromotersareencumbered" in t:
                bool_flags.append(txt)
            elif ("pledg" in t or "encumb" in t) and "percent" in t:
                val = _parse_float(txt, -1.0)
                if 0.0 <= val <= 100.0:
                    numeric_pct = round(val * 100.0, 2) if val <= 1.0 and "." in txt and val > 0.0 else round(val, 2)
        if numeric_pct is not None:
            return numeric_pct
        if bool_flags and all(f == "false" for f in bool_flags):
            return 0.0
        return None

    def fetch_and_store_nse_surveillance(self, target_symbols: Optional[List[str]] = None) -> Dict[str, Any]:
        """Sync official NSE `sec_list.csv` circuit bands, T2T (`BE`/`BZ`), and ASM/GSM remarks into `surveillance_status`."""
        if _is_offline_test_mode():
            return {"synced": 0, "offline_skipped": True}
        import csv
        import io
        from app.services.data_ingestion.surveillance_resolver import SurveillanceResolver
        url = "https://nsearchives.nseindia.com/content/equities/sec_list.csv"
        raw_text = _http_get_bytes(url, referer="https://www.nseindia.com/").decode("utf-8", errors="replace")
        reader = csv.DictReader(io.StringIO(raw_text))
        clean_targets = (
            {normalize_symbol(s).replace(".NS", "").replace(".BO", "").upper() for s in target_symbols}
            if target_symbols
            else {
                str(c.symbol).replace(".NS", "").replace(".BO", "").upper()
                for c in (self.store.list_companies() or [])
                if getattr(c, "symbol", None)
            }
        )
        records: List[Dict[str, Any]] = []
        for row in reader:
            sym = str(row.get("Symbol") or "").strip().upper()
            if not sym or (clean_targets and sym not in clean_targets):
                continue
            series = str(row.get("Series") or "EQ").strip().upper()
            band_raw = str(row.get("Band") or "20").strip()
            rem = str(row.get("Remarks") or "-").strip().upper()
            band_val = 20.0 if "NO BAND" in band_raw.upper() else _parse_float(band_raw, 20.0)
            t2t = series in ("BE", "BZ", "ST", "SM")
            asm_stage = rem if "ASM" in rem else "CLEAN"
            gsm_stage = rem if "GSM" in rem else "CLEAN"
            esm_stage = rem if "ESM" in rem else "CLEAN"
            records.append({
                "symbol": normalize_symbol(sym),
                "asm_stage": asm_stage,
                "gsm_stage": gsm_stage,
                "esm_stage": esm_stage,
                "t2t_flag": t2t,
                "fo_ban_flag": False,
                "circuit_band_pct": band_val if band_val > 0 else 20.0,
            })
        synced = SurveillanceResolver.bulk_update(records) if records else 0
        return {"fetched_rows": len(records), "synced": synced}

    # ------------------------------------------------------------------
    # 4. NSE SEBI PIT Reg 7(2) & Conversion Feed
    # ------------------------------------------------------------------
    @staticmethod
    def parse_nse_pit_payload(payload: Dict[str, Any], symbol: str) -> List[Dict[str, Any]]:
        """Normalize NSE `corporates-pit` records into SEBIInsiderTradingRadar + smart-money deal events."""
        out: List[Dict[str, Any]] = []
        norm_sym = normalize_symbol(symbol)
        for row in payload.get("data") or []:
            if not isinstance(row, dict):
                continue
            acq = str(row.get("acqName") or "").strip()
            mode = str(row.get("acqMode") or "OPEN_MARKET").strip()
            tx_raw = str(row.get("tdpTransactionType") or "").upper()
            tx_type = "SELL" if "SELL" in tx_raw or "DISPOSAL" in tx_raw else "BUY"
            qty = abs(_parse_float(row.get("secAcq") or row.get("buyQuantity") or row.get("sellquantity")))
            val_inr = abs(_parse_float(row.get("secVal") or row.get("buyValue") or row.get("sellValue")))
            if not acq or qty <= 0:
                continue
            price_inr = round(val_inr / qty, 2) if val_inr > 0 else 0.0
            dt = _parse_indian_date(row.get("acqtoDt") or row.get("acqfromDt") or row.get("date"))
            bcast_dt = _parse_indian_date(row.get("date") or row.get("intimDt") or dt)
            canon, tier, is_smart = SmartMoneySyncService._classify(acq)
            out.append({
                "symbol": norm_sym,
                "person_name": acq,
                "category": str(row.get("personCategory") or "OTHER"),
                "acquisition_mode": mode,
                "transaction_type": tx_type,
                "quantity": int(round(qty)),
                "price": price_inr,
                "value_inr": val_inr,
                "value_cr": round(val_inr / 1e7, 4),
                "trade_date": dt,
                "published_at": f"{bcast_dt}T18:30:00+00:00",
                "is_smart_money": is_smart,
                "smart_money_entity": canon,
                "tier": tier,
            })
        return out

    def fetch_nse_pit_transactions(self, symbol: str, store_marquee_allotments: bool = True) -> List[Dict[str, Any]]:
        """Fetch live SEBI PIT Reg 7(2)/conversion transactions for a symbol."""
        if _is_offline_test_mode():
            return []
        clean_sym = normalize_symbol(symbol).replace(".NS", "").replace(".BO", "").upper()
        url = f"https://www.nseindia.com/api/corporates-pit?index=equities&symbol={urllib.parse.quote(clean_sym)}"
        raw = _http_get_bytes(url, referer="https://www.nseindia.com/")
        parsed = self.parse_nse_pit_payload(json.loads(raw.decode("utf-8", errors="replace")), symbol)
        if store_marquee_allotments:
            for item in parsed:
                if item["is_smart_money"] and item["price"] > 0:
                    self._ensure_company(item["symbol"])
                    self.store.add_bulk_deal({
                        "symbol": item["symbol"],
                        "deal_date": item["trade_date"],
                        "deal_type": "PIT_DISCLOSURE",
                        "client_name": item["person_name"],
                        "transaction_type": item["transaction_type"],
                        "quantity": item["quantity"],
                        "trade_price": item["price"],
                        "value_cr": item["value_cr"],
                        "is_smart_money": True,
                        "smart_money_entity": item["smart_money_entity"],
                        "published_at": item["published_at"],
                        "source_name": "NSE_PIT_REG7",
                    })
        return parsed

    # ------------------------------------------------------------------
    # 5. Monthly Mutual Fund Top-Buy / Exit Ingestion Helper
    # ------------------------------------------------------------------
    def ingest_mf_monthly_changes(self, symbol: str, entries: List[Dict[str, Any]]) -> int:
        """Persist AMFI/MF monthly scheme net buy/sell changes into `bulk_block_deals` (`MF_MONTHLY`)."""
        stored = 0
        norm_sym = self._ensure_company(symbol) if entries else normalize_symbol(symbol)
        for item in entries or []:
            if not isinstance(item, dict):
                continue
            scheme = str(item.get("scheme_name") or item.get("fund_name") or item.get("client_name") or "").strip()
            qty = abs(_parse_float(item.get("quantity") or item.get("shares_delta")))
            price = _parse_float(item.get("trade_price") or item.get("avg_price") or item.get("month_end_price"))
            if not scheme or qty <= 0:
                continue
            tx_type = str(item.get("transaction_type") or ("SELL" if _parse_float(item.get("shares_delta")) < 0 else "BUY")).upper()
            deal_dt = _parse_indian_date(item.get("disclosure_date") or item.get("deal_date") or item.get("month_end"))
            canon, _, is_smart = self._classify(scheme)
            res = self.store.add_bulk_deal({
                "symbol": norm_sym,
                "deal_date": deal_dt,
                "deal_type": "MF_MONTHLY",
                "client_name": scheme,
                "transaction_type": tx_type,
                "quantity": qty,
                "trade_price": max(0.01, price),
                "is_smart_money": is_smart,
                "smart_money_entity": canon,
                "published_at": f"{deal_dt}T18:30:00+00:00",
                "source_name": "AMFI_MF_MONTHLY",
                "confidence": 0.90,
            })
            if not res.get("deduplicated"):
                stored += 1
        return stored

    # ------------------------------------------------------------------
    # Unified Per-Symbol & Batch Orchestrator
    # ------------------------------------------------------------------
    def sync_symbol(self, symbol: str, include_nse_deals: bool = True) -> Dict[str, Any]:
        """Sync Screener quarterly ownership, NSE XBRL >1% holders, PIT disclosures, and NSE deals."""
        summary: Dict[str, Any] = {
            "symbol": normalize_symbol(symbol),
            "ownership_quarters_synced": 0,
            "xbrl_holders_synced": 0,
            "pit_records": 0,
            "nse_deals_stored": 0,
            "errors": [],
        }
        try:
            snaps = self.fetch_and_store_screener_ownership(symbol)
            summary["ownership_quarters_synced"] = len(snaps)
        except Exception as exc:
            summary["errors"].append(f"screener_ownership: {exc}")

        try:
            xbrl_res = self.fetch_and_store_nse_xbrl_holders(symbol)
            summary["xbrl_holders_synced"] = int(xbrl_res.get("holders_stored", 0))
        except Exception as exc:
            summary["errors"].append(f"nse_xbrl: {exc}")

        try:
            pit = self.fetch_nse_pit_transactions(symbol)
            summary["pit_records"] = len(pit)
        except Exception as exc:
            summary["errors"].append(f"nse_pit: {exc}")

        if include_nse_deals:
            try:
                deals_res = self.fetch_and_store_nse_large_deals(target_symbol=symbol)
                summary["nse_deals_stored"] = int(deals_res.get("stored", 0))
            except Exception as exc:
                summary["errors"].append(f"nse_large_deals: {exc}")

        return summary
