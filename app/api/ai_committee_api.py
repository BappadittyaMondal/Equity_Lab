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
    """Run Simulated Master Investor Council (10 superstar investors & top fund managers) debate."""
    return VirtualInvestmentCommittee.evaluate_master_investor_council(
        symbol=payload.symbol,
        stock_data=payload.stock_data,
        requested_members=payload.requested_members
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
    from app.services.strategies.shareholding_pattern import query_superstar_radar
    radar_data = query_superstar_radar(
        tier=payload.tier,
        action=payload.action,
        sample_records=payload.sample_records,
    )
    records = radar_data.get("records", [])
    return {
        "status": "success",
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
    recon_result = reconstruct_superstar_transactions(
        symbol=payload.symbol,
        current_holders=payload.current_holders,
        historical_holders=payload.historical_holders,
        bulk_deals=payload.bulk_deals,
    )
    events = recon_result.get("events", [])
    for deal in events:
        inv = deal.get("investor_name") or deal.get("canonical_name") or ""
        act = deal.get("action") or ""
        deal["attribution"] = attribute_smart_money_action(
            symbol=payload.symbol,
            investor_name=inv,
            action=act,
            stock_data=payload.stock_data,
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


