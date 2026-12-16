"""Pydantic data schemas for request validation and response models.
"""

import uuid
from enum import Enum
from datetime import date, datetime, timezone
from typing import List, Dict, Any, Literal, Optional
from pydantic import BaseModel, Field, HttpUrl, ConfigDict, model_validator, field_validator


class ProbabilityType(str, Enum):
    """Institutional classification of probability-like quantitative outputs (§56)."""
    SCENARIO_INDEX = "SCENARIO_INDEX"                 # Qualitative ranking or diagnostic index
    HEURISTIC_CONFIDENCE = "HEURISTIC_CONFIDENCE"     # Rule-based score transformation
    EMPIRICAL_RATE = "EMPIRICAL_RATE"                 # Historical hit-rate frequency
    CALIBRATED_PROBABILITY = "CALIBRATED_PROBABILITY" # Statistically calibrated (Platt/Isotonic/Conformal)


class DecisionContext(BaseModel):
    """Immutable Execution and Point-in-Time Context for Quantitative Governance (§51)."""
    as_of: datetime = Field(default_factory=lambda: datetime.now(timezone.utc), description="Mandatory historical Point-in-Time timestamp")
    execution_id: str = Field(default_factory=lambda: str(uuid.uuid4()), description="Cryptographically unique execution trace ID")
    environment: Literal["LIVE_TRADING", "PAPER_SHADOW", "HISTORICAL_BACKTEST"] = Field(
        default="LIVE_TRADING", description="Operational environment"
    )
    allow_synthetic_fallback: bool = Field(
        default=False, description="Fail-closed policy: never fabricate synthetic Brownian price walks in backtests"
    )
    provider_snapshot_id: Optional[str] = Field(default=None, description="Immutable upstream market data snapshot hash")



class MetaHeader(BaseModel):
    source: str = Field(description="Name of the underlying market data feed/provider")
    as_of: str = Field(description="Timestamp in IST (Asia/Kolkata) when market data was generated")
    retrieved_at: str = Field(description="Timestamp in IST when backend fetched the data")
    market_data_type: str = Field(description="'realtime', 'delayed', or 'end_of_day'")
    stale: bool = Field(default=False, description="True if data is older than expected TTL")
    limitations: List[str] = Field(default_factory=list, description="Explicit limits, disclaimers, or notices")


class TickerQuoteResponse(BaseModel):
    symbol: str
    exchange: str = "NSE"
    currency: str = "INR"
    price: Optional[float] = None
    previous_close: Optional[float] = None
    change: Optional[float] = None
    change_percent: Optional[float] = None
    fifty_two_week_high: Optional[float] = None
    fifty_two_week_low: Optional[float] = None
    market_cap: Optional[float] = None
    pe_ratio: Optional[float] = None
    volume: Optional[int] = None
    meta: Optional[MetaHeader] = None



class MarketRegimeResponse(BaseModel):
    vix_level: float
    regime: str
    score: int
    a2_suitability: str
    observation: str
    nifty_spot: Optional[float] = None
    meta: MetaHeader


class ComparisonRequest(BaseModel):
    symbols: List[str] = Field(..., min_length=2, max_length=5, description="2 to 5 stock ticker symbols")
    period: str = Field(default="1y", description="Analysis period (e.g. 3m, 6m, 1y, 2y)")
    benchmark: str = Field(default="^NSEI", description="Benchmark index symbol (default ^NSEI for Nifty 50)")
    as_of: Optional[str] = Field(default=None, description="Optional Point-in-Time reference boundary (YYYY-MM-DD)")
    metrics: List[str] = Field(
        default=["price_return", "volatility", "drawdown", "pe", "market_cap"],
        description="List of requested metrics"
    )
    intent: Optional[str] = Field(
        default=None,
        description="Optional strategic archetype (e.g. SIP_COMPOUNDER, SWING_POSITIONAL, MULTIBAGGER, TURNAROUND)"
    )


class ComparisonResponse(BaseModel):
    symbols: List[str]
    period: str
    benchmark: str
    benchmark_return_pct: Optional[float] = None
    metrics_data: Dict[str, Dict[str, Any]]
    formula_explanations: Dict[str, str]
    score_breakdown: Optional[Dict[str, Dict[str, Any]]] = None
    pairwise_correlations: Optional[Dict[str, float]] = None
    correlation_degrees_of_freedom: Optional[Dict[str, Any]] = None
    intent_conditioned_ranking: Optional[Dict[str, Any]] = None
    cross_sector_comparison_notes: Optional[List[str]] = None
    disclaimer: str
    meta: MetaHeader



class ReturnProbabilityRequest(BaseModel):
    symbol: str = Field(..., description="Stock symbol (e.g. RELIANCE, TCS)")
    horizon_days: int = Field(default=30, ge=1, le=1825, description="Holding period in trading days (up to 5 years)")
    return_threshold_pct: float = Field(default=5.0, description="Target return threshold percentage (e.g. 5.0 for 5%)")
    method: Literal["historical_empirical", "bootstrap"] = Field(default="historical_empirical")
    as_of: Optional[str] = Field(default=None, description="Optional Point-in-Time cutoff timestamp (YYYY-MM-DD)")


class ReturnProbabilityResponse(BaseModel):
    symbol: str
    horizon_days: int
    return_threshold_pct: float
    method: str
    probability_above_threshold_pct: float
    probability_negative_return_pct: float
    median_return_pct: float
    percentiles: Dict[str, float]  # P5, P25, P50, P75, P95
    conformal_prediction_interval_90: Optional[Dict[str, float]] = Field(default=None, description="Non-parametric 90% conformal prediction interval bounds [lower_bound_pct, upper_bound_pct]")
    target_coverage_pct: float = Field(default=90.0, description="Target coverage rate for distribution-free empirical dispersion interval")
    coverage_guarantee: bool = Field(default=False, description="Whether finite-sample conformal guarantee holds under exchangeability")
    conformal_coverage_guarantee_pct: float = Field(default=90.0, description="[DEPRECATED ALIAS] Preserved for backward compatibility")
    conformal_risk_tier: Optional[Dict[str, Any]] = Field(default=None, description="Certified confidence tier based on numeric conformal interval width")
    coverage_nature: Optional[str] = Field(default="EMPIRICAL_IN_SAMPLE_DISPERSION", description="Nature of coverage: empirical in-sample dispersion or finite-sample holdout calibration")
    is_finite_sample_guaranteed: Optional[bool] = Field(default=False, description="True only if verified against an exchangeable holdout calibration dataset under i.i.d.")
    sample_size: int
    observation_window: Dict[str, str]  # start_date, end_date
    assumptions: List[str]
    warnings: List[str]
    meta: MetaHeader


class OptionsA2Request(BaseModel):
    underlying: str = Field(default="^NSEI", description="Index or ticker symbol (e.g. ^NSEI, RELIANCE)")
    expiry: str = Field(default="0-DTE", description="Expiry label (e.g. 0-DTE, Weekly)")
    spot_price: Optional[float] = Field(default=None, gt=0, description="Current spot price. If None, fetched live.")
    lower_strike: Optional[float] = Field(default=None, gt=0, description="Short Put strike price.")
    upper_strike: Optional[float] = Field(default=None, gt=0, description="Short Call strike price.")
    call_premium: Optional[float] = Field(default=None, ge=0, description="Call option premium collected")
    put_premium: Optional[float] = Field(default=None, ge=0, description="Put option premium collected")
    lot_size: int = Field(default=25, gt=0, description="Contract lot size (Nifty default 25)")
    risk_limit_amount: Optional[float] = Field(default=None, gt=0, description="Max total risk capital allocation")

    @model_validator(mode="before")
    @classmethod
    def alias_symbol_and_strikes(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "symbol" in data and "underlying" not in data:
                data["underlying"] = data["symbol"]
            if "strike_price" in data and not data.get("lower_strike") and not data.get("upper_strike"):
                data["lower_strike"] = data["strike_price"]
                data["upper_strike"] = data["strike_price"]
        return data


class OptionsA2Response(BaseModel):
    underlying: str
    expiry: str
    spot_price: float
    lower_strike: float
    upper_strike: float
    total_credit_per_lot: float
    max_profit: float
    max_loss: float
    breakeven_lower: float
    breakeven_upper: float
    probability_of_profit_empirical_pct: float
    expected_value_per_lot: float
    risk_reward_ratio: float
    estimated_margin_required: float
    recommended_max_lots: Optional[int] = None
    payoff_curve: List[Dict[str, float]]
    risk_warnings: List[str]
    meta: MetaHeader


class StrategyModule(BaseModel):
    id: str
    name: str
    category: str
    description: str
    status: str  # "production" or "coming_soon"
    required_inputs: List[str]
    universe: str
    metrics: List[str]
    risk_warnings: List[str]
    methodology: str


class StrategyRunRequest(BaseModel):
    symbol: Optional[str] = Field(default="RELIANCE", description="Ticker symbol if running single-stock diagnostic")
    universe: Optional[str] = Field(default="NSE500", description="Universe identifier")
    parameters: Optional[Dict[str, Any]] = Field(default_factory=dict)
    as_of: Optional[datetime] = Field(default=None, description="Point-in-time evaluation timestamp for historical backtesting")
    query_intent: Optional[str] = Field(default=None, description="Request-scoped investment query intent (TURNAROUND, SIP_COMPOUNDER, etc.)")
    query_text: Optional[str] = Field(default=None, description="Natural language user query string for intent classification")
    visual_features: Optional[Dict[str, Any]] = Field(default=None, description="Structured visual chart features for multimodal verification")


class StrategyRunResponse(BaseModel):
    strategy_id: str
    strategy_name: str
    status: str
    executed_at: str
    symbol: Optional[str] = None
    passed_gates: bool
    results: Dict[str, Any]
    metrics: Dict[str, Any]
    risk_warnings: List[str]
    disclaimer: str
    probability_type: Optional[ProbabilityType] = Field(default=ProbabilityType.HEURISTIC_CONFIDENCE, description="Typed evidentiary classification of probability outputs")
    meta: MetaHeader


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=500, description="Research prompt or query")
    mode: Optional[str] = Field(default="Quick", description="Query mode: Quick, Research, Technical, Fundamental")
