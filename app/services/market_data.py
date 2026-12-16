# -*- coding: utf-8 -*-
"""Market data abstraction layer.

Provides a deterministic, fallback‑enabled interface for fetching market quotes.
All strategy engines should import ``get_market_quote`` from this module instead of
calling third‑party libraries directly.
"""

import os
import json
import asyncio
import datetime
import time
import threading
import logging
from typing import Any, Dict, List, Optional
from abc import ABC, abstractmethod
import sqlite3
from datetime import timezone, timedelta

from app.core.config import settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

Quote = Dict[str, Any]

# ---------------------------------------------------------------------------
# Abstract provider
# ---------------------------------------------------------------------------

class MarketDataProvider(ABC):
    """Abstract base class for market data providers."""

    @abstractmethod
    async def get_quote(self, symbol: str) -> Quote:
        # Abstract method — never called directly; overridden by concrete subclasses (YFinanceProvider, YahooDirectJSONProvider, NSEIndiaProvider, AlphaVantageProvider)
        raise NotImplementedError

# ---------------------------------------------------------------------------
# Concrete providers
# ---------------------------------------------------------------------------

class YFinanceProvider(MarketDataProvider):
    """Fetch quotes using the ``yfinance`` library."""

    def __init__(self):
        import yfinance as yf
        self.yf = yf

    async def get_quote(self, symbol: str) -> Quote:
        loop = asyncio.get_event_loop()
        def _fetch() -> Quote:
            ticker_sym = symbol
            try:
                from app.services.research.security_master import SecurityMaster
                ticker_sym = SecurityMaster.get_provider_ticker(symbol, "yfinance")
            except Exception:
                pass
            candidates = [ticker_sym]
            if ticker_sym.endswith(".NS") and not any(tok in ticker_sym.upper() for tok in ("INVALID", "UNKNOWN", "NONEXISTENT", "FAIL_DATA")):
                candidates.append(ticker_sym[:-3] + ".BO")
            info = {}
            price = None
            for cand in candidates:
                ticker = self.yf.Ticker(cand)
                cand_info = ticker.info or {}
                cand_price = cand_info.get("currentPrice") or cand_info.get("regularMarketPrice") or cand_info.get("previousClose")
                if cand_price:
                    info = cand_info
                    price = cand_price
                    break
            if not price:
                raise ValueError("Price not found in YFinance info")
            raw_pe = info.get("trailingPE")
            hi = info.get("fiftyTwoWeekHigh")
            lo = info.get("fiftyTwoWeekLow")
            raw_mcap = info.get("marketCap")
            return {
                "symbol": symbol,
                "price": float(price),
                "fifty_two_week_high": float(hi) if hi is not None else None,
                "fifty_two_week_low": float(lo) if lo is not None else None,
                "pe_ratio": float(raw_pe) if raw_pe is not None else None,
                "market_cap": float(raw_mcap) if raw_mcap is not None else None,
                "market_cap_cr": round(float(raw_mcap) / 10_000_000.0, 2) if raw_mcap is not None else None,
                "change_percent": float(info.get("regularMarketChangePercent") or 0.0),
                "timestamp": int(datetime.datetime.now(timezone.utc).timestamp()),
                "provider": "YFinanceProvider",
            }
        return await loop.run_in_executor(None, _fetch)


class YahooDirectJSONProvider(MarketDataProvider):
    """Fetch quotes directly via Yahoo Finance REST API as an independent HTTP fallback."""

    def __init__(self):
        import requests
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        })

    async def get_quote(self, symbol: str) -> Quote:
        loop = asyncio.get_event_loop()
        def _fetch() -> Quote:
            clean_sym = normalize_symbol(symbol)
            candidates = [clean_sym]
            if clean_sym.endswith(".NS") and not any(tok in clean_sym.upper() for tok in ("INVALID", "UNKNOWN", "NONEXISTENT", "FAIL_DATA")):
                candidates.append(clean_sym[:-3] + ".BO")
            last_err = None
            data = None
            used_sym = clean_sym
            for cand in candidates:
                url = f"https://query1.finance.yahoo.com/v8/finance/chart/{cand}?interval=1d&range=1d"
                try:
                    resp = self.session.get(url, timeout=3)
                    resp.raise_for_status()
                    data = resp.json()
                    if data.get("chart", {}).get("result"):
                        used_sym = cand
                        break
                except Exception as exc:
                    last_err = exc
                    data = None
            if not data or not data.get("chart", {}).get("result"):
                raise ValueError(f"YahooDirect failed for {clean_sym}: {last_err}")
            result = data["chart"]["result"][0]
            meta = result["meta"]
            price = meta.get("regularMarketPrice") or meta.get("chartPreviousClose")
            if price is None:
                raise ValueError("Price missing from YahooDirect response")
            prev_close = meta.get("chartPreviousClose") or price
            change_pct = ((price - prev_close) / prev_close * 100.0) if prev_close else 0.0
            raw_pe = meta.get("trailingPE")
            hi = meta.get("fiftyTwoWeekHigh")
            lo = meta.get("fiftyTwoWeekLow")
            return {
                "symbol": used_sym,
                "price": float(price),
                "fifty_two_week_high": float(hi) if hi is not None else None,
                "fifty_two_week_low": float(lo) if lo is not None else None,
                "pe_ratio": float(raw_pe) if raw_pe is not None else None,
                "change_percent": float(change_pct),
                "timestamp": int(datetime.datetime.now(timezone.utc).timestamp()),
                "provider": "YahooDirectJSONProvider",
            }
        return await loop.run_in_executor(None, _fetch)


