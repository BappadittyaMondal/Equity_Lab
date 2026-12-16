"""Multi-Agent AI Committee & Next-Gen GenAI API Router."""

from typing import Dict, Any, Optional, List
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.ai_committee.investment_committee import VirtualInvestmentCommittee
from app.services.research.footnote_rpt_auditor import FootnoteRPTAuditor
from app.services.research.supply_chain_graph import SupplyChainGraphEngine
from app.services.query.nl_quant_compiler import NLQuantCompiler
from app.services.ml.post_mortem_learning import PostMortemLearningEngine

router = APIRouter(prefix="/api/v1/research/ai-committee", tags=["Next-Gen AI Committee & Intelligence"])


class ICReviewRequest(BaseModel):
    symbol: str = Field(..., json_schema_extra={"example": "SHILCHAR"})
    stock_data: Optional[Dict[str, Any]] = None


class MasterCouncilReviewRequest(BaseModel):
    symbol: str = Field(..., json_schema_extra={"example": "SHILCHAR"})
    stock_data: Optional[Dict[str, Any]] = None
    requested_members: Optional[List[str]] = Field(None, json_schema_extra={"example": ["RAAMDEO_AGRAWAL", "ANIL_LAMBA", "PRASHANT_JAIN"]})
    include_extended_cohort: bool = Field(False, json_schema_extra={"example": False})


class NLQueryRequest(BaseModel):
    user_query: str = Field(..., json_schema_extra={"example": "Find capital goods stocks under 2000Cr market cap with debt-free balance sheet and positive FCF"})


class PostMortemAuditRequest(BaseModel):
    symbol: str = Field(..., json_schema_extra={"example": "COFORGE"})
    initial_score: float = Field(88.5, json_schema_extra={"example": 88.5})
    forward_return_pct: float = Field(-18.0, json_schema_extra={"example": -18.0})
    actual_drawdown_pct: float = Field(22.5, json_schema_extra={"example": 22.5})


class SuperstarRadarRequest(BaseModel):
    tier: Optional[str] = Field(None, json_schema_extra={"example": "INDIVIDUAL"})
    action: Optional[str] = Field(None, json_schema_extra={"example": "FRESH_ENTRY"})
    sample_records: Optional[List[Dict[str, Any]]] = None


class SuperstarReconstructRequest(BaseModel):
    symbol: str = Field(..., json_schema_extra={"example": "JYOTISTRUC"})
    current_holders: Optional[List[Dict[str, Any]]] = None
    historical_holders: Optional[List[Dict[str, Any]]] = None
    bulk_deals: Optional[List[Dict[str, Any]]] = None
    stock_data: Optional[Dict[str, Any]] = None


class InsiderWarrantRequest(BaseModel):
    symbol: str = Field(..., json_schema_extra={"example": "KEDIA_PICK"})
    pit_transactions: Optional[List[Dict[str, Any]]] = None
    warrants: Optional[List[Dict[str, Any]]] = None
    current_market_price: Optional[float] = Field(None, json_schema_extra={"example": 350.0})
    debt_to_equity: Optional[float] = Field(None, json_schema_extra={"example": 0.15})


@router.post("/review", response_model=Dict[str, Any])
def run_ic_boardroom_review(payload: ICReviewRequest) -> Dict[str, Any]:
    """Run Multi-Agent Virtual Investment Committee debate and generate executive IC Memo."""
    return VirtualInvestmentCommittee.evaluate_investment_committee(
        symbol=payload.symbol,
        stock_data=payload.stock_data
    )


@router.post("/ace-investor-review", response_model=Dict[str, Any])
def run_ace_investor_review(payload: ICReviewRequest) -> Dict[str, Any]:
    """Run Simulated Indian Ace Investor Committee (Vijay Kedia, Ashish Kacholia, Mukul Agrawal) debate."""
    return VirtualInvestmentCommittee.evaluate_ace_investor_committee(
        symbol=payload.symbol,
        stock_data=payload.stock_data
    )


