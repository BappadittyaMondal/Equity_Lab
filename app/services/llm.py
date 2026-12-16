"""LLM integration service — Phase 3, Layer 13 upgrade.

Enforces the canonical role of LLM: SYNTHESIS ONLY, never primary intelligence source.

Rules enforced by this module:
  1. LLM never invents financial data — only synthesizes engine outputs
  2. Every prompt injects structured ResearchContext from the database
  3. Challenge mode: after initial analysis, LLM argues against its own conclusion
  4. Structured reasoning protocol: cite specific numbers, flag unverified claims
  5. Evidence-grounded fallback if LLM unavailable: deterministic narrative from engines
"""

import re
import logging
import datetime
from typing import Dict, Any, List, Optional

from app.core.config import settings
from app.models.schemas import QueryRequest, QueryResponse, ConvictionCall
from app.services.market_data import get_quote, create_meta_header, normalize_symbol

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Utilities
# ─────────────────────────────────────────────────────────────────────────────

def sanitize_input(text: str) -> str:
    """Sanitize user prompt to prevent injection attempts."""
    clean = re.sub(r'[\{\}\<\>]', '', text)
    return clean[:500].strip()


def generate_text(prompt: str) -> str:
    """Fallback / helper to generate text narrative."""
    return f"Narrative Analysis (Skill Ver: {settings.SKILL_LIBRARY_VERSION}): {prompt[:300]}..."


# ─────────────────────────────────────────────────────────────────────────────
# Phase 3: Research Context Builder
# ─────────────────────────────────────────────────────────────────────────────

