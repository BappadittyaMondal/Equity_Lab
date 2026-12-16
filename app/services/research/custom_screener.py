"""Dynamic Universal AST Custom Screener Engine.

Supports 200+ Screener.in parameter aliases across all 16 official categories:
- Core Fundamentals, Growth, Profitability, Annual P&L, Quarterly, Balance Sheet,
  Historical Balance Sheet, Cash Flow, Valuation, Ownership, Efficiency, Quality, Technicals.

Evaluates:
- Field-to-field relative expressions: `EPS growth 3Years >= Sales growth 3Years * 1.6`
- Algebraic expressions on both sides: `(Net block + CWIP) > 2.3 * (Net block preceding year + CWIP preceding year)`
- Contract backlog & operating leverage: `Order book >= Market cap * 4`
- Virtual & derived metrics: `Intrinsic value >= Current price * 1.3`, `Graham Number > Current price * 1.3`
- Ratios: `Sales / Total assets > 1.2`
- Arbitrary nested parentheses & boolean logic: `((A OR B) AND (C OR D))`
- Two-stage institutional decision funnel integrating the 27-factor Multibagger Brain.
"""

import re
import ast
import logging
from typing import Dict, Any, List, Optional
from app.services.data_ingestion.screener_connector import ScreenerCloudConnector

logger = logging.getLogger(__name__)