class QueryResponse(BaseModel):
    """Response model for AI query endpoint.

    Mirrors the fields returned by `process_llm_query`.
    """
    query: str = Field(..., description="Original research prompt")
    mode: str = Field(default="Quick", description="Query mode used")
    reply: str = Field(..., description="Narrative response or deterministic fallback")
    provider: str = Field(..., description="LLM provider or deterministic engine identifier")
    meta: MetaHeader = Field(..., description="Metadata header with source and timestamps")
    disclaimer: str = Field(..., description="Legal disclaimer for the response")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "query": "Show revenue growth for RELIANCE",
                "mode": "Quick",
                "reply": "Revenue grew 12% YoY over the last quarter...",
                "provider": "Google Gemini 1.5 Flash",
                "meta": {
                    "source": "IERL Market Data",
                    "as_of": "2026-08-16T09:00:00+05:30",
                    "retrieved_at": "2026-08-16T09:00:05+05:30",
                    "market_data_type": "realtime",
                    "stale": False,
                    "limitations": []
                },
                "disclaimer": "AI research assistant readout for educational/research purposes. Not investment advice."
            }
        }
    )


class SynthesizedEquitySnapshot(BaseModel):
    symbol: str
    consensus_price: Optional[float] = None
    consensus_pe: Optional[float] = None
    adjusted_price: Optional[float] = None
    adjusted_pe: Optional[float] = None
    anomaly_flags: List[str] = Field(default_factory=list, description="List of detected anomalies, e.g., price conflict, missing data")
    data_confidence_score: float = Field(default=1.0, description="Confidence score (0-1) for synthesized data")
    meta: MetaHeader



# Point-in-time research data contracts. A financial fact is never overwritten:
# corrections are ingested as a later observation with its own source/date.
FinancialMetric = Literal[
    "revenue", "ebitda", "ebit", "pat", "eps", "cfo", "fcf", "roce",
    "roic", "roe", "operating_margin", "net_debt", "gross_debt", "order_book",
    "capacity", "capacity_utilisation", "receivables", "inventory",
    "working_capital", "capex", "cash",
]
PeriodType = Literal["quarterly", "annual", "ttm"]
StatementScope = Literal["consolidated", "standalone"]
EventType = Literal[
    "capacity_expansion", "capacity_commissioned", "order_won", "order_cancelled",
    "new_customer", "new_segment", "new_geography", "management_guidance",
    "guidance_outcome", "debt_reduction", "promoter_transaction", "governance_alert",
    "large_contract", "acquisition", "strategic_partnership", "export_expansion",
    "regulatory_approval",
]
CorporateActionType = Literal[
    "split", "bonus", "rights", "dividend", "buyback", "merger",
    "demerger", "preferential_issue", "qip", "warrants", "dilution",
]
DocumentType = Literal[
    "annual_report", "quarterly_results", "investor_presentation",
    "concall_transcript", "exchange_filing", "corporate_announcement",
]


class CompanyUpsertRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=30)
    legal_name: str = Field(..., min_length=2, max_length=250)
    sector: Optional[str] = Field(default=None, max_length=120)
    industry: Optional[str] = Field(default=None, max_length=120)


class CompanyResponse(BaseModel):
    symbol: str
    legal_name: str
    sector: Optional[str] = None
    industry: Optional[str] = None
    created_at: datetime


class FinancialObservationIn(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=30)
    metric: FinancialMetric
    value: float
    unit: str = Field(..., min_length=1, max_length=32, description="For example INR_CRORE, INR, PERCENT, or COUNT.")
    currency: Optional[str] = Field(default="INR", min_length=3, max_length=3)
    period_end: date
    period_type: PeriodType
    statement_scope: StatementScope = "consolidated"
    published_at: datetime = Field(description="When this value first became public; used to prevent look-ahead bias.")
    source_name: str = Field(..., min_length=2, max_length=120)
    source_url: HttpUrl
    source_reference: Optional[str] = Field(default=None, max_length=250, description="Filing page, table, or document identifier.")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    source_tier: Optional[str] = Field(default=None, description="Data provenance tier: Tier A (Regulatory), Tier B (Primary API), Tier C (Aggregated), Tier D (Unverified)")
    notes: Optional[str] = Field(default=None, max_length=2000)


class FinancialObservationResponse(FinancialObservationIn):
    id: int
    ingested_at: datetime


class BusinessEventIn(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=30)
    event_type: EventType
    announced_at: datetime = Field(description="When the event became public.")
    effective_date: Optional[date] = Field(default=None, description="Known or expected business-effective date.")
    title: str = Field(..., min_length=3, max_length=300)
    summary: str = Field(..., min_length=10, max_length=4000)
    value: Optional[float] = None
    unit: Optional[str] = Field(default=None, max_length=32)
    source_name: str = Field(..., min_length=2, max_length=120)
    source_url: HttpUrl
    source_reference: Optional[str] = Field(default=None, max_length=250)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class BusinessEventResponse(BusinessEventIn):
    id: int
    ingested_at: datetime


class CorporateActionIn(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=30)
    action_type: CorporateActionType
    ratio_numerator: Optional[float] = Field(default=None, description="E.g., 5 for 5:1 split or 1:2 bonus")
    ratio_denominator: Optional[float] = Field(default=None, description="E.g., 1 for 5:1 split")
    amount_per_share: Optional[float] = Field(default=None, description="Dividend amount or buyback price")
    ex_date: date = Field(description="Ex-action date")
    record_date: Optional[date] = Field(default=None)
    announced_at: datetime = Field(description="Filing announcement timestamp")
    source_name: str = Field(..., min_length=2, max_length=120)
    source_url: HttpUrl
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class CorporateActionResponse(CorporateActionIn):
    id: int
    ingested_at: datetime
    adjustment_factor: float = 1.0


class OwnershipSnapshotIn(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=30)
    period_end: date = Field(description="Quarter end date (e.g. 2024-03-31)")
    promoter_pct: float = Field(..., ge=0.0, le=100.0)
    fii_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    dii_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    mutual_fund_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    insurance_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    public_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    aif_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    promoter_pledge_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    published_at: datetime = Field(description="Timestamp when filing became public")
    source_name: str = Field(..., min_length=2, max_length=120)
    source_url: HttpUrl
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class OwnershipSnapshotResponse(OwnershipSnapshotIn):
    id: int
    ingested_at: datetime


class DocumentMetadataIn(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=30)
    document_type: DocumentType
    title: str = Field(..., min_length=3, max_length=300)
    financial_period: Optional[str] = Field(default=None, max_length=30, description="E.g., FY2024 or Q3FY24")
    document_date: date
    publication_date: datetime = Field(description="When document was published")
    source_name: str = Field(..., min_length=2, max_length=120)
    source_url: HttpUrl
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    metadata_json: Optional[Dict[str, Any]] = Field(default_factory=dict)


class DocumentMetadataResponse(DocumentMetadataIn):
    id: int
    ingested_at: datetime


class MarketDailySnapshotIn(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=30)
    trading_date: date
    open_price: float = Field(..., gt=0)
    high_price: float = Field(..., gt=0)
    low_price: float = Field(..., gt=0)
    close_price: float = Field(..., gt=0)
    volume: int = Field(..., ge=0)
    delivery_volume: Optional[int] = Field(default=None, ge=0)
    delivery_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    market_cap: Optional[float] = Field(default=None, ge=0)
    published_at: datetime = Field(description="When data became publicly available")
    source_name: str = Field(default="NSE/BSE Data Feed", max_length=120)
    source_url: HttpUrl = Field(default="https://www.nseindia.com")


class MarketDailySnapshotResponse(MarketDailySnapshotIn):
    id: int
    adj_close_price: float
    adjustment_factor: float
    ingested_at: datetime


class CompanyTimelineResponse(BaseModel):
    company: CompanyResponse
    as_of: Optional[datetime] = Field(default=None, description="Only records public by this timestamp are included.")
    financial_observations: List[FinancialObservationResponse]
    business_events: List[BusinessEventResponse]
    corporate_actions: List[CorporateActionResponse] = Field(default_factory=list)
    ownership_snapshots: List[OwnershipSnapshotResponse] = Field(default_factory=list)
    document_metadata: List[DocumentMetadataResponse] = Field(default_factory=list)
    meta: MetaHeader


class GrowthInflectionResponse(BaseModel):
    symbol: str
    executed_at: str
    growth_inflection_score: float = Field(..., ge=0.0, le=100.0)
    stage: Literal["Early", "Developing", "Confirmed", "Exhausting", "Insufficient Data"]
    heuristic_confidence: float = Field(..., ge=0.0, le=100.0, description="Rule-based confidence estimate, not a statistically calibrated probability.")
    evidence: List[str]
    metrics_summary: Dict[str, Any]
    meta: MetaHeader