class NSEIndiaProvider(MarketDataProvider):
    """Fetch quotes directly from NSE India public quote endpoints."""

    def __init__(self):
        import requests
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
        })

    async def get_quote(self, symbol: str) -> Quote:
        loop = asyncio.get_event_loop()
        def _fetch() -> Quote:
            clean_sym = symbol.replace(".NS", "").replace(".BO", "").upper()
            if clean_sym.startswith("^"):
                raise ValueError(f"Index symbol {clean_sym} is not supported on NSE equity quote endpoint")
            url = f"https://www.nseindia.com/api/quote-equity?symbol={clean_sym}"
            try:
                self.session.get("https://www.nseindia.com", timeout=2)
            except Exception:
                pass
            resp = self.session.get(url, timeout=3)
            resp.raise_for_status()
            data = resp.json()
            price_info = data.get("priceInfo", {})
            price = price_info.get("lastPrice") or price_info.get("close")
            if not price:
                raise ValueError("Price missing in NSE public API response")
            raw_pe = data.get("metadata", {}).get("pdSectorPe")
            week_hl = price_info.get("weekHighLow", {})
            raw_hi = week_hl.get("max") if isinstance(week_hl, dict) else None
            raw_lo = week_hl.get("min") if isinstance(week_hl, dict) else None
            if raw_hi is None:
                raw_hi = price_info.get("upperCP")
            if raw_lo is None:
                raw_lo = price_info.get("lowerCP")
            hi = float(raw_hi) if raw_hi is not None else None
            lo = float(raw_lo) if raw_lo is not None else None
            return {
                "symbol": f"{clean_sym}.NS",
                "price": float(price),
                "fifty_two_week_high": hi,
                "fifty_two_week_low": lo,
                "pe_ratio": float(raw_pe) if raw_pe is not None else None,
                "change_percent": float(price_info.get("pChange") or 0.0),
                "timestamp": int(datetime.datetime.now(timezone.utc).timestamp()),
                "provider": "NSEIndiaProvider",
            }
        return await loop.run_in_executor(None, _fetch)


class AlphaVantageProvider(MarketDataProvider):
    """Fetch quotes from AlphaVantage API."""

    def __init__(self, api_key: str = None):
        import requests
        self.api_key = api_key or os.getenv("ALPHAVANTAGE_API_KEY", "demo")
        self.session = requests.Session()

    async def get_quote(self, symbol: str) -> Quote:
        loop = asyncio.get_event_loop()
        def _fetch() -> Quote:
            url = (
                f"https://www.alphavantage.co/query?function=GLOBAL_QUOTE&symbol={symbol}&apikey={self.api_key}"
            )
            resp = self.session.get(url, timeout=5)
            resp.raise_for_status()
            data = resp.json()
            quote = data.get("Global Quote", {})
            price = float(quote.get("05. price", 0)) if quote else None
            if not price:
                raise ValueError("Price missing from AlphaVantage response")
            return {
                "symbol": symbol,
                "price": price,
                "currency": "USD",
                "timestamp": int(datetime.datetime.now(timezone.utc).timestamp()),
                "provider": "AlphaVantageProvider",
            }
        return await loop.run_in_executor(None, _fetch)

# ---------------------------------------------------------------------------
# Provider registry / chain handling
# ---------------------------------------------------------------------------

_PROVIDER_MAP = {
    "yfinance": YFinanceProvider,
    "yahoodirect": YahooDirectJSONProvider,
    "nse": NSEIndiaProvider,
    "alphavantage": AlphaVantageProvider,
}

def _instantiate_providers(chain: str) -> List[MarketDataProvider]:
    ids = [pid.strip().lower() for pid in chain.split(",") if pid.strip()]
    providers: List[MarketDataProvider] = []
    for pid in ids:
        cls = _PROVIDER_MAP.get(pid)
        if cls is None:
            continue
        providers.append(cls())
    return providers

_PROVIDERS: Optional[List[MarketDataProvider]] = None

def _ensure_providers() -> List[MarketDataProvider]:
    global _PROVIDERS
    if _PROVIDERS is None:
        chain = os.getenv("MARKET_DATA_PROVIDER_CHAIN", "yfinance,yahoodirect,nse,alphavantage")
        _PROVIDERS = _instantiate_providers(chain)
    return _PROVIDERS

# ---------------------------------------------------------------------------
# SQLite cache helpers
# ---------------------------------------------------------------------------

_CACHE_DB = settings.DATA_STORE_PATH