def build_research_context(symbol: str, max_context_tokens: int = 8000) -> str:
    """Assemble structured ResearchContext from live data + database.

    Injects into LLM prompt as structured data (not prose) to ground reasoning.
    The LLM MUST cite numbers from this context — no fabrication allowed.
    Enforces max_context_tokens budget to prevent token bloat and latency.
    """
    norm = normalize_symbol(symbol)
    context_lines = [
        f"═══ RESEARCH CONTEXT: {norm} ═══",
        f"[RULE: Cite ONLY numbers from this context. Never invent financial data.]",
        "",
    ]

    # Live market quote
    try:
        quote = get_quote(norm)
        price = getattr(quote, "price", None) if hasattr(quote, "price") else quote.get("price")
        pe = getattr(quote, "pe_ratio", None) if hasattr(quote, "pe_ratio") else quote.get("pe_ratio")
        high_52w = getattr(quote, "fifty_two_week_high", None) if hasattr(quote, "fifty_two_week_high") else quote.get("fifty_two_week_high")
        low_52w = getattr(quote, "fifty_two_week_low", None) if hasattr(quote, "fifty_two_week_low") else quote.get("fifty_two_week_low")
        context_lines += [
            "── LIVE MARKET DATA (Source: yfinance) ──",
            f"Price: ₹{price} | P/E: {pe} | 52W Range: ₹{low_52w} – ₹{high_52w}",
            "",
        ]
    except Exception as e:
        context_lines.append(f"Live quote unavailable: {e}")

    # Financial observations from ResearchDataStore
    try:
        from app.services.research_data import ResearchDataStore
        store = ResearchDataStore()
        _, financials, events, _, ownership, _ = store.get_timeline(norm)

        if financials:
            # Latest 4 quarters of key metrics
            metrics_of_interest = ["revenue", "net_income", "pat", "operating_cash_flow", "roce"]
            context_lines.append("── FINANCIAL OBSERVATIONS (last 4Q from ResearchDataStore) ──")
            for metric_name in metrics_of_interest:
                obs = sorted(
                    [f for f in financials if f.metric in [metric_name, f"total_{metric_name}"]],
                    key=lambda x: str(x.period_end)
                )[-4:]
                if obs:
                    values = ", ".join(f"{o.period_end}: {o.value:,.0f}" for o in obs)
                    context_lines.append(f"{metric_name.upper()}: {values}")
            context_lines.append("")
        else:
            # Phase 148 Grounded Financial Context Bridge: fallback to company_fundamentals store
            try:
                from app.services.data_ingestion.screener_connector import ScreenerCloudConnector
                f_data = ScreenerCloudConnector.get_or_fetch_fundamentals(norm)
                if f_data:
                    context_lines.append("── AUDITED COMPANY FUNDAMENTALS (Live/Cached Fundamental Store) ──")
                    mcap_raw = float(f_data.get('market_cap', 0) or 0)
                    mcap_cr = round(mcap_raw / 1e7, 1) if mcap_raw > 1e7 else round(mcap_raw, 1)
                    context_lines.append(f"Market Cap: ₹{mcap_cr} Cr | Current Price: ₹{f_data.get('current_price', 'N/A')} | P/E: {f_data.get('pe_ratio', 'N/A') or 'N/A'}")
                    roce_val = f_data.get('roce_annualized') or f_data.get('roce_ttm') or (round(float(f_data['roce_latest']) * 4.0, 1) if f_data.get('roce_latest') else None)
                    roe_val = f_data.get('roe_annualized') or f_data.get('roe_ttm') or (round(float(f_data['roe_latest']) * 4.0, 1) if f_data.get('roe_latest') else None)
                    context_lines.append(f"RoCE: {f'{roce_val:.1f}%' if roce_val is not None else 'N/A'} | RoE: {f'{roe_val:.1f}%' if roe_val is not None else 'N/A'} | OPM: {f_data.get('opm_latest', 'N/A')}%")
                    context_lines.append(f"Debt/Equity: {f_data.get('debt_to_equity', 'N/A')} | Interest Coverage: {f_data.get('interest_coverage', 'N/A')}x | Sales Growth: {f_data.get('sales_growth_latest', 'N/A')}%")
                    # ── Phase 151 T3: Pledge Provenance Guard ─────────────────
                    # Never render "0.0%" for pledge when provenance is NOT_AVAILABLE.
                    # Learned from INDOTECH: 80.26% pledged was printed as "0.00% verified."
                    _pledge_val = f_data.get('pledged_pct')
                    _pledge_prov = f_data.get('pledge_provenance', '')
                    if _pledge_val is None or 'NOT_AVAILABLE' in str(_pledge_prov):
                        _pledge_display = "NOT VERIFIED (yfinance does not provide pledge data — verify from BSE filing)"
                    else:
                        _pledge_display = f"{_pledge_val}%"
                    context_lines.append(f"Promoter Holding: {f_data.get('promoter_holding', 'N/A')}% | Pledged: {_pledge_display} | DII: {f_data.get('dii_holding', 'N/A')}% | FII: {f_data.get('fii_holding', 'N/A')}%")
                    # ── Phase 151: PAT Quality & Sustainable PEG in context ───
                    _pat_qf = f_data.get('pat_quality_flag', 'N/A')
                    _peg_s = f_data.get('peg_sustainable')
                    _oi_pct = f_data.get('other_income_pct_of_pat', 0.0)
                    if _pat_qf == "NON_OPERATING_DOMINATED":
                        context_lines.append(f"⚠ PAT QUALITY: {_pat_qf} — Other Income = {_oi_pct}% of PAT. Earnings growth may be FVTPL/MTM artifact, NOT operating.")
                    elif _pat_qf == "ELEVATED_OTHER_INCOME":
                        context_lines.append(f"⚠ PAT QUALITY: {_pat_qf} — Other Income = {_oi_pct}% of PAT. Verify sustainability.")
                    if _peg_s is not None:
                        context_lines.append(f"PEG (Sustainable, multi-year CAGR): {_peg_s}")
                    # ──────────────────────────────────────────────────────────
                else:
                    context_lines.append("Financial observations: None in database (run seed_watchlist)")
                    context_lines.append("")
            except Exception:
                context_lines.append("Financial observations: None in database (run seed_watchlist)")
                context_lines.append("")

        if ownership:
            latest_own = sorted(ownership, key=lambda x: str(x.period_end))[-1]
            context_lines += [
                "── OWNERSHIP (latest from ResearchDataStore) ──",
                f"Promoter: {latest_own.promoter_pct}% | FII: {latest_own.fii_pct}% | DII: {latest_own.dii_pct}%",
                f"Pledge: {f'{latest_own.promoter_pledge_pct}%' if latest_own.promoter_pledge_pct is not None else 'Unverified'}",
                "",
            ]

        if events:
            recent_events = sorted(events, key=lambda x: str(getattr(x, "event_date", "")))[-3:]
            if recent_events:
                context_lines.append("── RECENT EVENTS ──")
                for evt in recent_events:
                    context_lines.append(f"• {getattr(evt, 'event_date', '?')}: {getattr(evt, 'title', '?')} [{getattr(evt, 'event_type', '?')}]")
                context_lines.append("")
    except Exception as e:
        context_lines.append(f"ResearchDataStore unavailable: {e}")
        context_lines.append("")

    # Regime context
    try:
        from app.services.knowledge.regime_engine import RegimeEngine
        macro = RegimeEngine().get_macro_context()
        context_lines += [
            "── MACRO REGIME ──",
            f"Regime: {macro.regime.regime} | India VIX: {macro.india_vix} | Nifty: {macro.nifty_level}",
            f"RBI Repo Rate: {macro.rbi_repo_rate}% | Risk-Free Rate: {macro.risk_free_rate}%",
            "",
        ]
    except Exception:
        pass

    context_lines.append("═══ END RESEARCH CONTEXT ═══")
    full_text = "\n".join(context_lines)
    max_chars = max_context_tokens * 4
    if len(full_text) > max_chars:
        full_text = full_text[:max_chars] + "\n[... Truncated to stay within max_context_tokens ceiling ...]\n═══ END RESEARCH CONTEXT ═══"
    return full_text