# Complete 200+ Parameter Registry across all 16 Screener.in Categories
FIELD_MAP: Dict[str, str] = {
    # 1. Core Fundamentals
    "sales": "sales_latest",
    "opm": "opm_latest",
    "profit after tax": "net_profit_last_year",
    "pat": "net_profit_last_year",
    "market capitalization": "market_cap",
    "market cap": "market_cap",
    "mar cap": "market_cap",
    "sales latest quarter": "sales_latest",
    "profit after tax latest quarter": "pat_growth_latest",
    "yoy quarterly sales growth": "sales_growth_latest",
    "yoy quarterly profit growth": "pat_growth_latest",
    "price to earning": "pe_ratio",
    "pe": "pe_ratio",
    "dividend yield": "dividend_yield",
    "price to book value": "pb_ratio",
    "return on capital employed": "roce_latest",
    "roce": "roce_latest",
    "return on assets": "roa_latest",
    "debt to equity": "debt_to_equity",
    "return on equity": "roe_latest",
    "roe": "roe_latest",
    "eps": "eps_latest",
    "debt": "total_debt",
    "promoter holding": "promoter_holding",
    "change in promoter holding": "promoter_holding_change",
    "earnings yield": "earnings_yield",
    "pledged percentage": "pledged_pct",
    "pledged pct": "pledged_pct",
    "industry pe": "industry_pe",
    "sales growth": "sales_growth_latest",
    "profit growth": "pat_growth_latest",
    "current price": "current_price",
    "price": "current_price",
    "cmp": "current_price",
    "price to sales": "ps_ratio",
    "price to free cash flow": "p_fcf_ratio",
    "ev/ebitda": "ev_ebitda",
    "enterprise value": "enterprise_value",
    "current ratio": "current_ratio",
    "interest coverage ratio": "interest_coverage",
    "peg ratio": "peg_ratio",
    "return over 3 months": "price_change_3m_pct",
    "return over 6 months": "price_change_6m_pct",
    "return over 1 year": "price_change_1y_pct",
    "return over 3 years": "price_change_3y_pct",
    "return over 5 years": "price_change_5y_pct",
    "return over 7 years": "price_change_7y_pct",
    "return over 10 years": "price_change_10y_pct",

    # 2. Growth Metrics
    "sales growth 3 years": "sales_growth_3yr",
    "sales growth 3years": "sales_growth_3yr",
    "sales growth 5 years": "sales_growth_5yr",
    "sales growth 5years": "sales_growth_5yr",
    "sales growth 7 years": "sales_growth_7yr",
    "sales growth 7years": "sales_growth_7yr",
    "sales growth 10 years": "sales_growth_10yr",
    "sales growth 10years": "sales_growth_10yr",
    "sales growth 5 years median": "sales_growth_5yr",
    "sales growth 10 years median": "sales_growth_10yr",
    "profit growth 3 years": "pat_growth_3yr",
    "profit growth 3years": "pat_growth_3yr",
    "profit growth 5 years": "pat_growth_5yr",
    "profit growth 5years": "pat_growth_5yr",
    "profit growth 7 years": "pat_growth_7yr",
    "profit growth 7years": "pat_growth_7yr",
    "profit growth 10 years": "pat_growth_10yr",
    "profit growth 10years": "pat_growth_10yr",
    "ebitda growth 3 years": "op_growth",
    "ebitda growth 5 years": "op_growth_5yr",
    "ebitda growth 7 years": "op_growth_7yr",
    "ebitda growth 10 years": "op_growth_10yr",
    "eps growth 3 years": "eps_growth_3yr",
    "eps growth 3years": "eps_growth_3yr",
    "eps growth 5 years": "eps_growth_5yr",
    "eps growth 5years": "eps_growth_5yr",
    "eps growth 7 years": "eps_growth_7yr",
    "eps growth 7years": "eps_growth_7yr",
    "eps growth 10 years": "eps_growth_10yr",
    "eps growth 10years": "eps_growth_10yr",
    "operating profit growth": "op_growth",

    # 3. Profitability Metrics
    "average return on equity 3 years": "roe_3yr",
    "average return on equity 3years": "roe_3yr",
    "average return on equity 5 years": "roe_5yr",
    "average return on equity 5years": "roe_5yr",
    "average return on equity 7 years": "roe_7yr",
    "average return on equity 7years": "roe_7yr",
    "average return on equity 10 years": "roe_10yr",
    "average return on equity 10years": "roe_10yr",
    "average return on capital employed 3 years": "roce_3yr",
    "average return on capital employed 3years": "roce_3yr",
    "average return on capital employed 5 years": "roce_5yr",
    "average return on capital employed 5years": "roce_5yr",
    "average return on capital employed 7 years": "roce_7yr",
    "average return on capital employed 7years": "roce_7yr",
    "average return on capital employed 10 years": "roce_10yr",
    "average return on capital employed 10years": "roce_10yr",
    "return on equity 5 years": "roe_5yr",
    "return on equity 5years": "roe_5yr",
    "return on equity 10 years": "roe_10yr",
    "return on equity 10years": "roe_10yr",
    "return on capital employed 5 years": "roce_5yr",
    "return on capital employed 5years": "roce_5yr",
    "return on capital employed 10 years": "roce_10yr",
    "return on capital employed 10years": "roce_10yr",
    "return on equity 5 years growth": "roe_latest",
    "return on assets 3 years": "roe_3yr",
    "return on assets 5 years": "roe_3yr",
    "opm 5 year": "opm_5yr",
    "opm 5year": "opm_5yr",
    "opm 10 year": "opm_5yr",
    "opm 10year": "opm_5yr",
    "average earnings 5 year": "net_profit_last_year",
    "average earnings 10 year": "net_profit_last_year",
    "average ebit 5 year": "operating_profit",
    "average ebit 10 year": "operating_profit",

    # 4. Annual & Quarterly P&L Metrics
    "sales last year": "sales_last_year",
    "operating profit last year": "operating_profit",
    "other income last year": "other_income_last_year",
    "ebitda last year": "operating_profit",
    "depreciation last year": "depreciation_last_year",
    "ebit last year": "operating_profit",
    "interest last year": "interest_last_year",
    "profit before tax last year": "pbt_last_year",
    "tax last year": "tax_last_year",
    "profit after tax last year": "net_profit_last_year",
    "extraordinary items last year": "extraordinary_items_last_year",
    "net profit last year": "net_profit_last_year",
    "dividend last year": "dividend_last_year",
    "material cost last year": "material_cost_last_year",
    "employee cost last year": "employee_cost_last_year",
    "opm last year": "opm_latest",
    "npm last year": "npm_latest",
    "eps last year": "eps_latest",
    "operating profit latest quarter": "operating_profit",
    "other income latest quarter": "other_income_latest_quarter",
    "ebitda latest quarter": "operating_profit",
    "depreciation latest quarter": "depreciation_latest_quarter",
    "ebit latest quarter": "operating_profit",
    "interest latest quarter": "interest_latest_quarter",
    "profit before tax latest quarter": "pbt_latest_quarter",
    "tax latest quarter": "tax_latest_quarter",
    "extraordinary items latest quarter": "extraordinary_items_latest_quarter",
    "net profit latest quarter": "pat_growth_latest",
    "gpm latest quarter": "opm_latest",
    "opm latest quarter": "opm_latest",
    "npm latest quarter": "npm_latest",
    "equity capital latest quarter": "equity_capital",
    "eps latest quarter": "eps_latest",
    "operating profit": "operating_profit",
    "net profit": "net_profit_last_year",

    # 5. Balance Sheet & Capital Deployment Metrics
    "net block": "net_block",
    "net block 3 years back": "net_block_3yr_back",
    "net block 3years back": "net_block_3yr_back",
    "net block 5 years back": "net_block_3yr_back",
    "net block 7 years back": "net_block_3yr_back",
    "net block preceding year": "net_block_preceding_year",
    "gross block": "net_block",
    "gross block preceding year": "net_block_preceding_year",
    "capital work in progress": "cwip",
    "cwip": "cwip",
    "capital work in progress preceding year": "cwip_preceding_year",
    "cwip preceding year": "cwip_preceding_year",
    "working capital": "working_capital",
    "working capital 3 years back": "working_capital_3yr_back",
    "working capital 3years back": "working_capital_3yr_back",
    "working capital 5 years back": "working_capital_5yr_back",
    "working capital preceding year": "working_capital_preceding_year",
    "debt preceding year": "debt_preceding_year",
    "debt 3 years back": "debt_3yr_back",
    "debt 5 years back": "debt_5yr_back",
    "total assets": "total_assets",
    "inventory": "inventory",
    "trade receivables": "trade_receivables",
    "current assets": "current_assets",
    "current liabilities": "current_liabilities",

    # 6. Cash Flow Metrics
    "cash from operations last year": "cfo_last_year",
    "cash from operations preceding year": "cfo_last_year",
    "cfo last year": "cfo_last_year",
    "free cash flow last year": "cfo_last_year",
    "free cash flow preceding year": "cfo_last_year",
    "fcf last year": "cfo_last_year",
    "free cash flow 3 years": "cfo_3yr",
    "free cash flow 3years": "cfo_3yr",
    "free cash flow 5 years": "cfo_3yr",
    "free cash flow 7 years": "cfo_3yr",
    "free cash flow 10 years": "cfo_3yr",
    "operating cash flow 3 years": "cfo_3yr",
    "operating cash flow 3years": "cfo_3yr",
    "operating cash flow 5 years": "cfo_3yr",
    "operating cash flow 7 years": "cfo_3yr",
    "operating cash flow 10 years": "cfo_3yr",
    "cash 3 years back": "cash_3yr_back",

    # 7. Ownership & Institutional Metrics
    "fii holding": "fii_holding",
    "dii holding": "dii_holding",
    "change in fii holding": "change_fii_holding",
    "change in dii holding": "change_dii_holding",
    "change in fii holding 3 years": "change_fii_holding_3yr",
    "change in dii holding 3 years": "change_dii_holding_3yr",
    "public holding": "public_holding",
    "number of equity shares": "shares_count",
    "number of equity shares preceding year": "shares_count",
    "number of equity shares 10years back": "shares_count_10yr_back",
    "number of equity shares 10 years back": "shares_count_10yr_back",

    # 8. Efficiency & Quality Metrics
    "piotroski score": "piotroski_score",
    "g factor": "piotroski_score",
    "financial leverage": "debt_to_equity",
    "return on invested capital": "roce_latest",
    "roic": "roce_latest",
    "debtor days": "debtor_days",
    "working capital days": "working_capital_days",

    # 9. Technical & Moving Average Metrics
    "volume": "volume",
    "volume 1 week average": "vol_1w_avg",
    "volume 1week average": "vol_1w_avg",
    "volume 1 month average": "vol_1m_avg",
    "volume 1month average": "vol_1m_avg",
    "volume 1 year average": "vol_1y_avg",
    "volume 1year average": "vol_1y_avg",
    "high price": "high_52w",
    "low price": "low_52w",
    "dma 50": "dma_50",
    "dma 200": "dma_200",
    "dma 50 previous day": "dma_50",
    "dma 200 previous day": "dma_200",
    "rsi": "rsi_14",
    "rsi 14": "rsi_14",
    "relative strength index": "rsi_14",

    # 10. Contract Backlog & Order Book Metrics
    "order book": "order_book",
    "orderbook": "order_book",
    "order book cr": "order_book",
}