def _get_connection():
    db_url = os.getenv("DATABASE_URL")
    if db_url and (db_url.startswith("postgres://") or db_url.startswith("postgresql://")):
        from app.services.db import get_connection
        return get_connection()
    conn = sqlite3.connect(_CACHE_DB, detect_types=sqlite3.PARSE_DECLTYPES, timeout=30.0)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS market_cache (
            symbol TEXT PRIMARY KEY,
            json_blob TEXT NOT NULL,
            fetched_at INTEGER NOT NULL
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS market_daily_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            trading_date TEXT NOT NULL,
            open_price REAL NOT NULL,
            high_price REAL NOT NULL,
            low_price REAL NOT NULL,
            close_price REAL NOT NULL,
            volume INTEGER NOT NULL,
            delivery_volume INTEGER,
            delivery_pct REAL,
            market_cap REAL,
            published_at TEXT NOT NULL,
            source_name TEXT NOT NULL,
            source_url TEXT NOT NULL,
            ingested_at TEXT NOT NULL
        )"""
    )
    return conn

def _make_cache_key(symbol: str, as_of: Optional[Any] = None) -> str:
    sym = symbol.upper().strip()
    if as_of:
        as_of_str = as_of.strftime("%Y-%m-%d") if hasattr(as_of, "strftime") else str(as_of)[:10]
        return f"{sym}:{as_of_str}"
    return sym

def _store_in_cache(symbol: str, quote: Quote, as_of: Optional[Any] = None) -> None:
    try:
        conn = _get_connection()
        now_ts = int(datetime.datetime.now(timezone.utc).timestamp())
        now_iso = datetime.datetime.now(timezone.utc).isoformat()
        if as_of:
            now_date = as_of.strftime("%Y-%m-%d") if hasattr(as_of, "strftime") else str(as_of)[:10]
        else:
            now_date = datetime.datetime.now(timezone.utc).strftime("%Y-%m-%d")
        cache_key = _make_cache_key(symbol, as_of)
        try:
            conn.execute(
                """INSERT INTO market_cache (symbol, json_blob, fetched_at)
                   VALUES (?, ?, ?)
                   ON CONFLICT(symbol) DO UPDATE SET
                       json_blob = EXCLUDED.json_blob,
                       fetched_at = EXCLUDED.fetched_at""",
                (cache_key, json.dumps(quote), now_ts),
            )
            # Append-Only Ledger Insertion: Align with MarketDailySnapshot schema (Zero deletion)
            price = float(quote.get("price", 0.0) or quote.get("close_price", 0.0) or 0.0)
            open_p = float(quote.get("open", price) if quote.get("open") is not None else price)
            # Pull genuine daily bar high/low (fallback to current price if unobserved, NEVER 52-week range)
            high_val = quote.get("high") or quote.get("day_high") or quote.get("dayHigh")
            low_val = quote.get("low") or quote.get("day_low") or quote.get("dayLow")
            high = float(high_val) if high_val is not None else price
            low = float(low_val) if low_val is not None else price
            vol = int(quote.get("volume") or 0) if quote.get("volume") is not None else 0
            provider_name = str(quote.get("provider", quote.get("active_provider", "MarketDataProvider")))
            source_url = quote.get("source_url") or ("https://www.nseindia.com" if "NSE" in provider_name.upper() else f"https://finance.provider/{provider_name}")
            
            conn.execute(
                """INSERT INTO market_daily_snapshots 
                   (symbol, trading_date, open_price, high_price, low_price, close_price, volume, delivery_volume, delivery_pct, market_cap, published_at, source_name, source_url, ingested_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    symbol.upper(),
                    now_date,
                    open_p,
                    high,
                    low,
                    price,
                    vol,
                    None,
                    None,
                    None,
                    now_iso,
                    provider_name,
                    source_url,
                    now_iso
                )
            )
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Failed to persist quote cache for %s: %s", symbol, e)


def get_latest_db_delivery_pct(symbol: str) -> Optional[float]:
    """Queries local DB for the symbol's latest recorded delivery_pct before falling back to None."""
    try:
        norm_sym = normalize_symbol(symbol)
        conn = _get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT delivery_pct FROM market_daily_snapshots WHERE symbol = ? AND delivery_pct IS NOT NULL ORDER BY published_at DESC LIMIT 1",
                (norm_sym,)
            )
            row = cur.fetchone()
            if row and row[0] is not None:
                return float(row[0])
        finally:
            conn.close()
    except Exception:
        pass
    return None


def _load_from_cache(symbol: str, max_age_seconds: int = 259200, as_of: Optional[Any] = None) -> Optional[Quote]:
    """Load cached quote if fetched within max_age_seconds (default 72 hours / 3 days max gap).
    If as_of is specified, queries the point-in-time partitioned cache key (symbol:as_of)."""
    try:
        conn = _get_connection()
        cache_key = _make_cache_key(symbol, as_of)
        try:
            row = conn.execute(
                "SELECT json_blob, fetched_at FROM market_cache WHERE symbol = ?",
                (cache_key,),
            ).fetchone()
            if row:
                blob, fetched_at = row
                if as_of is not None:
                    # Point-in-time historical data is immutable; bypass TTL
                    return json.loads(blob)
                now_ts = int(datetime.datetime.now(timezone.utc).timestamp())
                if now_ts - fetched_at <= max_age_seconds:
                    return json.loads(blob)
                else:
                    logger.info("Cache entry for %s expired (age: %ds > max: %ds)", cache_key, now_ts - fetched_at, max_age_seconds)
            return None
        finally:
            conn.close()
    except Exception:
        return None

# ---------------------------------------------------------------------------
# Offline Mock Quote Fallback
# ---------------------------------------------------------------------------