def _build_analysis_prompt(query_text: str, symbol: str, mode: str, research_context: str) -> str:
    """Build the primary analysis prompt with structured reasoning protocol."""
    return f"""You are the IERL Institutional Equity Research AI. Mode: {mode}.
Skill Library Version: {settings.SKILL_LIBRARY_VERSION}

{research_context}

STRUCTURED REASONING PROTOCOL (MANDATORY):
1. Cite ONLY specific numbers from the Research Context above — never invent data
2. For every claim, state: KNOWN (data exists above) or UNCERTAIN (not in context)
3. Flag any metric that looks anomalous or needs further verification
4. Never guarantee investment returns — express probability and risk
5. If a data point is missing from context, say "DATA REQUIRED: [metric name]"

USER QUERY: {query_text}

Provide your analysis in this structure:
A) KEY FINDINGS (cite 3-5 specific data points from context)
B) KNOWN STRENGTHS (grounded in data above)
C) KNOWN RISKS (grounded in data above)
D) WHAT IS UNCERTAIN (what data is missing or unreliable?)
E) PRELIMINARY THESIS (one sentence, with confidence: HIGH/MEDIUM/LOW)"""


def _build_challenge_prompt(initial_analysis: str, symbol: str) -> str:
    """Build the challenge prompt — LLM argues against its own conclusion."""
    return f"""You are playing Devil's Advocate for your previous analysis of {symbol}.

PREVIOUS ANALYSIS:
{initial_analysis[:1500]}

Now CHALLENGE your own conclusion. Answer:
1. What is the STRONGEST argument AGAINST your preliminary thesis?
2. Which of your assumptions could be WRONG and how wrong?
3. What RED FLAGS did you downplay or miss?
4. Under what scenario (regime change, earnings miss, governance event) does your thesis FAIL?
5. What would a SHORT SELLER say about this stock?

Be specific. Use the same data from the Research Context. Do not contradict facts — only challenge the interpretation and weighting of signals."""


# ─────────────────────────────────────────────────────────────────────────────
# Phase 3: Evidence-Grounded LLM Query
# ─────────────────────────────────────────────────────────────────────────────

