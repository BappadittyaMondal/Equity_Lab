"""Ownership Data Ingester — Fetches shareholding pattern and promoter pledge data.

Follows the same pattern as FinancialIngester and DailyPriceIngester.
Ingests quarterly ownership snapshots into ResearchDataStore via add_ownership_snapshot().
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app.services.research_data import ResearchDataStore
from app.services.market_data import normalize_symbol

logger = logging.getLogger(__name__)

_SOURCE_NAME = "bse_nse_filings"
_SOURCE_CONFIDENCE = 0.90


class OwnershipIngester:
    """Ingests quarterly shareholding patterns and promoter pledge data into ResearchDataStore."""

    def __init__(self, store: Optional[ResearchDataStore] = None):
        self.store = store or ResearchDataStore()

    def fetch_ownership_data(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Fetch official Screener + NSE XBRL shareholding pattern for a symbol."""
        try:
            from app.services.data_ingestion.smart_money_sync import SmartMoneySyncService
            svc = SmartMoneySyncService(store=self.store)
            snaps = svc.fetch_and_store_screener_ownership(symbol, max_quarters=4)
            if snaps:
                return snaps[-1]
        except Exception as exc:
            logger.debug("SmartMoneySyncService Screener ownership fallback for %s: %s", symbol, exc)
        return None

    def ingest_symbol(self, symbol: str) -> Dict[str, Any]:
        """Ingest ownership snapshots & >1% smart-money holders cleanly without duplicate inserts."""
        norm = normalize_symbol(symbol)
        ticker_str_clean = norm.replace(".NS", "").replace(".BO", "")

        result: Dict[str, Any] = {
            "symbol": ticker_str_clean,
            "snapshots_ingested": 0,
            "holders_ingested": 0,
            "errors": [],
        }

        try:
            from app.services.data_ingestion.smart_money_sync import SmartMoneySyncService
            svc = SmartMoneySyncService(store=self.store)
            sync_res = svc.sync_symbol(norm, include_nse_deals=False)
            result["snapshots_ingested"] = int(sync_res.get("ownership_quarters_synced", 0))
            result["holders_ingested"] = int(sync_res.get("xbrl_holders_synced", 0))
            if sync_res.get("errors"):
                result["errors"].extend(sync_res["errors"])
        except Exception as exc:
            logger.debug("OwnershipIngester smart-money sync failed for %s: %s", ticker_str_clean, exc)

        if result["snapshots_ingested"] == 0:
            raw_data = self.fetch_ownership_data(ticker_str_clean)
            if raw_data is None:
                if not result["errors"]:
                    result["errors"].append(
                        f"No ownership data available for {ticker_str_clean}"
                    )
                return result
            try:
                snapshot_payload = {
                    "symbol": norm,
                    "period_end": raw_data.get("period_end", datetime.now(timezone.utc).strftime("%Y-%m-%d")),
                    "promoter_pct": float(raw_data.get("promoter_pct", 0.0)),
                    "fii_pct": raw_data.get("fii_pct"),
                    "dii_pct": raw_data.get("dii_pct"),
                    "mutual_fund_pct": raw_data.get("mutual_fund_pct"),
                    "insurance_pct": raw_data.get("insurance_pct"),
                    "public_pct": raw_data.get("public_pct"),
                    "aif_pct": raw_data.get("aif_pct"),
                    "promoter_pledge_pct": raw_data.get("promoter_pledge_pct"),
                    "published_at": raw_data.get("published_at", datetime.now(timezone.utc).isoformat()),
                    "source_name": raw_data.get("source_name", _SOURCE_NAME),
                    "source_url": raw_data.get("source_url", f"https://www.nseindia.com/get-quotes/equity?symbol={ticker_str_clean}"),
                    "confidence": float(raw_data.get("confidence", _SOURCE_CONFIDENCE)),
                }
                self.store.upsert_ownership_snapshot(snapshot_payload)
                result["snapshots_ingested"] = 1
            except Exception as e:
                logger.error("Failed to store ownership snapshot for %s: %s", ticker_str_clean, e)
                result["errors"].append(f"Storage error for {ticker_str_clean}: {e}")

        return result