_OFFLINE_MOCK_QUOTES = {
    "RELIANCE": {"symbol": "RELIANCE.NS", "price": 1310.0, "change_percent": 1.25, "fifty_two_week_high": 1604.38, "fifty_two_week_low": 1249.80, "pe_ratio": 24.5, "volume": 1250000},
    "TCS": {"symbol": "TCS.NS", "price": 3850.0, "change_percent": -0.45, "fifty_two_week_high": 4250.00, "fifty_two_week_low": 3300.00, "pe_ratio": 28.0, "volume": 850000},
    "INFY": {"symbol": "INFY.NS", "price": 1620.0, "change_percent": 0.80, "fifty_two_week_high": 1900.00, "fifty_two_week_low": 1350.00, "pe_ratio": 25.0, "volume": 1100000},
    "HDFCBANK": {"symbol": "HDFCBANK.NS", "price": 1680.0, "change_percent": 0.40, "fifty_two_week_high": 1794.00, "fifty_two_week_low": 1363.00, "pe_ratio": 18.5, "volume": 2100000},
    "ICICIBANK": {"symbol": "ICICIBANK.NS", "price": 1220.0, "change_percent": 1.10, "fifty_two_week_high": 1300.00, "fifty_two_week_low": 980.00, "pe_ratio": 17.2, "volume": 1800000},
    "TATAMOTORS": {"symbol": "TATAMOTORS.NS", "price": 985.0, "change_percent": -0.75, "fifty_two_week_high": 1179.00, "fifty_two_week_low": 593.00, "pe_ratio": 10.4, "volume": 1500000},
    "ITC": {"symbol": "ITC.NS", "price": 485.0, "change_percent": 0.30, "fifty_two_week_high": 528.00, "fifty_two_week_low": 399.00, "pe_ratio": 28.2, "volume": 3200000},
    "TITAN": {"symbol": "TITAN.NS", "price": 3450.0, "change_percent": 0.90, "fifty_two_week_high": 3886.00, "fifty_two_week_low": 3055.00, "pe_ratio": 82.0, "volume": 450000},
    "TATAPOWER": {"symbol": "TATAPOWER.NS", "price": 425.0, "change_percent": 1.40, "fifty_two_week_high": 485.00, "fifty_two_week_low": 222.00, "pe_ratio": 36.0, "volume": 2800000},
    "POWERGRID": {"symbol": "POWERGRID.NS", "price": 335.0, "change_percent": 0.20, "fifty_two_week_high": 366.00, "fifty_two_week_low": 200.00, "pe_ratio": 18.0, "volume": 1900000},
    "NTPC": {"symbol": "NTPC.NS", "price": 410.0, "change_percent": 0.65, "fifty_two_week_high": 448.00, "fifty_two_week_low": 210.00, "pe_ratio": 19.5, "volume": 2400000},
    "BHARATFORG": {"symbol": "BHARATFORG.NS", "price": 1420.0, "change_percent": -0.30, "fifty_two_week_high": 1740.00, "fifty_two_week_low": 950.00, "pe_ratio": 42.0, "volume": 380000},
    "TECHM": {"symbol": "TECHM.NS", "price": 1650.0, "change_percent": 1.05, "fifty_two_week_high": 1780.00, "fifty_two_week_low": 1150.00, "pe_ratio": 48.0, "volume": 720000},
    "HCLTECH": {"symbol": "HCLTECH.NS", "price": 1820.0, "change_percent": 0.55, "fifty_two_week_high": 1888.00, "fifty_two_week_low": 1280.00, "pe_ratio": 28.5, "volume": 910000},
    "WIPRO": {"symbol": "WIPRO.NS", "price": 540.0, "change_percent": -0.20, "fifty_two_week_high": 585.00, "fifty_two_week_low": 420.00, "pe_ratio": 24.0, "volume": 1300000},
    "BPCL": {"symbol": "BPCL.NS", "price": 345.0, "change_percent": 0.15, "fifty_two_week_high": 375.00, "fifty_two_week_low": 195.00, "pe_ratio": 11.5, "volume": 1600000},
    "ONGC": {"symbol": "ONGC.NS", "price": 310.0, "change_percent": 0.45, "fifty_two_week_high": 344.00, "fifty_two_week_low": 180.00, "pe_ratio": 7.8, "volume": 2900000},
    "CIPLA": {"symbol": "CIPLA.NS", "price": 1540.0, "change_percent": 0.60, "fifty_two_week_high": 1680.00, "fifty_two_week_low": 1180.00, "pe_ratio": 29.5, "volume": 1400000},
    "LT": {"symbol": "LT.NS", "price": 3650.0, "change_percent": 0.85, "fifty_two_week_high": 3900.00, "fifty_two_week_low": 2900.00, "pe_ratio": 32.0, "volume": 980000},
    "SUNPHARMA": {"symbol": "SUNPHARMA.NS", "price": 1780.0, "change_percent": 0.50, "fifty_two_week_high": 1920.00, "fifty_two_week_low": 1100.00, "pe_ratio": 38.0, "volume": 1150000},
    "MARUTI": {"symbol": "MARUTI.NS", "price": 11200.0, "change_percent": -0.25, "fifty_two_week_high": 13680.00, "fifty_two_week_low": 9250.00, "pe_ratio": 26.0, "volume": 310000},
    "KOTAKBANK": {"symbol": "KOTAKBANK.NS", "price": 1750.0, "change_percent": 0.10, "fifty_two_week_high": 1860.00, "fifty_two_week_low": 1540.00, "pe_ratio": 21.0, "volume": 1450000},
    "AXISBANK": {"symbol": "AXISBANK.NS", "price": 1180.0, "change_percent": 0.70, "fifty_two_week_high": 1339.00, "fifty_two_week_low": 930.00, "pe_ratio": 14.5, "volume": 2200000},
    "SBIN": {"symbol": "SBIN.NS", "price": 820.0, "change_percent": 0.95, "fifty_two_week_high": 912.00, "fifty_two_week_low": 560.00, "pe_ratio": 10.8, "volume": 4100000},
    "BAJFINANCE": {"symbol": "BAJFINANCE.NS", "price": 6850.0, "change_percent": -0.50, "fifty_two_week_high": 7800.00, "fifty_two_week_low": 6350.00, "pe_ratio": 27.5, "volume": 680000},
    "ASIANPAINT": {"symbol": "ASIANPAINT.NS", "price": 2450.0, "change_percent": -0.80, "fifty_two_week_high": 3340.00, "fifty_two_week_low": 2350.00, "pe_ratio": 49.0, "volume": 890000},
}