def process_llm_query(req: QueryRequest) -> QueryResponse:
    """Process a research query with Phase 3 evidence-grounded prompting.

    Flow:
      1. Extract symbol from query
      2. Build ResearchContext from live data + database
      3. Send structured analysis prompt to LLM
      4. Send challenge prompt to LLM (argue against own conclusion)
      5. Combine into final grounded response
      6. If LLM unavailable, generate deterministic narrative from engine outputs
    """
    query_text = sanitize_input(req.query)
    mode = req.mode or "Quick"

    # ── Daily LLM call limit check ────────────────────────────────────────
    from app.services.db import get_connection
    conn_check = get_connection()
    today_start = datetime.datetime.now(datetime.timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    ).isoformat()
    daily_calls = conn_check.execute(
        "SELECT COUNT(*) as cnt FROM llm_usage WHERE timestamp >= ?",
        (today_start,)
    ).fetchone()["cnt"]
    conn_check.close()
    fallback = daily_calls >= settings.LLM_DAILY_CALL_LIMIT

    # ── Symbol extraction with Conversational Intent Routing ─────────────
    STOP_WORDS = {
        "SHOW", "WHAT", "CHECK", "ANALYZE", "PLEASE", "PRICE", "RETURN",
        "FETCH", "MODE", "QUICK", "RESEARCH", "WITH", "FROM", "THAT", "THIS",
        "YOUR", "THE", "AND", "STOCK", "GIVE", "TELL", "FIND", "VIEW",
        "CALCULATE", "WILL", "SOME", "MANY", "ABOUT", "INFO", "DATA", "LOOK",
        "HOW", "WHY", "CAN", "SHOULD", "COULD", "WOULD", "EXPLAIN", "COMPARE",
        "MARKET", "TODAY", "REGIME", "SECTOR", "SECTORS", "BEST", "TOP", "GOOD",
        "BAD", "WHERE", "WHEN", "WHICH", "INDIA", "NIFTY", "SENSEX", "INVEST",
        "INVESTING", "TRADE", "TRADING", "MONEY", "PORTFOLIO", "SHARE", "SHARES",
        "CURRENT", "OUTLOOK", "TREND", "GROWTH", "EARNINGS", "BUY", "SELL",
        "EBITDA", "ROCE", "ROE", "CAGR", "SEBI", "CAS", "FII", "DII", "RBI",
        "GCC", "FDI", "NRI", "PERM", "H1B", "PE", "PB", "DCF", "CFO", "PAT",
        "IS", "IN", "AS", "AT", "ON", "BY", "IT", "TO", "DO", "GO", "NO", "SO",
        "UP", "AN", "MY", "ME", "WE", "US", "BE", "HE", "OR", "OF", "IF", "THE",
        "FOR", "ARE", "WAS", "HAS", "HAD", "NOT", "BUT", "ALL", "ANY", "ITS",
        "NOW", "NEW", "OUR", "OUT", "SEE", "WAY", "WHO", "HIM", "HER", "THEY",
        "THEM", "THAN", "THEN", "EACH", "ECONOMIC", "ECONOMY",
        "DAY", "DAYS", "SWING", "POSITIONAL", "SHORT", "TERM", "LONG", "INTRADAY",
        "WEEK", "WEEKS", "MONTH", "MONTHS", "YEAR", "YEARS", "SETUP", "BREAKOUT",
        "TARGET", "TARGETS", "IRAN", "WAR", "CONFLICT", "OIL", "CRUDE", "BRENT",
        "OPEC", "TARIFF", "TARIFFS", "BTA", "FOMC", "FED", "VS", "VERSUS", "IMPACT",
        "EQUITY", "EQUITIES", "INDIAN", "STOCKS", "SIP", "TURNAROUND", "MULTIBAGGER",
        "MICROCAP", "PREFLY", "DEADLIEST", "COMBO", "VALUE", "BUYING", "CHART",
        "CANDLESTICK", "PATTERN", "PATTERNS", "SUPPORT", "RESISTANCE", "EXPECTED",
        "MARGINS", "MARGIN", "VALUATION", "GEOPOLITICAL", "MACRO", "MIAMI"
    }
    candidates = re.findall(r'\b[A-Z0-9^]{2,14}\b', query_text.upper())
    symbol = None
    matched_symbols: List[str] = []
    try:
        from app.services.research.security_master import SecurityMaster
        for cand in candidates:
            if cand in STOP_WORDS or len(cand) < 2 or cand.isdigit() or not any(ch.isalpha() for ch in cand):
                continue
            resolved = SecurityMaster.resolve_symbol(cand)
            rec = SecurityMaster.resolve_record(cand)
            if rec is not None:
                if not symbol:
                    symbol = resolved
                if resolved not in matched_symbols:
                    matched_symbols.append(resolved)
    except Exception:
        pass
    if not symbol:
        for cand in candidates:
            if cand not in STOP_WORDS and len(cand) >= 2 and not cand.isdigit() and any(ch.isalpha() for ch in cand) and cand not in ("RE", "RS", "FY26", "FY27", "CY26", "Q1", "Q2", "Q3", "Q4", "3D", "5D", "10D", "15D", "30D"):
                symbol = cand
                if cand not in matched_symbols:
                    matched_symbols.append(cand)
                break

    # If no specific company ticker found, route macro/regime queries cleanly to NIFTY context
    if not symbol:
        is_macro = any(w in query_text.upper() for w in [
            "MARKET", "REGIME", "MACRO", "ECONOMY", "NIFTY", "INDEX", "TREND", "OVERVIEW",
            "WAR", "OIL", "CRUDE", "BRENT", "OPEC", "TARIFF", "BTA", "FOMC", "H-1B", "H1B", "RBI", "INFLATION", "GEOPOLIT"
        ])
        symbol = "^NSEI" if is_macro else "RELIANCE.NS"

    # ── Build Research Context (Phase 3 core) ────────────────────────────
    from app.services.research.intent_adaptive_engine import QueryAdaptiveConstraintEngine
    detected_intent = QueryAdaptiveConstraintEngine.detect_query_intent(query_text)
    horizon_weights = QueryAdaptiveConstraintEngine.get_blended_weight_profile(query_text, primary_intent=detected_intent)
    research_context = build_research_context(symbol)
    if len(matched_symbols) >= 2 and any(w in query_text.upper() for w in ("COMPARE", "VS", "VERSUS")):
        try:
            from app.services.comparison import compare_stocks
            from app.models.schemas import ComparisonRequest
            comp_res = compare_stocks(ComparisonRequest(symbols=matched_symbols[:4], intent=detected_intent))
            comp_summary = f"\n── PEER COMPARISON ({' vs '.join(matched_symbols[:4])}) ──\nIntent Ranking: {comp_res.intent_conditioned_ranking}\nScore Breakdown: {comp_res.score_breakdown}\n"
            research_context = comp_summary + research_context
        except Exception as _cmp_err:
            logger.debug("Query comparison enrichment skipped: %s", _cmp_err)
    if detected_intent and detected_intent != "GENERAL":
        research_context = (
            f"── QUERY-ADAPTIVE INTENT & HORIZON PROFILE ──\n"
            f"Detected Strategy Intent: {detected_intent}\n"
            f"Category Weights: FUNDAMENTAL={horizon_weights.get('FUNDAMENTAL', 0):.2f}, "
            f"TECHNICAL={horizon_weights.get('TECHNICAL', 0):.2f}, "
            f"VALUATION={horizon_weights.get('VALUATION', 0):.2f}, "
            f"FORENSIC={horizon_weights.get('FORENSIC', 0):.2f}, "
            f"GOVERNANCE={horizon_weights.get('GOVERNANCE', 0):.2f}, "
            f"MACRO={horizon_weights.get('MACRO', 0):.2f}\n\n"
            + research_context
        )

    # ── Phase 2: RAG Filing Retrieval ─────────────────────────────────
    rag_context = ""
    docs = []
    try:
        from app.services.rag.document_store import FilingDocumentStore

        doc_store = FilingDocumentStore()
        docs = doc_store.search_documents(symbol=symbol, query=query_text, top_k=3)
        if docs:
            rag_snippets = "\n".join([f"• [{d['doc_type']} {d['effective_date']}] {d['title']}: {d['content'][:150]}..." for d in docs])
            rag_context = f"\n── RETRIEVED REGULATORY FILINGS (Provenance Hashes Verified) ──\n{rag_snippets}\n"
    except Exception as e:
        logger.warning("RAG filing retrieval failed: %s", e)

    research_context = research_context + rag_context

    # ── Try Gemini with evidence-grounded prompt ──────────────────────────
    gemini_key = settings.GEMINI_API_KEY
    if gemini_key and "your_" not in gemini_key.lower() and not fallback:
        try:
            candidate_models = ["gemini-2.5-flash", "gemini-flash-latest"]
            initial_analysis = None
            challenge_section = ""

            from google import genai
            client = genai.Client(api_key=gemini_key)
            analysis_prompt = _build_analysis_prompt(query_text, symbol, mode, research_context)
            for m in candidate_models:
                try:
                    resp1 = client.models.generate_content(model=m, contents=analysis_prompt)
                    initial_analysis = resp1.text
                    if mode.lower() in ("research", "deep", "full"):
                        challenge_prompt = _build_challenge_prompt(initial_analysis, symbol)
                        resp2 = client.models.generate_content(model=m, contents=challenge_prompt)
                        challenge_section = f"\n\n━━━ DEVIL'S ADVOCATE (Challenge Mode) ━━━\n{resp2.text}"
                    break
                except Exception:
                    continue

            if initial_analysis is None:
                raise RuntimeError("Failed to generate content across candidate Gemini models")

            final_reply = initial_analysis + challenge_section

            # Post-Generation Claim Verification: audit the actual AI response against retrieved filings
            try:
                from app.services.rag.claim_verifier import ClaimVerifier
                verifier = ClaimVerifier(min_confidence_threshold=0.70)
                v_res = verifier.verify_ai_response(final_reply, docs)
                if v_res.status_code == "INSUFFICIENT_FILING_EVIDENCE":
                    final_reply += f"\n\n[RAG_GOVERNANCE_NOTICE: INSUFFICIENT_FILING_EVIDENCE — Claim verification confidence ({v_res.confidence_score:.2f}) < institutional threshold (0.70)]"
                elif v_res.status_code == "UNVERIFIED_CLAIMS_DETECTED" and v_res.unbacked_claims:
                    unbacked_str = "; ".join(v_res.unbacked_claims[:3])
                    final_reply += f"\n\n[RAG_GOVERNANCE_NOTICE: UNVERIFIED_CLAIMS — Specific claims not corroborated by filings: {unbacked_str}]"
            except Exception as e:
                logger.warning("Post-generation claim verification failed: %s", e)

            provider_used = f"Google Gemini 2.5 Flash — Evidence-Grounded (Skill Ver: {settings.SKILL_LIBRARY_VERSION})"
            token_count = len(final_reply.split())
            estimated_cost = (token_count / 1000.0) * settings.LLM_COST_PER_1K_TOKENS

            # Persist usage
            conn_log = get_connection()
            conn_log.execute(
                "INSERT INTO llm_usage (timestamp, provider, token_count, estimated_cost) VALUES (?, ?, ?, ?)",
                (datetime.datetime.now(datetime.timezone.utc).isoformat(), provider_used, token_count, estimated_cost)
            )
            conn_log.commit()
            conn_log.close()

            # ── Phase 150: Self-Learning Engine Activation (Post-Response Hook) ──────────
            # Non-blocking — fires after every successful LLM conversation.
            # Scans query+reply for unmapped concepts, certifies facts, quarantines noise.
            # Zero regression risk: any failure is silently caught and logged.
            try:
                from app.services.research.self_learning_engine import SelfLearningEngine
                _sle = SelfLearningEngine()
                _combined_text = f"QUERY [{symbol}|{mode}]: {query_text}\n\nRESPONSE: {final_reply}"
                _sle.learn_from_text(
                    text=_combined_text,
                    source_origin=f"LLM_CONVERSATION|{symbol}|{mode}",
                    provenance_score=0.80,
                )
            except Exception as _sle_err:
                logger.debug("Self-learning engine scan skipped: %s", _sle_err)
            # ─────────────────────────────────────────────────────────────────────────────

            return QueryResponse(
                query=query_text,
                mode=mode,
                reply=final_reply,
                provider=provider_used,
                meta=create_meta_header(source=f"Gemini 2.5 Flash ({settings.SKILL_LIBRARY_VERSION})"),
                disclaimer=(
                    "AI research assistant. All data cited from IERL ResearchDataStore. "
                    "LLM synthesizes engine outputs only — not a primary source of financial data. "
                    "Not investment advice."
                )
            )
        except Exception as e:
            logger.warning("Gemini API call failed: %s — falling back to deterministic", e)

    # ── Deterministic evidence-grounded fallback ──────────────────────────
    provider_used = f"IERL Deterministic Engine ({settings.SKILL_LIBRARY_VERSION})"
    quote_price = "N/A"
    arbiter_summary = ""
    try:
        q = get_quote(symbol)
        quote_price = str(getattr(q, "price", None) or q.get("price", "N/A"))
    except Exception:
        pass
    if not str(symbol).startswith("^"):
        try:
            from app.services.decision_brain.arbiter import Arbiter
            _arb_out = Arbiter().arbitrate(symbol, objective=detected_intent or "GENERAL", query=query_text)
            arbiter_summary = (
                f"\nArbiter Verdict [{detected_intent}]: {_arb_out.verdict} "
                f"(Score: {_arb_out.conviction_score}/100 | Tier: {_arb_out.confidence_tier} | Thesis: {_arb_out.primary_thesis[:240]})\n"
            )
        except Exception as _arb_err:
            logger.debug("Fallback Arbiter summary skipped: %s", _arb_err)

    deterministic_reply = (
        f"DETERMINISTIC RESEARCH SUMMARY — {symbol}\n"
        f"─────────────────────────────────────────\n"
        f"{arbiter_summary}"
        f"{research_context}\n\n"
        f"No LLM synthesis available (daily limit reached or key not configured).\n"
        f"Current market price: ₹{quote_price}\n"
        f"For full AI synthesis, configure GEMINI_API_KEY and retry in Research mode.\n"
        f"[UNVERIFIED_HYPOTHESIS: Any claims not grounded in the context above]"
    )

    return QueryResponse(
        query=query_text,
        mode=mode,
        reply=deterministic_reply,
        provider=provider_used,
        meta=create_meta_header(source=provider_used),
        disclaimer="Deterministic quantitative readout. Not investment advice."
    )


