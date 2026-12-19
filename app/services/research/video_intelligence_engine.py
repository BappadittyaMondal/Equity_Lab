"""Multilingual Video Intelligence Analyst & Autonomous Innovation Radar Engine.

Provides:
  1. Epistemic Source Classification (Official Concall vs Retail Commentary)
  2. Contextual Financial Fact-Checking (Transcript Claims vs Audited Financials)
  3. Multilingual Q&A Synthesis with Timestamped Citations (Hindi, Bengali, English)
  4. Autonomous Platform Innovation Radar (Meta-Feedback Loop mapping to 45 Engines)
"""

import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from app.services.ingestion.youtube_transcript_service import YouTubeTranscriptService

logger = logging.getLogger(__name__)


class VideoIntelligenceEngine:
    """Institutional Multilingual Video Intelligence & Platform Evolution Engine."""

    OFFICIAL_INDICATORS = [
        "concall", "conference call", "earnings call", "analyst meet",
        "investor presentation", "q1", "q2", "q3", "q4", "fy24", "fy25", "fy26",
        "agm", "annual general meeting", "management interview", "ceo interview",
        "cfo interview", "cnbc", "bloomberg", "zee business", "et now", "ndtv profit"
    ]

    NOVEL_STRUCTURAL_INDICATORS = [
        "ind as 115", "contract asset", "unbilled revenue", "capacity execution velocity",
        "channel inventory aging", "fleet replacement cohort", "strip ratio", "plf load factor",
        "working capital drag", "cash conversion divergence", "scrappage policy multiplier",
        "dealer inventory days", "order backlog burn rate",
        "asset monetisation", "asset monetization", "nlmc",
        "banking regulation act", "26% voting cap", "voting cap",
        "liquid cooling", "skid assembly", "closing auction", "cas rules",
        "asset-liability mismatch", "alm mismatch", "commercial paper rollover", "circular spv",
        "prototype bid", "amca prototype", "legal scrubbing", "cbam lag"
    ]

    RETAIL_FOLKLORE_KEYWORDS = [
        "secret indicator", "99% win rate", "holy grail", "double your money tomorrow",
        "moon cycle", "best strategy for beginners", "options jackpot"
    ]

    IDEOLOGICAL_PARTISAN_KEYWORDS = [
        "deep state", "cia regime change", "popcorn hindu", "cockroach",
        "mother teresa", "italian congress", "ghar wapsi", "achhe din",
        "thank you trump", "conversion racket", "religious conversion",
        "donate via upi", "paytm", "phonepe", "gpay",
        "कॉकरोच जनता पार्टी", "पागल कुत्तों", "मोदी भक्त",
        "मुसलमानों को", "फ्री दे देकर", "भिखारी हो चुके",
    ]

    ASTRO_APOCALYPTIC_TRIGGERS = (
        "वर्ल्ड वॉर", "न्यूक्लियर अटैक", "महायुद्ध", "नक्शे से गायब",
        "कुंडली", "ज्योतिष", "भविष्यवाणी", "ग्रह गोचर", "बैंक स्कीम",
        "-64%", "64% crash", "world war 3", "12 countries nuked"
    )

    BENGALI_MIXED_FINANCE_MARKERS = (
        "চাণক্য", "টাকা বিনিয়োগ", "ইএমআই", "শেয়ার বাজার", "মিউচুয়াল ফান্ড"
    )

    SPECULATIVE_MEGAPROJECT_KEYWORDS = [
        "underwater railway", "underwater train", "subsea rail", "mumbai-dubai tunnel",
        "mumbai to dubai train"
    ]

    @classmethod
    def normalize_asr_transcript(cls, transcript_text: str) -> str:
        """Normalizes Hindi/English YouTube ASR homophones before financial NLP/entity matching."""
        if not transcript_text:
            return ""
        text = transcript_text
        # Market microstructure homophone: Hindi ASR transcribes CAS (Closing Auction Session) as 'कैश' or 'cash' near 3:30/SEBI/F&O
        if any(k in text.lower() for k in ("sebi", "closing auction", "3:30", "3:40", "3:45", "vwap", "f&o", "expiry")):
            text = re.sub(r"कैश", "CAS", text)
            text = re.sub(r"\bcash\s+(rules|window|session|closing|3:30|3:40)\b", r"CAS \1", text, flags=re.IGNORECASE)
        # Logistics entity homophone: 'Agility' / 'एजिलिटी' -> 'Aegis Logistics'
        text = re.sub(r"एजिलिटी|ऐजिस", "Aegis Logistics", text)
        # Industrial cooling terms
        text = re.sub(r"बेलोज|बेलोज़", "bellows", text)
        text = re.sub(r"वर्टिव", "Vertiv", text)
        return text

    @classmethod
    def detect_internal_contradictions(cls, transcript_text: str) -> List[Dict[str, Any]]:
        """Detects incompatible quantitative claims asserted within the same single-speaker transcript."""
        contradictions: List[Dict[str, Any]] = []
        if not transcript_text:
            return contradictions
        low = transcript_text.lower()

        has_severe_paycut = bool(
            re.search(r'(?:80\s*%|80\s*percent)\s*(?:pay\s*cut|कम|cut)', low)
            or ("1 लाख महीने" in low)
            or ("1 lakh per month" in low)
            or ("₹1l/month" in low)
        )
        has_dollar_or_crore_package = bool(
            ("paid in usd in india" in low)
            or ("salary" in low and "डॉलर में" in low)
            or ("1 करोड़" in low and ("salary" in low or "सैलरी" in low or "package" in low))
            or ("1 crore" in low and ("salary" in low or "package" in low or "gcc" in low))
        )
        if has_severe_paycut and has_dollar_or_crore_package:
            contradictions.append({
                "topic": "INTERNAL_SELF_CONTRADICTION",
                "claim": "Speaker claims both steep compensation compression (e.g. -80% / ₹1L monthly) AND ₹1 Cr / USD-denominated domestic starting pay for the same cohort.",
                "audited_fact": "Mutually incompatible compensation trajectories asserted within the same monologue.",
                "status": "DISCREPANCY_FLAGGED",
                "severity": "HIGH_ALERT",
                "guidance": "Apply mandatory narrative credibility haircut; verify employer bands independently before drawing macro conclusions."
            })

        return contradictions

    @classmethod
    def detect_fear_funnel_and_self_harm(cls, corpus_lower: str) -> List[str]:
        """Detects apocalyptic astro-panic monetization funnels and unsafe self-harm advice."""
        if not corpus_lower:
            return []
        markers: List[str] = []
        if re.search(r"(?:कील.{0,24}(?:चुभा|ठोंक|गाड़)|prick\s+(?:a\s+)?nail)", corpus_lower):
            markers.append("PHYSICAL_SELF_HARM_HAZARD")

        has_fear_bait_admission = any(
            k in corpus_lower for k in ("डर का ही खेल", "डराओ और पैसा कमाओ", "panic sells")
        )
        has_phone_lead = bool(re.search(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)", corpus_lower))
        astro_hits = [k for k in cls.ASTRO_APOCALYPTIC_TRIGGERS if k in corpus_lower]

        if has_fear_bait_admission:
            markers.append("EXPLICIT_FEAR_MONETIZATION_ADMISSION")
        if len(astro_hits) >= 2 and (has_phone_lead or "crash" in corpus_lower or "नक्शे से गायब" in corpus_lower or "न्यूक्लियर" in corpus_lower):
            markers.append("ASTROLOGICAL_APOCALYPTIC_FEAR_FUNNEL")
        if has_phone_lead and astro_hits:
            markers.append("CONSULTATION_PHONE_LEAD_FUNNEL")
        return list(dict.fromkeys(markers))

    _OFFSHORE_FUNNEL_TOKENS = (
        "exness", "zuperior", "fortressfx", "legionfunding",
        "tradeify", "bybit", "blofin", "tradefxbook", ".manus.space",
    )
    _FUNNEL_CTA_RE = re.compile(
        r"(?i)(?:https?://|partner\.|/r/|/ref/|promo|coupon|code|discount|%\s*off|zoom|register|sign\s*up|join\s+(?:now|free)|vip\s+signal|instant\s+flash|blow\s+as\s+many)"
    )
    _REBUTTAL_CONTEXT_RE = re.compile(
        r"(?i)(?:warning|warn(?:s|ed)?|scam|fraud|quarantine|blacklist|avoid|unregulated|illegal|fema\s+(?:risk|red\s+flag|violation)|debunk(?:ed|s|ing)?|mislead(?:s|ing)?|false\s+claim|condemn(?:s|ed)?|audit\s+of|critique|fake\s+claim|not\s+authorized)"
    )
    _AI_TTS_LEAK_RE = re.compile(
        r"(?i)(?:slow\s+emotional\s+build\s*up|with\s+background\s+tone|स्लो\s+इमोशनल\s+बिल्ड\s+अप|बैकग्राउंड\s+टोन)"
    )
    _PROPHECY_CLICKBAIT_RE = re.compile(
        r"(?i)(?:\bbaba\s+vanga\b|बाबा\s+वंगा|\b72\s+hours\s*!|\bsecret\s+orders\b|\bglobal\s+emergency\s+alert\b|\bww\s*3\b|world\s+war\s*3)"
    )
    _PRIMARY_CIRCULAR_RE = re.compile(
        r"\b(?:RBI/\d{4}-\d{2}/\d+|SEBI/[A-Z0-9/\-]+|DFARS\s+\d+\.\d+-\d+|PIB|WGC)\b"
    )
    _CRORE_AMOUNT_RE = re.compile(r"(?:₹|rs\.?\s*)([\d,]+(?:\.\d+)?)\s*(?:cr(?:ore)?s?|करोड़)", re.I)

    @classmethod
    def detect_epistemic_anomalies(
        cls,
        title: str = "",
        description: str = "",
        transcript_text: str = "",
    ) -> Dict[str, Any]:
        """Rebuttal-safe Phase 231 checks: offshore FEMA/prop CTA, AI-TTS/brief leaks, prophecy bait, >5x desc-vs-spoken drift, and primary circular extraction."""
        combined = cls.normalize_asr_transcript(f"{title}\n{description}\n{transcript_text}")
        low = combined.lower()
        is_rebuttal = bool(cls._REBUTTAL_CONTEXT_RE.search(combined))

        offshore_hits = [tok for tok in cls._OFFSHORE_FUNNEL_TOKENS if tok in low]
        has_cta = bool(cls._FUNNEL_CTA_RE.search(combined))
        offshore_flagged = bool(offshore_hits and has_cta and not is_rebuttal)

        ai_tts_leak = bool(cls._AI_TTS_LEAK_RE.search(combined)) and not is_rebuttal
        desc_top_lines = [ln.strip() for ln in (description or "").splitlines()[:12] if ln.strip()]
        ab_title_bullets = sum(
            1 for ln in desc_top_lines
            if re.match(r"^[\*\-•]\s+.{15,95}$", ln)
        )
        ai_brief_leak = ab_title_bullets >= 3

        prophecy_flagged = bool(cls._PROPHECY_CLICKBAIT_RE.search(combined)) and not is_rebuttal

        # >5x description-vs-spoken crore magnitude mismatch (e.g. ₹39,618 Cr vs ₹400 Cr)
        desc_vals = [float(m.replace(",", "")) for m in cls._CRORE_AMOUNT_RE.findall(description or "") if float(m.replace(",", "")) > 0]
        spok_vals = [float(m.replace(",", "")) for m in cls._CRORE_AMOUNT_RE.findall(transcript_text or "") if float(m.replace(",", "")) > 0]
        magnitude_mismatch = False
        if desc_vals and spok_vals:
            max_d, min_s = max(desc_vals), min(spok_vals)
            max_s, min_d = max(spok_vals), min(desc_vals)
            if (len(desc_vals) == 1 and len(spok_vals) == 1) and (max(max_d / min_s, max_s / min_d) >= 5.0):
                magnitude_mismatch = True

        circulars = list(dict.fromkeys(cls._PRIMARY_CIRCULAR_RE.findall(f"{description}\n{transcript_text}")))
        flags: List[str] = []
        if offshore_flagged:
            flags.append("FEMA_OFFSHORE_CFD_PROP_FUNNEL")
        if ai_tts_leak:
            flags.append("AI_TTS_STAGE_DIRECTION_LEAK")
        if ai_brief_leak:
            flags.append("AI_BRIEF_AB_TITLE_LEAK")
        if prophecy_flagged:
            flags.append("PROPHECY_COUNTDOWN_CLICKBAIT")
        if magnitude_mismatch:
            flags.append("DESC_VS_SPOKEN_MAGNITUDE_DRIFT_5X")

        return {
            "fema_offshore_cta_detected": offshore_flagged,
            "offshore_tokens": offshore_hits if offshore_flagged else [],
            "ai_tts_stage_leak_detected": ai_tts_leak,
            "ai_brief_ab_title_leak_detected": ai_brief_leak,
            "prophecy_clickbait_detected": prophecy_flagged,
            "desc_vs_spoken_magnitude_drift_5x": magnitude_mismatch,
            "rebuttal_context_exempted": bool(is_rebuttal and (offshore_hits or cls._PROPHECY_CLICKBAIT_RE.search(combined) or cls._AI_TTS_LEAK_RE.search(combined))),
            "primary_circular_citations": circulars,
            "hard_quarantine": bool(offshore_flagged or ai_tts_leak),
            "flags": flags,
        }

    @classmethod
    def classify_source_epistemic_tier(
        cls,
        title: str,
        description: str = "",
        channel: str = "",
        transcript_text: str = "",
    ) -> Dict[str, Any]:
        """Classifies video into Tier-1 Official Concall or Tier-2 Commentary with ideological & fear-funnel quarantine."""
        corpus = cls.normalize_asr_transcript(f"{title} {description} {transcript_text} {channel}").lower()

        is_official = any(ind in corpus for ind in cls.OFFICIAL_INDICATORS)
        ideology_hits = [kw for kw in cls.IDEOLOGICAL_PARTISAN_KEYWORDS if kw in corpus]
        fear_funnel_hits = cls.detect_fear_funnel_and_self_harm(corpus)
        epistemic_anomalies = cls.detect_epistemic_anomalies(
            title=title,
            description=description,
            transcript_text=transcript_text,
        )
        ideological_flag = len(ideology_hits) > 0
        fear_funnel_flag = len(fear_funnel_hits) > 0 or epistemic_anomalies["hard_quarantine"]
        speculative_hits = [kw for kw in cls.SPECULATIVE_MEGAPROJECT_KEYWORDS if kw in corpus]

        if is_official and not fear_funnel_flag:
            return {
                "tier": "TIER_1_OFFICIAL_CONCALL",
                "credibility_grade": "A+",
                "epistemic_authority": "PRIMARY_CATALYST_FEED",
                "ideological_contamination_flag": ideological_flag,
                "ideological_markers": ideology_hits,
                "fear_funnel_quarantine_flag": False,
                "fear_funnel_markers": [],
                "epistemic_anomalies": epistemic_anomalies,
                "speculative_megaproject_markers": speculative_hits,
                "epistemic_weight": 1.0 if not ideological_flag else 0.75,
                "rationale": "Official management, earnings concall, or institutional analyst briefing."
            }

        quarantined = ideological_flag or fear_funnel_flag
        authority = (
            "FEAR_FUNNEL_NOISE_QUARANTINED"
            if fear_funnel_flag
            else ("PARTISAN_NOISE_QUARANTINED" if ideological_flag else "QUALITATIVE_SENTIMENT_ONLY")
        )
        return {
            "tier": "TIER_2_INFLUENCER_COMMENTARY",
            "credibility_grade": "D" if quarantined else "B",
            "epistemic_authority": authority,
            "ideological_contamination_flag": ideological_flag,
            "ideological_markers": ideology_hits,
            "fear_funnel_quarantine_flag": fear_funnel_flag,
            "fear_funnel_markers": list(dict.fromkeys(fear_funnel_hits + epistemic_anomalies["flags"])),
            "epistemic_anomalies": epistemic_anomalies,
            "speculative_megaproject_markers": speculative_hits,
            "epistemic_weight": 0.0 if quarantined else 0.45,
            "rationale": (
                "Apocalyptic/fear-monetization or self-harm funnel quarantined from equity scoring (epistemic_weight=0.0)."
                if fear_funnel_flag
                else (
                    "Ideological/partisan commentary detected; quarantined from equity scoring models (epistemic_weight=0.0)."
                    if ideological_flag
                    else "Third-party market commentary or educational analysis; quarantined against audited financial tables."
                )
            )
        }

    @classmethod
    def fact_check_claims(
        cls,
        transcript_text: str,
        symbol: Optional[str] = None,
        company_data: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """Cross-references quantitative claims in transcript against verified company financials."""
        normalized_text = cls.normalize_asr_transcript(transcript_text)
        findings: List[Dict[str, Any]] = []
        text_lower = normalized_text.lower()

        # 0. Internal Single-Speaker Self-Contradiction Audit
        findings.extend(cls.detect_internal_contradictions(normalized_text))

        # If company data not directly provided, attempt to resolve via symbol
        audited = company_data or {}
        if not audited and symbol:
            try:
                from app.services.research.institutional_multibagger_engine import InstitutionalMultibaggerEngine
                from app.services.data_ingestion.screener_connector import ScreenerCloudConnector
                comp = ScreenerCloudConnector.get_company_fundamentals(symbol)
                if comp:
                    audited = comp
            except Exception:
                pass

        # 1. Debt Status Fact Check
        debt_claim_match = re.search(r'\b(debt[-\s]?free|zero debt|no debt|nil debt)\b', text_lower)
        if debt_claim_match:
            actual_debt = float(audited.get("debt") or audited.get("total_debt") or 0.0)
            de_ratio = float(audited.get("debt_to_equity") or 0.0)
            if actual_debt > 50.0 or de_ratio > 0.30:
                findings.append({
                    "topic": "DEBT_SOLVENCY",
                    "claim": "Speaker claimed company is debt-free / zero-debt.",
                    "audited_fact": f"Audited balance sheet shows total debt of ₹{actual_debt:,.1f}Cr (D/E: {de_ratio:.2f}x).",
                    "status": "DISCREPANCY_FLAGGED",
                    "severity": "HIGH_ALERT",
                    "guidance": "Speaker statement contradicts audited debt liabilities; verify whether net-debt includes off-balance sheet items."
                })
            elif audited:
                findings.append({
                    "topic": "DEBT_SOLVENCY",
                    "claim": "Speaker claimed company is debt-free.",
                    "audited_fact": f"Audited financials confirm negligible debt (₹{actual_debt:.1f}Cr, D/E: {de_ratio:.2f}x).",
                    "status": "VERIFIED_ACCURATE",
                    "severity": "CLEAN",
                    "guidance": "Debt-free status matches audited annual disclosures."
                })

        # 2. Promoter Pledge Check
        pledge_claim = re.search(r'\b(no pledge|zero pledge|clean holding|promoter holding.*good)\b', text_lower)
        if pledge_claim and audited:
            actual_pledge = float(audited.get("pledged_pct") or audited.get("promoter_pledge_pct") or 0.0)
            if actual_pledge > 10.0:
                findings.append({
                    "topic": "PROMOTER_PLEDGE",
                    "claim": "Speaker indicated clean promoter holding without encumbrances.",
                    "audited_fact": f"Shareholding pattern reflects {actual_pledge:.1f}% promoter pledge.",
                    "status": "DISCREPANCY_FLAGGED",
                    "severity": "HIGH_ALERT",
                    "guidance": "Encumbered promoter equity represents margin-call liquidation risk."
                })

        # 3. Order Book Claim Check
        order_book_match = re.search(r'order\s*book\s*(?:of|is|around)?\s*(?:₹|rs\.?|inr)?\s*([0-9,]+)\s*(?:cr|crore)', text_lower)
        if order_book_match and audited:
            claimed_val = float(order_book_match.group(1).replace(",", ""))
            net_block = float(audited.get("net_block") or audited.get("fixed_assets") or 1.0)
            cfr = round(claimed_val / max(net_block * 2.0, 1.0), 1)
            if cfr > 4.0:
                findings.append({
                    "topic": "CAPACITY_FEASIBILITY",
                    "claim": f"Speaker highlighted order book of ₹{claimed_val:,.1f}Cr.",
                    "audited_fact": f"Fixed assets (Net Block: ₹{net_block:,.1f}Cr) yield Capacity Feasibility Ratio CFR of {cfr:.1f}x.",
                    "status": "CAPACITY_STRESS_WARNING",
                    "severity": "MODERATE",
                    "guidance": f"Order book exceeds 4x manufacturing capacity; monitor for subcontractor margin leakage unless capex underway."
                })

        # 4. Speculative Uncontracted Megaproject Check (requires signed EPC order book)
        spec_hits = [kw for kw in cls.SPECULATIVE_MEGAPROJECT_KEYWORDS if kw in text_lower]
        if spec_hits:
            signed_contracts = int(audited.get("signed_epc_contracts") or audited.get("order_book_contracts") or 0)
            if signed_contracts <= 0:
                findings.append({
                    "topic": "CONCEPT_VS_SIGNED_EPC",
                    "claim": f"Transcript cites conceptual megaproject ({spec_hits[0]}) as an investable trigger.",
                    "audited_fact": f"PIT EPC order-book filings show signed_epc_contracts={signed_contracts}.",
                    "status": "DISCREPANCY_FLAGGED",
                    "severity": "HIGH_ALERT",
                    "guidance": "Do not extrapolate conceptual corridors into revenue before signed tenders and funded EPC awards exist."
                })

        # 5. Growth-Hype Shorts High-P/E Valuation Extrapolation Sanity Guardrail
        has_hype_growth = bool(re.search(r'\b(30\s*[-–]?\s*50\s*%|50%\s*growth|7x|multi[-\s]?bagger|seven bagger)\b', text_lower))
        pe_val = audited.get("pe_ratio") or audited.get("pe") or audited.get("trailing_pe") if audited else None
        roce_val = (audited.get("roce") or audited.get("roce_latest") or audited.get("roce_pct")) if audited else None
        try:
            pe_f = float(pe_val) if pe_val is not None else None
        except (TypeError, ValueError):
            pe_f = None

        if has_hype_growth and pe_f is not None and pe_f >= 50.0:
            roce_note = f", ROCE: {float(roce_val):.1f}%" if roce_val is not None else ""
            findings.append({
                "topic": "VALUATION_EXTRAPOLATION_WARNING",
                "claim": "Video extrapolates 30-50%+ growth or past multi-bagger velocity without valuation downside framing.",
                "audited_fact": f"Audited live multiple is elevated at P/E {pe_f:.1f}x{roce_note}.",
                "status": "VALUATION_CAUTION",
                "severity": "HIGH_ALERT",
                "guidance": "Avoid chasing high-P/E growth reels blindly; enforce PEG / ROCE valuation sanity before entry."
            })

        # 6. Defence Prototype R&D Bid vs Commercial Series Production Guardrail
        has_prototype_bid = bool(
            re.search(r'\b(l1\s*bid|5\s*prototypes?|prototype\s*contract|amca\s*prototype|54\s*months?)\b', text_lower)
        )
        if has_prototype_bid and ((pe_f is not None and pe_f >= 60.0) or (audited and not audited.get("mod_award_signed", True))):
            findings.append({
                "topic": "PROTOTYPE_VS_COMMERCIAL_PRODUCTION",
                "claim": "Transcript discusses multi-year defence R&D L1 prototype bid as an immediate earnings trigger.",
                "audited_fact": f"Prototype R&D contracts span multi-year gestation prior to series production{' (elevated P/E: ' + f'{pe_f:.1f}x' + ')' if pe_f is not None else ''}.",
                "status": "VALUATION_CAUTION",
                "severity": "HIGH_ALERT",
                "guidance": "Discount multi-year prototype R&D orders separately from confirmed commercial manufacturing backlogs and wait for formal MoD LOI."
            })

        # 7. Bilateral Trade Pact Conclusion vs Legal Scrubbing & CBAM Lag Guardrail
        has_trade_pact = bool(
            re.search(r'\b(cepa|eu\s*fta|free\s*trade\s*agreement|bilateral\s*trade\s*pact)\b', text_lower)
        )
        if has_trade_pact and (not audited or not audited.get("gazetted_tariff_schedule", False)):
            findings.append({
                "topic": "TRADE_PACT_RATIFICATION_LAG",
                "claim": "Transcript cites concluded FTA/CEPA trade talks as an immediate export margin catalyst.",
                "audited_fact": "Political conclusion requires legal scrubbing, legislative ratification, and CBAM transition checks before statutory tariffs change.",
                "status": "LEGAL_SCRUBBING_AND_CBAM_LAG",
                "severity": "MODERATE",
                "guidance": "Model export EPS re-rating only after gazetted tariff schedules become binding."
            })

        # 8. Parliamentary Standing Committee Non-Binding Capex & CPSE Census Verification
        if re.search(r'(?:21\s*में\s*से\s*20|20\s*(?:out\s*of|of)\s*21).*(?:बंद|लॉस|loss|closed)', text_lower):
            findings.append({
                "topic": "CPSE_TURNAROUND_CENSUS_DISTORTION",
                "claim": "Speaker claims 20 out of 21 Heavy Industries CPSEs are closed or loss-making.",
                "audited_fact": "Verified 332nd Parliamentary Standing Committee on Industry census records 21 MHI CPSEs: 16 operational (11 profitable, 5 loss-making), 4 under closure, 1 non-operational.",
                "status": "DISCREPANCY_FLAGGED",
                "severity": "HIGH_ALERT",
                "guidance": "Do not treat distorted PSU closure counts as sector reality; audit individual PSU financials (ROCE and PAT consistency)."
            })

        return findings

    @classmethod
    def evaluate_platform_innovation_radar(
        cls,
        transcript_text: str,
        title: str = ""
    ) -> Dict[str, Any]:
        """Scans transcript for novel institutional techniques that could improve Equity Lab's 45 engines."""
        corpus = f"{title} {transcript_text}".lower()

        # Reject retail folklore
        is_retail_folklore = any(folk in corpus for folk in cls.RETAIL_FOLKLORE_KEYWORDS)
        if is_retail_folklore:
            return {
                "has_platform_improvement_idea": False,
                "confidence_score": 10.0,
                "status": "RETAIL_FOLKLORE_VETOED",
                "advisories": []
            }

        advisories: List[Dict[str, Any]] = []

        # Check for unmeasured structural dimensions
        for indicator in cls.NOVEL_STRUCTURAL_INDICATORS:
            if indicator in corpus:
                # Build context-aware advisory
                if "ind as 115" in indicator or "contract asset" in indicator or "unbilled revenue" in indicator:
                    advisories.append({
                        "innovation_topic": "Ind AS 115 Unbilled Contract Asset Drift",
                        "target_engine": "Engine F12 (Working Capital Cycle) & Capacity Feasibility (CFR)",
                        "target_file": "app/services/research/institutional_multibagger_engine.py",
                        "current_capability": "Evaluates trade receivables DSO and gross cash conversion cycle days.",
                        "proposed_enhancement": "Track ratio of contract assets (unbilled revenue) to trade receivables. A growth rate > 1.5x in contract assets signals aggressive early revenue recognition prior to physical milestone certification.",
                        "fiduciary_impact": "HIGH_ALPHA: Early detection of EPC and software milestone inflation."
                    })
                elif "fleet replacement" in indicator or "scrappage policy" in indicator:
                    advisories.append({
                        "innovation_topic": "Fleet Replacement Age Cohort Multiplier",
                        "target_engine": "Engine E20 (Causal Analysis Engine) & Auto Sector Matrix",
                        "target_file": "app/services/research/causal_engine.py",
                        "current_capability": "Evaluates macro interest rate changes and fuel price pass-through on auto volumes.",
                        "proposed_enhancement": "Integrate 15-year commercial vehicle deregistration cohorts to forecast replacement demand inflection.",
                        "fiduciary_impact": "MODERATE_ALPHA: Improves cyclic bottom forecasting in automotive OEMs."
                    })
                elif "plf load factor" in indicator:
                    advisories.append({
                        "innovation_topic": "Power Plant PLF Dispatch Inflection",
                        "target_engine": "Engine F11 (Operating Leverage) & Power Sector Engine",
                        "target_file": "app/services/research/institutional_multibagger_engine.py",
                        "current_capability": "Evaluates quarterly revenue growth and EBITDA margin spread.",
                        "proposed_enhancement": "Incorporate Plant Load Factor (PLF) crossing 70% threshold as non-linear fixed cost absorption trigger.",
                        "fiduciary_impact": "HIGH_ALPHA: Accurately predicts margin expansion in power generation."
                    })
                elif "asset monetis" in indicator or "asset monetiz" in indicator or "nlmc" in indicator:
                    advisories.append({
                        "innovation_topic": "PSU Asset Monetization Debt-Recovery Coverage",
                        "target_engine": "Turnaround Engine (E20) & Unit Economics (E8)",
                        "target_file": "app/services/turnaround/turnaround_engine.py",
                        "current_capability": "Tracks gross asset monetization headlines and absolute deleveraging.",
                        "proposed_enhancement": "Compute Proceeds / Bank Default Principal & Total Debt ratio to prevent over-counting partial land auctions.",
                        "fiduciary_impact": "MODERATE_ALPHA: Eliminates false PSU balance-sheet turnaround signals."
                    })
                elif "banking regulation act" in indicator or "voting cap" in indicator:
                    advisories.append({
                        "innovation_topic": "Bank M&A 26% Voting Cap & ROE Dilution Guard",
                        "target_engine": "Unit Economics (E8 BANKING)",
                        "target_file": "app/services/strategies/unit_economics.py",
                        "current_capability": "Evaluates NIM, Credit Growth, and CASA.",
                        "proposed_enhancement": "Track economic ownership vs statutory Section 12(2) 26% voting ceiling alongside pro-forma Tier-1 CAR vs near-term ROE dilution.",
                        "fiduciary_impact": "MODERATE_ALPHA: Prevents extrapolating preferential bank infusions linearly."
                    })
                elif "liquid cooling" in indicator or "skid assembly" in indicator:
                    advisories.append({
                        "innovation_topic": "AI Data-Center Liquid-Cooling Skid Supply Chain",
                        "target_engine": "SecurityMaster & SupplyChainGraphEngine",
                        "target_file": "app/services/research/security_master.py",
                        "current_capability": "Maps precision chillers & grid transformers (THERMAX, SCHNEIDER, SHILCHAR).",
                        "proposed_enhancement": "Track direct-to-chip liquid cooling skid OEM vendors (AEROFLEX / Vertiv ecosystem) gated by live P/E vs ROCE.",
                        "fiduciary_impact": "HIGH_ALPHA: Captures structural thermal buildout with multiple discipline."
                    })
                elif "closing auction" in indicator or "cas rules" in indicator:
                    advisories.append({
                        "innovation_topic": "SEBI Dec 2026 Revised 10-Min CAS & Expiry VWAP Split",
                        "target_engine": "SelfLearningEngine Microstructure Registry",
                        "target_file": "app/services/research/self_learning_engine.py",
                        "current_capability": "Models generic Closing Auction Session liquidity stabilization.",
                        "proposed_enhancement": "Encode 3:30 PM F&O cash restore, 3:30-3:40 PM CAS window, 3:45 PM non-expiry F&O vs 3:00-3:30 PM expiry VWAP settlement.",
                        "fiduciary_impact": "OPERATIONAL_ACCURACY: Prevents execution-window confusion around expiry close."
                    })
                elif "alm" in indicator or "asset-liability" in indicator or "commercial paper" in indicator or "circular spv" in indicator:
                    advisories.append({
                        "innovation_topic": "IL&FS Asset-Liability Mismatch & Circular SPV Contagion Matrix",
                        "target_engine": "ForensicAuditor ALM & Circularity Gate",
                        "target_file": "app/services/research/forensic_auditor.py",
                        "current_capability": "Audits Beneish M-Score, Altman Z-Score, CADR dilution, and MSME DSO fragility.",
                        "proposed_enhancement": "Flag ST Borrowings / (Cash + 1Y CFO) > 1.5x and SPV dividend/interest circularity > 50% rev on negative FCF (excluding Banks & FMCG).",
                        "fiduciary_impact": "HIGH_ALPHA: Prevents NBFC/Infra holding-company rollover collapses."
                    })
                elif "prototype bid" in indicator or "amca prototype" in indicator:
                    advisories.append({
                        "innovation_topic": "Defence Prototype R&D Bid vs Commercial Series Backlog Separation",
                        "target_engine": "Unit Economics (E8 INFRA_CAP_GOODS)",
                        "target_file": "app/services/strategies/unit_economics.py",
                        "current_capability": "Evaluates gross order book-to-sales ratio and inflow growth.",
                        "proposed_enhancement": "Separate unfunded/multi-year R&D prototype bids from commercial manufacturing production orders cleanly inside E8.",
                        "fiduciary_impact": "MODERATE_ALPHA: Avoids extrapolating 54-month R&D prototypes into near-term manufacturing EPS."
                    })

        has_idea = len(advisories) > 0
        return {
            "has_platform_improvement_idea": has_idea,
            "confidence_score": 88.0 if has_idea else 20.0,
            "status": "INNOVATION_ADVISORY_DETECTED" if has_idea else "NO_NOVEL_MODEL_DETECTED",
            "advisories_count": len(advisories),
            "advisories": advisories
        }

    @classmethod
    def synthesize_qa(
        cls,
        segments: List[Dict[str, Any]],
        user_query: Optional[str] = None,
        language_pref: str = "en"
    ) -> Dict[str, Any]:
        """Synthesizes an evidence-grounded answer to the user's question citing timestamps."""
        if not segments:
            return {
                "answer": "No transcript content available to answer query.",
                "cited_timestamps": [],
                "confidence": 0.0
            }

        q_raw = (user_query or "summarize key investment highlights, guidance, and risks").lower().strip()
        q = cls.normalize_asr_transcript(q_raw).lower()
        stop_words = {
            "what", "how", "why", "when", "does", "the", "and", "for", "from", "with", "into",
            "क्या", "कैसे", "क्यों", "कितना", "कब", "का", "की", "के", "में", "से", "को", "पर", "है", "हैं", "और", "होगा",
            "কি", "কী", "কেন", "কত", "কিভাবে", "এর", "থেকে", "এবং", "হবে", "আছে", "নিয়ে"
        }
        raw_terms = re.findall(r'[\w\u0900-\u097F\u0980-\u09FF]+', q)
        terms = [
            t for t in raw_terms
            if t not in stop_words and (len(t) > 2 or (any(ord(ch) > 127 for ch in t) and len(t) >= 2))
        ]

        # Match relevant segments
        scored_segments = []
        for s in segments:
            score = 0
            text_lower = cls.normalize_asr_transcript(s["text"]).lower()
            for t in terms:
                if t in text_lower:
                    score += 1
            if score > 0:
                scored_segments.append((score, s))

        scored_segments.sort(key=lambda x: x[0], reverse=True)
        top_matches = [item[1] for item in scored_segments[:5]]

        if not top_matches:
            top_matches = segments[:3]  # Fallback to opening segments

        citations = [m["timestamp"] for m in top_matches]
        summary_points = [f"• [{m['timestamp']}] {m['text']}" for m in top_matches]

        answer_lead = "Synthesized Analysis from Video Transcript"
        if language_pref.lower() in ("hi", "hindi"):
            answer_lead = "वीडियो ट्रांसक्रिप्ट से विश्लेषण (हिंदी)"
        elif language_pref.lower() in ("bn", "bengali"):
            answer_lead = "ভিডিও ট্রান্সক্রিপ্ট থেকে বিশ্লেষণ (বাংলা)"

        answer_text = (
            f"**{answer_lead}**\n\n"
            f"**Query Addressed**: *{user_query or 'Key Highlights'}*\n\n"
            + "\n".join(summary_points)
        )

        return {
            "answer": answer_text,
            "cited_timestamps": citations,
            "top_matches_count": len(top_matches),
            "confidence": 85.0 if scored_segments else 60.0
        }

    @classmethod
    def analyze_youtube_video(
        cls,
        url_or_video_id: str,
        user_query: Optional[str] = None,
        symbol: Optional[str] = None,
        language_pref: str = "en",
        title: str = "Corporate Management Analysis",
        company_data: Optional[Dict[str, Any]] = None,
        channel_name: str = ""
    ) -> Dict[str, Any]:
        """Master orchestrator: transcript retrieval, source classification, fact check, Q&A, and innovation radar."""
        video_id = YouTubeTranscriptService.extract_video_id(url_or_video_id) or url_or_video_id
        if not video_id:
            return {
                "status": "ERROR_INVALID_URL",
                "error": "Could not extract valid YouTube video ID.",
                "video_id": None
            }

        # 1. Fetch transcript (forwarding metadata for disk cache persistence)
        transcript_res = YouTubeTranscriptService.fetch_transcript(
            video_id,
            title=title if title != "Corporate Management Analysis" else None,
            channel_name=channel_name or None,
        )
        if transcript_res.get("status") != "SUCCESS":
            return {
                "status": transcript_res.get("status"),
                "error": transcript_res.get("error"),
                "video_id": video_id
            }

        segments = transcript_res.get("segments", [])
        full_text = transcript_res.get("full_text", "")
        eff_channel = channel_name or str(transcript_res.get("channel") or transcript_res.get("channel_name") or "")

        # 2. Classify epistemic tier (keep description separate from transcript_text so >5x desc-vs-spoken drift fires live)
        source_class = cls.classify_source_epistemic_tier(
            title=title,
            description=str(transcript_res.get("description") or ""),
            channel=eff_channel,
            transcript_text=full_text,
        )

        # 3. Contextual financial fact check
        fact_checks = cls.fact_check_claims(
            transcript_text=full_text,
            symbol=symbol,
            company_data=company_data
        )

        # 4. Multilingual Q&A synthesis
        qa_res = cls.synthesize_qa(
            segments=segments,
            user_query=user_query,
            language_pref=language_pref
        )

        # 5. Autonomous Platform Innovation Radar
        innovation_radar = cls.evaluate_platform_innovation_radar(
            transcript_text=full_text,
            title=title
        )

        return {
            "status": "SUCCESS",
            "video_id": video_id,
            "title": title,
            "language_detected": transcript_res.get("language"),
            "source_classification": source_class,
            "fact_checks": fact_checks,
            "discrepancies_count": sum(1 for f in fact_checks if f.get("status") == "DISCREPANCY_FLAGGED"),
            "qa_synthesis": qa_res,
            "platform_innovation_radar": innovation_radar,
            "total_segments": len(segments),
            "duration_sec": transcript_res.get("total_duration_sec", 0.0)
        }