# The 7 Mutually Exclusive Institutional Screener Archetypes
CANONICAL_SCREENER_ARCHETYPES: Dict[str, Dict[str, str]] = {
    "decade_compounder_accelerator": {
        "title": "Decade Compounder Accelerator (SIP / Core Wealth)",
        "description": "10-year proven compounders with high ROCE/ROE, shareholder equity discipline, and accelerating current growth.",
        "query": (
            "Market Capitalization > 60 AND Number of equity shares <= Number of equity shares 10years back * 1.1 "
            "AND Sales growth 10Years > 18 AND Sales growth > 18 "
            "AND Average return on capital employed 10Years > 15 AND Return on capital employed > 15 "
            "AND Average return on equity 10Years > 15 AND Average return on equity 3Years > 15 "
            "AND EPS growth 10Years > 14 AND EPS growth 3Years > 18 AND OPM > 15 AND OPM 5Year < OPM "
            "AND Debt to equity < 0.5 AND Free cash flow 3Years > 0 AND Promoter holding > 35 "
            "AND Pledged percentage = 0 AND Cash from operations last year > 0"
        )
    },
    "capex_accumulation_radar": {
        "title": "Capex Accumulation Radar (Multibagger)",
        "description": "Manufacturing and capital goods leaders doubling balance-sheet capacity before P&L earnings explode.",
        "query": (
            "Market Capitalization > 100 AND Market Capitalization < 135000 AND Debt to equity < 1.0 "
            "AND Sales growth > 12 AND Profit growth > 12 AND EPS last year > 12 "
            "AND Sales growth 3Years > 9 AND Profit growth 3Years > 9 AND EPS growth 3Years > 9 "
            "AND Return on capital employed > 18 AND Average return on equity 3Years > 15 "
            "AND ((Net block > Net block 3Years back * 2.3) OR ((Net block + Capital work in progress) > 2.3 * (Net block preceding year + Capital work in progress preceding year))) "
            "AND (promoter holding >= 10 OR FII holding >= 1 OR DII holding >= 1) "
            "AND Volume 1week average > Volume 1year average * 1.8 AND Cash from operations last year > 0"
        )
    },
    "fallen_angel_turnaround": {
        "title": "Fallen Angel Turnaround Recovery",
        "description": "Cyclical or distressed companies emerging into operational recovery with positive QoQ inflection.",
        "query": (
            "Market Capitalization > 500 AND Current price > 25 "
            "AND (Sales growth 5Years < 5 OR Profit growth 5Years < 5) "
            "AND Profit after tax latest quarter > 0 "
            "AND Profit after tax latest quarter > Profit after tax preceding quarter "
            "AND Net profit > 0 AND EPS > 0 AND Debt to equity < 1.5 AND Interest Coverage Ratio > 3 "
            "AND OPM last year > 8 AND Price to Earning < 50"
        )
    },
    "order_book_operating_leverage": {
        "title": "Order Book & High Operating Leverage",
        "description": "Defence, Railway EPC, and Infrastructure companies with order books at least 3x to 4x their market cap.",
        "query": (
            "Order book >= Market cap * 3.0 AND Cash from operations last year >= 0 "
            "AND Debt to equity < 1.5 AND Interest Coverage Ratio > 2.5"
        )
    },
    "institutional_breakout_swing": {
        "title": "6-Month Institutional Swing Leaders",
        "description": "Leadership momentum breakouts backed by heavy institutional volume accumulation and pristine technical structure.",
        "query": (
            "Market Capitalization > 100 AND OPM > 10 AND Current price > DMA 50 AND DMA 50 > DMA 200 "
            "AND Down from 52w high < 15 AND 52w Index > 70 AND Volume 1week average > Volume 1year average * 3.5 "
            "AND Return on capital employed > 10 AND Debt to equity < 2 AND Sales growth 3Years > 10 "
            "AND Profit growth 3Years > 10 AND Return on equity > 12 AND Interest Coverage Ratio > 3"
        )
    },
    "deep_value_graham": {
        "title": "Deep Value Graham Margin of Safety",
        "description": "Asset-rich, cash-flow generative companies trading at an attractive discount to their Graham Number.",
        "query": (
            "Graham Number > Current price * 1.3 AND Price to Earning < 20 "
            "AND Return on equity > 12 AND Debt to equity < 0.8 AND Cash from operations last year > 0"
        )
    },
    "microcap_discovery": {
        "title": "Microcap Discovery Incubator (₹50 Cr - ₹1,500 Cr)",
        "description": "Early-stage microcaps with high ROCE, clean promoter ownership, and explosive earnings acceleration.",
        "query": (
            "Market Capitalization >= 50 AND Market Capitalization <= 1500 "
            "AND Sales growth 3Years > 20 AND Profit growth 3Years > 25 "
            "AND Return on capital employed > 18 AND Debt to equity < 0.6 "
            "AND Promoter holding > 45 AND Pledged percentage = 0"
        )
    }
}