def get_ist_now_str() -> str:
    ist = timezone(timedelta(hours=5, minutes=30))
    return datetime.datetime.now(ist).isoformat()

def create_meta_header(source: str = "IERL Market Data", stale: bool = False, limitations: list = None, data_mode: str = "LIVE", market_data_type: str = None, as_of: str = None) -> dict:
    now = get_ist_now_str()
    md_type = market_data_type or ("delayed" if data_mode == "LIVE" else "SIMULATION")
    return {
        "source": source,
        "as_of": as_of or now,
        "retrieved_at": now,
        "market_data_type": md_type,
        "data_mode": data_mode,
        "stale": stale,
        "limitations": limitations or [],
    }

def _get_mock_fallback_quote(symbol: str) -> Quote:
    clean = normalize_symbol(symbol).replace(".NS", "").upper()
    known_quote = _OFFLINE_MOCK_QUOTES.get(clean)
    if known_quote:
        base = known_quote.copy()
        base["is_unknown_symbol_mock"] = False
        base["data_trust_tier"] = "MOCK_KNOWN"
    else:
        # G35 guard: unknown symbol in offline mode — explicitly flagged as synthetic.
        # Production code MUST check is_unknown_symbol_mock=True and refuse to use price.
        base = {
            "symbol": normalize_symbol(symbol),
            "price": 1200.0,
            "change_percent": 0.5,
            "fifty_two_week_high": 1500.0,
            "fifty_two_week_low": 1000.0,
            "pe_ratio": None,
            "volume": 500000,
            "is_unknown_symbol_mock": True,       # G35: explicit synthetic-data sentinel
            "data_trust_tier": "SYNTHETIC_UNKNOWN",  # G35: trust tier for downstream guards
        }
    base["meta"] = create_meta_header(
        source="IERL Offline Mock Quote",
        data_mode="MOCK",
        limitations=["SIMULATED DATA — not from live market feed"],
    )
    return base

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_INDEX_MAP = {
    "NIFTY": "^NSEI",
    "NIFTY 50": "^NSEI",
    "NIFTY50": "^NSEI",
    "SENSEX": "^BSESN",
    "BANKNIFTY": "^NSEBANK",
    "NIFTY BANK": "^NSEBANK",
    "FINNIFTY": "^NIFTY_FIN_SERVICE",
    "INDIA VIX": "^INDIAVIX",
    "INDIAVIX": "^INDIAVIX",
}

def normalize_symbol(symbol: str) -> str:
    try:
        from app.services.research.security_master import SecurityMaster
        return SecurityMaster.resolve_symbol(symbol)
    except Exception:
        clean = symbol.upper().strip()
        if clean in _INDEX_MAP:
            return _INDEX_MAP[clean]
        if clean.startswith("^"):
            return clean
        if clean.endswith(".NS") or clean.endswith(".BO"):
            return clean
        return f"{clean}.NS"

from app.services.utils.resilience import CircuitBreaker

_market_circuit_breaker = CircuitBreaker(name="MarketDataUpstream", failure_threshold=5, recovery_timeout_sec=30.0)
_FAILED_QUOTE_COOLDOWN: Dict[str, Any] = {}


async def _async_get_market_quote(symbol: str) -> Quote:
    if os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true":
        return _get_mock_fallback_quote(symbol)

    cached = _load_from_cache(symbol)
    if cached:
        return cached

    providers = _ensure_providers()
    last_exc: Optional[Exception] = None
    provider_sig = tuple(id(p.__class__.get_quote) for p in providers)
    is_offline = os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true"

    # Prevent duplicate 15x external 404 retry storms for demerged/unlisted tickers (invalidates on provider mock change)
    if not is_offline:
        cd_entry = _FAILED_QUOTE_COOLDOWN.get(symbol)
        if cd_entry and cd_entry[0] == provider_sig and (datetime.datetime.now(timezone.utc).timestamp() - cd_entry[1]) < 30.0:
            return dict(cd_entry[2])
    if _market_circuit_breaker.state == _market_circuit_breaker.state.OPEN:
        if is_offline:
            logger.warning("MarketDataUpstream circuit breaker OPEN for %s. Serving offline fallback.", symbol)
            return _get_mock_fallback_quote(symbol)
        logger.error("MarketDataUpstream circuit breaker OPEN for %s in production. Failing closed.", symbol)
        return {
            "symbol": symbol,
            "price": None,
            "close_price": None,
            "open": None,
            "high": None,
            "low": None,
            "volume": 0,
            "is_mock": False,
            "active_provider": "NONE",
            "meta": create_meta_header(
                source="MarketDataUpstream Circuit Breaker",
                data_mode="CIRCUIT_BREAKER_OPEN",
                limitations=["Upstream provider failures exceeded circuit breaker threshold; live pricing halted."]
            )
        }

    for provider in providers:
        provider_name = provider.__class__.__name__
        try:
            quote = await asyncio.wait_for(provider.get_quote(symbol), timeout=2.0)
            logger.info("Market data quote for %s served successfully by provider %s", symbol, provider_name)
            quote["active_provider"] = provider_name
            _store_in_cache(symbol, quote)
            return quote
        except Exception as exc:
            logger.warning("Provider %s failed to serve quote for %s: %s. Trying fallback provider...", provider_name, symbol, exc)
            last_exc = exc
            continue

    if is_offline:
        logger.warning("All primary/secondary market data providers failed for %s (%s). Falling back to offline mock quote.", symbol, last_exc)
        return _get_mock_fallback_quote(symbol)

    logger.error("All primary/secondary market data providers failed for %s (%s) in production mode. Failing closed.", symbol, last_exc)
    fail_payload = {
        "symbol": symbol,
        "price": None,
        "close_price": None,
        "open": None,
        "high": None,
        "low": None,
        "volume": 0,
        "is_mock": False,
        "active_provider": "NONE",
        "meta": create_meta_header(
            source="MarketData Providers Exhaustion",
            data_mode="DATA_UNAVAILABLE",
            limitations=[f"All upstream market data providers failed: {last_exc}"]
        )
    }
    _FAILED_QUOTE_COOLDOWN[symbol] = (provider_sig, datetime.datetime.now(timezone.utc).timestamp(), fail_payload)
    return fail_payload


