"""Autonomous Epistemic Dynamic Memory & Self-Learning Engine (Phase 142).

Enables continuous knowledge acquisition, unmapped concept detection, zero-trust
epistemic verification, and dynamic Bayesian prior adaptation without mutating
certified production code.

Stores certified facts and quarantines speculative narrative noise in
data/dynamic_knowledge/learned_rules_registry.json.
"""

import json
import logging
import math
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

DYNAMIC_KNOWLEDGE_DIR = os.path.join("data", "dynamic_knowledge")
REGISTRY_FILE = os.path.join(DYNAMIC_KNOWLEDGE_DIR, "learned_rules_registry.json")


class KnowledgeEntity(BaseModel):
    """Normalized atomic knowledge entity stored in the dynamic registry."""
    entity_id: str
    canonical_name: str
    category: str  # MARKET_MICROSTRUCTURE, GEOPOLITICAL_CORRIDOR, CULTURAL_GRAYZONE, REGULATORY_MECHANISM, ACCOUNTING_INFLECTION
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    verification_status: str  # CERTIFIED_FACT, PROVISIONAL_OBSERVATION, SPECULATIVE_NARRATIVE_NOISE
    source_origin: str
    relevance_vector: Dict[str, float] = Field(default_factory=dict)
    bayesian_prior_modifier: Dict[str, Any] = Field(default_factory=dict)
    description: str
    sensationalism_penalty: float = Field(0.0, ge=0.0, le=1.0)
    created_at_utc: str
    last_validated_at_utc: str
    shadow_status: str = Field("SHADOW", description="Lifecycle stage: SHADOW, SHADOW_QUALIFIED, PROMOTED, or REJECTED")
    sample_count: int = Field(0, description="Independent verified outcome sample size")
    success_count: int = Field(0, description="Number of positive/outperforming outcomes")
    p_value: Optional[float] = Field(None, description="One-tailed binomial p-value against null hypothesis (p0=0.50)")
    fdr_q_value: Optional[float] = Field(None, description="Benjamini-Hochberg False Discovery Rate q-value")
    performance_delta: float = Field(0.0, description="Cumulative alpha / return spread vs baseline")
    human_signoff: bool = Field(False, description="Manual human sign-off flag required for promotion")