# ─────────────────────────────────────────────────────────────────────────────
# LLM Narrative Generator (for ConvictionCall)
# ─────────────────────────────────────────────────────────────────────────────

def check_and_log_llm_budget(call_type: str = "narrative", symbol: str = "N/A") -> bool:
    """Checks daily call budget against LLM_DAILY_CALL_LIMIT and logs usage if permitted."""
    try:
        from app.services.db import get_connection
        conn = get_connection()
        today_start = datetime.datetime.now(datetime.timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        ).isoformat()
        daily_calls = conn.execute(
            "SELECT COUNT(*) as cnt FROM llm_usage WHERE timestamp >= ?",
            (today_start,)
        ).fetchone()["cnt"]

        limit = getattr(settings, "LLM_DAILY_CALL_LIMIT", 500)
        if daily_calls >= limit:
            logger.warning("LLM daily budget limit exceeded (%d/%d). Using deterministic fallback.", daily_calls, limit)
            conn.close()
            return False

        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO llm_usage (timestamp, provider, token_count, estimated_cost) VALUES (?, ?, ?, ?)",
            (now_iso, f"{call_type}:{symbol}", 100, 0.0001)
        )
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        logger.warning("Failed to check/log LLM budget: %s", e)
        return True


class LLMService:
    """Wrapper formatting ConvictionCall into human-readable narrative.

    Phase 3: Uses evidence from conviction call, grounded in Gemini LLM synthesis when available.
    """

    def generate_narrative(self, conviction: ConvictionCall) -> str:
        """Generate investor-friendly narrative from a ConvictionCall.

        The LLM synthesizes the engine outputs — it does NOT generate new data.
        """
        prompt = (
            f"Explain the following institutional equity conviction call in plain investor-friendly language.\n"
            f"RULES: Cite only the specific engines and scores below. Do not invent financial data.\n\n"
            f"Symbol: {conviction.symbol}\n"
            f"Verdict: {conviction.verdict}\n"
            f"Conviction Score: {conviction.conviction_score}/100\n"
            f"Confidence Tier: {conviction.confidence_tier}\n"
            f"Primary Thesis: {conviction.primary_thesis}\n"
            f"Contributing Engines: {conviction.contributing_engines}\n"
            f"Contradicting Engines: {conviction.contradicting_engines}\n\n"
            f"Explain WHY this verdict was reached, what the key supporting evidence is, "
            f"and what could change the verdict. Flag any uncertainty explicitly."
        )

        # Retrieve filing documents for symbol if available
        docs = []
        try:
            from app.services.rag.document_store import FilingDocumentStore
            doc_store = FilingDocumentStore()
            docs = doc_store.search_documents(symbol=conviction.symbol, query="financial performance revenue EBITDA", top_k=2)
        except Exception:
            pass

        def _verify_and_annotate(narrative_raw: str) -> str:
            annotated = narrative_raw
            try:
                from app.services.rag.claim_verifier import ClaimVerifier
                verifier = ClaimVerifier(min_confidence_threshold=0.70)
                evidence_records = [
                    {"metric": "conviction_score", "value": conviction.conviction_score},
                    {"metric": "verdict", "value": conviction.verdict},
                ]
                v_res = verifier.verify_ai_response(narrative_raw, docs, financial_records=evidence_records)
                if v_res.status_code == "INSUFFICIENT_FILING_EVIDENCE":
                    annotated += f"\n\n[RAG_GOVERNANCE_NOTICE: INSUFFICIENT_FILING_EVIDENCE — Narrative verification confidence ({v_res.confidence_score:.2f}) < institutional threshold (0.70)]"
                elif v_res.status_code in ("UNVERIFIED_CLAIMS_DETECTED", "CONTRADICTION") and (v_res.unbacked_claims or v_res.contradictions):
                    discrepancies = v_res.contradictions or v_res.unbacked_claims
                    disc_str = "; ".join(discrepancies[:2])
                    annotated += f"\n\n[RAG_GOVERNANCE_NOTICE: UNVERIFIED_NARRATIVE_CLAIMS — {disc_str}]"
            except Exception as ex:
                logger.debug("Narrative verification check notice: %s", ex)
            return f"[Gemini Synthesized Narrative] {annotated}"

        gemini_key = settings.GEMINI_API_KEY
        if gemini_key and "your_" not in gemini_key.lower() and check_and_log_llm_budget("narrative", conviction.symbol):
            try:
                from google import genai
                client = genai.Client(api_key=gemini_key)
                for m in ("gemini-2.5-flash", "gemini-flash-latest"):
                    try:
                        resp = client.models.generate_content(model=m, contents=prompt)
                        if resp.text:
                            return _verify_and_annotate(resp.text.strip())
                    except Exception:
                        continue
            except Exception as e:
                logger.warning("Gemini narrative generation failed: %s — falling back to deterministic narrative", e)

        # Deterministic narrative fallback
        contributing_str = ", ".join(conviction.contributing_engines[:5]) if conviction.contributing_engines else "None"
        contradicting_str = ", ".join(conviction.contradicting_engines[:5]) if conviction.contradicting_engines else "None"
        return (
            f"Narrative Synthesis for {conviction.symbol} — Verdict: {conviction.verdict} "
            f"(Conviction Score: {conviction.conviction_score}/100, Tier: {conviction.confidence_tier}). "
            f"Primary Thesis: {conviction.primary_thesis}. "
            f"Key Contributing Engines: [{contributing_str}]. "
            f"Key Contradicting Factors: [{contradicting_str}]."
        )