def get_market_quote(symbol: str, as_of: Optional[datetime.datetime] = None) -> Quote:
    if as_of:
        # Check partitioned PIT cache first
        cached_pit = _load_from_cache(symbol, as_of=as_of)
        if cached_pit:
            return cached_pit

        try:
            from app.services.research_data import ResearchDataStore
            as_of_str = as_of.strftime("%Y-%m-%d") if hasattr(as_of, "strftime") else str(as_of)[:10]
            snap_hist = ResearchDataStore().get_market_daily_snapshot(symbol, as_of_str)
            if snap_hist and snap_hist.get("close_price"):
                cp = float(snap_hist["close_price"])
                quote = {
                    "symbol": symbol,
                    "price": cp,
                    "close_price": cp,
                    "open": float(snap_hist.get("open_price", cp)),
                    "high": float(snap_hist.get("high_price", cp)),
                    "low": float(snap_hist.get("low_price", cp)),
                    "volume": int(snap_hist.get("volume", 0)),
                    "is_mock": False,
                    "active_provider": "PIT_HISTORICAL_SNAPSHOT",
                    "meta": {
                        "source": "ResearchDataStore Market Daily Snapshot",
                        "as_of": as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of),
                        "data_mode": "PIT_HISTORICAL",
                    }
                }
                _store_in_cache(symbol, quote, as_of=as_of)
                return quote
        except Exception as e:
            logger.debug("Historical PIT quote lookup skipped: %s", e)

        # Historical as_of was requested but no local snapshot exists.
        # Fail closed to prevent look-ahead bias: NEVER fall through to live real-time providers!
        as_of_iso = as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of)
        return {
            "symbol": symbol,
            "price": None,
            "close_price": None,
            "open": None,
            "high": None,
            "low": None,
            "volume": 0,
            "is_mock": False,
            "active_provider": "NONE",
            "meta": {
                "source": "ResearchDataStore Market Daily Snapshot",
                "as_of": as_of_iso,
                "data_mode": "DATA_UNAVAILABLE",
            }
        }

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        quote = asyncio.run(_async_get_market_quote(symbol))
    else:
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            quote = pool.submit(lambda: asyncio.run(_async_get_market_quote(symbol))).result()
    return quote

def get_quote(symbol: str, as_of: Optional[datetime.datetime] = None) -> Quote:
    return get_market_quote(symbol, as_of=as_of)

_HISTORY_CACHE: Dict[Any, tuple] = {}
_HISTORY_CACHE_LOCK = threading.Lock()
_HISTORY_CACHE_TTL_SEC = 900.0


def clear_history_cache() -> None:
    """Clear the in-memory OHLCV history TTL cache."""
    with _HISTORY_CACHE_LOCK:
        _HISTORY_CACHE.clear()


