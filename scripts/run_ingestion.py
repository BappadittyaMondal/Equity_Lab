"""Run Ingestion Job — Tier 0 Data Pipeline Orchestration.

Usage:
    python scripts/run_ingestion.py
    python scripts/run_ingestion.py --scope universe --limit 100 --delay 0.5

Sequentially ingests target symbols (`watchlist` default or full 523-company `universe`):
1. Resolves watchlist (seeding if empty) or full `companies` table
2. Runs FinancialIngester for every symbol
3. Runs DailyPriceIngester for every symbol
4. Logs success/failure per symbol
"""

import argparse
import logging
import sys
import time
from pathlib import Path

# Ensure root directory is on sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.services.research_data import ResearchDataStore
from app.services.ingestion.financial_ingester import FinancialIngester
from app.services.ingestion.daily_price_ingester import DailyPriceIngester
from app.services.ingestion.ownership_ingester import OwnershipIngester
from app.services.ingestion.seed_watchlist import run_seed

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("run_ingestion")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Tier 0 Data Pipeline Ingestion Runner")
    parser.add_argument(
        "--scope",
        choices=("watchlist", "universe"),
        default="watchlist",
        help="Symbol scope to ingest: 'watchlist' (default) or full 'universe' (companies table).",
    )
    parser.add_argument("--limit", type=int, default=None, help="Optional cap on number of symbols processed.")
    parser.add_argument("--offset", type=int, default=0, help="Optional starting offset for batched universe runs.")
    parser.add_argument("--delay", type=float, default=0.0, help="Optional throttle delay in seconds between symbols.")
    parser.add_argument(
        "--include-smart-money",
        action="store_true",
        help="Also sync daily NSE bulk/block deals and per-symbol Screener/NSE XBRL smart-money holdings.",
    )
    return parser


def resolve_target_symbols(store: ResearchDataStore, scope: str = "watchlist", limit: int | None = None, offset: int = 0) -> list[str]:
    if scope == "universe":
        companies = store.list_companies() or []
        raw_syms = [
            (c.get("symbol") if isinstance(c, dict) else getattr(c, "symbol", ""))
            for c in companies
        ]
    else:
        watchlist = store.get_watchlist()
        if not watchlist:
            logger.info("Watchlist table empty — running seed_watchlist logic...")
            run_seed()
            watchlist = store.get_watchlist()
        raw_syms = [item["symbol"] for item in watchlist]

    seen: set[str] = set()
    symbols: list[str] = []
    for sym in raw_syms:
        clean = str(sym or "").replace(".NS", "").replace(".BO", "").strip().upper()
        if clean and clean not in seen and clean != "INDEX":
            seen.add(clean)
            symbols.append(clean)

    if offset > 0:
        symbols = symbols[offset:]
    if limit is not None and limit > 0:
        symbols = symbols[:limit]
    return symbols


def main(argv: list[str] | None = None) -> None:
    args = build_arg_parser().parse_args(argv)
    store = ResearchDataStore()
    symbols = resolve_target_symbols(store, scope=args.scope, limit=args.limit, offset=args.offset)
    logger.info("Starting %s ingestion job for %d symbols", args.scope, len(symbols))

    fin_ingester = FinancialIngester(store)
    price_ingester = DailyPriceIngester(store)
    ownership_ingester = OwnershipIngester(store) if args.include_smart_money else None

    if args.include_smart_money:
        try:
            from app.services.data_ingestion.smart_money_sync import SmartMoneySyncService
            sm_svc = SmartMoneySyncService(store)
            deals_summary = sm_svc.fetch_and_store_nse_large_deals()
            logger.info("NSE daily large deals synced: %s", deals_summary)
            surv_summary = sm_svc.fetch_and_store_nse_surveillance()
            logger.info("NSE surveillance/price-band status synced: %s", surv_summary)
        except Exception as e:
            logger.warning("NSE daily smart-money/surveillance sync skipped: %s", e)

    success_count = 0
    failure_count = 0
    per_symbol_results = {}

    for i, symbol in enumerate(symbols, 1):
        logger.info("[%d/%d] Ingesting data for symbol: %s", i, len(symbols), symbol)
        symbol_errors = []

        # Financial ingestion
        try:
            fin_res = fin_ingester.ingest_symbol(symbol)
            fin_count = fin_res.get("financials_ingested", 0)
            symbol_errors.extend(fin_res.get("errors", []))
        except Exception as e:
            fin_count = 0
            symbol_errors.append(f"FinancialIngester exception: {e}")

        # Daily price ingestion
        try:
            price_res = price_ingester.ingest_symbol(symbol, period="2y")
            price_count = price_res.get("snapshots_ingested", 0)
            symbol_errors.extend(price_res.get("errors", []))
        except Exception as e:
            price_count = 0
            symbol_errors.append(f"DailyPriceIngester exception: {e}")

        if ownership_ingester is not None:
            try:
                ownership_ingester.ingest_symbol(symbol)
            except Exception as e:
                logger.debug("OwnershipIngester non-fatal skip for %s: %s", symbol, e)

        if symbol_errors:
            failure_count += 1
            logger.warning("  [WARN] %s: Ingested %d financials, %d prices with errors: %s",
                           symbol, fin_count, price_count, symbol_errors)
        else:
            success_count += 1
            logger.info("  [OK] %s: Ingested %d financials, %d price snapshots",
                        symbol, fin_count, price_count)

        per_symbol_results[symbol] = {
            "financials_ingested": fin_count,
            "prices_ingested": price_count,
            "status": "SUCCESS" if not symbol_errors else "FAILED_WITH_ERRORS",
            "errors": symbol_errors,
        }
        if args.delay > 0 and i < len(symbols):
            time.sleep(args.delay)

    logger.info("=" * 60)
    logger.info("INGESTION JOB COMPLETE")
    logger.info("  Processed: %d symbols", len(symbols))
    logger.info("  Successes: %d", success_count)
    logger.info("  Failures:  %d", failure_count)
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