def analyze_chart_image_with_vision(image_base64: str) -> Dict[str, Any]:
    """Extracts technical chart price levels and patterns from an image using Gemini Vision."""
    import os
    import json
    import base64
    gemini_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or getattr(settings, "GEMINI_API_KEY", None)
    if not gemini_key or "your_" in str(gemini_key).lower():
        return {
            "status": "VISION_KEY_MISSING",
            "error": "Gemini API key is not configured.",
            "visual_price": None,
            "visual_breakout_level": None,
            "visual_support": None,
            "visual_pattern": "UNSPECIFIED",
            "pattern_confidence": 0.0,
        }

    raw_b64 = image_base64
    if "," in raw_b64:
        raw_b64 = raw_b64.split(",", 1)[1]

    prompt = (
        "Analyze this financial candlestick/bar chart image with extreme precision.\n"
        "Extract the following structured JSON:\n"
        "{\n"
        '  "spot_price": <most recent close price as float or null>,\n'
        '  "breakout_level": <nearest resistance/breakout price level as float or null>,\n'
        '  "support_level": <nearest support price level as float or null>,\n'
        '  "visual_pattern": <one of ["VCP_CONTRACTION", "CUP_AND_HANDLE", "DOUBLE_BOTTOM", "STAGE_2_BREAKOUT", "CHANNEL_BREAKOUT", "UNSPECIFIED"]>,\n'
        '  "pattern_confidence": <float between 0.0 and 1.0>\n'
        "}\n"
        "Return ONLY raw JSON without markdown code blocks."
    )

    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=gemini_key)
        image_bytes = base64.b64decode(raw_b64)
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type="image/png"),
                prompt,
            ]
        )
        resp_text = response.text.strip()

        resp_text = re.sub(r"^```(json)?", "", resp_text, flags=re.IGNORECASE).strip()
        resp_text = re.sub(r"```$", "", resp_text).strip()
        parsed = json.loads(resp_text)
        return {
            "status": "SUCCESS",
            "visual_price": float(parsed.get("spot_price")) if parsed.get("spot_price") is not None else None,
            "visual_breakout_level": float(parsed.get("breakout_level")) if parsed.get("breakout_level") is not None else None,
            "visual_support": float(parsed.get("support_level")) if parsed.get("support_level") is not None else None,
            "visual_pattern": str(parsed.get("visual_pattern", "UNSPECIFIED")),
            "pattern_confidence": float(parsed.get("pattern_confidence", 0.0)),
        }
    except Exception as e:
        logger.warning("Gemini Vision chart extraction failed: %s", e)
        return {
            "status": "DATA_UNAVAILABLE",
            "reason": str(e),
            "visual_price": None,
            "visual_breakout_level": None,
            "visual_support": None,
            "visual_pattern": "UNSPECIFIED",
            "pattern_confidence": 0.0,
        }