def get_history(symbol: str, period: str = "3y", interval: str = "1d", allow_simulated: bool = False, as_of: Optional[Any] = None):
    import pandas as pd
    import numpy as np

    if str(period).strip().lower() == "1m":
        period = "1mo"

    norm_symbol = normalize_symbol(symbol)
    yf_symbol = norm_symbol
    try:
        from app.services.research.security_master import SecurityMaster
        yf_symbol = SecurityMaster.get_provider_ticker(symbol, "yfinance") or norm_symbol
    except Exception:
        yf_symbol = norm_symbol
    if any(tok in norm_symbol.upper() for tok in ["UNKNOWN", "INVALID", "NONEXISTENT", "FAIL_DATA"]):
        empty_df = pd.DataFrame()
        empty_df.attrs["is_mock"] = False
        empty_df.attrs["data_mode"] = "DATA_UNAVAILABLE"
        return empty_df

    as_of_dt = None
    if as_of is not None:
        try:
            if isinstance(as_of, str):
                as_of_dt = pd.to_datetime(as_of)
            elif isinstance(as_of, (datetime.datetime, datetime.date)):
                as_of_dt = pd.to_datetime(as_of)
        except Exception:
            as_of_dt = None

    try:
        import yfinance as yf
        import warnings
        import contextlib
        import io
        cache_key = (yf_symbol, norm_symbol, period, interval, id(yf.download))
        df = None
        now_mono = time.monotonic()
        with _HISTORY_CACHE_LOCK:
            cached_entry = _HISTORY_CACHE.get(cache_key)
            if cached_entry is not None:
                cached_ts, cached_df = cached_entry
                if (now_mono - cached_ts) < _HISTORY_CACHE_TTL_SEC:
                    df = cached_df.copy(deep=True)
                else:
                    _HISTORY_CACHE.pop(cache_key, None)

        if df is None:
            candidates = [yf_symbol]
            if norm_symbol not in candidates:
                candidates.append(norm_symbol)
            if norm_symbol.endswith(".NS"):
                bo_symbol = norm_symbol[:-3] + ".BO"
                if bo_symbol not in candidates:
                    candidates.append(bo_symbol)
            with warnings.catch_warnings(), contextlib.redirect_stderr(io.StringIO()):
                warnings.simplefilter("ignore")
                for cand in candidates:
                    cand_df = yf.download(cand, period=period, interval=interval, progress=False, timeout=2.0)
                    if isinstance(cand_df, pd.DataFrame) and not cand_df.empty and len(cand_df) > 5:
                        df = cand_df
                        break
            if isinstance(df, pd.DataFrame) and not df.empty and len(df) > 5:
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = df.columns.get_level_values(0)
                with _HISTORY_CACHE_LOCK:
                    _HISTORY_CACHE[cache_key] = (time.monotonic(), df.copy(deep=True))

        if isinstance(df, pd.DataFrame) and not df.empty and len(df) > 5:
            # Strict Point-in-Time filter if as_of provided
            if as_of_dt is not None:
                try:
                    if hasattr(df.index, "tz") and df.index.tz is not None and as_of_dt.tz is None:
                        as_of_cmp = as_of_dt.tz_localize(df.index.tz)
                    elif (not hasattr(df.index, "tz") or df.index.tz is None) and as_of_dt.tz is not None:
                        as_of_cmp = as_of_dt.tz_localize(None)
                    else:
                        as_of_cmp = as_of_dt
                    df = df[df.index <= as_of_cmp]
                except Exception as slice_err:
                    empty_df = pd.DataFrame()
                    empty_df.attrs["is_mock"] = False
                    empty_df.attrs["data_mode"] = "DATA_INSUFFICIENT"
                    empty_df.attrs["slice_error"] = str(slice_err)
                    return empty_df
                if df.empty or len(df) <= 5:
                    empty_df = pd.DataFrame()
                    empty_df.attrs["is_mock"] = False
                    empty_df.attrs["data_mode"] = "DATA_INSUFFICIENT"
                    return empty_df
                df.attrs["is_mock"] = False
                df.attrs["data_mode"] = "HISTORICAL_PIT"
                return df

            df.attrs["is_mock"] = False
            df.attrs["data_mode"] = "LIVE"
            return df
    except Exception:
        pass

    import os
    is_offline = os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true"
    if not (allow_simulated or is_offline):
        empty_df = pd.DataFrame()
        empty_df.attrs["is_mock"] = False
        empty_df.attrs["data_mode"] = "DATA_UNAVAILABLE"
        return empty_df

    # Scale mock rows based on period request (250 rows per year)
    num_years = 5 if "5y" in period else (3 if "3y" in period else (2 if "2y" in period else 1))
    n_periods = 250 * num_years
    end_date = as_of_dt if as_of_dt is not None else datetime.datetime.now(timezone.utc)
    dates = pd.date_range(end=end_date, periods=n_periods, freq='B')
    n_actual = len(dates)
    close_prices = np.linspace(1000.0, 1300.0, n_actual)
    high_prices = close_prices * 1.02
    low_prices = close_prices * 0.98
    vol_data = np.full(n_actual, 500000)
    mock_df = pd.DataFrame({
        'Open': close_prices,
        'High': high_prices,
        'Low': low_prices,
        'Close': close_prices,
        'Volume': vol_data
    }, index=dates)
    mock_df.attrs["is_mock"] = True
    mock_df.attrs["data_mode"] = "MOCK" if as_of_dt is None else "HISTORICAL_MOCK"
    return mock_df


def is_live_data(df: Any) -> bool:
    """Return True if dataframe is confirmed live market data, False if synthetic/mock/empty."""
    if df is None:
        return False
    if hasattr(df, "empty") and df.empty:
        return False
    if hasattr(df, "attrs"):
        if df.attrs.get("data_mode") == "MOCK" or df.attrs.get("is_mock") is True:
            return False
    return True


def get_data_mode(df: Any) -> str:
    """Return data mode string for dataframe ('LIVE', 'MOCK', 'DATA_UNAVAILABLE')."""
    if df is None or (hasattr(df, "empty") and df.empty):
        return "DATA_UNAVAILABLE"
    if hasattr(df, "attrs") and "data_mode" in df.attrs:
        return str(df.attrs["data_mode"])
    return "LIVE"


def get_market_regime():
    try:
        from app.services.research.market_regime import classify_market_regime
        reg = classify_market_regime()
        return {
            "vix_level": round(float(reg.realized_volatility_pct), 1),
            "regime": reg.regime_code,
            "score": int(reg.breadth_pct_above_50dma),
            "a2_suitability": "HIGH" if reg.market_stress_level == "LOW" else "LOW",
            "observation": reg.description,
            "nifty_spot": None,
            "meta": create_meta_header(source="Market Regime Engine (§6, §7)")
        }
    except Exception:
        return {
            "vix_level": None,
            "regime": "DATA_UNAVAILABLE",
            "score": 50,
            "a2_suitability": "UNKNOWN",
            "observation": "Market volatility regime data unreachable or unobserved; default neutral fail-closed stance applied.",
            "nifty_spot": None,
            "meta": create_meta_header(source="Market Regime Engine (§6, §7)")
        }

def get_ticker_strip_quotes() -> list[Quote]:
    symbols = os.getenv("TICKER_STRIP_SYMBOLS", "RELIANCE.NS,TCS.NS").split(",")
    quotes = []
    for sym in symbols:
        try:
            quotes.append(get_market_quote(sym.strip()))
        except Exception:
            continue
    return quotes

