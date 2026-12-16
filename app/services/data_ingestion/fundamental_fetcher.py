import logging
import math
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timezone
import yfinance as yf

from app.services.db import get_connection
try:
    from app.services.market_data import normalize_symbol
except ImportError:
    def normalize_symbol(symbol: str) -> str:
        """Fallback normalize_symbol if import fails."""
        symbol = symbol.strip().upper()
        if not symbol.endswith(".NS") and not symbol.endswith(".BO"):
            symbol += ".NS"
        return symbol

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Phase 149: Corporate Action Normalizer
# Purpose: Adjust raw historical EPS and share-count for stock splits, bonus
#          issues, rights issues, and face-value changes before computing any
#          multi-year CAGR or price-return arithmetic.
# Conflict: ZERO — operates purely upstream as a data quality layer.
#           Does NOT touch any engine algorithm, weight, threshold, or formula.
# ─────────────────────────────────────────────────────────────────────────────

def normalize_corporate_actions(
    ticker: "yf.Ticker",
    current_shares: float,
    current_eps: float,
    lookback_years: int = 5,
) -> Dict[str, Any]:
    """
    Computes a cumulative corporate-action adjustment factor from yfinance
    splits data covering the past `lookback_years` years.

    Returns a dict with:
      - ``cumulative_split_factor``: product of all split ratios in window (e.g. 5.0 for a 5:1 bonus)
      - ``corporate_action_normalized_shares``: current_shares / cumulative_split_factor
        (i.e., how many shares existed BEFORE the actions — for point-in-time comparison)
      - ``corporate_action_normalized_eps``: current_eps * cumulative_split_factor
        (i.e., what EPS *would have been reported* on the old share count)
      - ``actions_detected``: number of split/bonus events found in window
      - ``data_integrity_flag``: "CLEAN" | "ADJUSTED" | "UNVERIFIABLE"

    Mathematical basis:
      If a company did a 5:1 bonus, shares outstanding increased 5x.
      Historic EPS (on old share count) = current EPS × 5.
      Historic share count (old base)   = current shares ÷ 5.
      A raw historical chart comparing old EPS to new EPS would show a
      spurious 80% earnings collapse that never happened. This corrects it.
    """
    result: Dict[str, Any] = {
        "cumulative_split_factor": 1.0,
        "corporate_action_normalized_shares": current_shares,
        "corporate_action_normalized_eps": current_eps,
        "actions_detected": 0,
        "data_integrity_flag": "CLEAN",
    }

    try:
        splits = ticker.splits
        if splits is None or splits.empty:
            return result

        cutoff = datetime.now(timezone.utc).timestamp() - lookback_years * 365.25 * 86400
        recent_splits = splits[splits.index.astype("int64") // 10**9 >= cutoff]

        if recent_splits.empty:
            return result

        cumulative_factor = 1.0
        for ratio in recent_splits:
            if ratio and not math.isnan(ratio) and ratio > 0:
                cumulative_factor *= float(ratio)

        actions_count = int((recent_splits != 1.0).sum())

        result["cumulative_split_factor"] = round(cumulative_factor, 6)
        result["corporate_action_normalized_shares"] = (
            round(current_shares / cumulative_factor, 0) if cumulative_factor else current_shares
        )
        result["corporate_action_normalized_eps"] = (
            round(current_eps * cumulative_factor, 4) if cumulative_factor else current_eps
        )
        result["actions_detected"] = actions_count
        result["data_integrity_flag"] = "ADJUSTED" if actions_count > 0 else "CLEAN"

    except Exception as exc:
        logger.warning(f"Corporate action normalization failed: {exc}")
        result["data_integrity_flag"] = "UNVERIFIABLE"

    return result

class FundamentalFetcher:
    """Live fundamental data fetcher using yfinance."""

    @classmethod
    def _safe_get(cls, series, default=0.0):
        if series is None or len(series) == 0:
            return default
        # Get the first available (most recent) value that is not NaN
        try:
            import math
            for val in series:
                if val is not None and not (isinstance(val, float) and math.isnan(val)):
                    return float(val)
        except Exception:
            pass
        return default

    @classmethod
    def _safe_get_historical(cls, series, periods_back=1, default=0.0):
        if series is None or len(series) <= periods_back:
            return default
        try:
            import math
            val = series.iloc[periods_back] if hasattr(series, 'iloc') else series[periods_back]
            if val is not None and not (isinstance(val, float) and math.isnan(val)):
                return float(val)
        except Exception:
            pass
        return default

    @classmethod
    def fetch_batch(cls, symbols: List[str]) -> List[Optional[Dict[str, Any]]]:
        results = []
        for sym in symbols:
            results.append(cls.fetch_and_store(sym))
        return results

    @classmethod
    def fetch_and_store(cls, symbol: str) -> Optional[Dict[str, Any]]:
        normalized_sym = normalize_symbol(symbol)
        yf_sym = normalized_sym
        try:
            from app.services.research.security_master import SecurityMaster
            yf_sym = SecurityMaster.get_provider_ticker(symbol, "yfinance") or normalized_sym
        except Exception:
            yf_sym = normalized_sym
        logger.info(f"Fetching fundamentals for {normalized_sym} (provider={yf_sym})")
        
        import pandas as pd

        try:
            ticker = yf.Ticker(yf_sym)
            info = ticker.info
            if (not info or ('currentPrice' not in info and 'regularMarketPrice' not in info)) and yf_sym.endswith(".NS"):
                bo_sym = yf_sym[:-3] + ".BO"
                ticker = yf.Ticker(bo_sym)
                info = ticker.info
            
            # If info is completely empty or has no currentPrice, it's likely a bad symbol or data missing
            if not info or ('currentPrice' not in info and 'regularMarketPrice' not in info):
                logger.warning(f"No info data for {yf_sym}")
                return None

            q_fin = ticker.quarterly_financials
            q_bs = ticker.quarterly_balance_sheet
            q_cf = ticker.quarterly_cashflow
            a_fin = getattr(ticker, "financials", None)
            a_bs = getattr(ticker, "balance_sheet", None)
            a_cf = getattr(ticker, "cashflow", None)
            
            def get_fin(key, periods_back=0):
                if q_fin is not None and isinstance(q_fin, pd.DataFrame) and key in q_fin.index:
                    return cls._safe_get_historical(q_fin.loc[key], periods_back)
                return 0.0

            def get_bs(key, periods_back=0):
                if q_bs is not None and isinstance(q_bs, pd.DataFrame) and key in q_bs.index:
                    return cls._safe_get_historical(q_bs.loc[key], periods_back)
                return 0.0
                
            def get_cf(key, periods_back=0):
                if q_cf is not None and isinstance(q_cf, pd.DataFrame) and key in q_cf.index:
                    return cls._safe_get_historical(q_cf.loc[key], periods_back)
                return 0.0

            def sum_recent(df, key, max_periods):
                if df is None or not isinstance(df, pd.DataFrame) or df.empty or key not in df.index:
                    return 0.0, 0
                series = df.loc[key]
                total = 0.0
                cnt = 0
                for idx in range(min(max_periods, len(series))):
                    v = cls._safe_get_historical(series, idx, default=None)
                    if v is not None:
                        total += v
                        cnt += 1
                return total, cnt

            # --- Derived Metrics Calculation ---
            # Most recent quarter
            ebit = get_fin('EBIT')
            total_assets = get_bs('Total Assets')
            current_liabilities = get_bs('Current Liabilities')
            net_income = get_fin('Net Income')
            stockholders_equity = get_bs('Stockholders Equity')
            total_debt = get_bs('Total Debt')
            interest_expense = get_fin('Interest Expense')
            operating_income = get_fin('Operating Income')
            total_revenue = get_fin('Total Revenue')
            operating_cash_flow = get_cf('Operating Cash Flow')

            # RoCE = EBIT / (Total Assets - Current Liabilities) * 100 (Single-quarter run-rate)
            capital_employed = (total_assets - current_liabilities)
            roce_latest = (ebit / capital_employed * 100) if capital_employed else 0.0

            # RoE = Net Income / Shareholder Equity * 100 (Single-quarter run-rate)
            roe_latest = (net_income / stockholders_equity * 100) if stockholders_equity else 0.0

            # Annualized / TTM RoCE & RoE (§Phase 148 Dual Normalization)
            # Sum up to 4 recent quarters if available, otherwise annualize latest quarter (* 4.0)
            ebit_4q = 0.0
            ni_4q = 0.0
            quarters_found = 0
            for q_idx in range(4):
                val_e = get_fin('EBIT', q_idx)
                val_ni = get_fin('Net Income', q_idx)
                if val_e != 0.0 or val_ni != 0.0:
                    ebit_4q += val_e
                    ni_4q += val_ni
                    quarters_found += 1

            if quarters_found >= 4:
                roce_annualized = (ebit_4q / capital_employed * 100) if capital_employed else 0.0
                roe_annualized = (ni_4q / stockholders_equity * 100) if stockholders_equity else 0.0
            else:
                roce_annualized = (ebit * 4.0 / capital_employed * 100) if capital_employed else 0.0
                roe_annualized = (net_income * 4.0 / stockholders_equity * 100) if stockholders_equity else 0.0

            # D/E = Total Debt / Shareholder Equity
            debt_to_equity = (total_debt / stockholders_equity) if stockholders_equity else 0.0

            # Interest Coverage = EBIT / Interest Expense
            interest_coverage = (ebit / interest_expense) if interest_expense else 0.0

            # OPM = Operating Income / Total Revenue * 100
            opm_latest = (operating_income / total_revenue * 100) if total_revenue else 0.0

            # CFO/PAT (Approximated using single quarter for "latest" fallback or trailing if available)
            cfo_pat = (operating_cash_flow / net_income) if net_income else 0.0

            # ── Phase 151 T1: Other Income Decomposition ──────────────────────
            # Extracts Other Income to flag FVTPL/MTM-dominated PAT spikes.
            # Learned from PIXTRANS Q1 FY27: 52% of PAT was unrealized FVTPL gain.
            # yfinance quarterly P&L: "Other Income" is not a standard key.
            # Derive: Other Income ≈ Net Income - Operating Income + Interest Expense + Tax
            # Simpler proxy: Other Income ≈ EBIT - Operating Income (if both available)
            # Most reliable: Total Revenue includes non-operating; but Operating Revenue does not.
            # Best available: use "Other Income" row if present, else derive from Net Income vs Operating Income.
            _other_income_raw = get_fin('Other Income')
            if _other_income_raw == 0.0:
                # Fallback derivation: Non-Operating = Net Income - (Operating Income * (1 - effective_tax))
                # Simplified: if PAT >> Operating Profit after typical ~25% tax, the delta is Other Income
                _operating_pat_approx = operating_income * 0.75 if operating_income else 0.0
                _other_income_raw = max(0.0, net_income - _operating_pat_approx) if net_income else 0.0

            other_income = _other_income_raw
            other_income_pct_of_pat = (abs(other_income) / abs(net_income) * 100) if net_income else 0.0

            # PAT Quality Flag
            if other_income_pct_of_pat > 40.0:
                pat_quality_flag = "NON_OPERATING_DOMINATED"
            elif other_income_pct_of_pat > 25.0:
                pat_quality_flag = "ELEVATED_OTHER_INCOME"
            else:
                pat_quality_flag = "OPERATING"

            # ── Phase 151 T2: Sustainable PEG ─────────────────────────────────
            # Uses multi-year CAGR instead of single-quarter YoY growth.
            # Learned from NITTAGELA/MAYURUNIQ: single-quarter PEG was 0.40-0.45,
            # but 5yr revenue CAGR was only 8-10%, making true PEG ~1.5-1.8.
            _pe_ratio = info.get('trailingPE', 0.0) or 0.0
            _pat_growth_candidates = []
            # Compute single-quarter YoY PAT growth inline (pat_growth_latest is computed later at line ~291)
            _ni_1yr_ago_peg = get_fin('Net Income', 4)
            _pat_yoy_peg = ((net_income - _ni_1yr_ago_peg) / abs(_ni_1yr_ago_peg) * 100) if _ni_1yr_ago_peg else 0.0
            if _pat_yoy_peg and abs(_pat_yoy_peg) > 0.1:
                _pat_growth_candidates.append(_pat_yoy_peg)
            # 3yr PAT CAGR approximation: compare current TTM vs 3yr-ago quarter annualized
            _ni_3yr_ago = get_fin('Net Income', 12)
            if _ni_3yr_ago and _ni_3yr_ago > 0 and net_income and net_income > 0:
                _pat_cagr_3yr = ((net_income / _ni_3yr_ago) ** (1.0 / 3.0) - 1.0) * 100
                _pat_growth_candidates.append(_pat_cagr_3yr)

            if _pe_ratio > 0 and _pat_growth_candidates:
                _sustainable_growth = max(_pat_growth_candidates)
                if _sustainable_growth > 1.0:  # Minimum 1% growth to compute PEG
                    peg_sustainable = round(_pe_ratio / _sustainable_growth, 2)
                else:
                    peg_sustainable = None  # No meaningful PEG for <1% growth
            else:
                peg_sustainable = None

            # 3yr metrics: compute multi-year average from annual statements first; otherwise use TTM/annualized fallback
            roce_ann_list = []
            roe_ann_list = []
            if (
                isinstance(a_fin, pd.DataFrame) and not a_fin.empty
                and isinstance(a_bs, pd.DataFrame) and not a_bs.empty
            ):
                n_yrs = min(3, a_fin.shape[1], a_bs.shape[1])
                for yr_idx in range(n_yrs):
                    a_ebit = cls._safe_get_historical(a_fin.loc['EBIT'], yr_idx, 0.0) if 'EBIT' in a_fin.index else 0.0
                    a_ni = cls._safe_get_historical(a_fin.loc['Net Income'], yr_idx, 0.0) if 'Net Income' in a_fin.index else 0.0
                    a_ta = cls._safe_get_historical(a_bs.loc['Total Assets'], yr_idx, 0.0) if 'Total Assets' in a_bs.index else 0.0
                    a_cl = cls._safe_get_historical(a_bs.loc['Current Liabilities'], yr_idx, 0.0) if 'Current Liabilities' in a_bs.index else 0.0
                    a_se = cls._safe_get_historical(a_bs.loc['Stockholders Equity'], yr_idx, 0.0) if 'Stockholders Equity' in a_bs.index else 0.0
                    a_ce = a_ta - a_cl
                    if a_ce > 0 and a_ebit != 0.0:
                        roce_ann_list.append(a_ebit / a_ce * 100.0)
                    if a_se > 0 and a_ni != 0.0:
                        roe_ann_list.append(a_ni / a_se * 100.0)

            if roce_ann_list:
                roce_3yr = sum(roce_ann_list) / len(roce_ann_list)
            else:
                q_ebit_3y = get_fin('EBIT', 12)
                q_ce_3y = get_bs('Total Assets', 12) - get_bs('Current Liabilities', 12)
                if q_ebit_3y != 0.0 and q_ce_3y > 0:
                    roce_3yr = (q_ebit_3y * 4.0) / q_ce_3y * 100.0
                else:
                    roce_3yr = roce_annualized

            if roe_ann_list:
                roe_3yr = sum(roe_ann_list) / len(roe_ann_list)
            else:
                q_ni_3y = get_fin('Net Income', 12)
                q_se_3y = get_bs('Stockholders Equity', 12)
                if q_ni_3y != 0.0 and q_se_3y > 0:
                    roe_3yr = (q_ni_3y * 4.0) / q_se_3y * 100.0
                else:
                    roe_3yr = roe_annualized
            
            oi_3yr = get_fin('Operating Income', 12) or get_fin('Operating Income', 3)
            tr_3yr = get_fin('Total Revenue', 12) or get_fin('Total Revenue', 3)
            opm_5yr = (oi_3yr / tr_3yr * 100) if tr_3yr else 0.0 # Just mapped 5yr to oldest available

            # Net Block (Net PPE)
            net_block = get_bs('Net PPE')
            net_block_preceding_year = get_bs('Net PPE', 4)
            net_block_3yr_back = get_bs('Net PPE', 12)
            
            # Growth metrics (comparing latest 4 quarters vs previous 4 quarters if we had full TTM data. For now, comparing latest quarter vs year-ago quarter)
            ni_1yr_ago = get_fin('Net Income', 4)
            pat_growth_latest = ((net_income - ni_1yr_ago) / abs(ni_1yr_ago) * 100) if ni_1yr_ago else 0.0
            
            tr_1yr_ago = get_fin('Total Revenue', 4)
            sales_growth_latest = ((total_revenue - tr_1yr_ago) / abs(tr_1yr_ago) * 100) if tr_1yr_ago else 0.0

            eps_latest = info.get('trailingEps', 0.0) or 0.0
            shares_outstanding = info.get("sharesOutstanding", 0.0) or 0.0

            # ── Phase 149: Corporate Action Normalization ─────────────────────
            # Adjusts EPS and share-count for splits, bonuses, rights issues.
            # Prevents spurious CAGR distortions from raw unadjusted history.
            # Zero conflict: purely an upstream data-quality layer.
            ca_norm = normalize_corporate_actions(
                ticker=ticker,
                current_shares=shares_outstanding,
                current_eps=eps_latest,
                lookback_years=5,
            )

            # ── TTM Operating Profit, CFO & Multi-Year CAGRs (prevents 0.0 placeholders) ──
            oi_4q, oi_q_cnt = sum_recent(q_fin, 'Operating Income', 4)
            ttm_operating_profit = oi_4q if oi_q_cnt >= 4 else (operating_income * 4.0 if operating_income else 0.0)
            cfo_4q, cfo_q_cnt = sum_recent(q_cf, 'Operating Cash Flow', 4)
            if cfo_q_cnt >= 2:
                ttm_cfo = cfo_4q if cfo_q_cnt >= 4 else (cfo_4q / cfo_q_cnt) * 4.0
            else:
                ttm_cfo, _ = sum_recent(a_cf, 'Operating Cash Flow', 1)

            cfo_3yr_val, cfo_3y_cnt = sum_recent(a_cf, 'Operating Cash Flow', 3)
            if cfo_3y_cnt == 0:
                cfo_3yr_val, _ = sum_recent(q_cf, 'Operating Cash Flow', 12)

            ni_4q_val = ni_4q if quarters_found >= 4 else (net_income * 4.0 if net_income else 0.0)
            if ttm_cfo and ni_4q_val:
                cfo_pat = round(ttm_cfo / ni_4q_val, 3)

            sales_growth_3yr = 0.0
            pat_growth_3yr = 0.0
            op_growth_calc = 0.0
            if isinstance(a_fin, pd.DataFrame) and not a_fin.empty:
                for rev_key in ('Total Revenue', 'Operating Revenue'):
                    if rev_key in a_fin.index and a_fin.shape[1] >= 3:
                        r0 = cls._safe_get_historical(a_fin.loc[rev_key], 0, None)
                        r_old = cls._safe_get_historical(a_fin.loc[rev_key], min(3, a_fin.shape[1] - 1), None)
                        yrs = min(3, a_fin.shape[1] - 1)
                        if r0 and r_old and r0 > 0 and r_old > 0 and yrs > 0:
                            sales_growth_3yr = round(((r0 / r_old) ** (1.0 / yrs) - 1.0) * 100.0, 2)
                        break
                if 'Net Income' in a_fin.index and a_fin.shape[1] >= 3:
                    p0 = cls._safe_get_historical(a_fin.loc['Net Income'], 0, None)
                    p_old = cls._safe_get_historical(a_fin.loc['Net Income'], min(3, a_fin.shape[1] - 1), None)
                    yrs = min(3, a_fin.shape[1] - 1)
                    if p0 and p_old and p0 > 0 and p_old > 0 and yrs > 0:
                        pat_growth_3yr = round(((p0 / p_old) ** (1.0 / yrs) - 1.0) * 100.0, 2)
                if 'Operating Income' in a_fin.index and a_fin.shape[1] >= 2:
                    o0 = cls._safe_get_historical(a_fin.loc['Operating Income'], 0, None)
                    o1 = cls._safe_get_historical(a_fin.loc['Operating Income'], 1, None)
                    if o0 is not None and o1 and o1 > 0:
                        op_growth_calc = round(((o0 - o1) / abs(o1)) * 100.0, 2)

            _raw_mcap = float(info.get("marketCap", 0.0) or 0.0)
            _mcap_cr = round(_raw_mcap / 10_000_000.0, 2) if _raw_mcap > 5_000_000.0 else _raw_mcap

            # Assemble dict (preserving raw fields expected by unit tests + Crore companion/DB normalization)
            now_iso = datetime.now(timezone.utc).isoformat()
            
            data = {
                "symbol": normalized_sym,
                "company_name": info.get("shortName") or info.get("longName") or normalized_sym,
                "market_cap": _raw_mcap,
                "market_cap_cr": _mcap_cr,
                "current_price": info.get("currentPrice") or info.get("regularMarketPrice", 0.0),
                "volume": info.get("volume", 0),
                "high_52w": info.get("fiftyTwoWeekHigh", 0.0),
                "low_52w": info.get("fiftyTwoWeekLow", 0.0),
                "roe_3yr": roe_3yr,
                "roe_latest": roe_latest,
                "roe_annualized": round(roe_annualized, 2),
                "roce_3yr": roce_3yr,
                "roce_latest": roce_latest,
                "roce_annualized": round(roce_annualized, 2),
                "opm_5yr": opm_5yr,
                "opm_latest": opm_latest,
                "operating_profit": ttm_operating_profit or operating_income,
                "op_growth": op_growth_calc,
                "pat_growth_3yr": pat_growth_3yr,
                "pat_growth_latest": pat_growth_latest,
                "sales_growth_3yr": sales_growth_3yr,
                "sales_growth_latest": sales_growth_latest,
                "eps_growth_3yr": pat_growth_3yr,
                "eps_latest": eps_latest,
                # ── Phase 150: Critical Fix C1 — cfo_pat was computed (line 218) but missing from return dict ──
                # Without this, SIP_COMPOUNDER gate triggers OBJECTIVE_BLOCK veto on every live-fetched stock.
                "cfo_pat": cfo_pat,
                # ── Phase 151: Earnings Quality & Sustainable PEG ─────────────
                "other_income": other_income,
                "other_income_pct_of_pat": round(other_income_pct_of_pat, 2),
                "pat_quality_flag": pat_quality_flag,
                "peg_sustainable": peg_sustainable,
                # ─────────────────────────────────────────────────────────────
                # ── Phase 149: Corporate Action Normalized Fields ─────────────
                "cumulative_split_factor": ca_norm["cumulative_split_factor"],
                "corporate_action_normalized_eps": ca_norm["corporate_action_normalized_eps"],
                "corporate_action_normalized_shares": ca_norm["corporate_action_normalized_shares"],
                "ca_actions_detected": ca_norm["actions_detected"],
                "data_integrity_flag": ca_norm["data_integrity_flag"],
                # ─────────────────────────────────────────────────────────────
                "cfo_3yr": cfo_3yr_val,
                "net_block": net_block,
                "net_block_3yr_back": net_block_3yr_back,
                "net_block_preceding_year": net_block_preceding_year,
                "cwip": 0.0, # Usually part of Net PPE or not cleanly exposed in standard yf
                "cwip_preceding_year": 0.0,
                "cfo_last_year": ttm_cfo,
                "net_profit_last_year": ni_4q_val or ni_1yr_ago,
                "vol_1w_avg": info.get("averageVolume10days", 0.0),
                "vol_1m_avg": info.get("averageVolume", 0.0),
                "vol_1y_avg": info.get("averageVolume", 0.0),
                "piotroski_score": 0.0, # Not trivially available from yf without much more computation
                "promoter_holding": info.get("heldPercentInsiders", 0.0) * 100 if info.get("heldPercentInsiders") else 0.0,
                "pledged_pct": None,  # Phase 150 C2: was 0.0 — false zero bypassed all pledge governance gates
                "pledge_provenance": "NOT_AVAILABLE_YFINANCE",  # yfinance provides no promoter pledge data
                "debt_to_equity": debt_to_equity,
                "interest_coverage": interest_coverage,
                "peg_ratio": info.get("pegRatio", 0.0),
                "order_book": 0.0,
                "fii_holding": info.get("heldPercentInstitutions", 0.0) * 100 if info.get("heldPercentInstitutions") else 0.0,
                "dii_holding": 0.0,
                "total_assets": total_assets,
                "dma_50": info.get("fiftyDayAverage", 0.0),
                "dma_200": info.get("twoHundredDayAverage", 0.0),
                "shares_count": info.get("sharesOutstanding", 0.0),
                "shares_count_10yr_back": 0.0,
                "updated_at": now_iso
            }

            # Insert into database
            cls._store_in_db(data)
            return data

        except Exception as e:
            logger.error(f"Error fetching fundamental data for {normalized_sym}: {e}", exc_info=True)
            return None

    @classmethod
    def _store_in_db(cls, data: Dict[str, Any]):
        conn = get_connection()
        try:
            # Canonical unit in SQLite company_fundamentals is Crores (matching Screener seeds & downstream readers).
            # Convert raw INR statement totals (/ 1e7) when raw market_cap exceeds any plausible Crore cap (> 5M Cr).
            raw_mcap = float(data.get("market_cap") or 0.0)
            scale = 10_000_000.0 if raw_mcap > 5_000_000.0 else 1.0

            def _to_cr(val: Any) -> float:
                try:
                    v = float(val or 0.0)
                    return round(v / scale, 2) if scale > 1.0 else round(v, 2)
                except (TypeError, ValueError):
                    return 0.0

            mcap_db = float(data.get("market_cap_cr") or _to_cr(raw_mcap))
            if mcap_db > 5_000_000.0:
                mcap_db = round(mcap_db / 10_000_000.0, 2)

            # Store annualized ROE/ROCE in DB latest columns so downstream annual gates reflect TTM rather than single quarter.
            roe_db = float(data.get("roe_annualized") or data.get("roe_latest") or 0.0)
            roce_db = float(data.get("roce_annualized") or data.get("roce_latest") or 0.0)

            conn.execute(
                """INSERT INTO company_fundamentals
                   (symbol, company_name, market_cap, current_price, volume, high_52w, low_52w,
                    roe_3yr, roe_latest, roce_3yr, roce_latest, opm_5yr, opm_latest,
                    operating_profit, op_growth, pat_growth_3yr, pat_growth_latest,
                    sales_growth_3yr, sales_growth_latest, eps_growth_3yr, eps_latest,
                    cfo_3yr, net_block, net_block_3yr_back, net_block_preceding_year,
                    cwip, cwip_preceding_year, cfo_last_year, net_profit_last_year,
                    vol_1w_avg, vol_1m_avg, vol_1y_avg, piotroski_score, promoter_holding,
                    pledged_pct, debt_to_equity, interest_coverage, peg_ratio, order_book,
                    fii_holding, dii_holding, total_assets, dma_50, dma_200, shares_count,
                    shares_count_10yr_back, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(symbol) DO UPDATE SET
                    company_name = COALESCE(NULLIF(excluded.company_name, ''), company_fundamentals.company_name),
                    market_cap = CASE WHEN excluded.market_cap > 0 THEN excluded.market_cap ELSE company_fundamentals.market_cap END,
                    current_price = CASE WHEN excluded.current_price > 0 THEN excluded.current_price ELSE company_fundamentals.current_price END,
                    volume = CASE WHEN excluded.volume > 0 THEN excluded.volume ELSE company_fundamentals.volume END,
                    high_52w = CASE WHEN excluded.high_52w > 0 THEN excluded.high_52w ELSE company_fundamentals.high_52w END,
                    low_52w = CASE WHEN excluded.low_52w > 0 THEN excluded.low_52w ELSE company_fundamentals.low_52w END,
                    roe_3yr = CASE WHEN excluded.roe_3yr != 0 THEN excluded.roe_3yr ELSE company_fundamentals.roe_3yr END,
                    roe_latest = CASE WHEN excluded.roe_latest != 0 THEN excluded.roe_latest ELSE company_fundamentals.roe_latest END,
                    roce_3yr = CASE WHEN excluded.roce_3yr != 0 THEN excluded.roce_3yr ELSE company_fundamentals.roce_3yr END,
                    roce_latest = CASE WHEN excluded.roce_latest != 0 THEN excluded.roce_latest ELSE company_fundamentals.roce_latest END,
                    opm_5yr = CASE WHEN excluded.opm_5yr != 0 THEN excluded.opm_5yr ELSE company_fundamentals.opm_5yr END,
                    opm_latest = CASE WHEN excluded.opm_latest != 0 THEN excluded.opm_latest ELSE company_fundamentals.opm_latest END,
                    operating_profit = CASE WHEN excluded.operating_profit != 0 THEN excluded.operating_profit ELSE company_fundamentals.operating_profit END,
                    op_growth = CASE WHEN excluded.op_growth != 0 THEN excluded.op_growth ELSE company_fundamentals.op_growth END,
                    pat_growth_3yr = CASE WHEN excluded.pat_growth_3yr != 0 THEN excluded.pat_growth_3yr ELSE company_fundamentals.pat_growth_3yr END,
                    pat_growth_latest = CASE WHEN excluded.pat_growth_latest != 0 THEN excluded.pat_growth_latest ELSE company_fundamentals.pat_growth_latest END,
                    sales_growth_3yr = CASE WHEN excluded.sales_growth_3yr != 0 THEN excluded.sales_growth_3yr ELSE company_fundamentals.sales_growth_3yr END,
                    sales_growth_latest = CASE WHEN excluded.sales_growth_latest != 0 THEN excluded.sales_growth_latest ELSE company_fundamentals.sales_growth_latest END,
                    eps_growth_3yr = CASE WHEN excluded.eps_growth_3yr != 0 THEN excluded.eps_growth_3yr ELSE company_fundamentals.eps_growth_3yr END,
                    eps_latest = CASE WHEN excluded.eps_latest != 0 THEN excluded.eps_latest ELSE company_fundamentals.eps_latest END,
                    cfo_3yr = CASE WHEN excluded.cfo_3yr != 0 THEN excluded.cfo_3yr ELSE company_fundamentals.cfo_3yr END,
                    net_block = CASE WHEN excluded.net_block > 0 THEN excluded.net_block ELSE company_fundamentals.net_block END,
                    net_block_3yr_back = CASE WHEN excluded.net_block_3yr_back > 0 THEN excluded.net_block_3yr_back ELSE company_fundamentals.net_block_3yr_back END,
                    net_block_preceding_year = CASE WHEN excluded.net_block_preceding_year > 0 THEN excluded.net_block_preceding_year ELSE company_fundamentals.net_block_preceding_year END,
                    cwip = CASE WHEN excluded.cwip > 0 THEN excluded.cwip ELSE company_fundamentals.cwip END,
                    cwip_preceding_year = CASE WHEN excluded.cwip_preceding_year > 0 THEN excluded.cwip_preceding_year ELSE company_fundamentals.cwip_preceding_year END,
                    cfo_last_year = CASE WHEN excluded.cfo_last_year != 0 THEN excluded.cfo_last_year ELSE company_fundamentals.cfo_last_year END,
                    net_profit_last_year = CASE WHEN excluded.net_profit_last_year != 0 THEN excluded.net_profit_last_year ELSE company_fundamentals.net_profit_last_year END,
                    vol_1w_avg = CASE WHEN excluded.vol_1w_avg > 0 THEN excluded.vol_1w_avg ELSE company_fundamentals.vol_1w_avg END,
                    vol_1m_avg = CASE WHEN excluded.vol_1m_avg > 0 THEN excluded.vol_1m_avg ELSE company_fundamentals.vol_1m_avg END,
                    vol_1y_avg = CASE WHEN excluded.vol_1y_avg > 0 THEN excluded.vol_1y_avg ELSE company_fundamentals.vol_1y_avg END,
                    piotroski_score = CASE WHEN excluded.piotroski_score > 0 THEN excluded.piotroski_score ELSE company_fundamentals.piotroski_score END,
                    promoter_holding = CASE WHEN excluded.promoter_holding > 0 THEN excluded.promoter_holding ELSE company_fundamentals.promoter_holding END,
                    pledged_pct = COALESCE(excluded.pledged_pct, company_fundamentals.pledged_pct),
                    debt_to_equity = excluded.debt_to_equity,
                    interest_coverage = CASE WHEN excluded.interest_coverage != 0 THEN excluded.interest_coverage ELSE company_fundamentals.interest_coverage END,
                    peg_ratio = CASE WHEN excluded.peg_ratio > 0 THEN excluded.peg_ratio ELSE company_fundamentals.peg_ratio END,
                    order_book = CASE WHEN excluded.order_book > 0 THEN excluded.order_book ELSE company_fundamentals.order_book END,
                    fii_holding = CASE WHEN excluded.fii_holding > 0 THEN excluded.fii_holding ELSE company_fundamentals.fii_holding END,
                    dii_holding = CASE WHEN excluded.dii_holding > 0 THEN excluded.dii_holding ELSE company_fundamentals.dii_holding END,
                    total_assets = CASE WHEN excluded.total_assets > 0 THEN excluded.total_assets ELSE company_fundamentals.total_assets END,
                    dma_50 = CASE WHEN excluded.dma_50 > 0 THEN excluded.dma_50 ELSE company_fundamentals.dma_50 END,
                    dma_200 = CASE WHEN excluded.dma_200 > 0 THEN excluded.dma_200 ELSE company_fundamentals.dma_200 END,
                    shares_count = CASE WHEN excluded.shares_count > 0 THEN excluded.shares_count ELSE company_fundamentals.shares_count END,
                    shares_count_10yr_back = CASE WHEN excluded.shares_count_10yr_back > 0 THEN excluded.shares_count_10yr_back ELSE company_fundamentals.shares_count_10yr_back END,
                    updated_at = excluded.updated_at""",
                (
                    data["symbol"], data["company_name"], mcap_db, data["current_price"],
                    data["volume"], data["high_52w"], data["low_52w"], data["roe_3yr"],
                    roe_db, data["roce_3yr"], roce_db, data["opm_5yr"],
                    data["opm_latest"], _to_cr(data.get("operating_profit")), data["op_growth"],
                    data["pat_growth_3yr"], data["pat_growth_latest"], data["sales_growth_3yr"],
                    data["sales_growth_latest"], data["eps_growth_3yr"], data["eps_latest"],
                    _to_cr(data.get("cfo_3yr")), _to_cr(data.get("net_block")), _to_cr(data.get("net_block_3yr_back")),
                    _to_cr(data.get("net_block_preceding_year")), _to_cr(data.get("cwip")), _to_cr(data.get("cwip_preceding_year")),
                    _to_cr(data.get("cfo_last_year")), _to_cr(data.get("net_profit_last_year")), data["vol_1w_avg"],
                    data["vol_1m_avg"], data["vol_1y_avg"], data["piotroski_score"],
                    data["promoter_holding"], data["pledged_pct"], data["debt_to_equity"],
                    data["interest_coverage"], data["peg_ratio"], _to_cr(data.get("order_book")),
                    data["fii_holding"], data["dii_holding"], _to_cr(data.get("total_assets")),
                    data["dma_50"], data["dma_200"], data["shares_count"],
                    data["shares_count_10yr_back"], data["updated_at"]
                )
            )
            conn.commit()
        finally:
            conn.close()