@router.post("/master-council-review", response_model=Dict[str, Any])
def run_master_council_review(payload: MasterCouncilReviewRequest) -> Dict[str, Any]:
    """Run Simulated Master Investor Council (10 core + optional extended institutional cohort) debate."""
    return VirtualInvestmentCommittee.evaluate_master_investor_council(
        symbol=payload.symbol,
        stock_data=payload.stock_data,
        requested_members=payload.requested_members,
        include_extended_cohort=payload.include_extended_cohort,
    )


@router.get("/governance-audit/{symbol}", response_model=Dict[str, Any])
def audit_governance(symbol: str) -> Dict[str, Any]:
    """Audit Form AOC-2 RPTs, promoter pledging, and auditor report notes."""
    return FootnoteRPTAuditor.audit_governance_and_footnotes(symbol)


@router.get("/supply-chain/{symbol}", response_model=Dict[str, Any])
def get_supply_chain_graph(symbol: str) -> Dict[str, Any]:
    """Fetch customer-supplier graph and second-order catalyst chain."""
    return SupplyChainGraphEngine.get_supply_chain_profile(symbol)


@router.post("/nl-query", response_model=Dict[str, Any])
def compile_nl_query(payload: NLQueryRequest) -> Dict[str, Any]:
    """Compile plain English search query into quantitative engine constraints."""
    return NLQuantCompiler.compile_natural_language_query(payload.user_query)


from app.services.intelligence.financial_forensics import FinancialForensicsEngine
from app.services.ml.evt_gpd_engine import EVTGPDEngine
from app.services.market_data import get_history, normalize_symbol


@router.post("/post-mortem", response_model=Dict[str, Any])
def audit_post_mortem(payload: PostMortemAuditRequest) -> Dict[str, Any]:
    """Run continuous failure post-mortem audit on underperforming stocks."""
    return PostMortemLearningEngine.audit_stock_drawdown(
        symbol=payload.symbol,
        initial_score=payload.initial_score,
        forward_return_pct=payload.forward_return_pct,
        actual_drawdown_pct=payload.actual_drawdown_pct
    )


@router.get("/forensics/{symbol}", response_model=Dict[str, Any])
def get_company_forensics(symbol: str) -> Dict[str, Any]:
    """Fetch balance sheet forensic analysis (CWIP turn, working capital drag, Cash-PAT persistence)."""
    return FinancialForensicsEngine.analyze_company_forensics({"symbol": symbol})


@router.get("/evt-tail/{symbol}", response_model=Dict[str, Any])
def get_evt_tail_metrics(symbol: str) -> Dict[str, Any]:
    """Fetch Extreme Value Theory (EVT) GPD tail-fitting parameters and 99th percentile breakout VaR."""
    norm_sym = normalize_symbol(symbol)
    try:
        hist = get_history(norm_sym, period="3y")
        returns = hist["Close"].pct_change().dropna().values if hist is not None and not hist.empty else None
    except Exception:
        returns = None

    return EVTGPDEngine.fit_gpd_tail_exceedances(returns)