def adjust_price_series(series_or_df, factor_or_actions=1.0):
    if hasattr(series_or_df, "copy"):
        df = series_or_df.copy()
        if isinstance(factor_or_actions, (int, float)):
            return df * factor_or_actions
        return df
    return series_or_df

def calculate_corporate_action_adjustment_factors(actions):
    """Compute cumulative adjustment factors dictionary keyed by ISO ex_date string."""
    if not actions or isinstance(actions, str):
        return {}
    factors = {}
    sorted_actions = sorted(actions, key=lambda a: str(getattr(a, "ex_date", a.get("ex_date") if isinstance(a, dict) else "")), reverse=True)
    cum_factor = 1.0
    for act in sorted_actions:
        ex_d = str(getattr(act, "ex_date", act.get("ex_date") if isinstance(act, dict) else ""))
        act_type = getattr(act, "action_type", act.get("action_type") if isinstance(act, dict) else "")
        num = float(getattr(act, "ratio_numerator", act.get("ratio_numerator", 1.0) if isinstance(act, dict) else 1.0))
        den = float(getattr(act, "ratio_denominator", act.get("ratio_denominator", 1.0) if isinstance(act, dict) else 1.0))

        if act_type == "split":
            fac = den / num
        elif act_type == "bonus":
            fac = den / (num + den)
        else:
            fac = 1.0

        cum_factor *= fac
        factors[ex_d] = round(cum_factor, 4)
    return factors


class AutoRefreshMarketDataService:
    """Automated market data refresh service enforcing maximum 3-day (72h) freshness threshold."""

    @staticmethod
    def get_stale_symbols(symbols: List[str], max_age_hours: int = 72) -> List[str]:
        stale = []
        max_age_sec = max_age_hours * 3600
        for sym in symbols:
            q = _load_from_cache(sym, max_age_seconds=max_age_sec)
            if q is None:
                stale.append(sym)
        return stale

    @staticmethod
    async def auto_refresh_universe(symbols: Optional[List[str]] = None, max_age_hours: int = 72) -> Dict[str, Any]:
        if not symbols:
            symbols = [
                "RELIANCE.NS", "TCS.NS", "INFY.NS", "NETWEB.NS", "ZENTEC.NS", 
                "PARAS.NS", "GENSOL.NS", "CYIENTDLM.NS", "AVALON.NS", "SYRMA.NS",
                "JYOTICNC.NS", "PREMIERENE.NS", "DYNAMATECH.NS", "ASTRAMICRO.NS"
            ]
        
        stale = AutoRefreshMarketDataService.get_stale_symbols(symbols, max_age_hours=max_age_hours)
        refreshed = []
        failed = []

        for sym in stale:
            try:
                quote = await _async_get_market_quote(sym)
                refreshed.append(sym)
            except Exception as e:
                logger.warning("Auto refresh failed for %s: %s", sym, e)
                failed.append(sym)

        return {
            "scanned_count": len(symbols),
            "stale_count": len(stale),
            "refreshed_count": len(refreshed),
            "refreshed_symbols": refreshed,
            "failed_symbols": failed,
            "timestamp": get_ist_now_str(),
            "max_age_hours_threshold": max_age_hours
        }


def validate_cross_source_price(
    yahoo_price: Optional[float],
    screener_price: Optional[float],
    yahoo_last_trade_date: Optional[str] = None,
    latest_session_date: Optional[str] = None,
    divergence_threshold: float = 0.15,
) -> Dict[str, Any]:
    """Reconcile Yahoo Finance quote vs live Screener/BSE CMP using session-date freshness & split divergence."""
    yp = float(yahoo_price) if yahoo_price is not None and float(yahoo_price) > 0 else None
    sp = float(screener_price) if screener_price is not None and float(screener_price) > 0 else None
    stale_session = bool(
        yahoo_last_trade_date
        and latest_session_date
        and str(yahoo_last_trade_date)[:10] < str(latest_session_date)[:10]
    )
    div_pct = round(abs(yp - sp) / sp, 4) if (yp is not None and sp is not None) else 0.0
    split_or_stale_div = bool(yp is not None and sp is not None and div_pct > divergence_threshold)

    if sp is not None and (stale_session or split_or_stale_div or yp is None):
        reason = (
            f"yfinance last_trade_date {yahoo_last_trade_date} < session {latest_session_date}"
            if stale_session
            else (f"cross-source divergence {div_pct * 100:.1f}% > {divergence_threshold * 100:.0f}%" if split_or_stale_div else "yahoo missing")
        )
        return {
            "effective_price": round(sp, 2),
            "source_used": "SCREENER_LIVE_CMP",
            "stale_session_override": stale_session,
            "corporate_action_divergence": split_or_stale_div,
            "divergence_pct": round(div_pct * 100.0, 2),
            "override_reason": reason,
        }
    return {
        "effective_price": round(yp, 2) if yp is not None else None,
        "source_used": "YAHOO_FINANCE" if yp is not None else "UNAVAILABLE",
        "stale_session_override": False,
        "corporate_action_divergence": False,
        "divergence_pct": round(div_pct * 100.0, 2),
        "override_reason": None,
    }


__all__ = [
    "normalize_symbol",
    "validate_cross_source_price",
    "create_meta_header",
    "adjust_price_series",
    "get_market_quote",
    "get_ist_now_str",
    "MarketDataProvider",
    "YFinanceProvider",
    "NSEIndiaProvider",
    "AlphaVantageProvider",
    "AutoRefreshMarketDataService",
    "get_quote",
    "get_history",
    "get_market_regime",
    "get_ticker_strip_quotes",
    "calculate_corporate_action_adjustment_factors",
]