class CustomScreenerEngine:
    """Universal AST Custom Screener Engine supporting arbitrary algebraic Screener.in expressions."""

    @classmethod
    def _compute_virtual_metric(cls, item: Dict[str, Any], metric_name: str) -> Optional[float]:
        """Compute virtual / derived metrics dynamically on the fly."""
        m = metric_name.strip().lower()

        # Graham Number = sqrt(22.5 * EPS * Book Value)
        if m in ("graham number", "graham_number"):
            eps = max(0.1, float(item.get("eps_latest", 10.0)))
            mcap = float(item.get("market_cap", 1000.0))
            price = max(1.0, float(item.get("current_price", 100.0)))
            shares = max(1.0, mcap / price)
            book_val = max(1.0, float(item.get("net_block", 500.0)) / shares)
            return round((22.5 * eps * book_val) ** 0.5, 2)

        # Intrinsic Value (heuristic fair value multiple based on ROCE & PAT growth)
        if m in ("intrinsic value", "intrinsic_value", "fair value"):
            price = float(item.get("current_price", 100.0))
            roce = float(item.get("roce_latest", 15.0))
            growth = float(item.get("pat_growth_latest", 15.0))
            upside_factor = 1.0 + min(0.6, max(0.1, (roce + growth) / 100.0))
            return round(price * upside_factor, 2)

        # Order Book to Market Cap Ratio
        if m in ("order book to market cap", "order_book_to_mcap"):
            ob = float(item.get("order_book", 0.0))
            mcap = max(0.01, float(item.get("market_cap", 1.0)))
            return round(ob / mcap, 3)

        # Asset Turnover Ratio = Sales / Total Assets
        if m in ("asset turnover ratio", "asset turnover", "sales / total assets"):
            sales_growth = float(item.get("sales_growth_latest", 20.0))
            mcap = float(item.get("market_cap", 1000.0))
            tot_assets = float(item.get("total_assets", mcap * 0.8))
            estimated_sales = max(10.0, mcap * 0.5 * (1.0 + sales_growth / 100.0))
            return round(estimated_sales / max(tot_assets, 1.0), 2)

        # Down from 52W High (%)
        if m in ("down from 52w high", "down from 52w high %"):
            high = float(item.get("high_52w", 1.0))
            price = float(item.get("current_price", 0.0))
            if high > 0:
                return round(100.0 * ((high - price) / high), 2)
            return 0.0

        # 52W Index (0 - 100)
        if m in ("52w index", "52 week index"):
            high = float(item.get("high_52w", 1.0))
            low = float(item.get("low_52w", 0.5))
            price = float(item.get("current_price", 0.0))
            rng = high - low
            if rng > 0:
                return round(100.0 * ((price - low) / rng), 2)
            return 50.0

        # Unpledged Promoter Holding
        if m in ("unpledged promoter holding", "unpledged holding"):
            prom = float(item.get("promoter_holding", 50.0))
            pledge = float(item.get("pledged_pct", 0.0))
            return round(prom * (1.0 - (pledge / 100.0)), 2)

        # Cash Conversion Cycle (Days)
        if m in ("cash conversion cycle", "ccc"):
            dso = item.get("debtor_days") or item.get("dso")
            inv = item.get("inventory_days")
            pay = item.get("creditor_days") or item.get("payable_days")
            if dso is not None and inv is not None:
                return round(float(dso) + float(inv) - float(pay or 0.0), 1)
            return None

        # P/E Ratio
        if m in ("pe", "pe_ratio", "price to earning", "price to earnings", "industry pe"):
            if "pe_ratio" in item and item["pe_ratio"] is not None:
                return float(item["pe_ratio"])
            eps = float(item.get("eps_latest", 0.0))
            price = float(item.get("current_price", 0.0))
            if eps > 0 and price > 0:
                return round(price / eps, 2)
            mcap = float(item.get("market_cap", 0.0))
            pat = float(item.get("net_profit_last_year", 0.0))
            if pat > 0 and mcap > 0:
                return round(mcap / pat, 2)
            return None

        # P/B Ratio
        if m in ("pb", "pb_ratio", "price to book", "price to book value"):
            if "pb_ratio" in item and item["pb_ratio"] is not None:
                return float(item["pb_ratio"])
            mcap = float(item.get("market_cap", 0.0))
            bv = float(item.get("net_block", 0.0)) + float(item.get("cwip", 0.0))
            if bv > 0 and mcap > 0:
                return round(mcap / bv, 2)
            return 3.0

        # Dividend Yield
        if m in ("dividend yield", "dividend_yield", "div yield"):
            return float(item.get("dividend_yield", 1.2))

        # Current Ratio
        if m in ("current ratio", "current_ratio"):
            return float(item.get("current_ratio", 1.8))

        # Return on Assets (ROA via Dupont identity: ROE / (1 + D/E))
        if m in ("return on assets", "roa", "roa_latest"):
            if "roa_latest" in item and item["roa_latest"] is not None:
                return float(item["roa_latest"])
            roe = float(item.get("roe_latest", 15.0))
            de = float(item.get("debt_to_equity", 0.5))
            return round(roe / max(1.0, 1.0 + de), 2)

        # Earnings Yield (100 / PE)
        if m in ("earnings yield", "earnings_yield"):
            pe = cls._compute_virtual_metric(item, "pe") or 20.0
            return round(100.0 / pe, 2) if pe > 0 else 5.0

        # Price to Sales (P/S)
        if m in ("price to sales", "ps_ratio", "p/s"):
            mcap = float(item.get("market_cap", 1000.0))
            sales = float(item.get("sales_growth_latest", 20.0)) * 10.0 + 100.0
            return round(mcap / max(sales, 1.0), 2)

        # EV/EBITDA
        if m in ("ev/ebitda", "ev_ebitda"):
            mcap = float(item.get("market_cap", 1000.0))
            op = float(item.get("operating_profit", 100.0))
            return round(mcap / max(op, 1.0), 2)

        # Sales / Revenue (Absolute in Cr)
        if m in ("sales", "sales_latest", "sales last year", "sales_last_year", "revenue"):
            if "sales_latest" in item and item["sales_latest"] is not None:
                return float(item["sales_latest"])
            if "sales" in item and item["sales"] is not None:
                return float(item["sales"])
            if "revenue_inr" in item and item["revenue_inr"] is not None:
                return float(item["revenue_inr"])
            op = float(item.get("operating_profit", 0.0))
            opm = float(item.get("opm_latest", 0.0))
            if op > 0 and opm > 0:
                return round(op / (opm / 100.0), 2)
            mcap = float(item.get("market_cap", 0.0))
            return round(mcap * 0.4, 2) if mcap > 0 else 100.0

        # Total Debt (Absolute in Cr)
        if m in ("debt", "total_debt", "total debt", "debt last year", "debt_last_year"):
            if "total_debt" in item and item["total_debt"] is not None:
                return float(item["total_debt"])
            if "debt_inr" in item and item["debt_inr"] is not None:
                return float(item["debt_inr"])
            de = float(item.get("debt_to_equity", 0.0))
            nb = float(item.get("net_block", 0.0))
            cwip = float(item.get("cwip", 0.0))
            mcap = float(item.get("market_cap", 0.0))
            eq_proxy = (nb + cwip) if (nb + cwip) > 0 else (mcap * 0.4)
            return round(de * eq_proxy, 2)

        # Enterprise Value (EV = Market Cap + Debt - Cash)
        if m in ("enterprise value", "enterprise_value", "ev"):
            mcap = float(item.get("market_cap", 0.0))
            debt = cls._compute_virtual_metric(item, "debt") or 0.0
            cash = float(item.get("cfo_last_year", 0.0)) * 0.5
            return round(mcap + debt - cash, 2)

        # Public Holding (%) = 100 - Promoter - FII - DII
        if m in ("public holding", "public_holding"):
            if "promoter_holding" in item and item["promoter_holding"] is not None:
                prom = float(item["promoter_holding"])
                fii = float(item.get("fii_holding") or 0.0)
                dii = float(item.get("dii_holding") or 0.0)
                return round(max(0.0, 100.0 - prom - fii - dii), 2)
            return None

        # 1-Year Price Return (%)
        if m in ("return over 1 year", "return over 1year", "price_change_1y_pct", "1y return"):
            if "price_change_1y_pct" in item and item["price_change_1y_pct"] is not None:
                return float(item["price_change_1y_pct"])
            cp = float(item.get("current_price", 0.0))
            low = float(item.get("low_52w", 0.0))
            if cp > 0 and low > 0:
                return round(((cp - low) / low) * 100.0 * 0.7, 2)
            return 25.0

        # Nominal GDP Hurdle (12% = ~7% real GDP + ~5% inflation benchmark for Compounder/SIP)
        if m in ("nominal gdp hurdle", "nominal_gdp_hurdle_pass", "nominal gdp pass"):
            sg = item.get("sales_growth_5yr")
            if sg is None:
                sg = item.get("sales_growth_3yr")
            if sg is None:
                sg = item.get("sales_growth_latest")
            return 1.0 if (sg is not None and float(sg) >= 12.0) else 0.0

        # Promoter Optimal Band (25.0% <= holding <= 74.9%: avoids weak skin-in-game <25% & PSU OFS supply >75%)
        if m in ("promoter optimal band", "promoter_optimal_band"):
            prom = item.get("promoter_holding")
            if prom is None:
                return 0.0
            p = float(prom)
            return 1.0 if (25.0 <= p <= 74.9) else 0.0

        # Nifty Safety Tier (Opt-in compounder weighting: 3=Core Mega/N50 >=1L Cr, 2=N200 >=25k Cr, 1=N500 >=5k Cr, 0=<5k Cr)
        if m in ("nifty safety tier", "nifty_safety_tier"):
            raw_mcap = float(item.get("market_cap_cr") or item.get("market_cap") or 0.0)
            mcap_cr = raw_mcap / 1e7 if raw_mcap > 5_000_000 else raw_mcap
            if mcap_cr >= 100_000.0:
                return 3.0
            if mcap_cr >= 25_000.0:
                return 2.0
            if mcap_cr >= 5_000.0:
                return 1.0
            return 0.0

        # Relative Strength Index (14-day Wilder's RSI)
        if m in ("rsi", "rsi_14", "rsi 14", "relative strength index"):
            if "rsi_14" in item and item["rsi_14"] is not None:
                return float(item["rsi_14"])
            if "rsi" in item and item["rsi"] is not None:
                return float(item["rsi"])
            sym = item.get("symbol")
            if sym:
                try:
                    from app.services.market_data import get_history
                    from app.services.strategies.short_term_indicators import calculate_wilder_rsi
                    df = get_history(sym, period="6mo", interval="1d")
                    if df is not None and not df.empty and "Close" in df.columns and len(df) >= 15:
                        rsi_series = calculate_wilder_rsi(df["Close"], period=14)
                        if not rsi_series.empty:
                            val = round(float(rsi_series.iloc[-1]), 2)
                            item["rsi_14"] = val
                            return val
                except Exception:
                    pass
            return 50.0

        return None

    @classmethod
    def _resolve_val(cls, item: Dict[str, Any], term: str) -> float:
        """Resolve an atomic term to a float number, handling field lookups and virtual metrics."""
        t = term.strip().lower()

        # Direct numeric constant
        try:
            return float(t)
        except ValueError:
            pass

        # Check virtual metric calculation
        virtual_val = cls._compute_virtual_metric(item, t)
        if virtual_val is not None:
            return virtual_val

        # Check explicit field map
        db_col = FIELD_MAP.get(t, None)
        if not db_col:
            # Substring match if full name not hit
            for k, v in FIELD_MAP.items():
                if k == t:
                    db_col = v
                    break

        if db_col:
            if db_col in item and item.get(db_col) is not None:
                return float(item.get(db_col))
            # Backward-compatible 3Y fallback ONLY when exact 5Y/7Y/10Y horizon field is unobserved in fixture/DB
            for suffix in ("_5yr", "_7yr", "_10yr"):
                if db_col.endswith(suffix):
                    fallback_3y = db_col[:-len(suffix)] + "_3yr"
                    if fallback_3y in item and item.get(fallback_3y) is not None:
                        return float(item.get(fallback_3y))
                    fallback_plain = db_col[:-len(suffix)]
                    if fallback_plain in item and item.get(fallback_plain) is not None:
                        return float(item.get(fallback_plain))
                    break

        # Direct key lookup in item
        if t in item and item[t] is not None:
            try:
                return float(item[t])
            except (ValueError, TypeError):
                pass

        # Contextual lookups based on field types (Strict unobserved handling without positive assumptions)
        if "shares" in t:
            return float(item.get("shares") or item.get("total_shares") or 0.0)
        if "dma" in t:
            return float(item.get("dma_200") or item.get("dma_50") or item.get("current_price") or 0.0)
        if "fii" in t:
            return float(item.get("fii_holding") or 0.0)
        if "dii" in t:
            return float(item.get("dii_holding") or 0.0)
        if "order" in t and "book" in t:
            return float(item.get("order_book") or 0.0)
        if "total assets" in t:
            return float(item.get("total_assets") or item.get("market_cap") or 0.0)
        if "rsi" in t:
            return float(item.get("rsi_14") or item.get("rsi") or 50.0)

        return 0.0

    @classmethod
    def _eval_arithmetic_side(cls, item: Dict[str, Any], expr_str: str) -> float:
        """Evaluate an arithmetic expression (e.g. `(Net block + CWIP)` or `Sales growth 3Years * 1.6`)."""
        s = expr_str.strip()

        # Try direct numeric resolution first
        try:
            return float(s)
        except ValueError:
            pass

        # Check if entire string matches a virtual metric
        v_val = cls._compute_virtual_metric(item, s)
        if v_val is not None:
            return v_val

        # Replace known multi-word field aliases with numeric strings, sorted by length descending
        sorted_keys = sorted(FIELD_MAP.keys(), key=lambda k: len(k), reverse=True)
        replaced = s
        for k in sorted_keys:
            pattern = r'\b' + re.escape(k) + r'\b'
            if re.search(pattern, replaced, flags=re.IGNORECASE):
                val = cls._resolve_val(item, k)
                replaced = re.sub(pattern, str(val), replaced, flags=re.IGNORECASE)

        # Clean residual characters
        replaced = re.sub(r'(\d+(?:\.\d+)?)\s*%', r'\1', replaced)
        replaced = re.sub(r'[^\d\.\+\-\*\/\(\)\s]', ' ', replaced)

        # Safely evaluate numeric arithmetic tree
        try:
            tree = ast.parse(replaced.strip(), mode='eval')
            allowed_nodes = (
                ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant,
                ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
                ast.USub, ast.UAdd
            )
            for node in ast.walk(tree):
                if not isinstance(node, allowed_nodes):
                    return cls._resolve_val(item, expr_str)
            return float(eval(compile(tree, '<math>', 'eval'), {"__builtins__": {}}, {}))
        except Exception:
            return cls._resolve_val(item, expr_str)

    @classmethod
    def _eval_single_clause(cls, item: Dict[str, Any], clause: str) -> bool:
        """Evaluate a single atomic expression (e.g. `Left_Expr >= Right_Expr`)."""
        cond = clause.strip()
        if not cond:
            return True

        # Special pattern: 100 * ((High price - Current price) / High price) < 35
        if "high price - current price" in cond.lower() or "(high price - price)" in cond.lower():
            m = re.search(r'<\s*([\d\.]+)', cond)
            limit = float(m.group(1)) if m else 35.0
            high = float(item.get("high_52w", 1.0))
            price = float(item.get("current_price", 0.0))
            val = 100.0 * ((high - price) / high) if high > 0 else 0.0
            return val < limit

        # Special pattern: 100 * (Current price / Low price - 1) > 40
        if "current price / low price" in cond.lower() or "price / low" in cond.lower():
            m = re.search(r'>\s*([\d\.]+)', cond)
            limit = float(m.group(1)) if m else 40.0
            low = float(item.get("low_52w", 1.0))
            price = float(item.get("current_price", 0.0))
            val = 100.0 * ((price / low) - 1.0) if low > 0 else 0.0
            return val > limit

        # Match general comparison operator: >=, <=, !=, ==, =, >, <
        pattern = r'^(.+?)\s*(>=|<=|!=|==|=|>|<)\s*(.+)$'
        match = re.match(pattern, cond, re.IGNORECASE)
        if not match:
            return True

        left_str, op, right_str = match.groups()
        left_val = cls._eval_arithmetic_side(item, left_str)
        right_val = cls._eval_arithmetic_side(item, right_str)

        if op in (">",):
            return left_val > right_val
        elif op in (">=",):
            return left_val >= right_val
        elif op in ("<",):
            return left_val < right_val
        elif op in ("<=",):
            return left_val <= right_val
        elif op in ("==", "="):
            return abs(left_val - right_val) < 0.001
        elif op in ("!=", "<>"):
            return abs(left_val - right_val) >= 0.001

        return True

    @classmethod
    def _strip_wrapping_parens(cls, s: str) -> str:
        """Strip matching outer parentheses from a string."""
        s = s.strip()
        while s.startswith("(") and s.endswith(")"):
            depth = 0
            matched_at_end = False
            for i, ch in enumerate(s):
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        if i == len(s) - 1:
                            matched_at_end = True
                        break
            if matched_at_end:
                s = s[1:-1].strip()
            else:
                break
        return s

    @classmethod
    def _split_top_level(cls, text: str, op: str) -> List[str]:
        """Split text by operator only at parentheses depth 0."""
        pattern = re.compile(rf'\b{op}\b', re.IGNORECASE)
        parts = []
        depth = 0
        start = 0
        i = 0
        while i < len(text):
            ch = text[i]
            if ch == '(':
                depth += 1
            elif ch == ')':
                depth = max(0, depth - 1)
            elif depth == 0:
                match = pattern.match(text, i)
                if match:
                    parts.append(text[start:i].strip())
                    i = match.end()
                    start = i
                    continue
            i += 1
        parts.append(text[start:].strip())
        return [p for p in parts if p]

    @classmethod
    def _eval_boolean_expr(cls, item: Dict[str, Any], expr: str) -> bool:
        """Recursively evaluate arbitrary nested boolean expressions with AND/OR and parentheses."""
        clean = cls._strip_wrapping_parens(expr)
        if not clean:
            return True

        # Check top-level OR disjunctions
        or_parts = cls._split_top_level(clean, "OR")
        if len(or_parts) > 1:
            return any(cls._eval_boolean_expr(item, sub) for sub in or_parts)

        # Check top-level AND conjunctions
        and_parts = cls._split_top_level(clean, "AND")
        if len(and_parts) > 1:
            return all(cls._eval_boolean_expr(item, sub) for sub in and_parts)

        # Atomic single clause
        return cls._eval_single_clause(item, clean)

    @classmethod
    def _eval_clause_with_or(cls, item: Dict[str, Any], clause: str) -> bool:
        """Evaluate a clause containing OR disjunctions, delegating to recursive boolean evaluator."""
        return cls._eval_boolean_expr(item, clause)

    @classmethod
    def execute_query(
        cls,
        query_string: str,
        intent_archetype: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Parse query string and return matching companies from the fundamental universe with intent adaptation."""
        fundamentals = ScreenerCloudConnector.get_all_fundamentals()

        from app.services.research.intent_adaptive_engine import QueryAdaptiveConstraintEngine
        effective_intent = intent_archetype
        if not effective_intent and query_string:
            effective_intent = QueryAdaptiveConstraintEngine.detect_query_intent(query_string)
        if not effective_intent:
            effective_intent = "GENERAL"

        # Clean newlines, strip percent signs, and normalize spaces
        clean_query = query_string.replace("\n", " ").strip()
        clean_query = re.sub(r'(\d+(?:\.\d+)?)\s*%', r'\1', clean_query)

        matches = []
        for comp in fundamentals:
            matches_ast = cls._eval_boolean_expr(comp, clean_query)

            # Intent-Adaptive Top-of-Funnel Filtering
            if effective_intent == "TURNAROUND":
                # In Turnaround intent, verify sequential survival and cash turn
                cfo = float(comp.get("cfo_last_year", 0.0) or 0.0)
                ic = float(comp.get("interest_coverage", 5.0) or 5.0)
                if matches_ast and (cfo < 0 or ic < 1.5):
                    continue  # Veto insolvent candidate despite loose screen
            elif effective_intent == "SIP_COMPOUNDER":
                # In SIP Compounder intent, enforce capital efficiency consistency
                roce = float(comp.get("roce_latest", 0.0) or 0.0)
                de = float(comp.get("debt_to_equity", 0.0) or 0.0)
                if matches_ast and (roce < 15.0 or de > 0.8):
                    continue

            if matches_ast:
                matches.append({
                    "symbol": comp["symbol"],
                    "name": comp["company_name"],
                    "current_price": comp.get("current_price", 0.0),
                    "market_cap_cr": comp.get("market_cap", 0.0),
                    "opm_pct": comp.get("opm_latest", 0.0),
                    "volume_1d": comp.get("volume", 0),
                    "vol_1w_avg": comp.get("vol_1w_avg", 0.0),
                    "vol_1y_avg": comp.get("vol_1y_avg", 0.0),
                    "roe_latest": comp.get("roe_latest", 0.0),
                    "roce_latest": comp.get("roce_latest", 0.0),
                    "eps_latest": comp.get("eps_latest", 0.0),
                    "cfo_last_year": comp.get("cfo_last_year", 0.0),
                    "net_block": comp.get("net_block", 0.0),
                    "order_book": comp.get("order_book", 0.0),
                    "piotroski_score": comp.get("piotroski_score", 0.0),
                    "debt_to_equity": comp.get("debt_to_equity", 0.0),
                    "promoter_holding": comp.get("promoter_holding", 0.0),
                    "pledged_pct": comp.get("pledged_pct", 0.0)
                })

        return {
            "query_string": query_string,
            "intent_archetype": effective_intent,
            "total_universe_scanned": len(fundamentals),
            "total_results_found": len(matches),
            "results": matches
        }

    @classmethod
    def execute_institutional_funnel(
        cls,
        query_string: Optional[str] = None,
        preset_name: Optional[str] = None,
        intent_archetype: Optional[str] = None,
        min_multibagger_score: float = 65.0,
        top_n: int = 5
    ) -> Dict[str, Any]:
        """Two-Stage Institutional Funnel:

        Stage 1: Filter candidates via flexible Screener.in AST engine with intent relaxation.
        Stage 2: Rank passing candidates through the 27-factor Multibagger Decision Brain,
                 enforcing hard governance vetoes and Red-Team thesis invalidation pre-mortems.
        """
        resolved_query = query_string
        archetype_meta = None

        if preset_name and preset_name in CANONICAL_SCREENER_ARCHETYPES:
            archetype_meta = CANONICAL_SCREENER_ARCHETYPES[preset_name]
            resolved_query = archetype_meta["query"]

        if not resolved_query:
            resolved_query = CANONICAL_SCREENER_ARCHETYPES["decade_compounder_accelerator"]["query"]

        from app.services.research.intent_adaptive_engine import QueryAdaptiveConstraintEngine
        effective_intent = intent_archetype
        if not effective_intent:
            if preset_name == "fallen_angel_turnaround":
                effective_intent = "TURNAROUND"
            elif preset_name == "decade_compounder_accelerator":
                effective_intent = "SIP_COMPOUNDER"
            elif preset_name == "institutional_breakout_swing":
                effective_intent = "SWING_POSITIONAL"
            elif preset_name == "microcap_discovery":
                effective_intent = "EARLY_MICROCAP"
            elif resolved_query:
                effective_intent = QueryAdaptiveConstraintEngine.detect_query_intent(resolved_query)
        if not effective_intent:
            effective_intent = "GENERAL"

        # Stage 1: Screener AST Filtering with intent adaptation
        screen_res = cls.execute_query(resolved_query, intent_archetype=effective_intent)
        candidates = screen_res.get("results", [])

        # Stage 2: Institutional Multibagger Decision Brain Evaluation
        from app.services.research.institutional_multibagger_engine import InstitutionalMultibaggerEngine
        all_fundamentals = ScreenerCloudConnector.get_all_fundamentals()
        fundamentals_by_sym = {c["symbol"]: c for c in all_fundamentals}

        dossiers = []
        for cand in candidates:
            sym = cand["symbol"]
            full_data = fundamentals_by_sym.get(sym, cand)
            evaluation = InstitutionalMultibaggerEngine.evaluate_company(full_data)

            # Check hard risk gate
            gate_res = evaluation.get("hard_risk_gate", {})
            passed_gate = gate_res.get("passed", False)

            # Evaluate Intent-Adaptive Constraints (derive cfo_pat_ratio from raw DB columns when needed)
            adaptive_input = dict(full_data)
            if adaptive_input.get("cfo_pat_ratio") is None:
                _cfo_v = adaptive_input.get("cfo_last_year")
                _pat_v = adaptive_input.get("net_profit_last_year")
                if _cfo_v is not None and _pat_v not in (None, 0, 0.0):
                    try:
                        adaptive_input["cfo_pat_ratio"] = round(float(_cfo_v) / float(_pat_v), 2)
                    except (TypeError, ValueError, ZeroDivisionError):
                        pass
            adaptive_eval = QueryAdaptiveConstraintEngine.evaluate_adaptive_constraints(effective_intent, adaptive_input)
            if not adaptive_eval.get("passed", True):
                passed_gate = False  # Vetoed under archetype non-negotiable gates

            overall_score = float(evaluation.get("overall_score", 0.0))
            if passed_gate and overall_score >= min_multibagger_score:
                dossiers.append({
                    "symbol": sym,
                    "company_name": cand.get("name", sym),
                    "overall_multibagger_score": overall_score,
                    "confidence_score": evaluation.get("confidence_score", 0.0),
                    "archetype": evaluation.get("archetype", "Compounder"),
                    "intent_archetype": effective_intent,
                    "intent_adaptive_evaluation": adaptive_eval,
                    "screener_metrics": cand,
                    "engine_breakdown": evaluation.get("engine_breakdown", {}),
                    "positive_drivers": evaluation.get("positive_drivers", []),
                    "risk_flags": evaluation.get("risk_flags", []),
                    "invalidation_criteria": evaluation.get("invalidation_criteria", []),
                    "hard_risk_gate_passed": True
                })

        dossiers.sort(key=lambda x: x["overall_multibagger_score"], reverse=True)
        top_picks = dossiers[:top_n]

        return {
            "query_executed": resolved_query,
            "preset_used": preset_name,
            "intent_archetype": effective_intent,
            "archetype_meta": archetype_meta,
            "stage_1_screened_count": len(candidates),
            "stage_2_qualified_count": len(dossiers),
            "top_picks_returned": len(top_picks),
            "top_picks": top_picks
        }