class TurnaroundStageResponse(BaseModel):
    symbol: str
    executed_at: str
    turnaround_score: float = Field(..., ge=0.0, le=100.0)
    current_stage: str
    turnaround_stage_score_pct: float = Field(default=0.0, ge=0.0, le=100.0, description="Deterministic multi-stage turnaround progression index score")
    success_probability_pct: float = Field(..., ge=0.0, le=100.0, description="Legacy alias for turnaround_stage_score_pct")
    calibration_status: str = Field(default="HEURISTIC_SCORE_NOT_EMPIRICALLY_CALIBRATED", description="Calibration disclosure")
    probability_type: Optional[ProbabilityType] = Field(default=ProbabilityType.SCENARIO_INDEX, description="Classification: diagnostic scenario index")
    false_turnaround_risk: Literal["LOW", "MODERATE", "HIGH", "CRITICAL", "UNKNOWN"]
    evidence: List[str]
    metrics_summary: Dict[str, Any]
    meta: MetaHeader


class GrowthMarketGapResponse(BaseModel):
    symbol: str
    executed_at: str
    business_growth_score: float = Field(..., ge=0.0, le=100.0)
    market_recognition_score: float = Field(..., ge=0.0, le=100.0)
    growth_recognition_gap: float
    gap_classification: Literal["HIGH_ARBITRAGE", "BALANCED", "PRICED_IN", "OVERVALUED", "INSUFFICIENT_DATA"]
    potential_rerating_score: float = Field(..., ge=0.0, le=100.0)
    cagr_comparison: Dict[str, Optional[float]]
    evidence: List[str]
    meta: MetaHeader


class GovernanceQualityResponse(BaseModel):
    symbol: str
    executed_at: str
    governance_score: float = Field(..., ge=0.0, le=100.0)
    governance_grade: Literal["EXCELLENT", "GOOD", "ADEQUATE", "POOR", "UNKNOWN"]
    accounting_hygiene_flag: Literal["PASS", "WARNING", "FAIL", "UNKNOWN"]
    promoter_pledge_risk: Literal["LOW", "MODERATE", "HIGH", "CRITICAL", "UNKNOWN"]
    promoter_holding_pct: Optional[float] = None
    promoter_pledge_pct: Optional[float] = None
    cfo_pat_ratio: Optional[float] = None
    evidence: List[str]
    metrics_summary: Dict[str, Any]
    meta: MetaHeader



class ExpectationGapResponse(BaseModel):
    symbol: str
    executed_at: str
    market_implied_growth: float
    internal_forecast_growth: float
    expectation_gap: float
    gap_classification: Literal[
        "POSITIVE_EXPECTATION_GAP",
        "BALANCED_EXPECTATION",
        "NEGATIVE_EXPECTATION_GAP",
        "DATA_INSUFFICIENT"
    ]
    heuristic_confidence: float = Field(..., ge=0.0, le=100.0, description="Rule-based confidence estimate, not a statistically calibrated probability.")
    data_insufficient: bool = False
    evidence: List[str]
    cagr_components: Dict[str, Optional[float]]
    meta: MetaHeader


class MultibaggerScreenerResponse(BaseModel):
    symbol: str
    executed_at: str
    multibagger_score: float = Field(..., ge=0.0, le=100.0)
    conviction_category: Literal[
        "HIGH_CONVICTION_EARLY_MULTIBAGGER",
        "HIGH_GROWTH_REVALUATION_CANDIDATE",
        "SPECULATIVE_TURNAROUND",
        "MONITOR_LIST",
        "AVOID_OR_HIGH_RISK",
        "INSUFFICIENT_DATA"
    ]
    heuristic_confidence: float = Field(..., ge=0.0, le=100.0, description="Rule-based confidence estimate, not a statistically calibrated probability.")
    key_drivers: List[str]
    key_risks: List[str]
    component_scores: Dict[str, Any]
    meta: MetaHeader


class GrowthArbitrageResponse(BaseModel):
    symbol: str
    executed_at: str
    current_price: float
    pe_ratio: float
    expected_growth_rate: float
    market_implied_growth: float
    growth_arbitrage_gap: float
    intrinsic_value_dcf: float
    fair_value_range: Dict[str, float]  # bear_case, base_case, bull_case, margin_of_safety_pct
    composite_score: float = Field(..., ge=0.0, le=100.0)
    recommendation: Literal["STRONG_BUY", "BUY", "ACCUMULATE", "HOLD", "AVOID"]
    risk_rating: Literal["LOW", "MEDIUM", "HIGH", "EXTREME"]
    pillar_scores: Dict[str, float]
    horizon_forecasts: Dict[str, Dict[str, float]]
    key_drivers: List[str]
    key_risks: List[str]
    disclaimer: str
    meta: MetaHeader


class WatchlistItemRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=30)
    company_name: Optional[str] = Field(default="")
    target_price: Optional[float] = Field(default=0.0)
    notes: Optional[str] = Field(default="")


class WatchlistItemResponse(BaseModel):
    id: int
    symbol: str
    company_name: Optional[str] = ""
    target_price: Optional[float] = 0.0
    notes: Optional[str] = ""
    added_at: str
    current_price: Optional[float] = None
    change_percent: Optional[float] = None
    pe_ratio: Optional[float] = None


class WatchlistListResponse(BaseModel):
    items: List[WatchlistItemResponse]
    count: int


class ExecutiveDecisionCard(BaseModel):
    """Executive 3-Bullet Decision Card synthesizing action, key drivers/risks, and guardrails (§101)."""
    fiduciary_action: str = Field(..., description="Action verdict: Strong Buy, Buy, Accumulate, Watch, Avoid, etc.")
    primary_horizon: str = Field(..., description="Primary strategy horizon: e.g. 3D-30D Tactical Swing, 1-3Y Turnaround, 3-10Y Compounder")
    conviction_tier: str = Field(..., description="Conviction tier: Confirmed, Model-dependent, Contested")
    top_conviction_drivers: List[str] = Field(default_factory=list, description="Top positive conviction drivers / operational catalysts")
    primary_invalidation_threat: str = Field(..., description="Top 1 forensic, valuation, or structural risk threat")
    execution_guardrails: Dict[str, Any] = Field(
        default_factory=dict,
        description="Actionable guardrails: position_sizing_pct, stop_loss, target_price, rrr, review_trigger"
    )


class ConvictionCall(BaseModel):
    """Arbitrated decision for a ticker."""
    symbol: str
    verdict: Literal["Strong Buy", "Buy", "Accumulate", "Watch", "Avoid", "ABSTAIN"]
    conviction_score: int = Field(..., ge=0, le=100)
    primary_thesis: str
    contributing_engines: List[str] = []
    contradicting_engines: List[str] = []
    confidence_tier: Literal["Confirmed", "Model-dependent", "Contested"] = "Model-dependent"
    consensus_view: Optional[str] = Field(default=None, description="Current consensus/market pricing view")
    variant_view: Optional[str] = Field(default=None, description="Independent internal research thesis / variant perception")
    supporting_evidence: Optional[List[str]] = Field(default=None, description="Empirical evidence supporting variant view")
    invalidation_condition: Optional[str] = Field(default=None, description="Specific measurable condition that invalidates thesis")
    catalyst_timing: Optional[str] = Field(default=None, description="Estimated timing horizon for catalyst re-rating")
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="UTC timestamp when the conviction was generated",
    )
    data_backed: bool = Field(default=False, description="True if based on empirical ResearchDataStore observations (confidence >= 0.3)")
    ml_outperformance_probability: Optional[float] = Field(default=None, description="Scikit-Learn baseline estimated probability of benchmark outperformance (0.0 to 1.0)")
    is_ml_fallback: Optional[bool] = Field(default=None, description="True if ml_outperformance_probability was computed from a heuristic fallback formula")
    ml_sample_count: Optional[int] = Field(default=None, description="Training sample count for active ML model")
    evidence_coverage_pct: float = Field(default=100.0, description="Percentage of standard category evidence clusters available (0.0 to 100.0)")
    decision_manifest: Optional[Dict[str, Any]] = Field(default=None, description="Immutable Decision Run Manifest containing run_id, dataset lineage, and config hash")
    evidence_clusters: Optional[Dict[str, Any]] = Field(default=None, description="Independent evidence cluster score breakdown")
    executive_decision_card: Optional[ExecutiveDecisionCard] = Field(
        default=None,
        description="Executive 3-Bullet Decision Card synthesizing action, key drivers/risks, and guardrails"
    )
    disclaimer: str = Field(
        default="Quantitative research report generated for decision support. Not personalized investment advice under SEBI regulations.",
        description="Regulatory disclaimer string"
    )


class ThesisDriftEvent(BaseModel):
    """Logged when a symbol's conviction_score moves > 15 points or verdict changes."""
    symbol: str
    old_score: int
    new_score: int
    delta: int
    old_verdict: str
    new_verdict: str
    triggering_engines: List[str] = []
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

class PortfolioSnapshot(BaseModel):
    """Aggregated view of all watch‑list symbols."""
    average_score: float
    verdict_counts: Dict[str, int]
    symbols: Dict[str, ConvictionCall]
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class LifecycleState(BaseModel):
    """Lifecycle state machine representation for a company."""
    symbol: str
    previous_stage: Optional[str] = None
    current_stage: str = Field(..., description="E.g. DISCOVERY, TURNAROUND, RECOVERY, GROWTH_INFLECTION, EARNINGS_ACCELERATION, RECOGNITION, RERATING, MATURE_GROWTH, DECELERATION, BREAKDOWN")
    transition_date: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    transition_reason: str
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    supporting_evidence: List[str] = Field(default_factory=list)