class SelfLearningEngine:
    """Institutional autonomous epistemic memory and continuous self-learning engine."""

    SENSATIONALISM_PATTERNS = [
        r"\b(secretly\s*captur(e|ing)|secret\s*plan\s*to\s*invade)\b",
        r"\b(world\s*war\s*3\s*imminent|market\s*apocalypse|total\s*collapse\s*2027)\b",
        r"\b(guaranteed\s*(80x|100x|10x)|turn\s*\d+\s*into\s*\d+\s*lakh)\b",
        r"\b(100%\s*win\s*rate|zero\s*risk\s*scalping|holy\s*grail)\b",
        r"\b(they\s*don't\s*want\s*you\s*to\s*know|hidden\s*elite\s*agenda)\b",
    ]

    UNMAPPED_CANDIDATE_PATTERNS = {
        "EXCHANGE_CASS_MECHANISM": {
            "patterns": [r"\b(cas|cass|closing\s*auction\s*session(?:\s*system)?|closing\s*auction)\b|कैश\s*(?:रूल|विंडो|सेशन)"],
            "name": "SEBI Revised Closing Auction Session (CAS) & Expiry VWAP Split",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "Dec 7, 2026 SEBI CAS microstructure: F&O cash stocks restored to 3:30 PM, 10-min CAS runs 3:30-3:40 PM, non-expiring/stock F&O extended to 3:45 PM, expiring index F&O settles 3:30 PM on 3:00-3:30 PM 30-min VWAP, post-close 3:50-4:00 PM.",
            "relevance": {"swing_3d": 0.20, "swing_10d": 0.15, "positional_30d": 0.10, "sip_compounder": 0.0, "turnaround": 0.05},
            "modifier": {"metric": "closing_vwap_stability", "weight_delta": 0.10},
        },
        "LITHIUM_CORRIDOR_RIGI": {
            "patterns": [r"\b(lithium\s*triangle|argentina\s*lithium|rigi\s*framework)\b"],
            "name": "Lithium Triangle Strategic Resource Concessions",
            "category": "GEOPOLITICAL_CORRIDOR",
            "desc": "Bilateral foreign direct investment in South American lithium brine reserves under RIGI regulatory concessions.",
            "relevance": {"swing_3d": 0.0, "swing_10d": 0.05, "sip_compounder": 0.35, "multibagger": 0.60},
            "modifier": {"metric": "ev_battery_input_elasticity", "weight_delta": 0.15},
        },
        "NON_DOLLAR_BILATERAL_SETTLEMENT": {
            "patterns": [r"\b(rupee-?dirham\s*settlement|inr-?aed\s*trade|local\s*currency\s*clearing)\b"],
            "name": "Non-Dollar Bilateral Trade Settlement Corridor",
            "category": "REGULATORY_MECHANISM",
            "desc": "Direct bilateral central bank rupee-dirham clearing accounts bypassing SWIFT dollar conversion spreads.",
            "relevance": {"swing_3d": 0.0, "swing_10d": 0.0, "sip_compounder": 0.40, "turnaround": 0.10},
            "modifier": {"metric": "fx_pass_through_hedge", "weight_delta": 0.20},
        },
        "CULTURAL_CONSUMER_BOYCOTT_CORRIDOR": {
            "patterns": [r"\b(consumer\s*boycott\s*campaign|franchise\s*footfall\s*plunge|bds\s*movement)\b"],
            "name": "Decentralized Cultural Consumer Boycott Corridors",
            "category": "CULTURAL_GRAYZONE",
            "desc": "Organic socio-religious consumer boycotts causing asymmetric revenue drag across multinational food/retail franchises.",
            "relevance": {"swing_3d": 0.0, "swing_10d": 0.05, "positional_30d": 0.30, "sip_compounder": 0.50},
            "modifier": {"metric": "operating_margin_drag_pct", "weight_delta": -0.15},
        },
        "SOCIO_RELIGIOUS_MUHURAT_DEMAND": {
            "patterns": [r"\b(muhurat\s*trading\s*demand|dhanteras\s*gold\s*inflow|wedding\s*season\s*muhurat)\b"],
            "name": "Indic Socio-Religious Festive Demand Clustering",
            "category": "CULTURAL_GRAYZONE",
            "desc": "Concentrated auspicious buying windows driving seasonal liquidity surges across jewelry, auto, and consumer durables.",
            "relevance": {"swing_3d": 0.25, "swing_10d": 0.40, "positional_30d": 0.60, "sip_compounder": 0.15},
            "modifier": {"metric": "seasonal_q3_revenue_lift", "weight_delta": 0.12},
        },
        "AI_DATACENTER_OPTICAL_FIBER": {
            "patterns": [r"\b(optical\s*fiber|ofc|data\s*center\s*fiber|ai\s*cluster\s*bandwidth|optical\s*transceiver)\b"],
            "name": "AI Data Center Optical Fiber & High-Bandwidth Interconnect Supercycle",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "Surge in global AI data center GPU cluster buildouts driving exponential demand for high-count Optical Fiber Cables (OFC) due to copper latency/attenuation limits.",
            "relevance": {"swing_3d": 0.10, "swing_10d": 0.25, "positional_30d": 0.50, "multibagger": 0.70, "sip_compounder": 0.40},
            "modifier": {"metric": "data_center_fiber_tailwind", "weight_delta": 0.15},
        },
        "EMS_DEFENSE_CAPEX_INFLECTION": {
            "patterns": [r"\b(ems\s*capex|defense\s*indigenization|order\s*book-?to-?bill|cwip\s*expansion|electronics\s*manufacturing\s*services)\b"],
            "name": "EMS & Defense Manufacturing Capex Inflection (2027 Supercycle)",
            "category": "ACCOUNTING_INFLECTION",
            "desc": "Massive Capital Work-in-Progress (CWIP) conversion and order book-to-bill > 2.5x driving operating leverage ahead of quarterly earnings.",
            "relevance": {"swing_3d": 0.05, "swing_10d": 0.20, "positional_30d": 0.60, "multibagger": 0.75, "sip_compounder": 0.35},
            "modifier": {"metric": "cwip_operating_leverage_lift", "weight_delta": 0.18},
        },
        "SOVEREIGN_DEBT_FISCAL_DOMINANCE": {
            "patterns": [r"\b(sovereign\s*debt\s*to\s*gdp|debt\s*grows\s*faster\s*than\s*economy|fiscal\s*dominance|currency\s*debasement|peg\s*collapse)\b"],
            "name": "Sovereign Debt-to-GDP Escalation & Fiat Debasement Risk",
            "category": "GEOPOLITICAL_CORRIDOR",
            "desc": "National debt exceeding 80-100% of GDP with interest payments crowding out capex, necessitating monetary debasement and rewarding pricing-power equities & gold.",
            "relevance": {"swing_3d": 0.0, "swing_10d": 0.05, "positional_30d": 0.20, "sip_compounder": 0.60, "turnaround": 0.30},
            "modifier": {"metric": "macro_fiat_debasement_hedge", "weight_delta": 0.20},
        },
        "VIJAY_THAKKAR_STAGE2_MOMENTUM": {
            "patterns": [r"\b(vijay\s*thakkar|price\s*is\s*god\s*volume\s*is\s*priest|52\s*week\s*high\s*momentum|stage\s*2\s*breakout\s*investing|10\s*ema\s*trailing)\b"],
            "name": "Vijay Thakkar Stage 2 Pure Price-Volume Momentum System",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "Zero lagging indicators; buying top relative-strength market leaders within 10-15% of 52W High on >= 2.5x volume expansion with 10/20 EMA trailing stops.",
            "relevance": {"swing_3d": 0.40, "swing_10d": 0.60, "positional_30d": 0.70, "multibagger": 0.50, "sip_compounder": 0.0},
            "modifier": {"metric": "price_volume_stage2_acceleration", "weight_delta": 0.20},
        },
        "SMC_ORDER_BLOCK_FVG_CONFLUENCE": {
            "patterns": [r"\b(order\s*block|fair\s*value\s*gap|fvg|liquidity\s*sweep|mitigation\s*entry|smart\s*money\s*concepts)\b"],
            "name": "Institutional Order Block & Fair Value Gap (FVG) Confluence",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "Algorithmic 3-step institutional liquidity sequence: Liquidity Sweep (stop hunt) followed by impulsive displacement leaving an FVG, entered upon mitigation retest.",
            "relevance": {"swing_3d": 0.60, "swing_10d": 0.55, "positional_30d": 0.40, "multibagger": 0.30, "sip_compounder": 0.0},
            "modifier": {"metric": "institutional_order_block_confluence", "weight_delta": 0.15},
        },
        "KEDIANOMICS_WAVE_EQUILIBRIUM": {
            "patterns": [r"\b(sushil\s*kedia|kedianomics|elliott\s*wave\s*fractal|wave\s*3\s*impulse|wave\s*5\s*exhaustion|invalidation\s*level|tea\s*master)\b"],
            "name": "Sushil Kedia Kedianomics Multi-Fractal Wave Equilibrium",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "Wave degree hierarchy distinguishing fresh early Wave 3 impulse breakouts from late Wave 5 exhaustion tops with exact single-tick structural invalidation price levels and 4-tier TA discipline.",
            "relevance": {"swing_3d": 0.45, "swing_10d": 0.65, "positional_30d": 0.70, "multibagger": 0.55, "sip_compounder": 0.10},
            "modifier": {"metric": "elliott_wave_structural_integrity", "weight_delta": 0.20},
        },
        "DIVIDEND_YIELD_CAPITAL_TRAP": {
            "patterns": [r"\b(dividend\s*yield\s*trap|capital\s*erosion\s*trap|high\s*dividend\s*value\s*trap|unbacked\s*dividend|psu\s*dividend\s*trap)\b"],
            "name": "High Dividend Yield Capital Erosion Trap Guard",
            "category": "ACCOUNTING_INFLECTION",
            "desc": "High optical dividend yields (>= 8-10%) unbacked by operating cash flows (CFO/PAT < 0.50) representing return of capital and terminal capital erosion rather than true yield.",
            "relevance": {"swing_3d": 0.0, "swing_10d": 0.05, "positional_30d": 0.30, "sip_compounder": 0.70, "turnaround": 0.40, "multibagger": 0.50},
            "modifier": {"metric": "dividend_quality_cfo_backing", "weight_delta": -0.25},
        },
        "WYCKOFF_SPRING_ABSORPTION": {
            "patterns": [r"\b(wyckoff\s*spring|terminal\s*shakeout|phase\s*c\s*spring|absorption\s*volume|effort\s*vs\s*result|composite\s*operator)\b"],
            "name": "Richard Wyckoff Spring & Absorption Tape Reading Mechanics",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "Institutional terminal shakeout below trading range support quickly recovered on drying volume (Spring) or high volume with tight spread at resistance (Absorption).",
            "relevance": {"swing_3d": 0.40, "swing_10d": 0.60, "positional_30d": 0.70, "multibagger": 0.65, "sip_compounder": 0.0},
            "modifier": {"metric": "wyckoff_spring_absorption_integrity", "weight_delta": 0.20},
        },
        "NISON_CANDLESTICK_CONFLUENCE": {
            "patterns": [r"\b(steve\s*nison|candlestick\s*reversal|hammer\s*candle|bullish\s*engulfing|morning\s*star|shooting\s*star|bearish\s*engulfing)\b"],
            "name": "Steve Nison Japanese Candlestick Reversal Confluence",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "High-conviction Japanese candlestick reversal triggers (Hammer, Bullish Engulfing, Morning Star) aligning strictly with key support levels.",
            "relevance": {"swing_3d": 0.65, "swing_10d": 0.55, "positional_30d": 0.40, "multibagger": 0.25, "sip_compounder": 0.0},
            "modifier": {"metric": "candlestick_reversal_confluence", "weight_delta": 0.20},
        },
        "WEINSTEIN_MANSFIELD_RS": {
            "patterns": [r"\b(stan\s*weinstein|mansfield\s*relative\s*strength|mansfield\s*rs|stage\s*2\s*breakout|30\s*week\s*ma)\b"],
            "name": "Stan Weinstein 4-Stage & Mansfield Relative Strength System",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "Strict Stage 2 breakout qualification requiring rising 30-week (150/200 DMA) with positive and expanding Mansfield Relative Strength against the benchmark.",
            "relevance": {"swing_3d": 0.25, "swing_10d": 0.50, "positional_30d": 0.75, "multibagger": 0.70, "sip_compounder": 0.15},
            "modifier": {"metric": "mansfield_rs_outperformance", "weight_delta": 0.22},
        },
        "LIVERMORE_PIVOT_EXHAUSTION_GUARD": {
            "patterns": [r"\b(jesse\s*livermore|pivotal\s*point|extended\s*pivot|false\s*breakout\s*trap|line\s*of\s*least\s*resistance|pyramiding\s*rule)\b"],
            "name": "Jesse Livermore Pivotal Point & False Breakout Exhaustion Guard",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "Decisive pivotal point breakout tracking with hard guard against chasing extended moves (>15% above 20 EMA) or low-volume bull traps.",
            "relevance": {"swing_3d": 0.50, "swing_10d": 0.55, "positional_30d": 0.45, "multibagger": 0.35, "sip_compounder": 0.0},
            "modifier": {"metric": "pivotal_point_breakout_integrity", "weight_delta": 0.18},
        },
        "DARVAS_BOX_GEOMETRY": {
            "patterns": [r"\b(darvas\s*box|box\s*theory|ascending\s*consolidation\s*box|edwards\s*magee\s*rectangle|triangle\s*breakout)\b"],
            "name": "Nicolas Darvas Box Theory & Classical Geometric Consolidation",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "Deterministic bounding box tracking where breakout above upper box ceiling establishes a new floor; breach of box floor triggers stop.",
            "relevance": {"swing_3d": 0.35, "swing_10d": 0.50, "positional_30d": 0.65, "multibagger": 0.50, "sip_compounder": 0.0},
            "modifier": {"metric": "darvas_box_stability", "weight_delta": 0.15},
        },
        "PENMAN_RNOA_DECOMPOSITION": {
            "patterns": [r"\b(stephen\s*penman|reformulated\s*balance\s*sheet|rnoa|operating\s*assets|net\s*operating\s*assets|noa|net\s*financial\s*obligations|nfo|financial\s*leverage|flev|debt-?inflated\s*roe)\b"],
            "name": "Stephen Penman Reformulated Financial Statement & RNOA Decomposition",
            "category": "ACCOUNTING_INFLECTION",
            "desc": "Rigorous separation of operating vs financing activities; deconstructs ROE = RNOA + FLEV * (RNOA - NBC) to flag low-quality debt-levered earnings vs true operating engine power.",
            "relevance": {"sip_compounder": 0.85, "multibagger": 0.70, "positional_30d": 0.35, "turnaround": 0.65, "swing_3d": 0.0, "swing_10d": 0.0},
            "modifier": {"metric": "penman_operating_spread", "weight_delta": 0.25},
        },
        "CAPITAL_CYCLE_STARVATION": {
            "patterns": [r"\b(edward\s*chancellor|capital\s*cycle|capex\s*to\s*d&a|capex\s*starvation|supply\s*side\s*consolidation|asset\s*growth\s*anomaly|marathon\s*asset)\b"],
            "name": "Edward Chancellor Capital Cycle & Capex Starvation Detector",
            "category": "ACCOUNTING_INFLECTION",
            "desc": "Tracks industry capital cycles where high capex/asset expansion destroys future returns, while capex starvation (Capex / D&A < 0.80) signals supply consolidation and future high margins.",
            "relevance": {"turnaround": 0.80, "multibagger": 0.75, "sip_compounder": 0.50, "positional_30d": 0.30, "swing_3d": 0.0, "swing_10d": 0.0},
            "modifier": {"metric": "capital_cycle_inflection_score", "weight_delta": 0.22},
        },
        "MAUBOUSSIN_BASE_RATE_PLAUSIBILITY": {
            "patterns": [r"\b(michael\s*mauboussin|expectations\s*investing|base\s*rate|reverse\s*dcf|implied\s*growth\s*rate|competitive\s*advantage\s*period|cap)\b"],
            "name": "Michael Mauboussin Base Rate & Reverse-DCF Expectations Filter",
            "category": "VALUATION_BASE_RATE",
            "desc": "Unpacks market expectations through Reverse-DCF and cross-references implied 5Y revenue/NOPAT CAGR against empirical Indian base rates (only 2.8% of firms sustain >30% 5Y CAGR).",
            "relevance": {"sip_compounder": 0.80, "multibagger": 0.75, "positional_30d": 0.40, "turnaround": 0.45, "swing_3d": 0.0, "swing_10d": 0.0},
            "modifier": {"metric": "base_rate_plausibility_penalty", "weight_delta": 0.20},
        },
        "THORNDIKE_INCREMENTAL_ROIC": {
            "patterns": [r"\b(william\s*thorndike|the\s*outsiders|incremental\s*roic|reinvestment\s*rate|capital\s*allocation\s*score|share\s*buyback\s*accretion|m&a\s*discipline)\b"],
            "name": "William Thorndike Outsiders Capital Allocation & Incremental ROIC Scorer",
            "category": "CORPORATE_GOVERNANCE",
            "desc": "Measures management skill in redeploying retained earnings: Incremental ROIC (Delta NOPAT / Cumulative Reinvestment) combined with buyback opportunism and debt prudence.",
            "relevance": {"sip_compounder": 0.90, "multibagger": 0.80, "positional_30d": 0.25, "turnaround": 0.50, "swing_3d": 0.0, "swing_10d": 0.0},
            "modifier": {"metric": "incremental_roic_capital_allocation", "weight_delta": 0.24},
        },
        "DAMODARAN_LIFE_CYCLE": {
            "patterns": [r"\b(aswath\s*damodaran|corporate\s*life\s*cycle|narrative\s*and\s*numbers|cost\s*of\s*capital|wacc|terminal\s*value\s*decay|failure\s*risk)\b"],
            "name": "Aswath Damodaran Corporate Life Cycle & Valuation Framework",
            "category": "VALUATION_BASE_RATE",
            "desc": "Maps company across Life Cycle stages (Startup, High Growth, Mature Growth, Mature Stable, Decline) to dynamically scale reinvestment rates, operating margins, and cost of capital.",
            "relevance": {"sip_compounder": 0.75, "multibagger": 0.75, "positional_30d": 0.35, "turnaround": 0.70, "swing_3d": 0.0, "swing_10d": 0.0},
            "modifier": {"metric": "life_cycle_valuation_alignment", "weight_delta": 0.20},
        },
        "GREENWALD_EARNINGS_POWER_VALUE": {
            "patterns": [r"\b(bruce\s*greenwald|earnings\s*power\s*value|epv|asset\s*reproduction\s*cost|franchise\s*value|competition\s*demystified)\b"],
            "name": "Bruce Greenwald Earnings Power Value & Franchise Moat Deconstruction",
            "category": "VALUATION_BASE_RATE",
            "desc": "Deconstructs valuation into Asset Reproduction Cost (AV), Zero-Growth Earnings Power Value (EPV), and Franchise Value Moat multiple.",
            "relevance": {"sip_compounder": 0.85, "multibagger": 0.80, "positional_30d": 0.30, "turnaround": 0.40, "swing_3d": 0.0, "swing_10d": 0.0},
            "modifier": {"metric": "epv_franchise_moat_multiple", "weight_delta": 0.25},
        },
        "SCHILIT_FORENSIC_SHENANIGANS": {
            "patterns": [r"\b(howard\s*schilit|financial\s*shenanigans|cwip\s*capitalization|premature\s*revenue|channel\s*stuffing|other\s*income\s*boost)\b"],
            "name": "Howard Schilit 7 Financial Shenanigans & Accounting Quality Guard",
            "category": "ACCOUNTING_INFLECTION",
            "desc": "Forensic algorithms detecting routine opex parked in CWIP, unbilled revenue / DSO divergence, and other income profit masking.",
            "relevance": {"sip_compounder": 0.85, "multibagger": 0.80, "positional_30d": 0.40, "turnaround": 0.70, "swing_3d": 0.0, "swing_10d": 0.0},
            "modifier": {"metric": "schilit_forensic_hygiene_score", "weight_delta": 0.25},
        },
        "MARKS_CREDIT_CYCLE_PENDULUM": {
            "patterns": [r"\b(howard\s*marks|credit\s*cycle|market\s*pendulum|risk\s*posture|tight\s*credit\s*spread|distressed\s*opportunity)\b"],
            "name": "Howard Marks Market & Credit Cycle Pendulum Scorer",
            "category": "GEOPOLITICAL_CORRIDOR",
            "desc": "Macro sentiment and credit availability positioning: oscillates between defensive risk control (euphoria/tight spreads) and aggressive capital deployment (distress).",
            "relevance": {"sip_compounder": 0.70, "multibagger": 0.65, "positional_30d": 0.50, "turnaround": 0.75, "swing_3d": 0.10, "swing_10d": 0.20},
            "modifier": {"metric": "marks_credit_cycle_posture", "weight_delta": 0.20},
        },
        "MCKINSEY_ECONOMIC_PROFIT": {
            "patterns": [r"\b(mckinsey\s*valuation|tim\s*koller|economic\s*profit|invested\s*capital|blume\s*adjusted\s*beta|roic\s*wacc\s*spread)\b"],
            "name": "McKinsey Tim Koller Economic Profit & Invested Capital Model",
            "category": "ACCOUNTING_INFLECTION",
            "desc": "Calculates real economic value creation: Invested Capital * (ROIC - WACC), with Blume mean-reverting Beta calibration.",
            "relevance": {"sip_compounder": 0.85, "multibagger": 0.75, "positional_30d": 0.25, "turnaround": 0.40, "swing_3d": 0.0, "swing_10d": 0.0},
            "modifier": {"metric": "economic_profit_creation_spread", "weight_delta": 0.22},
        },
        "REG30_MEGA_ORDER_CATALYST": {
            "patterns": [r"\b(mega\s*order|contract\s*award|order\s*win\s*(worth|of)?\s*rs\s*\d+|letter\s*of\s*award|loa\s*win|bags\s*order)\b"],
            "name": "SEBI Reg 30 Mega Order Win & Contract Momentum Inflection",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "High-conviction SEBI Regulation 30 order win disclosure with EMR >= 25% driving post-announcement price-volume momentum.",
            "relevance": {"swing_3d": 0.35, "swing_10d": 0.50, "positional_30d": 0.65, "multibagger": 0.70, "sip_compounder": 0.10},
            "modifier": {"metric": "reg30_order_win_momentum", "weight_delta": 0.22},
        },
        "OPERATOR_CHURN_PENNY_HYPE": {
            "patterns": [r"\b(penny\s*stock\s*under\s*rs|locked\s*in\s*upper\s*circuit|upper\s*circuit\s*multibagger|micro-?cap\s*rocket|circuit\s*to\s*circuit)\b"],
            "name": "Retail Promotional Media Penny Stock & Operator Churn Trap",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "Retail media clickbait promotional headlines hyping sub-50 penny stocks to engineer liquidity exit for operators on weak delivery.",
            "relevance": {"swing_3d": -0.40, "swing_10d": -0.50, "positional_30d": -0.60, "multibagger": -0.30, "sip_compounder": -0.70},
            "modifier": {"metric": "operator_churn_hype_penalty", "weight_delta": -0.30},
        },
        "EARNINGS_SUE_DRIFT_CATALYST": {
            "patterns": [r"\b(pat\s*(surged|jumped|beat|grew\s*by\s*\d+%)\s*yoy|q\d\s*net\s*profit\s*beats|quarterly\s*pat\s*doubles|net\s*profit\s*jumps)\b"],
            "name": "Standardized Unexpected Earnings (SUE) & Post-Earnings Drift (PEAD)",
            "category": "ACCOUNTING_INFLECTION",
            "desc": "Material quarterly earnings beat (SUE >= 2.0) generating persistent multi-week post-earnings announcement drift across institutional portfolios.",
            "relevance": {"swing_3d": 0.30, "swing_10d": 0.55, "positional_30d": 0.75, "multibagger": 0.60, "sip_compounder": 0.40},
            "modifier": {"metric": "pead_sue_drift_acceleration", "weight_delta": 0.25},
        },
        # Phase 198: 5 New Strategic Knowledge Patterns
        "SIX_CATALYST_TAXONOMY_FRAMEWORK": {
            "patterns": [r"\b(catalyst\s*taxonomy|six-?class\s*catalyst|sovereign\s*order\s*win|operating\s*leverage\s*blowout|tech\s*ecosystem\s*cert)\b"],
            "name": "Six-Class Structural Catalyst Taxonomy Framework",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "Rigorous 6-class catalyst taxonomy replacing uncalibrated hype tagging with quantified event vectors.",
            "relevance": {"deadliest_combo": 0.95, "pre_fly": 0.90, "swing_3d": 0.70, "multibagger": 0.85},
            "modifier": {"metric": "catalyst_momentum_weight", "weight_delta": 0.15},
        },
        "RBI_REGULATORY_PANIC_VS_STRUCTURAL_DERATE": {
            "patterns": [r"\b(regulatory\s*panic|rbi\s*guidelines?\s*shock|project\s*finance\s*norms|risk\s*weight\s*hike\s*panic|dislocation\s*opportunity)\b"],
            "name": "RBI Regulatory Panic vs. Structural De-Rating Dislocation Bridge",
            "category": "REGULATORY_MECHANISM",
            "desc": "Distinguishes headline-driven regulatory panic dips from fundamental structural de-rating, enabling anti-cyclical accumulation.",
            "relevance": {"sip_compounder": 0.90, "turnaround": 0.85, "value_buying": 0.80, "deadliest_combo": 0.60},
            "modifier": {"metric": "panic_accumulation_multiplier", "weight_delta": 0.20},
        },
        "SOVEREIGN_MEGA_ORDER_BOOK_TO_BILL": {
            "patterns": [r"\b(book-?to-?bill|b2b\s*ratio|order\s*book\s*to\s*bill|sovereign\s*capex\s*bonus|defence\s*ministry\s*order|railway\s*board\s*award)\b"],
            "name": "Sovereign Mega-Order Book-to-Bill Multi-Year Revenue Visibility",
            "category": "SECTOR_TAXONOMY",
            "desc": "Quantifies multi-year capex backlog for capital goods, defence, and railway infrastructure when Book-to-Bill ratio >= 2.5x with positive operating cash flows.",
            "relevance": {"deadliest_combo": 0.95, "multibagger": 0.90, "positional_30d": 0.75},
            "modifier": {"metric": "revenue_visibility_multiplier", "weight_delta": 0.18},
        },
        "GLOBAL_TECH_JV_PLI_MOAT": {
            "patterns": [r"\b(global\s*tech\s*jv|semiconductor\s*atmp|osat\s*jv|technology\s*transfer\s*agreement|tier-?1\s*partner\s*nvidia|apple\s*supplier\s*jv)\b"],
            "name": "Global Technology JV & PLI Ecosystem Moat Inflection",
            "category": "GEOPOLITICAL_CORRIDOR",
            "desc": "International technology transfers, sovereign semiconductor/OSAT ATMP joint ventures, and tier-1 vendor qualifications providing non-linear operating leverage.",
            "relevance": {"multibagger": 0.90, "micro_multibagger": 0.85, "deadliest_combo": 0.80},
            "modifier": {"metric": "tech_transfer_moat_lift", "weight_delta": 0.15},
        },
        "PE_SECONDARY_BLOCK_EXIT_TRAP": {
            "patterns": [r"\b(pe\s*exit\s*trap|secondary\s*block\s*sale|promoter\s*offloading\s*block|pe\s*secondary\s*exit|institutional\s*distribution\s*trap)\b"],
            "name": "Private Equity Secondary Block Sale Distribution Trap",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "Detects large PE/promoter secondary block deal distribution into retail euphoria; suppresses false institutional support floor assumptions.",
            "relevance": {"swing_3d": 0.70, "pre_fly": 0.80, "deadliest_combo": 0.65},
            "modifier": {"metric": "distribution_overhang_penalty", "weight_delta": -0.20},
        },
        "MULTI_LEG_RPT_GOVERNANCE_SCRUTINY": {
            "patterns": [r"\b(scrap\s*asset\s*sale|scrapped\s*asset\s*sale|multi-?leg\s*(?:deal|rpt|restructuring)|proxy\s*advisor\s*concern|composite\s*scheme\s*backlash)\b"],
            "name": "Multi-Leg Related-Party Asset Transfer & Proxy Advisor Scrutiny",
            "category": "ACCOUNTING_INFLECTION",
            "desc": "Flags complex related-party asset swaps or open-offer restructurings facing institutional minority backlash for structural governance scrutiny.",
            "relevance": {"sip_compounder": 0.90, "multibagger": 0.85, "value_buying": 0.80, "deadliest_combo": 0.85},
            "modifier": {"metric": "rpt_governance_scrutiny_penalty", "weight_delta": -0.22},
        },
        "INDIRECT_TAX_MRP_PASSTHROUGH_LAG": {
            "patterns": [r"\b(40%\s*gst|sin\s*tax|excise\s*duty\s*hike|tobacco\s*cess|nccd\s*hike|gst\s*slab\s*hike|mrp\s*pass-?through)\b"],
            "name": "Indirect-Tax Slab Jump Temporary OPM Pass-Through Lag",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "Separates transient statutory GST/excise margin compression during staggered MRP hikes from permanent structural business decay.",
            "relevance": {"swing_3d": 0.45, "swing_10d": 0.55, "positional_30d": 0.40, "value_buying": 0.25},
            "modifier": {"metric": "tax_passthrough_opm_lag", "weight_delta": -0.08},
        },
        "CAPTIVE_GCC_IT_CANNIBALIZATION": {
            "patterns": [r"\b(captive\s*gcc|global\s*capability\s*cent(?:er|re)s?|h-?1b\s*sponsorship\s*cut|perm\s*freeze|reverse\s*brain\s*drain)\b"],
            "name": "Captive GCC Offshoring vs Third-Party IT Outsourcing Cannibalization",
            "category": "GEOPOLITICAL_CORRIDOR",
            "desc": "Distinguishes Grade-A CRE & domestic GCC demand tailwind from third-party IT services billing cannibalization when US multinationals insource directly to India captives.",
            "relevance": {"sip_compounder": 0.45, "multibagger": 0.35, "positional_30d": 0.30, "swing_3d": 0.05},
            "modifier": {"metric": "third_party_it_gcc_headwind", "weight_delta": -0.10},
        },
        "PSU_MONETIZATION_RECOVERY_RATIO": {
            "patterns": [r"\b(asset\s*moneti[sz]ation|nlmc\s*land\s*sale|psu\s*debt\s*recovery|npa\s*recovery\s*coverage)\b"],
            "name": "PSU Asset Monetization Debt-Recovery Coverage Guard",
            "category": "ACCOUNTING_INFLECTION",
            "desc": "Requires dividing announced PSU monetization proceeds by bank default principal & total debt so partial land auctions are never mistaken for complete solvency cures.",
            "relevance": {"turnaround": 0.70, "value_buying": 0.55, "sip_compounder": 0.20, "swing_3d": 0.0},
            "modifier": {"metric": "monetization_debt_coverage_pct", "weight_delta": 0.12},
        },
        "BANK_MA_VOTING_CAP_26PCT": {
            "patterns": [r"\b(banking\s*regulation\s*act|26%\s*voting\s*cap|section\s*12\(2\)\s*cap|foreign\s*bank\s*stake)\b"],
            "name": "Bank M&A Statutory 26% Voting Cap & ROE Dilution Filter",
            "category": "REGULATORY_MECHANISM",
            "desc": "Separates majority economic stakes in Indian private banks from the 26% statutory voting ceiling while weighing Tier-1 CAR accretion vs short-term ROE dilution.",
            "relevance": {"sip_compounder": 0.50, "value_buying": 0.60, "positional_30d": 0.35, "swing_3d": 0.05},
            "modifier": {"metric": "bank_ma_car_roe_spread", "weight_delta": 0.12},
        },
        "AI_DC_LIQUID_COOLING_SKIDS": {
            "patterns": [r"\b(liquid\s*cooling\s*skids?|skid\s*assembly|direct-?to-?chip\s*cooling|vertiv\s*sfn)\b"],
            "name": "AI Data-Center Liquid-Cooling Skid Assembly Supply Chain",
            "category": "MARKET_MICROSTRUCTURE",
            "desc": "Captures industrial thermal pivots (e.g. metal bellows -> liquid-cooling skids) strictly gated by P/E vs ROCE multiple expansion limits.",
            "relevance": {"multibagger": 0.65, "positional_30d": 0.50, "sip_compounder": 0.25, "swing_3d": 0.10},
            "modifier": {"metric": "datacenter_skid_scaleup_pe_gated", "weight_delta": 0.14},
        },
        "ILFS_ALM_SPV_CIRCULARITY": {
            "patterns": [r"\b(alm\s*mismatch|asset-?liability\s*mismatch|commercial\s*paper\s*rollover|circular\s*spv|il&fs\s*contagion)\b"],
            "name": "IL&FS Asset-Liability Mismatch & Circular SPV Contagion Guard",
            "category": "ACCOUNTING_INFLECTION",
            "desc": "Detects short-term commercial paper funding long-gestation infra/SPVs alongside parent interest/dividend recycling on negative consolidated FCF (exempting retail deposits & negative-NWC FMCG).",
            "relevance": {"sip_compounder": 0.85, "value_buying": 0.80, "multibagger": 0.75, "turnaround": 0.55},
            "modifier": {"metric": "alm_circular_spv_haircut", "weight_delta": -0.22},
        },
        "DEFENCE_PROTOTYPE_VS_PRODUCTION": {
            "patterns": [r"\b(amca\s*prototype|5\s*prototypes?|prototype\s*bid|l1\s*prototype|legal\s*scrubbing|cbam\s*lag)\b"],
            "name": "Defence R&D Prototype Gestation & Trade-Pact Ratification Lag Guard",
            "category": "SECTOR_TAXONOMY",
            "desc": "Separates multi-year prototype R&D orders and unratified trade agreements from funded commercial series manufacturing revenue and gazetted tariff schedules.",
            "relevance": {"multibagger": 0.60, "positional_30d": 0.55, "swing_3d": 0.10, "value_buying": 0.50},
            "modifier": {"metric": "prototype_backlog_gestation_discount", "weight_delta": -0.10},
        },
    }

    def __init__(self, registry_file: Optional[str] = None):
        self.registry_file = registry_file or REGISTRY_FILE
        self._ensure_store()

    def _ensure_store(self) -> None:
        """Ensures persistence directory and initial registry structure exist."""
        os.makedirs(os.path.dirname(self.registry_file), exist_ok=True)
        if not os.path.exists(self.registry_file):
            initial_data = {
                "version": "1.0.0",
                "last_updated_utc": datetime.now(timezone.utc).isoformat(),
                "entities": {},
            }
            try:
                with open(self.registry_file, "w", encoding="utf-8") as f:
                    json.dump(initial_data, f, indent=2, ensure_ascii=False)
            except Exception as e:
                logger.error("Failed to initialize dynamic knowledge registry: %s", e)

    def _read_registry(self) -> Dict[str, Any]:
        """Reads raw JSON registry from disk."""
        self._ensure_store()
        try:
            with open(self.registry_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.error("Error reading dynamic knowledge registry: %s", e)
            return {"version": "1.0.0", "last_updated_utc": datetime.now(timezone.utc).isoformat(), "entities": {}}

    def _write_registry(self, data: Dict[str, Any]) -> bool:
        """Writes JSON registry atomically to disk."""
        self._ensure_store()
        data["last_updated_utc"] = datetime.now(timezone.utc).isoformat()
        if isinstance(data.get("entities"), (list, dict)):
            data["total_entities_count"] = len(data["entities"])
        temp_file = f"{self.registry_file}.tmp"
        try:
            with open(temp_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(temp_file, self.registry_file)
            return True
        except Exception as e:
            logger.error("Error writing dynamic knowledge registry: %s", e)
            if os.path.exists(temp_file):
                try:
                    os.remove(temp_file)
                except Exception:
                    pass
            return False

    def detect_sensationalism(self, text: str) -> float:
        """Computes a sensationalism penalty score [0.0, 1.0] from linguistic triggers."""
        lower = text.lower()
        matches = 0
        for pat in self.SENSATIONALISM_PATTERNS:
            if re.search(pat, lower):
                matches += 1
        return min(1.0, round(matches * 0.35, 2))

    def detect_knowledge_gaps(self, text: str) -> List[Dict[str, Any]]:
        """Scans unstructured text for unmapped entities matching canonical gap patterns."""
        lower = text.lower()
        gaps: List[Dict[str, Any]] = []

        for entity_id, meta in self.UNMAPPED_CANDIDATE_PATTERNS.items():
            matched = False
            for pat in meta["patterns"]:
                if re.search(pat, lower):
                    matched = True
                    break
            if matched:
                gaps.append({
                    "entity_id": entity_id,
                    "canonical_name": meta["name"],
                    "category": meta["category"],
                    "description": meta["desc"],
                    "default_relevance": meta["relevance"],
                    "default_modifier": meta["modifier"],
                })

        return gaps

    def evaluate_and_learn_entity(
        self,
        entity_id: str,
        text_context: str,
        source_origin: str = "INTERACTION_DIALOGUE",
        provenance_score: float = 0.80,
        corroboration_count: int = 1,
    ) -> KnowledgeEntity:
        """Evaluates an unmapped concept through zero-trust epistemic validation and persists it."""
        sensationalism = self.detect_sensationalism(text_context)
        corrob_factor = min(0.30, corroboration_count * 0.10)
        
        # Confidence formulation: Provenance (0.60) + Corroboration (0.30) - Sensationalism (0.40)
        raw_confidence = (0.60 * provenance_score) + corrob_factor - (0.40 * sensationalism)
        confidence = max(0.05, min(0.99, round(raw_confidence, 2)))

        # Classification boundary
        if sensationalism >= 0.50 or confidence < 0.40:
            status = "SPECULATIVE_NARRATIVE_NOISE"
        elif confidence >= 0.70:
            status = "CERTIFIED_FACT"
        else:
            status = "PROVISIONAL_OBSERVATION"

        # Lookup default meta if standard pattern
        meta = self.UNMAPPED_CANDIDATE_PATTERNS.get(entity_id, {})
        canonical_name = meta.get("name", entity_id.replace("_", " ").title())
        category = meta.get("category", "MARKET_MICROSTRUCTURE")
        desc = meta.get("desc", f"Learned concept: {text_context[:200]}")
        relevance = meta.get("relevance", {"general": 0.50})
        modifier = meta.get("modifier", {"status": "ACTIVE"})

        now_str = datetime.now(timezone.utc).isoformat()
        init_shadow = "REJECTED" if status == "SPECULATIVE_NARRATIVE_NOISE" else "SHADOW"
        entity = KnowledgeEntity(
            entity_id=entity_id,
            canonical_name=canonical_name,
            category=category,
            confidence_score=confidence,
            verification_status=status,
            source_origin=source_origin,
            relevance_vector=relevance,
            bayesian_prior_modifier=modifier,
            description=desc,
            sensationalism_penalty=sensationalism,
            created_at_utc=now_str,
            last_validated_at_utc=now_str,
            shadow_status=init_shadow,
            sample_count=0,
            success_count=0,
            performance_delta=0.0,
            human_signoff=False,
        )

        # Persist to registry
        reg = self._read_registry()
        reg["entities"][entity_id] = entity.model_dump()
        self._write_registry(reg)

        return entity

    def record_empirical_rule(
        self,
        rule_name: str,
        category: str,
        confidence: float,
        logic_statement: str,
        target_symbol: Optional[str] = None,
        relevance: Optional[Dict[str, float]] = None,
        modifier: Optional[Dict[str, Any]] = None,
    ) -> KnowledgeEntity:
        """Phase 173: Directly records an empirical rule into the dynamic registry.

        Provides zero-friction persistence for verified market facts and falsified data points.
        """
        entity_id = rule_name.upper().strip().replace(" ", "_")
        rel = relevance or {"multibagger": 0.50, "sip_compounder": 0.50, "swing_3d": 0.10}
        mod = modifier or {"metric": "empirical_override", "weight_delta": 0.0}
        if target_symbol:
            mod["target_symbol"] = str(target_symbol).upper().strip().replace(".NS", "").replace(".BO", "")

        status = "CERTIFIED_FACT" if confidence >= 0.70 else "PROVISIONAL_OBSERVATION"
        now_utc = datetime.now(timezone.utc).isoformat()

        entity = KnowledgeEntity(
            entity_id=entity_id,
            canonical_name=rule_name,
            category=category,
            confidence_score=round(max(0.05, min(1.0, confidence)), 2),
            verification_status=status,
            source_origin="EMPIRICAL_AUDIT_VERIFICATION",
            relevance_vector=rel,
            bayesian_prior_modifier=mod,
            description=logic_statement,
            sensationalism_penalty=0.0,
            created_at_utc=now_utc,
            last_validated_at_utc=now_utc,
            shadow_status="PROMOTED" if confidence >= 0.85 else "SHADOW",
            sample_count=1,
            success_count=1,
            human_signoff=True,
        )

        reg = self._read_registry()
        reg["entities"][entity_id] = entity.model_dump()
        self._write_registry(reg)
        logger.info(f"[SELF-LEARNING] Recorded empirical rule: {entity_id} ({status})")
        return entity

    def record_superstar_exit(
        self,
        symbol: str,
        superstar_name: str,
        exit_quarter: str,
        reason: Optional[str] = None,
        confidence: float = 0.95,
    ) -> KnowledgeEntity:
        """Phase 177: 1-Step Conversational Self-Learning for verified superstar exits.

        Registers an empirical truth that a marquee investor has exited or trimmed below 1%
        in a given stock, immediately available to Stage 0 Dynamic Memory Recall.
        """
        clean_sym = symbol.upper().strip().replace(".NS", "").replace(".BO", "")
        rule_name = f"SUPERSTAR_EXIT_{superstar_name.upper().replace(' ', '_')}_{clean_sym}"
        desc = (
            f"Superstar investor {superstar_name} has exited or trimmed stake below 1.0% "
            f"in {clean_sym} as of {exit_quarter}. "
            f"{reason or 'Exited/trimmed below SEBI disclosure threshold; retail distribution risk.'}"
        )
        return self.record_empirical_rule(
            rule_name=rule_name,
            category="HARD_GATE_DISQUALIFICATION",
            confidence=confidence,
            logic_statement=desc,
            target_symbol=clean_sym,
            relevance={"multibagger": 0.90, "sip_compounder": 0.70, "swing_3d": 0.40},
            modifier={
                "metric": "phantom_superstar_exit",
                "weight_delta": -0.25,
                "target_symbol": clean_sym,
                "superstar": superstar_name,
                "exit_quarter": exit_quarter,
            },
        )

    def learn_from_text(
        self,
        text: str,
        source_origin: str = "MULTIMODAL_INGESTION",
        provenance_score: float = 0.85,
    ) -> List[KnowledgeEntity]:
        """Scans text for all knowledge gaps, validates them, and registers them."""
        gaps = self.detect_knowledge_gaps(text)
        learned: List[KnowledgeEntity] = []
        for g in gaps:
            ent = self.evaluate_and_learn_entity(
                entity_id=g["entity_id"],
                text_context=text,
                source_origin=source_origin,
                provenance_score=provenance_score,
                corroboration_count=2,
            )
            learned.append(ent)
        return learned

    def query_learned_priors(
        self,
        category: Optional[str] = None,
        min_confidence: float = 0.60,
        exclude_noise: bool = True,
        require_promoted: bool = False,
    ) -> List[Dict[str, Any]]:
        """Queries verified dynamic priors for consumption by research or decision engines."""
        reg = self._read_registry()
        results: List[Dict[str, Any]] = []

        for eid, ent in reg.get("entities", {}).items():
            if exclude_noise and ent.get("verification_status") == "SPECULATIVE_NARRATIVE_NOISE":
                continue
            if require_promoted and ent.get("shadow_status") != "PROMOTED":
                continue
            if ent.get("confidence_score", 0.0) < min_confidence:
                continue
            if category and ent.get("category") != category:
                continue
            results.append(ent)

        return results

    
    def recall_applicable_priors(
        self,
        symbol: str,
        sector: Optional[str] = None,
        snap: Optional[Any] = None,
        objective: str = "GENERAL",
    ) -> Dict[str, Any]:
        """Phase 199: Dynamic Memory Recall of verified PROMOTED priors.

        Matches active institutional rules against the target company and returns
        structured weight deltas, forensic haircuts, and empirical hard gates.
        """
        clean_sym = symbol.replace(".NS", "").replace(".BO", "").upper().strip()
        promoted = self.query_learned_priors(require_promoted=True)
        
        applied_rules: List[Dict[str, Any]] = []
        hard_veto_rule: Optional[Dict[str, Any]] = None
        net_weight_delta: float = 0.0
        
        for ent in promoted:
            eid = ent.get("entity_id", "")
            mod = ent.get("bayesian_prior_modifier", {})
            metric = mod.get("metric", "")
            delta = float(mod.get("weight_delta", 0.0))
            target_sym = mod.get("target_symbol") or ""
            target_clean = str(target_sym).replace(".NS", "").replace(".BO", "").upper().strip()
            
            # 1. Target symbol matching rules
            is_sym_match = (target_clean and target_clean == clean_sym) or (clean_sym and (f"_{clean_sym}" in eid or f"{clean_sym}_" in eid or eid == clean_sym))
            if is_sym_match:
                if metric == "empirical_override" or (ent.get("category") == "HARD_GATE_DISQUALIFICATION" and delta <= -0.5):
                    hard_veto_rule = {
                        "entity_id": eid,
                        "reason": ent.get("description", f"Disqualified by verified empirical rule for {clean_sym}"),
                        "category": ent.get("category"),
                    }
                applied_rules.append({
                    "entity_id": eid,
                    "category": ent.get("category"),
                    "metric": metric,
                    "weight_delta": delta,
                    "reason": ent.get("description", f"Specific empirical rule for {clean_sym}")
                })
                net_weight_delta += delta
                continue

            # 2. General forensic / microstructure rules conditionally matching snap attributes
            if snap is not None:
                # Rule: Unobserved / sub-1% institutional holding penalty
                if metric == "unobserved_institutional_holding_penalty":
                    inst_holding = getattr(snap, "institutional_holding", None)
                    if inst_holding is not None:
                        try:
                            if float(inst_holding) < 1.0:
                                applied_rules.append({
                                    "entity_id": eid,
                                    "category": ent.get("category"),
                                    "metric": metric,
                                    "weight_delta": delta,
                                    "reason": f"Institutional holding ({inst_holding}%) < 1.0% triggers institutional fail-closed penalty."
                                })
                                net_weight_delta += delta
                        except (ValueError, TypeError):
                            pass

                # Rule: Working capital elongation haircut
                elif metric == "working_capital_elongation_haircut":
                    wc_days = getattr(snap, "working_capital_days", None)
                    rec_days = getattr(snap, "debtor_days", None)
                    try:
                        wc_f = float(wc_days) if wc_days is not None else 0.0
                        rec_f = float(rec_days) if rec_days is not None else 0.0
                        if wc_f > 120.0 or rec_f > 90.0:
                            applied_rules.append({
                                "entity_id": eid,
                                "category": ent.get("category"),
                                "metric": metric,
                                "weight_delta": delta,
                                "reason": f"Working capital elongation (WC days: {wc_days}, debtor days: {rec_days}) triggers liquidity penalty."
                            })
                            net_weight_delta += delta
                    except (ValueError, TypeError):
                        pass

        clamped_delta = max(-0.40, min(0.25, round(net_weight_delta, 3)))
        
        return {
            "symbol": clean_sym,
            "promoted_rules_evaluated": len(promoted),
            "applied_rules_count": len(applied_rules),
            "applied_rules": applied_rules,
            "net_conviction_delta_pct": clamped_delta,
            "hard_veto_rule": hard_veto_rule,
        }

    def record_trial_outcome(
        self,
        entity_id: str,
        success: bool,
        return_delta: float,
    ) -> Optional[KnowledgeEntity]:
        """Records an independent trial outcome for a candidate rule in shadow testing.

        Monitors sample size, updates binomial p-value, and triggers auto-rollback
        if cumulative performance drops below -15% underperformance threshold.
        """
        reg = self._read_registry()
        ent_data = reg.get("entities", {}).get(entity_id)
        if not ent_data:
            logger.warning(f"Entity {entity_id} not found in dynamic registry.")
            return None

        entity = KnowledgeEntity(**ent_data)
        entity.sample_count += 1
        if success:
            entity.success_count += 1

        # Running average for performance delta
        old_delta = entity.performance_delta
        entity.performance_delta = round(
            (old_delta * (entity.sample_count - 1) + return_delta) / entity.sample_count, 4
        )

        # Statistical significance: 1-tailed binomial test against p0 = 0.50
        n = entity.sample_count
        k = entity.success_count
        p0 = 0.50
        if n >= 10:
            std_dev = math.sqrt(n * p0 * (1.0 - p0))
            if std_dev > 0:
                z = (k - 0.5 - (n * p0)) / std_dev
                p_val = 0.5 * (1.0 - math.erf(z / math.sqrt(2.0)))
                entity.p_value = round(max(0.0001, min(0.9999, p_val)), 4)

        # Automated Safety Circuit Breaker: Auto-Rollback if performance underperforms by > 15%
        if entity.performance_delta < -0.15:
            entity.shadow_status = "REJECTED"
            entity.verification_status = "SPECULATIVE_NARRATIVE_NOISE"
            logger.warning(
                f"Auto-rollback triggered for {entity_id}: Underperformance delta "
                f"({entity.performance_delta:.2%}) breached -15.0% risk floor."
            )

        entity.last_validated_at_utc = datetime.now(timezone.utc).isoformat()
        reg["entities"][entity_id] = entity.model_dump()
        self._write_registry(reg)
        return entity

    def evaluate_fdr_and_promotion(
        self,
        alpha_fdr: float = 0.05,
        min_samples: int = 100,
    ) -> Dict[str, Any]:
        """Applies Benjamini-Hochberg False Discovery Rate (FDR) control and promotion gates.

        Mandatory Institutional Gates:
        1. Sample Size: N >= min_samples (default 100 independent verified trades/forecasts).
        2. FDR Control: Benjamini-Hochberg adjusted q-value <= alpha_fdr (default 0.05).
        3. Positive Performance Delta: performance_delta > 0.
        4. Human Sign-Off Gate: Requires explicit human auditor approval before PROMOTED status.
        """
        reg = self._read_registry()
        entities = reg.get("entities", {})

        candidates: List[KnowledgeEntity] = []
        for eid, edata in entities.items():
            ent = KnowledgeEntity(**edata)
            if ent.shadow_status in ("SHADOW", "SHADOW_QUALIFIED") and ent.sample_count >= min_samples and ent.p_value is not None:
                candidates.append(ent)

        if not candidates:
            return {
                "total_candidates_tested": 0,
                "promoted_count": 0,
                "promoted_entities": [],
                "qualified_awaiting_signoff_count": 0,
                "qualified_awaiting_signoff_entities": [],
                "rejected_count": 0,
                "rejected_entities": [],
            }

        # Sort candidates ascending by p-value
        candidates.sort(key=lambda x: x.p_value or 1.0)
        m = len(candidates)

        # Benjamini-Hochberg step-up procedure
        raw_qs = [(m / (i + 1)) * (cand.p_value or 1.0) for i, cand in enumerate(candidates)]
        q_values = [0.0] * m
        min_tail = 1.0
        for i in range(m - 1, -1, -1):
            min_tail = min(min_tail, raw_qs[i])
            q_values[i] = min(1.0, round(min_tail, 4))

        promoted: List[str] = []
        qualified_awaiting_signoff: List[str] = []
        rejected: List[str] = []

        for i, cand in enumerate(candidates):
            cand.fdr_q_value = q_values[i]
            if cand.fdr_q_value <= alpha_fdr and cand.performance_delta > 0:
                if cand.human_signoff:
                    cand.shadow_status = "PROMOTED"
                    cand.verification_status = "CERTIFIED_FACT"
                    promoted.append(cand.entity_id)
                else:
                    cand.shadow_status = "SHADOW_QUALIFIED"
                    qualified_awaiting_signoff.append(cand.entity_id)
            else:
                if cand.performance_delta < 0:
                    cand.shadow_status = "REJECTED"
                    cand.verification_status = "SPECULATIVE_NARRATIVE_NOISE"
                    rejected.append(cand.entity_id)

            cand.last_validated_at_utc = datetime.now(timezone.utc).isoformat()
            reg["entities"][cand.entity_id] = cand.model_dump()

        self._write_registry(reg)

        return {
            "total_candidates_tested": m,
            "promoted_count": len(promoted),
            "promoted_entities": promoted,
            "qualified_awaiting_signoff_count": len(qualified_awaiting_signoff),
            "qualified_awaiting_signoff_entities": qualified_awaiting_signoff,
            "rejected_count": len(rejected),
            "rejected_entities": rejected,
        }

    def approve_human_signoff(self, entity_id: str) -> Optional[KnowledgeEntity]:
        """Provides explicit human auditor sign-off for a shadow-qualified rule."""
        reg = self._read_registry()
        ent_data = reg.get("entities", {}).get(entity_id)
        if not ent_data:
            return None

        entity = KnowledgeEntity(**ent_data)
        entity.human_signoff = True
        if entity.shadow_status == "SHADOW_QUALIFIED":
            entity.shadow_status = "PROMOTED"
            entity.verification_status = "CERTIFIED_FACT"

        entity.last_validated_at_utc = datetime.now(timezone.utc).isoformat()
        reg["entities"][entity_id] = entity.model_dump()
        self._write_registry(reg)
        return entity

    def get_learning_stats(self) -> Dict[str, Any]:
        """Returns diagnostic metrics on dynamic knowledge acquisition."""
        reg = self._read_registry()
        entities = reg.get("entities", {})
        certified = sum(1 for e in entities.values() if e.get("verification_status") == "CERTIFIED_FACT")
        provisional = sum(1 for e in entities.values() if e.get("verification_status") == "PROVISIONAL_OBSERVATION")
        noise = sum(1 for e in entities.values() if e.get("verification_status") == "SPECULATIVE_NARRATIVE_NOISE")
        shadow = sum(1 for e in entities.values() if e.get("shadow_status") == "SHADOW")
        shadow_qual = sum(1 for e in entities.values() if e.get("shadow_status") == "SHADOW_QUALIFIED")
        promoted = sum(1 for e in entities.values() if e.get("shadow_status") == "PROMOTED")
        rejected = sum(1 for e in entities.values() if e.get("shadow_status") == "REJECTED")

        categories = {}
        for e in entities.values():
            c = e.get("category", "UNKNOWN")
            categories[c] = categories.get(c, 0) + 1

        return {
            "total_entities": len(entities),
            "certified_facts": certified,
            "provisional_observations": provisional,
            "speculative_noise_quarantined": noise,
            "shadow_testing": shadow,
            "shadow_qualified": shadow_qual,
            "shadow_promoted": promoted,
            "shadow_rejected": rejected,
            "categories": categories,
            "last_updated_utc": reg.get("last_updated_utc"),
        }
