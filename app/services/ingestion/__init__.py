"""Data ingestion framework for IERL Research Database.

Provides ingesters that pull real financial data from external sources
and store it in the append-only, point-in-time ResearchDataStore.
"""

from .financial_ingester import FinancialIngester
from .daily_price_ingester import DailyPriceIngester
from .sansad_committee_harvester import (
    fetch_latest_committee_reports,
    extract_policy_bottleneck_signals,
    parse_dspace_search_payload,
)

__all__ = [
    "FinancialIngester",
    "DailyPriceIngester",
    "fetch_latest_committee_reports",
    "extract_policy_bottleneck_signals",
    "parse_dspace_search_payload",
]