class ThesisMonitor(BaseModel):
    """Tracks thesis state and conditions for a symbol."""
    symbol: str
    why_buy: str
    growth_drivers: List[str] = Field(default_factory=list)
    catalysts: List[str] = Field(default_factory=list)
    risks: List[str] = Field(default_factory=list)
    thesis_conditions: List[str] = Field(default_factory=list)
    invalidation_conditions: List[str] = Field(default_factory=list)
    thesis_state: Literal["STRENGTHENING", "STABLE", "WEAKENING", "BROKEN"] = "STABLE"
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class MetricTrend(BaseModel):
    """Multi-period financial metric trend classification."""
    metric_name: str
    current: Optional[float] = None
    prev_quarter: Optional[float] = None
    prev_year: Optional[float] = None
    trend_3y: Optional[float] = None
    trend_5y: Optional[float] = None
    classification: Literal["improving", "stable", "accelerating", "decelerating", "recovering", "deteriorating", "broken"] = "stable"


class ContradictionReport(BaseModel):
    """Structured Bull vs Bear debate with severity-weighted contradictions.

    Phase 3 upgrade: Full evidence-based debate, not just positive/negative lists.
    """
    symbol: str
    # Legacy fields (preserved for backward compatibility)
    primary_positives: List[str] = Field(default_factory=list)
    primary_negatives: List[str] = Field(default_factory=list)
    key_contradiction: Optional[str] = None
    decision_impact: str = ""

    # Phase 3 additions
    bull_case: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Top 3 supporting engines with cited evidence"
    )
    bear_case: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Top 3 contradicting engines with cited evidence"
    )
    falsification_conditions: List[str] = Field(
        default_factory=list,
        description="2–3 specific measurable conditions that would invalidate the thesis"
    )
    contradiction_severity: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] = "LOW"
    net_evidence_balance: Optional[str] = None  # e.g. "BULLISH_DOMINANT", "CONTESTED", "BEARISH_DOMINANT"
    debate_generated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class SystemAlert(BaseModel):
    """Lightweight event-driven alert notification."""
    id: Optional[int] = None
    symbol: str
    event_type: str = Field(..., description="E.g. SCORE_CHANGE, LIFECYCLE_TRANSITION, THESIS_WEAKENING, THESIS_BROKEN, GOVERNANCE_WARNING")
    severity: Literal["INFO", "WARNING", "CRITICAL"] = "INFO"
    details: str
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


# =====================================================================
# Phase 1 — Data Foundation Schemas
# =====================================================================

class RegimeClassification(BaseModel):
    """Market regime classification based on VIX, trend, and breadth."""
    regime: Literal["CALM", "ELEVATED", "VOLATILE", "CRISIS"] = "CALM"
    vix_level: Optional[float] = None
    nifty_200dma_distance_pct: Optional[float] = None
    fii_net_flow_direction: Optional[Literal["INFLOW", "OUTFLOW", "NEUTRAL"]] = None
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    determined_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    evidence: List[str] = Field(default_factory=list)


class MacroContext(BaseModel):
    """Macro-economic context provided to every analysis engine."""
    regime: RegimeClassification = Field(default_factory=RegimeClassification)
    nifty_level: Optional[float] = None
    india_vix: Optional[float] = None
    rbi_repo_rate: float = Field(default=6.5, description="RBI repo rate (manual override)")
    usd_inr: Optional[float] = None
    ten_year_gsec_yield: Optional[float] = None
    risk_free_rate: float = Field(default=7.0, description="10Y G-Sec yield or default 7%")
    as_of: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class SectorProfile(BaseModel):
    """Sector-relative context for a company."""
    sector: Optional[str] = None
    industry: Optional[str] = None
    sector_median_pe: Optional[float] = None
    sector_median_pb: Optional[float] = None
    sector_median_roe: Optional[float] = None
    sector_avg_revenue_growth_pct: Optional[float] = None
    company_pe_vs_sector: Optional[str] = None  # "PREMIUM", "DISCOUNT", "INLINE"
    peer_symbols: List[str] = Field(default_factory=list)


class DataQualityReport(BaseModel):
    """Data quality assessment attached to every engine output."""
    quarters_available: int = 0
    has_ownership_data: bool = False
    has_corporate_events: bool = False
    latest_financial_date: Optional[str] = None
    data_freshness_days: Optional[int] = None
    source_credibility_avg: float = Field(default=0.0, ge=0.0, le=1.0)
    grade: Literal["A", "B", "C", "D", "F"] = "F"
    warnings: List[str] = Field(default_factory=list)

    @classmethod
    def compute_grade(cls, quarters: int, has_ownership: bool, credibility: float) -> str:
        score = min(quarters, 12) * 5  # max 60 from quarters
        score += 15 if has_ownership else 0
        score += int(credibility * 25)  # max 25 from credibility
        if score >= 80:
            return "A"
        elif score >= 60:
            return "B"
        elif score >= 40:
            return "C"
        elif score >= 20:
            return "D"
        return "F"


class SourceCredibility(BaseModel):
    """Standard credibility tiers for data sources."""
    BSE_FILING: float = 1.0
    NSE_FILING: float = 1.0
    ANNUAL_REPORT: float = 0.95
    SCREENER_IN: float = 0.85
    YFINANCE: float = 0.75
    NEWS_ARTICLE: float = 0.60
    AI_GENERATED: float = 0.30
    UNKNOWN: float = 0.50


# ─────────────────────────────────────────────────────────────────────────────
# Phase 4 — Layer 14: Explainability & Audit Layer
# ─────────────────────────────────────────────────────────────────────────────

class EngineOutputRecord(BaseModel):
    """Single engine output stored inside a DecisionAuditTrail.

    Answers: Which engine? What score? What evidence? How confident?
    What data quality? Is data real or insufficient?
    """
    engine_id: str
    engine_name: str = ""
    category: str = ""                   # FUNDAMENTAL / TECHNICAL / VALUATION / FORENSIC / MACRO
    verdict: Literal["Buy", "Avoid"] = "Avoid"
    passed_gates: bool = False
    score_0_100: Optional[float] = None  # Normalised score if available
    confidence_pct: int = 50
    data_status: str = "unknown"         # "production" | "data_insufficient" | "error"
    evidence: List[str] = Field(default_factory=list)
    data_quality_grade: str = "C"        # A/B/C/D/F
    regime_at_execution: str = "CALM"


class DecisionAuditTrail(BaseModel):
    """Complete, persisted audit trail for every conviction call.

    Answers every institutional question:
      WHY?         → why_this_verdict + engine_outputs
      WHAT?        → engine_outputs[n].evidence
      WHEN?        → timestamp + engine_outputs[n] (per-engine time)
      CONFIDENCE?  → confidence_decomposition
      INVALIDATION?→ falsification_conditions
      DATA SOURCE? → data_lineage

    Persisted to SQLite for historical comparison queries.
    """
    id: Optional[int] = None
    symbol: str
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    model_version: str = "0.4.0"

    # Engine outputs (full scored record from each engine)
    engine_outputs: List[EngineOutputRecord] = Field(default_factory=list)

    # Macro context at time of decision
    macro_regime: str = "CALM"
    india_vix_at_decision: Optional[float] = None

    # Contradiction summary (from Phase 3 debate engine)
    contradiction_severity: str = "LOW"
    net_evidence_balance: Optional[str] = None
    bull_engine_ids: List[str] = Field(default_factory=list)
    bear_engine_ids: List[str] = Field(default_factory=list)

    # Prediction summary (from Phase 4 prediction engine)
    expected_return_1y_pct: Optional[float] = None
    expected_return_3y_pct: Optional[float] = None
    confidence_composite_pct: Optional[float] = None
    catalyst_count: int = 0

    # Final verdict
    final_score: int = 0
    final_verdict: Literal["Strong Buy", "Buy", "Accumulate", "Watch", "Avoid", "ABSTAIN"] = "Watch"
    governance_veto_applied: bool = False

    # Explainability (Layer 14 core outputs)
    why_this_verdict: str = ""
    falsification_conditions: List[str] = Field(default_factory=list)

    # Data lineage: source → timestamp → confidence for key inputs
    data_lineage: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Traceable source chain for each key data input"
    )

    # Cryptographic immutability (Phase 4 / BRAIN-06 tamper-proof ledger)
    record_hash: Optional[str] = Field(default=None, description="SHA-256 hash of canonical audit payload chained with prev_record_hash")
    prev_record_hash: Optional[str] = Field(default=None, description="SHA-256 hash of previous audit record in immutable ledger")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "symbol": "RELIANCE",
                "final_verdict": "Buy",
                "final_score": 72,
                "why_this_verdict": "Verdict BUY (72/100): (1) E1 Growth Inflection 78/100 — Revenue +23% YoY. (2) C9 Reverse DCF — modest expectations priced in. No forensic red flags.",
                "falsification_conditions": [
                    "Thesis invalidated if revenue growth falls below 10% YoY",
                    "Thesis invalidated if D/E exceeds 0.5x",
                ]
            }
        }
    )



class QualityGrowthConditionResult(BaseModel):
    """Detailed audit trail for a single screening condition in the Quality-Growth filter."""
    condition_id: str
    description: str
    threshold: str
    actual_value: Optional[Any] = None
    status: Literal["PASS", "FAIL", "DATA_UNAVAILABLE", "NOT_APPLICABLE"] = "DATA_UNAVAILABLE"
    as_of_date: Optional[str] = None
    source: str = "ResearchDataStore"
    notes: Optional[str] = None