@router.post("/superstar-radar", response_model=Dict[str, Any])
def get_superstar_radar(payload: SuperstarRadarRequest) -> Dict[str, Any]:
    """Query multi-tier smart money radar (Individual HNIs, Domestic DIIs, Foreign FIIs)."""
    from app.services.strategies.shareholding_pattern import (
        query_superstar_radar,
        classify_smart_money_entity,
    )

    records_input = payload.sample_records
    source_mode = "CLIENT_SUPPLIED"
    if records_input is None:
        source_mode = "LIVE_DB_STORE"
        records_input = []
        try:
            from app.services.research_data import ResearchDataStore
            deals = ResearchDataStore().get_latest_bulk_deals_feed(smart_money_only=True, limit=250)
            for d in deals:
                cls_info = classify_smart_money_entity(str(d.get("client_name") or ""))
                tx_raw = str(d.get("transaction_type") or "BUY").upper()
                records_input.append({
                    "entity_name": d.get("smart_money_entity") or cls_info.get("display_name") or d.get("client_name"),
                    "client_name": d.get("client_name"),
                    "tier": cls_info.get("tier") or "INDIVIDUAL",
                    "action": "FRESH_ENTRY" if tx_raw == "BUY" else "EXIT_OR_SUB_1_PCT",
                    "transaction_type": tx_raw,
                    "deal_type": d.get("deal_type"),
                    "symbol": d.get("symbol"),
                    "deal_date": d.get("deal_date"),
                    "trade_price_inr": d.get("trade_price"),
                    "value_cr": d.get("value_cr"),
                    "source_name": d.get("source_name"),
                })
        except Exception:
            records_input = []

    radar_data = query_superstar_radar(
        tier=payload.tier,
        action=payload.action,
        sample_records=records_input,
    )
    records = radar_data.get("records", [])
    return {
        "status": "success",
        "source_mode": source_mode,
        "filter": {"tier": payload.tier, "action": payload.action},
        "count": len(records),
        "results": records,
        "radar_metadata": radar_data,
    }


@router.post("/superstar-reconstruct", response_model=Dict[str, Any])
def reconstruct_superstar_deals(payload: SuperstarReconstructRequest) -> Dict[str, Any]:
    """Reconstruct exact entry/exit/trim transactions and forensic attributions across filings and deals."""
    from app.services.strategies.shareholding_pattern import (
        reconstruct_superstar_transactions,
        attribute_smart_money_action,
    )

    stock_data = payload.stock_data
    current_price = None
    if isinstance(stock_data, dict):
        current_price = stock_data.get("current_price") or stock_data.get("cmp")
    if stock_data is None:
        stock_data = {}
        try:
            from app.services.data_ingestion.screener_connector import ScreenerCloudConnector
            from app.services.research_data import ResearchDataStore
            cf = ScreenerCloudConnector.get_company_fundamentals(payload.symbol)
            if isinstance(cf, dict):
                stock_data.update(cf)
                current_price = cf.get("current_price")
            ow = [
                s for s in ResearchDataStore().get_ownership_snapshots(payload.symbol, limit=8)
                if s.get("fii_pct") is not None or s.get("dii_pct") is not None
            ]
            if len(ow) >= 2:
                net_qoq = (
                    (float(ow[0].get("fii_pct") or 0.0) + float(ow[0].get("dii_pct") or 0.0))
                    - (float(ow[1].get("fii_pct") or 0.0) + float(ow[1].get("dii_pct") or 0.0))
                )
                stock_data["net_fii_dii_qoq_pct"] = round(net_qoq, 2)
        except Exception:
            pass

    recon_result = reconstruct_superstar_transactions(
        symbol=payload.symbol,
        current_holders=payload.current_holders,
        historical_holders=payload.historical_holders,
        bulk_deals=payload.bulk_deals,
        current_price=float(current_price) if current_price else None,
    )
    events = recon_result.get("events", [])
    for deal in events:
        inv = deal.get("investor_name") or deal.get("canonical_name") or ""
        act = deal.get("action") or ""
        deal["attribution"] = attribute_smart_money_action(
            symbol=payload.symbol,
            investor_name=inv,
            action=act,
            stock_data=stock_data,
            exec_price_inr=deal.get("split_adjusted_price_inr") or deal.get("trade_price_inr"),
            cmp_vs_exec_pct=deal.get("cmp_vs_exec_pct"),
        )
    return {
        "status": "success",
        "symbol": payload.symbol,
        "deals_count": len(events),
        "reconstructed_deals": events,
        "summary": recon_result,
    }