class QualityGrowthScreenResponse(BaseModel):
    """Structured pre-filter output for Quality-Growth candidate screening (28 conditions)."""
    symbol: str
    screening_status: Literal["PASS", "FAIL", "DATA_UNAVAILABLE"] = "FAIL"
    total_conditions: int = 28
    conditions_passed: int = 0
    conditions_failed: int = 0
    conditions_unavailable: int = 0
    condition_results: List[QualityGrowthConditionResult] = Field(default_factory=list)
    quality_growth_profile: Dict[str, Any] = Field(default_factory=dict)
    meta: MetaHeader


# ─────────────────────────────────────────────────────────────────────────────
# Gap Closure Schemas — Scorecard Matrix, CAGR Sensitivity, Swing Alerts
# ─────────────────────────────────────────────────────────────────────────────

class ScorecardScores(BaseModel):
    business_quality: str = Field(..., description="Business quality score (e.g. 8.5/10)")
    growth_potential: str = Field(..., description="Growth potential score (e.g. 9.0/10)")
    optionality_15x: str = Field(..., description="15x optionality score (e.g. 8.5/10)")
    risk_score: str = Field(..., description="Risk score (e.g. 8.0/10)")
    overall_score: int = Field(..., ge=0, le=100)


class ScorecardProbabilities(BaseModel):
    prob_1y: str = Field(default="N/A", description="1-year return probability")
    prob_2y: str = Field(default="N/A", description="2-year return probability")
    prob_3y: str = Field(default="N/A", description="3-year return probability")
    prob_3y_2x_plus: str = Field(default="N/A", description="3-year probability of 2x+ return")
    prob_5y_15x: str = Field(default="N/A", description="5-year 15x optionality probability")


class ScorecardItemResponse(BaseModel):
    rank: Optional[int] = None
    symbol: str
    company_name: str
    scores: ScorecardScores
    horizon_probabilities: ScorecardProbabilities
    qualitative_view: str
    risk_tier: Literal["Low", "Medium", "High", "Critical"] = "Medium"
    meta: MetaHeader


class ScorecardMatrixRequest(BaseModel):
    symbols: List[str] = Field(..., min_length=1, max_length=20)


class ScorecardMatrixResponse(BaseModel):
    items: List[ScorecardItemResponse]
    count: int
    executed_at: str
    meta: MetaHeader


class CAGRScenarioRow(BaseModel):
    growth_scenario_label: str
    revenue_eps_cagr_pct: float
    target_price_1y: float
    target_price_3y: float
    target_price_5y: float
    projected_return_cagr_3y_pct: float
    projected_return_cagr_5y_pct: float
    margin_of_safety_pct: float


class CAGRSensitivityMatrixResponse(BaseModel):
    symbol: str
    current_price: float
    current_pe: float
    base_case_cagr_pct: float
    scenario_matrix: List[CAGRScenarioRow]
    key_takeaway: str
    scenario_grid_3x3: Optional[Dict[str, Any]] = None
    meta: MetaHeader


class SwingTradeAlertItem(BaseModel):
    symbol: str
    company_name: str = ""
    swing_setup_score: float = Field(..., ge=0.0, le=100.0)
    weinstein_stage: str
    rs_rating: int
    volume_signal: str
    entry_zone: str
    stop_loss_level: float
    target_price: float
    alert_type: Literal["STAGE_2_POCKET_PIVOT", "VPA_ACCUMULATION_BREAKOUT", "RS_LEADER_PULLBACK"]
    triggered_at: str
    atr_14: Optional[float] = None
    risk_reward_ratio: Optional[float] = None
    stop_loss_distance_pct: Optional[float] = None
    market_regime: Optional[str] = Field(default=None, description="Benchmark market regime code (e.g. R1_BULL_TREND, R4_BEAR_TREND)")
    market_regime_favorable: Optional[bool] = Field(default=True, description="True if broader market index is supportive of breakout momentum")


class SwingTradeAlertsResponse(BaseModel):
    alerts: List[SwingTradeAlertItem]
    count: int
    scanned_universe: str
    market_regime: Optional[str] = Field(default=None, description="Benchmark market regime code")
    market_regime_favorable: Optional[bool] = Field(default=True, description="True if broader market index is supportive of breakout momentum")
    meta: MetaHeader


# ─────────────────────────────────────────────────────────────────────────────
# Institutional Fundamental Early-Multibagger Detection Framework Schemas (§58)
# ─────────────────────────────────────────────────────────────────────────────

class MultibaggerTierDefinition(BaseModel):
    target_tier: Literal["Multiplier (2x)", "Multibagger (3-5x)", "Super-multibagger (10x)"] = "Multibagger (3-5x)"
    horizon_years: int = 4
    implied_cagr_pct: float = 30.0
    probability_estimate: float = Field(0.35, ge=0.0, le=1.0)
    quality_adjusted_return_ratio: float = 1.8


class GovernanceRedFlagChecklist(BaseModel):
    ownership_pledge_risk: str = "LOW"
    audit_integrity: str = "CLEAN"
    related_party_risk: str = "ARM_LENGTH"
    regulatory_litigation_risk: str = "LOW"
    beneish_m_score: Optional[float] = -2.45
    altman_z_score: Optional[float] = 3.82
    piotroski_f_score: Optional[int] = 8
    mohanram_g_score: Optional[int] = 7
    hard_gate_status: Literal["PASS", "AMBER", "FAIL"] = "PASS"


class InsiderConvictionSignal(BaseModel):
    promoter_net_transaction_30d: float = 0.0
    promoter_pledge_pct: Optional[float] = None
    promoter_pledge_trend: str = "DECREASING"
    bulk_block_deal_conviction: str = "ACCUMULATION"
    esop_alignment_grade: str = "ALIGNED"
    promoter_comp_ratio: float = 0.02
    buying_into_weakness_flag: bool = True
    insider_conviction_score: float = Field(78.0, ge=0.0, le=100.0)


class ShareholdingPatternIntelligence(BaseModel):
    fii_holding_pct: float = 12.5
    fii_qoq_change: float = 1.2
    dii_mf_holding_pct: float = 18.2
    dii_qoq_change: float = 0.8
    institutional_accumulation_quarters: int = 3
    retail_holding_trend: str = "DECREASING"
    free_float_index_catalyst: str = "NIFTY_MIDCAP_INCLUSION_CANDIDATE"
    ownership_concentration_risk: str = "BALANCED"


class ScuttlebuttAltDataSignal(BaseModel):
    gst_eway_bill_momentum: str = "ACCELERATING"
    epfo_payroll_growth_pct: float = 14.2
    vahan_registration_growth_pct: float = 18.5
    channel_checks_summary: str = "Strong dealer pull, zero pricing pressure"
    external_confirmation_score: Literal["HIGH", "MEDIUM", "LOW"] = "HIGH"


class ManagementNLPCommentarySignal(BaseModel):
    tone_shift_direction: str = "BULLISH_CONFIDENT"
    guidance_specificity_score: float = 85.0
    language_consistency_index: float = 90.0
    q_and_a_deflection_count: int = 0
    commentary_confidence_score: float = Field(82.0, ge=0.0, le=100.0)


class PolicyCatalystCorporateActionSignal(BaseModel):
    pli_scheme_eligibility: bool = True
    tariff_customs_protection: str = "POSITIVE"
    buyback_pricing_vs_intrinsic: str = "ACCRETIVE_BUYBACK"
    credit_rating_trend: str = "UPGRADE_WATCH"
    catalyst_timing_horizon: str = "6-12 MONTHS"


class PortfolioPositionSizingSignal(BaseModel):
    recommended_position_pct: float = 4.5
    fractional_kelly_weight: float = 0.05
    liquidity_cap_pct: float = 5.0
    correlation_group: str = "CAPITAL_GOODS_INFLECTION"
    scaling_ladder: List[Dict[str, Any]] = Field(default_factory=list)
    exit_triggers: List[str] = Field(default_factory=list)
    drawdown_tolerance_band_pct: float = 25.0
    event_proximity_multiplier: float = 1.0
    base_recommended_pct: Optional[float] = None
    tilt_protection_active: bool = False
    tilt_multiplier: float = 1.0
    consecutive_stop_losses: int = 0


class RedTeamReviewRecord(BaseModel):
    written_bear_case: str
    adversarial_review_notes: str
    pre_mortem_failure_causes: List[str]
    forced_reevaluation_trigger: str


class DataValueState(str):
    AVAILABLE = "AVAILABLE"
    NOT_DISCLOSED = "NOT_DISCLOSED"
    ESTIMATED = "ESTIMATED"
    ERROR = "ERROR"


class MachineReadableStockReport(BaseModel):
    """Standardized Machine-Readable Stock Report Schema (§58)."""
    symbol: str
    as_of: str
    company_name: str = "Company Ltd"
    sector: str = "MANUFACTURING"
    archetype: str = "EARLY_GROWTH"
    mivs_composite_score: float = 75.0
    multibagger_tier: str = "TIER_1_HIGH_CONVICTION_MULTIBAGGER"
    verdict: str = "Strong Buy"
    hard_gates_status: str = "PASS"
    hard_gate_reasons: List[str] = Field(default_factory=list)
    mivs_breakdown: Dict[str, Any] = Field(default_factory=dict)
    strategic_conviction: Dict[str, Any] = Field(
        default_factory=lambda: {
            "horizon": "1-3_YEARS",
            "business_quality_score": 18,
            "financial_quality_score": 17,
            "growth_quality_score": 18,
            "valuation_margin_of_safety_pct": 14.8,
            "conviction_tier": "HIGH_CONVICTION"
        },
        description="1-3 Year Fundamental & Strategic Quality Scorecard (Gate 1-8)"
    )
    tactical_execution: Dict[str, Any] = Field(
        default_factory=lambda: {
            "horizon": "5-30_DAYS",
            "setup_identity": "VOLATILITY_CONTRACTION_BREAKOUT",
            "win_probability_pct": 68.5,
            "expected_value_per_lot": 386.05,
            "execution_status": "READY_FOR_ENTRY"
        },
        description="5-30 Day Tactical Timing & Probability Matrix (Layer 1-12)"
    )
    governance_signal: Optional[GovernanceRedFlagChecklist] = None
    insider_signal: Optional[InsiderConvictionSignal] = None
    shareholding_signal: Optional[ShareholdingPatternIntelligence] = None
    alt_data_signal: Optional[ScuttlebuttAltDataSignal] = None
    concall_nlp_signal: Optional[ManagementNLPCommentarySignal] = None
    policy_catalyst_signal: Optional[PolicyCatalystCorporateActionSignal] = None
    position_sizing_signal: Optional[PortfolioPositionSizingSignal] = None
    red_team_record: Optional[RedTeamReviewRecord] = None
    executive_decision_card: Optional[ExecutiveDecisionCard] = Field(
        default=None,
        description="Executive 3-Bullet Decision Card synthesizing action, key drivers/risks, and guardrails"
    )
    evidence_log: List[str] = Field(default_factory=list)


class MarketRegimeClassification(BaseModel):
    regime_code: str = "DATA_UNAVAILABLE"  # R1..R6 or DATA_UNAVAILABLE
    description: str = "Market history unobserved or insufficient for deterministic regime classification"
    nifty_sma20_slope_pct: float = 0.0
    nifty_sma50_slope_pct: float = 0.0
    breadth_pct_above_50dma: float = 50.0
    advance_decline_ratio: float = 1.0
    realized_volatility_pct: float = 16.0
    market_stress_level: str = "UNKNOWN"
    breadth_divergence_flag: bool = False
    smallcap_nifty_spread_pct: Optional[float] = None
    breadth_source: str = "NIFTY_ONLY"
    hmm_state: Optional[int] = None
    hmm_label: Optional[str] = None
    hmm_probabilities: Optional[List[float]] = None


class TechnicalStateVector(BaseModel):
    trend_direction: str = "UPTREND"
    trend_efficiency_ratio: float = 0.72
    extension_z_score: float = 1.15
    ram_6m: float = 1.85  # Risk-adjusted momentum 6M
    ram_12m: float = 2.10
    rs_rating_0_99: int = 88
    rs_acceleration: float = 4.2
    pre_breakout_rs_leadership: bool = True
    base_quality_score: float = 82.0
    volatility_compression_state: str = "COMPRESSED_READY_FOR_EXPANSION"
    setup_class: str = "SETUP_A_BREAKOUT"  # Setups A..H
    rvol: float = 2.45
    udvr: float = 1.85
    delivery_pct: float = 58.4
    anchored_vwap_status: str = "ABOVE_EARNINGS_VWAP"


class CalibratedProbabilityLadder(BaseModel):
    event_t1_prob_5pct_10d: float = 0.68  # P(+5% before -3% in 10d)
    event_t2_prob_10pct_20d: float = 0.58  # P(+10% before -5% in 20d)
    event_t3_prob_20pct_60d: float = 0.44  # P(+20% before -8% in 60d)
    historical_brier_score: Optional[float] = None
    reference_benchmark_brier: float = 0.14
    calibration_confidence: str = "HIGH"
    expected_value_pct: float = 6.45
    risk_adjusted_ev: float = 2.15
    median_time_to_target_days: int = 12
    expected_mae_pct: float = -2.1
    expected_mfe_pct: float = +12.4
    probability_nature: str = "HEURISTIC_BASE_RATE_ADJUSTED"
    is_empirically_calibrated: bool = False
    heuristic_win_index: float = 0.58
    heuristic_ev_proxy: float = 6.45


class SurveillanceRiskGate(BaseModel):
    asm_stage: str = "CLEAN"  # CLEAN, STAGE_I, STAGE_II, STAGE_III, STAGE_IV, UNKNOWN
    gsm_stage: str = "CLEAN"
    esm_stage: str = "CLEAN"  # CLEAN, STAGE_I, STAGE_II, UNKNOWN (SEBI Enhanced Surveillance Measure)
    t2t_flag: bool = False
    fo_ban_flag: bool = False
    circuit_band_pct: float = 20.0
    circuit_lock_risk: str = "LOW"
    slippage_ceiling_pct: float = 0.35
    total_roundtrip_cost_pct: float = 0.42
    hard_gate_status: str = "PASS"  # PASS, AMBER, FAIL, DATA_INSUFFICIENT

    @property
    def is_cleared_for_trading(self) -> bool:
        """Strict institutional fail-closed trading clearance.
        Only PASS (or AMBER if not in F&O ban and not in ESM Stage II) permits trading.
        FAIL, DATA_INSUFFICIENT, and ESM Stage II unconditionally prohibit trading.
        """
        if self.hard_gate_status in ("FAIL", "DATA_INSUFFICIENT") or self.fo_ban_flag:
            return False
        if self.esm_stage == "STAGE_II":
            return False
        return self.hard_gate_status in ("PASS", "AMBER")


class PortfolioHeatRisk(BaseModel):
    current_portfolio_heat_pct: float = 11.5
    portfolio_heat_cap_pct: float = 18.0
    concurrent_positions_count: int = 6
    concurrent_positions_cap: int = 10
    sector_concentration_pct: float = 22.0
    sector_concentration_cap_pct: float = 30.0
    correlation_discount_factor: float = 0.88
    gate11_status: str = "PASS"


class InPositionManagementState(BaseModel):
    initial_stop_price: float
    breakeven_trigger_price: float
    breakeven_status: str = "PENDING"  # PENDING, ACTIVE
    partial_target_price: float  # +1.5R
    partial_exit_status: str = "PENDING"
    chandelier_atr_stop_price: float
    time_stop_days_remaining: int = 15
    managed_exit_verdict: str = "HOLD_TREND"


class MachineReadableTechnicalReport(BaseModel):
    """Standardized Machine-Readable Technical Probability Report (§113)."""
    symbol: str
    as_of: str
    technical_state_score: float = 84.5  # TSS 0-100
    setup_type: str = "SETUP_A_BREAKOUT"
    verdict: str = "High Conviction Breakout"
    market_regime: MarketRegimeClassification
    state_vector: TechnicalStateVector
    probability_ladder: CalibratedProbabilityLadder
    surveillance_gate: SurveillanceRiskGate
    portfolio_heat: PortfolioHeatRisk
    trade_management: InPositionManagementState
    fundamental_technical_divergence_state: str = "STATE_A_CONFIRMATION"  # States A..D
    evidence_log: List[str] = Field(default_factory=list)


# ─────────────────────────────────────────────────────────────────────────────
# Multi-Horizon Matrix Research Schemas
# ─────────────────────────────────────────────────────────────────────────────

class MultiHorizonMatrixRequest(BaseModel):
    symbols: List[str] = Field(..., min_length=1, max_length=50, description="List of stock symbols to evaluate")
    use_live_data: bool = Field(default=True, description="Whether to fetch live quote & fundamentals")


class MultiHorizonMatrixItem(BaseModel):
    symbol: str
    company_name: str
    sector: Optional[str] = "Equity"
    market_cap_cr: Optional[float] = None
    current_price: float
    m_stage: str = Field(..., description="Multibagger maturity stage M0 to M4")
    strategy_bucket: str = Field(..., description="Strategy bucket A, B, C, or D")
    conformal_confidence_score: float = Field(..., ge=0.0, le=100.0)
    conformal_confidence_label: str = Field(..., description="HIGH, MEDIUM-HIGH, MEDIUM, or SPECULATIVE")
    
    # CAGRs (%)
    cagr_6m_pct: float
    cagr_1y_pct: float
    cagr_2y_pct: float
    cagr_3y_pct: float
    cagr_5y_pct: float
    
    # Target Prices (INR)
    target_price_6m: float
    target_price_1y: float
    target_price_2y: float
    target_price_3y: float
    target_price_5y: float
    
    # Probabilities (%)
    prob_6m_positive_pct: float
    prob_1y_positive_pct: float
    prob_2y_positive_pct: float
    prob_3y_2x_pct: float
    prob_3y_3x_pct: float
    prob_5y_3x_pct: float
    prob_5y_5x_pct: float
    
    primary_catalyst_thesis: str
    forensic_invalidation_rules: List[str] = Field(default_factory=list)

    @field_validator("conformal_confidence_label")
    @classmethod
    def validate_confidence_label(cls, v: str) -> str:
        v_upper = v.upper().strip()
        valid_keywords = ["HIGH", "MEDIUM-HIGH", "MEDIUM", "SPECULATIVE", "UNTRUSTED"]
        if not any(kw in v_upper for kw in valid_keywords):
            raise ValueError(f"Invalid conformal confidence label '{v}'. Must contain one of {valid_keywords}")
        return v

    @field_validator("m_stage")
    @classmethod
    def validate_m_stage(cls, v: str) -> str:
        v_upper = v.upper().strip()
        valid_stages = ["M0", "M1", "M2", "M3", "M4"]
        if not any(stage in v_upper for stage in valid_stages):
            raise ValueError(f"Invalid M-stage '{v}'. Must contain one of {valid_stages}")
        return v