@router.post("/insider-warrant-radar", response_model=Dict[str, Any])
def audit_insider_and_warrants(payload: InsiderWarrantRequest) -> Dict[str, Any]:
    """Audit SEBI PIT Regulation 7(2) insider market flows and preferential warrant moneyness."""
    from app.services.strategies.insider_trading_radar import analyze_insider_and_warrant_intelligence
    return analyze_insider_and_warrant_intelligence(
        symbol=payload.symbol,
        pit_transactions=payload.pit_transactions,
        warrants=payload.warrants,
        current_market_price=payload.current_market_price,
        debt_to_equity=payload.debt_to_equity,
    )


class Phase215SovereignSieveRequest(BaseModel):
    symbol: str = Field(..., json_schema_extra={"example": "VMARC"})
    target_position_shares: float = Field(50000.0, json_schema_extra={"example": 50000.0})
    adtv_30d_shares: float = Field(80000.0, json_schema_extra={"example": 80000.0})
    free_float_shares: float = Field(1500000.0, json_schema_extra={"example": 1500000.0})
    volume_30d_shares: float = Field(2400000.0, json_schema_extra={"example": 2400000.0})
    market_cap_cr: float = Field(4000.0, json_schema_extra={"example": 4000.0})
    headline_pat_growth_yoy_pct: float = Field(-12.0, json_schema_extra={"example": -12.0})
    ebitda_margin_bps_change: float = Field(120.0, json_schema_extra={"example": 120.0})
    order_inflow_growth_yoy_pct: float = Field(25.0, json_schema_extra={"example": 25.0})
    exceptional_items: Optional[List[str]] = Field(None, json_schema_extra={"example": ["Tax re-assessment", "FX MTM"]})
    export_revenue_pct: float = Field(10.0, json_schema_extra={"example": 10.0})
    us_eu_revenue_share_pct: float = Field(5.0, json_schema_extra={"example": 5.0})


@router.post("/phase215-sovereign-sieve", response_model=Dict[str, Any])
def audit_phase215_sovereign_sieve(payload: Phase215SovereignSieveRequest) -> Dict[str, Any]:
    """Execute Phase 215 Circuit Liquidity, Concall Earnings Triage, and Export Geopolitical Sieve."""
    from app.services.microstructure.circuit_liquidity_sieve import CircuitLiquiditySieve
    from app.services.forensic.concall_earnings_triage import ConcallEarningsTriage
    from app.services.macro.export_geopolitical_sieve import ExportGeopoliticalSieve

    circuit_result = CircuitLiquiditySieve.evaluate_circuit_risk(
        symbol=payload.symbol,
        target_position_shares=payload.target_position_shares,
        adtv_30d_shares=payload.adtv_30d_shares,
        free_float_shares=payload.free_float_shares,
        volume_30d_shares=payload.volume_30d_shares,
        market_cap_cr=payload.market_cap_cr,
    )
    earnings_result = ConcallEarningsTriage.audit_earnings_reaction(
        symbol=payload.symbol,
        headline_pat_growth_yoy_pct=payload.headline_pat_growth_yoy_pct,
        ebitda_margin_bps_change=payload.ebitda_margin_bps_change,
        order_inflow_growth_yoy_pct=payload.order_inflow_growth_yoy_pct,
        exceptional_items_detected=payload.exceptional_items,
    )
    geopolitical_result = ExportGeopoliticalSieve.audit_geopolitical_vulnerability(
        symbol=payload.symbol,
        export_revenue_pct=payload.export_revenue_pct,
        us_eu_revenue_share_pct=payload.us_eu_revenue_share_pct,
    )

    return {
        "status": "success",
        "symbol": payload.symbol.upper(),
        "phase": "PHASE_215_SOVEREIGN_LIQUIDITY_TRIAGE",
        "circuit_liquidity": circuit_result,
        "concall_earnings_triage": earnings_result,
        "export_geopolitical": geopolitical_result,
    }