class MultiHorizonMatrixResponse(BaseModel):
    symbols_evaluated: int
    as_of: str
    matrix: List[MultiHorizonMatrixItem]
    meta: MetaHeader


# ─────────────────────────────────────────────────────────────────────────────
# Sub-Agent & Intelligence Output Validation Schemas
# ─────────────────────────────────────────────────────────────────────────────

class SubAgentEvidenceOutput(BaseModel):
    agent_id: str = Field(..., description="Sub-agent identifier (e.g. FORENSIC_AUDITOR, SUPPLY_CHAIN, RED_TEAM)")
    symbol: str = Field(..., description="Stock symbol")
    finding: str = Field(..., description="Summary of qualitative finding")
    evidence: str = Field(..., description="Direct quote or fact from primary documents")
    quality_tag: Literal["HIGH", "MEDIUM", "LOW"] = Field(default="MEDIUM")
    severity: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW", "NONE"] = Field(default="NONE")
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    source_type: str = Field(default="ANNUAL_REPORT_FOOTNOTE")

    @field_validator("confidence")
    @classmethod
    def validate_confidence_range(cls, v: float) -> float:
        if not (0.0 <= v <= 1.0):
            raise ValueError(f"Confidence value {v} must be strictly between 0.0 and 1.0")
        return round(v, 4)


class QualitativeMultiplierOutput(BaseModel):
    symbol: str
    qualitative_multiplier: float = Field(..., ge=0.5, le=1.5, description="Multiplier clamped between 0.5 and 1.5")
    evidence_count: int = Field(default=0, ge=0)
    primary_boosters: List[str] = Field(default_factory=list)
    primary_penalties: List[str] = Field(default_factory=list)

    @field_validator("qualitative_multiplier")
    @classmethod
    def validate_multiplier_clamp(cls, v: float) -> float:
        if v < 0.5 or v > 1.5:
            raise ValueError(f"Qualitative multiplier {v} out of bounds [0.5, 1.5]")
        return round(v, 4)


class YouTubeAnalyzeRequest(BaseModel):
    url: str = Field(..., description="YouTube video URL or bare 11-character video ID")
    query: Optional[str] = Field(default=None, description="User question or research focus")
    symbol: Optional[str] = Field(default=None, description="Optional NSE/BSE stock ticker for audited fact-checking")
    language_pref: Optional[str] = Field(default="en", description="Preferred output language: 'en', 'hi', or 'bn'")
    title: Optional[str] = Field(default="Corporate Management Analysis", description="Optional title or context")
    channel_name: Optional[str] = Field(default=None, description="Optional channel name for Tier-1 institutional attribution")


class YouTubeAnalyzeResponse(BaseModel):
    status: str
    video_id: Optional[str] = None
    title: Optional[str] = None
    language_detected: Optional[str] = None
    source_classification: Dict[str, Any] = Field(default_factory=dict)
    fact_checks: List[Dict[str, Any]] = Field(default_factory=list)
    discrepancies_count: int = 0
    qa_synthesis: Dict[str, Any] = Field(default_factory=dict)
    platform_innovation_radar: Dict[str, Any] = Field(default_factory=dict)
    total_segments: int = 0
    duration_sec: float = 0.0
    error: Optional[str] = None


# ── Phase 139: MAP-Rank — Multi-Asset Pareto Ranking Engine ───────────────────

class MultiAssetRankRequest(BaseModel):
    """Request model for MAP-Rank cross-sectional Pareto ranking of N candidate stocks."""
    symbols: List[str] = Field(
        ..., min_length=2, max_length=50,
        description="2–50 NSE/BSE ticker symbols to rank simultaneously"
    )
    intent: Optional[str] = Field(
        default=None,
        description="Optional archetype intent (e.g. MULTIBAGGER, SIP_COMPOUNDER, TURNAROUND, SWING_3D)"
    )
    top_n: Optional[int] = Field(
        default=None, ge=1,
        description="Return only the top-N ranked stocks. Omit to return all."
    )


class MAPRankEntry(BaseModel):
    """Single ranked stock entry from the MAP-Rank Pareto tournament."""
    symbol: str
    pareto_rank: int = Field(description="Cross-sectional rank (1 = best)")
    composite_score: float = Field(description="Weighted composite MAP score [0, 100]")
    solvency_score: float
    cash_quality_score: float
    valuation_headroom_score: float
    geopolitical_moat_score: float
    caqi: Optional[float] = Field(default=None, description="Cash Accrual Quality Index = CFO_TTM / PAT_TTM")
    caqi_gate: str = Field(default="PASS", description="PASS | FAIL | DATA_UNAVAILABLE")
    deme_hr: Optional[float] = Field(default=None, description="DEME-HR = Sector P/E Ceiling / Current Trailing P/E")
    deme_hr_verdict: str = Field(default="FAIR_VALUE", description="UNDERVALUED | FAIR_VALUE | VALUATION_CONSTRAINED | DATA_UNAVAILABLE")
    archetype: Optional[str] = None
    confidence_label: Optional[str] = None
    risk_flags: List[str] = Field(default_factory=list)


class MultiAssetRankResponse(BaseModel):
    """MAP-Rank cross-sectional Pareto tournament result."""
    status: str
    intent: Optional[str] = None
    total_candidates: int
    ranked: List[MAPRankEntry]
    methodology: str = Field(
        default="Pareto 4-Dimension: Solvency × CashQuality × ValuationHeadroom × GeopoliticalMoat"
    )
    executed_at: str
    meta: MetaHeader


# ── Phase 139: β_geo Shock Matrix — Vectorized Geopolitical Sensitivity ───────

class GeoShockSensitivityResponse(BaseModel):
    """Asset-level β_geo sensitivity vector across 5 global shock scenarios."""
    symbol: str
    sector: str
    beta_crude_spike: float = Field(description="Sensitivity to Crude Oil Spike (+30%)")
    beta_maritime_chokepoint: float = Field(description="Sensitivity to Maritime Chokepoint disruption (Strait of Hormuz/Red Sea)")
    beta_china_dumping: float = Field(description="Sensitivity to China export dumping pressure")
    beta_grid_hardware_deficit: float = Field(description="Sensitivity to global grid hardware / transformer deficit")
    beta_us_rate_hike: float = Field(description="Sensitivity to US interest rate hike (+100bps)")
    aggregate_geo_beta: float = Field(description="Equal-weighted aggregate of 5 betas")
    dominant_shock: str = Field(description="The scenario with maximum absolute beta impact")
    verdict: str = Field(description="GEO_TAILWIND | GEO_NEUTRAL | GEO_HEADWIND | GEO_CRITICAL")
    evidence: List[str] = Field(default_factory=list)
    executed_at: str
    meta: MetaHeader


# ── Phase 139: Multimodal Watchlist Bridge ────────────────────────────────────

class MultimodalWatchlistRequest(BaseModel):
    """Request model for image-uploaded brokerage watchlist OCR → Arbiter pipeline."""
    image_base64: Optional[str] = Field(
        default=None,
        description="Base64-encoded image of a brokerage watchlist screenshot (PNG/JPEG)"
    )
    raw_symbols: Optional[List[str]] = Field(
        default=None,
        description="Optional list of symbols if already parsed (skips OCR step)"
    )
    intent: Optional[str] = Field(
        default=None,
        description="Investment intent archetype for all symbols (e.g. MULTIBAGGER, SIP_COMPOUNDER)"
    )


class WatchlistAuditEntry(BaseModel):
    """Arbiter audit result for a single symbol from the watchlist."""
    symbol: str
    verdict: str
    conviction_score: Optional[float] = None
    archetype: Optional[str] = None
    risk_flags: List[str] = Field(default_factory=list)
    caqi: Optional[float] = None
    caqi_gate: str = Field(default="DATA_UNAVAILABLE")
    deme_hr: Optional[float] = None
    deme_hr_verdict: str = Field(default="DATA_UNAVAILABLE")
    pareto_rank: Optional[int] = None
    error: Optional[str] = None


class MultimodalWatchlistResponse(BaseModel):
    """Full Multimodal Watchlist Bridge audit response."""
    status: str
    ocr_symbols_detected: List[str] = Field(default_factory=list)
    total_audited: int
    intent: Optional[str] = None
    audit_results: List[WatchlistAuditEntry] = Field(default_factory=list)
    map_rank_summary: Optional[List[MAPRankEntry]] = None
    executed_at: str
    meta: MetaHeader


# ── Phase 140: Geopolitical PEWS, PDLR Gate, & Event Self-Learning Schemas ──

class PreEventSignalInput(BaseModel):
    """Input representation of a pre-event weak signal."""
    signal_type: str = Field(description="Signal identifier: AIRSPACE_NOTAM_CLOSURE, AIS_TRANSPONDER_DARK, DIPLOMATIC_SCHEDULE_COLLAPSE, CRUDE_CALL_SKEW_SPIKE, SOVEREIGN_FX_SWAP_EMERGENCY, LEADER_SIGNALLING_ANOMALY")
    intensity: float = Field(default=1.0, ge=0.0, le=1.0, description="Normalized signal intensity")
    likelihood_ratio: Optional[float] = Field(default=None, description="Optional custom Likelihood Ratio P(S|E)/P(S|¬E)")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0, description="Observation confidence")
    age_hours: float = Field(default=0.0, ge=0.0, description="Hours elapsed since observation")
    theater: str = Field(default="GLOBAL", description="Geopolitical theater")
    source_description: str = Field(default="", description="Descriptive metadata on signal origin")


class PreEventEvaluationRequest(BaseModel):
    """Request payload for PEWS Bayesian log-odds evaluation."""
    signals: List[PreEventSignalInput] = Field(..., description="Array of observed leading indicator signals")
    prior_probability: float = Field(default=0.10, ge=0.01, le=0.99, description="Baseline tension prior probability P_0")
    theater: str = Field(default="GLOBAL", description="Primary theater of interest")


class PreEventEvaluationResponse(BaseModel):
    """Response payload for PEWS Bayesian imminence calculation."""
    status: str
    pews_probability: float = Field(description="Bayesian posterior event imminence probability P(Event|S)")
    imminence_rating: str = Field(description="CRITICAL_IMMINENT_INTERVENTION | ELEVATED_PRE_STRIKE_PROBABILITY | WATCHLIST_STAGE_TENSION | BASELINE_NOISE")
    prior_probability: float
    posterior_logit: float
    dominant_signals: List[Dict[str, Any]] = Field(default_factory=list)
    theaters_at_risk: List[str] = Field(default_factory=list)
    recommended_stance: str
    executed_at: str
    meta: MetaHeader


class PhysicalDisruptionGateRequest(BaseModel):
    """Request payload for evaluating the PDLR Gate."""
    pdlr: float = Field(..., ge=0.0, description="Physical Disruption Likelihood Ratio")
    raw_overlay_pct: float = Field(..., description="Un-gated macro overlay percentage")
    sector: Optional[str] = Field(default=None, description="Asset sector")


class PhysicalDisruptionGateResponse(BaseModel):
    """Response payload for PDLR Gate."""
    status: str
    pdlr_ratio: float
    classification: str = Field(description="SYMBOLIC_THEATER_OR_POSTURING | ELEVATED_FRICTION_RISK | PHYSICAL_DISRUPTION_CONFIRMED")
    gate_action: str
    raw_overlay_pct: float
    effective_overlay_pct: float
    allow_fatal_veto: bool
    allow_sizing_haircut: bool
    sector: str
    thesis: str
    executed_at: str
    meta: MetaHeader


class GeopoliticalEventLogRequest(BaseModel):
    """Payload to log a new pre-event prediction into the event prediction ledger."""
    event_id: str = Field(..., description="Unique event identifier")
    title: str = Field(..., description="Event title or crisis summary")
    event_type: str = Field(..., description="Event classification")
    theater: str = Field(default="GLOBAL", description="Geographic theater")
    pews_probability: float = Field(default=0.50, ge=0.0, le=1.0)
    pdlr_ratio: float = Field(default=0.50, ge=0.0)
    pdlr_classification: str = Field(default="ELEVATED_FRICTION_RISK")
    shock_vector: Optional[Dict[str, float]] = None
    predicted_betas: Optional[Dict[str, float]] = None
    notes: Optional[str] = None


class GeopoliticalEventLogResponse(BaseModel):
    """Response from logging an event prediction."""
    event_id: str
    title: str
    event_type: str
    theater: str
    status: str
    pews_probability: float
    pdlr_ratio: float
    pdlr_classification: str
    shock_vector: Dict[str, float]
    predicted_betas: Dict[str, float]
    created_at: str


class GeopoliticalEventCalibrateRequest(BaseModel):
    """Payload to record actual market moves and trigger Bayesian Kalman calibration."""
    event_id: str = Field(..., description="Unique event identifier")
    realized_shock: Dict[str, float] = Field(..., description="Actual observed shock magnitudes (e.g. {'crude': 0.25})")
    empirical_asset_returns: Dict[str, float] = Field(..., description="Observed asset and benchmark returns")
    event_occurred: bool = Field(default=True, description="Whether the kinetic event materialized")
    benchmark_symbol: str = Field(default="^NSEI", description="Benchmark symbol for excess returns")


class GeopoliticalEventCalibrateResponse(BaseModel):
    """Response from Bayesian Kalman beta calibration."""
    event_id: str
    status: str
    brier_score: float
    kalman_gain: float
    dominant_shock_key: str
    shock_magnitude: float
    prior_betas: Dict[str, float]
    calibrated_betas: Dict[str, float]
    drift_guard_applied: bool
    max_drift_step: float
    calibrated_at: str
    meta: MetaHeader


# ── Phase 143: IPO Intelligence & Listing Gain Models ──

class IPOLookupRequest(BaseModel):
    """Payload to evaluate listing gain probability for an upcoming IPO."""
    company_name: str = Field(..., description="Issuer company name")
    symbol: Optional[str] = Field(None, description="Proposed NSE/BSE trading symbol")
    sector: str = Field(default="GENERAL", description="Primary operating sector")
    gmp_inr: float = Field(default=0.0, description="Grey market premium in ₹")
    qib_multiple: float = Field(default=0.0, ge=0.0, description="QIB bidding multiple (x)")
    nii_multiple: float = Field(default=0.0, ge=0.0, description="NII bidding multiple (x)")
    rii_multiple: float = Field(default=0.0, ge=0.0, description="Retail bidding multiple (x)")
    total_multiple: float = Field(default=0.0, ge=0.0, description="Total book multiple (x)")
    total_issue_size_cr: float = Field(..., gt=0.0, description="Total offer size in ₹ Cr")
    fresh_issue_cr: float = Field(default=0.0, ge=0.0, description="Fresh issue component in ₹ Cr")
    offer_for_sale_cr: float = Field(default=0.0, ge=0.0, description="Offer for sale component in ₹ Cr")
    price_band_lower: float = Field(..., gt=0.0, description="Floor price band in ₹")
    price_band_upper: float = Field(..., gt=0.0, description="Cap price band in ₹")
    post_issue_promoter_holding_pct: float = Field(default=50.0, ge=0.0, le=100.0, description="Promoter holding % post-issue")
    anchor_lockin_days: int = Field(default=90, description="Anchor investor lock-in days")
    implied_pe: Optional[float] = Field(None, description="Implied P/E multiple at upper band")
    peer_median_pe: Optional[float] = Field(None, description="Median P/E of listed peers")
    implied_pb: Optional[float] = Field(None, description="Implied P/B multiple")
    peer_median_pb: Optional[float] = Field(None, description="Median P/B of listed peers")
    roe_pct: Optional[float] = Field(None, description="Return on Equity %")
    pat_cagr_3y_pct: Optional[float] = Field(None, description="3-year PAT CAGR %")
    market_regime_favorable: bool = Field(default=True, description="Market trend favorable")
    india_vix: float = Field(default=13.5, ge=0.0, description="Current India VIX")


class IPOLookupResponse(BaseModel):
    """Quantitative listing gain probability and IPO advisory verdict."""
    company_name: str
    symbol: Optional[str]
    sector: str
    listing_gain_probability: float
    expected_listing_pop_pct: float
    verdict: str
    conviction_tier: str
    sub_scores: Dict[str, float]
    risk_flags: List[str]
    methodology_note: str
    meta: MetaHeader


class IPOPipelineResponse(BaseModel):
    """Registry response of top upcoming pre-IPO and unlisted Indian companies."""
    pipeline: List[Dict[str, Any]]
    count: int
    summary: str
    meta: MetaHeader


# ── Phase 144: Weak Signal Ingestion & Parser Models ──

class WeakSignalIngestRequest(BaseModel):
    """Payload to ingest and parse unstructured geopolitical weak signals."""
    text: str = Field(..., description="Raw intelligence text, news headline, or OSINT dispatch")
    source: str = Field(default="OSINT_MONITOR", description="Source descriptor")
    prior_probability: float = Field(default=0.05, ge=0.0, le=1.0, description="Baseline tension prior")
    age_hours: float = Field(default=1.0, ge=0.0, description="Estimated signal age in hours")


class WeakSignalIngestResponse(BaseModel):
    """Output from automated weak signal parsing and Bayesian imminence calculation."""
    status: str
    theater: str
    parsed_signals_count: int
    signals: List[Dict[str, Any]]
    evaluation: Optional[Dict[str, Any]] = None
    summary: str
    meta: MetaHeader


# ── Phase 145: Closed-Loop Geopolitical Outcome Collector Models ──

class GeopoliticalAutoCollectRequest(BaseModel):
    """Payload to trigger autonomous collection of geopolitical outcomes."""
    min_age_hours: float = Field(default=24.0, ge=0.0, description="Minimum post-event maturity in hours")
    force_event_id: Optional[str] = Field(None, description="Specific event_id to force calibration")
    custom_realized_shock: Optional[Dict[str, float]] = Field(None, description="Optional override for observed shocks")
    custom_empirical_returns: Optional[Dict[str, float]] = Field(None, description="Optional override for asset returns")
    event_occurred: bool = Field(default=True, description="Whether the kinetic event materialized")
    benchmark_symbol: str = Field(default="^NSEI", description="Benchmark symbol")


class GeopoliticalAutoCollectResponse(BaseModel):
    """Output summary of autonomous outcome collection cycle."""
    events_scanned: int
    events_matured: int
    calibrations_executed: int
    calibration_records: List[Dict[str, Any]]
    average_brier_score: Optional[float] = None
    summary: str
    meta: MetaHeader









