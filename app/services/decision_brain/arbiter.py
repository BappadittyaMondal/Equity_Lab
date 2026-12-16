"""Arbiter — Phase 4, Layer 11 upgrade.

Full weighted conviction engine replacing the previous binary pass/fail logic.

Key changes from Phase 3:
  - Weighted composite scoring: Fundamental 30%, Valuation 20%, Technical 15%,
    Forensic 15%, Macro/Regime 10%, Prediction (from L10) 10%
  - Per-engine confidence: score × (data_quality_grade / 100)
  - Forensic veto: Beneish > -1.78, Altman < 1.81, or pledge > 40% → score capped at 15 (50% of VETO_SCORE_CAP 30)
  - 5-tier granular verdicts: Strong Buy / Buy / Accumulate / Watch / Avoid
  - Auto-logs every call to prediction_ledger (Phase 5 prerequisite)
  - Generates full DecisionAuditTrail (Layer 14)
  - Integrates prediction engine (Layer 10) for forward-looking context
"""

import os
import json
import uuid
import logging
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.models.schemas import ConvictionCall, ContradictionReport, MacroContext
from app.services.synthesis import DataSynthesizer
from app.services.decision_brain.debate_engine import generate_debate, ENGINE_CATEGORIES
from app.core.config import settings
from app.core.constants import PLEDGE_VETO_THRESHOLD

logger = logging.getLogger(__name__)

# ── Engine category weights (configurable) ─────────────────────────────────
# Must sum to 1.0
CATEGORY_WEIGHTS: Dict[str, float] = {
    "FUNDAMENTAL": 0.30,
    "VALUATION":   0.20,
    "TECHNICAL":   0.15,
    "FORENSIC":    0.15,
    "MACRO":       0.10,
    "GOVERNANCE":  0.10,
    "OTHER":       0.00,  # Excluded from composite
    "OPTIONS":     0.00,  # Options strategies don't affect equity conviction
}

# Archetype-specific weight profiles for dynamic context-aware arbitration
from app.services.research.intent_adaptive_engine import ARCHETYPE_WEIGHT_PROFILES, QueryAdaptiveConstraintEngine

_TACTICAL_SWING_OBJECTIVES = frozenset({
    "SWING_3D", "SWING_10D", "POSITIONAL_30D", "SWING_POSITIONAL", "PRE_FLY", "NEWS_VOLUME_CATALYST"
})
_OPPORTUNISTIC_PATTERN_ENGINES = frozenset({"B5", "B8", "D15", "D16", "D17", "OBV_ACC"})
_TURNAROUND_SCOPED_ENGINES = frozenset({"E2", "E18", "E20", "E21", "C14"})


def _should_skip_niche_avoid(
    eng_id: str,
    out: Dict[str, Any],
    norm_obj: str,
    has_non_pattern_in_cat: bool = False,
) -> bool:
    """Return True when a non-triggered setup/regime engine's Avoid should not dilute active category averages."""
    if out.get("verdict") != "Avoid":
        return False
    raw_obj = out.get("raw")
    res = (getattr(raw_obj, "results", {}) or {}) if raw_obj else {}
    risk_lvl = str(res.get("forensic_risk", "")).upper()
    if risk_lvl in ("HIGH", "CRITICAL") or res.get("manipulation_flag"):
        return False
    if eng_id == "E18":
        return norm_obj not in _TACTICAL_SWING_OBJECTIVES
    if norm_obj not in ("TURNAROUND", "KELA_MACRO") and eng_id in _TURNAROUND_SCOPED_ENGINES:
        return True
    if eng_id in _OPPORTUNISTIC_PATTERN_ENGINES and has_non_pattern_in_cat:
        # Honor VCP (B5) and OBV_ACC strictly in PRE_FLY launchpad scans; otherwise skip idle setup misses
        if not (norm_obj == "PRE_FLY" and eng_id in ("B5", "OBV_ACC")):
            return True
    return False


def _resolve_ml_horizon(norm_obj: str) -> str:
    """Maps canonical investment objective to horizon-isolated ML model cohort."""
    if norm_obj == "SWING_3D":
        return "3D"
    if norm_obj == "SWING_10D":
        return "10D"
    if norm_obj in ("POSITIONAL_30D", "SWING_POSITIONAL", "PRE_FLY", "NEWS_VOLUME_CATALYST"):
        return "30D"
    return "1Y"


MODEL_VERSION = "0.4.0"


_TABLES_ENSURED = False


def _ensure_table():
    global _TABLES_ENSURED
    if _TABLES_ENSURED:
        return
    try:
        from app.services.db import db_session
        with db_session() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS conviction_calls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    conviction_score INTEGER NOT NULL,
                    primary_thesis TEXT,
                    contributing_engines TEXT,
                    contradicting_engines TEXT,
                    confidence_tier TEXT,
                    created_at TEXT NOT NULL,
                    data_backed BOOLEAN DEFAULT 0
                )
            """)
            # Auto-migration: ensure data_backed column exists and backfill 0
            try:
                from app.services.db import get_table_columns
                cols = get_table_columns(conn, "conviction_calls")
                if "data_backed" not in cols:
                    conn.execute("ALTER TABLE conviction_calls ADD COLUMN data_backed BOOLEAN DEFAULT 0")
                    conn.execute("UPDATE conviction_calls SET data_backed = 0 WHERE data_backed IS NULL")
            except Exception:
                pass
            conn.execute("""
                CREATE TABLE IF NOT EXISTS thesis_drift_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    old_score INTEGER NOT NULL,
                    new_score INTEGER NOT NULL,
                    old_verdict TEXT NOT NULL,
                    new_verdict TEXT NOT NULL,
                    delta INTEGER NOT NULL,
                    timestamp TEXT NOT NULL
                )
            """)
        _TABLES_ENSURED = True
    except Exception as e:
        logger.debug("Database table check deferred: %s", e)


class Arbiter:
    """Master Conviction Engine — canonical multi-lens platform arbitration.

    Pipeline: DATA → RESEARCH → REASONING → DEBATE → PREDICTION → CONVICTION → AUDIT
    Combines: Fundamental (30%), Valuation (20%), Technical (15%), Forensic (15%), Macro (10%), Governance (10%).
    """

    # Governance veto threshold
    GOVERNANCE_VETO_SCORE = 30
    VETO_SCORE_CAP = 30

    def __init__(self):
        self.synthesizer = DataSynthesizer()
        self._macro_context: Optional[MacroContext] = None

    @property
    def macro_context(self) -> MacroContext:
        if self._macro_context is None:
            try:
                from app.services.knowledge.regime_engine import RegimeEngine
                self._macro_context = RegimeEngine().get_macro_context()
            except Exception as e:
                logger.warning("Failed to fetch macro context: %s — using defaults", e)
                self._macro_context = MacroContext()
        return self._macro_context

    # ──────────────────────────────────────────────────────────────────────
    # 1. Collect engine outputs
    # ──────────────────────────────────────────────────────────────────────
    def _collect_engine_outputs(
        self, symbol: str, snap: Optional[Any] = None, as_of: Optional[datetime] = None
    ) -> List[Dict[str, Any]]:
        from app.services.strategies import registry
        from app.services.strategies.registry import run_strategy_module

        if snap is None:
            snap = self.synthesizer.synthesize(symbol, as_of=as_of)
        confidence = int(snap.data_confidence_score * 100)

        regime = self.macro_context.regime.regime
        outputs = []
        skipped_unimplemented = set()

        all_modules = {**registry.STRATEGY_MODULES, **registry.RESEARCH_ENGINES}
        for engine_id, module in all_modules.items():
            if module.status != "production":
                continue
            try:
                resp = run_strategy_module(engine_id, symbol, as_of=as_of)
            except Exception as e:
                logger.warning("Engine %s failed for %s: %s", engine_id, symbol, e)
                continue
            if getattr(resp, "status", None) in ("coming_soon", "unimplemented", "not_implemented"):
                skipped_unimplemented.add(engine_id)
                continue

            # Dynamic per-engine score extraction
            score_0_100 = None
            resp_metrics = getattr(resp, "metrics", None)
            resp_results = getattr(resp, "results", None)
            if hasattr(resp, "score_0_100") and resp.score_0_100 is not None:
                score_0_100 = float(resp.score_0_100)
            elif hasattr(resp, "score") and resp.score is not None:
                score_0_100 = float(resp.score)
            elif isinstance(resp_metrics, dict):
                score_keys = [
                    "score", "vpa_score", "pocket_pivot_score", "confluence_score",
                    "rs_rating_0_99", "mean_reversion_score", "obv_convexity_score",
                    "sector_relative_percentile", "mivs_score", "multibagger_score",
                    "overall_score", "composite_score", "moat_score", "turnaround_score",
                    "success_probability_pct", "potential_rerating_score", "f_score_0_9",
                    "f_score", "tss_score", "growth_inflection_score",
                    "insider_conviction_score", "institutional_flow_score",
                    "commentary_confidence_score", "catalyst_score", "alt_data_score",
                    "unit_economics_score", "governance_score", "quality_growth_score",
                    "passed_pct",
                ]
                for key in score_keys:
                    if key in resp_metrics and isinstance(resp_metrics[key], (int, float)) and not isinstance(resp_metrics[key], bool):
                        val = float(resp_metrics[key])
                        score_0_100 = (val / 9.0 * 100.0) if key in ("f_score_0_9", "f_score") else min(100.0, max(0.0, val))
                        break
            if score_0_100 is None and isinstance(resp_results, dict):
                score_keys = [
                    "score", "pocket_pivot_score", "vpa_score", "confluence_score",
                    "rs_rating", "mean_reversion_score", "obv_convexity_score",
                    "sector_relative_percentile", "potential_rerating_score",
                    "success_probability_pct", "growth_inflection_score", "mivs_score",
                    "multibagger_score", "overall_score", "composite_score", "moat_score",
                    "governance_score", "turnaround_score",
                ]
                for key in score_keys:
                    if key in resp_results and isinstance(resp_results[key], (int, float)) and not isinstance(resp_results[key], bool):
                        val = float(resp_results[key])
                        score_0_100 = min(100.0, max(0.0, val))
                        break

            # Deterministic quantitative fallback for production engines exposing domain verdicts/yields
            if score_0_100 is None and getattr(resp, "status", None) == "production":
                if engine_id == "C9" and isinstance(resp_results, dict) and "market_expectations_verdict" in resp_results:
                    score_0_100 = {
                        "DEEP_VALUE_LOW_EXPECTATIONS": 88.0,
                        "UNDERVALUED_MODEST_EXPECTATIONS": 78.0,
                        "FAIR_VALUE_GROWTH_PRICED": 62.0,
                        "GROWTH_PRICED_IN": 52.0,
                        "OVERVALUED_AGGRESSIVE_EXPECTATIONS": 32.0,
                    }.get(str(resp_results.get("market_expectations_verdict", "")), 72.0 if getattr(resp, "passed_gates", False) else 35.0)
                elif engine_id == "E7" and isinstance(resp_metrics, dict) and isinstance(resp_metrics.get("expectation_gap"), (int, float)):
                    score_0_100 = min(92.0, max(20.0, 55.0 + float(resp_metrics["expectation_gap"]) * 5.0))
                elif engine_id == "C10" and isinstance(resp_metrics, dict) and isinstance(resp_metrics.get("fcf_yield_pct"), (int, float)):
                    score_0_100 = min(95.0, max(20.0, 48.0 + float(resp_metrics["fcf_yield_pct"]) * 7.5))
                elif engine_id in ("C11", "C12", "C13") and isinstance(resp_results, dict):
                    if resp_results.get("forensic_risk") == "CRITICAL":
                        score_0_100 = 15.0
                    elif "governance_grade" in resp_results:
                        score_0_100 = {
                            "EXCELLENT": 90.0,
                            "GOOD": 78.0,
                            "ADEQUATE": 65.0,
                            "POOR": 20.0,
                            "UNKNOWN": 25.0,
                        }.get(str(resp_results.get("governance_grade", "")), 55.0)
                elif engine_id == "E16" and isinstance(resp_metrics, dict) and "gate_7_passed" in resp_metrics:
                    score_0_100 = 78.0 if resp_metrics["gate_7_passed"] else 25.0
                elif engine_id == "D15" and isinstance(resp_metrics, dict) and isinstance(resp_metrics.get("distance_high_pct"), (int, float)):
                    _dist_h = abs(float(resp_metrics["distance_high_pct"]))
                    score_0_100 = round(max(15.0, min(95.0, 95.0 - _dist_h * 2.0)), 1)
                elif engine_id in ("B5", "B8") and isinstance(resp_metrics, dict) and (resp_metrics.get("spot_price") or resp_metrics.get("price")):
                    score_0_100 = 75.0 if getattr(resp, "passed_gates", False) else 35.0

            if score_0_100 is None:
                score_0_100 = None

            verdict = "Buy" if (getattr(resp, "passed_gates", False) and (score_0_100 is None or score_0_100 >= 55.0)) else "Avoid"

            outputs.append({
                "symbol":     symbol,
                "engine_id":  engine_id,
                "verdict":    verdict,
                "confidence": confidence,
                "score_0_100": round(score_0_100, 1) if score_0_100 is not None else None,
                "regime":     regime,
                "raw":        resp,
                "status":     getattr(resp, "status", "unknown"),
            })

        production_engines = [eid for eid, mod in all_modules.items() if mod.status == "production" and eid not in skipped_unimplemented]
        evaluated_ids = [o["engine_id"] for o in outputs]
        self._last_engines_missing = [eid for eid in production_engines if eid not in evaluated_ids]

        return outputs

    # ──────────────────────────────────────────────────────────────────────
    # 2. Weighted composite scoring (Layer 11 core)
    # ──────────────────────────────────────────────────────────────────────
    def _compute_weighted_score(
        self,
        outputs: List[Dict[str, Any]],
        objective: str = "GENERAL",
        weight_override: Optional[Dict[str, float]] = None,
    ) -> Tuple[float, Dict[str, float]]:
        """Compute weighted conviction score across engine categories.

        Dynamically routes archetype-specific weights based on investment objective:
        GENERAL, TURNAROUND, SIP_COMPOUNDER, SWING_POSITIONAL, EARLY_MICROCAP.
        Per-engine contribution = per-engine score_0_100 (if Buy) scaled by data confidence.
        Engines with status=data_insufficient contribute 0 (excluded).
        Returns (composite_score_0_100, category_breakdown_dict).
        """
        norm_obj = QueryAdaptiveConstraintEngine.normalize_intent_alias(objective)
        weights = weight_override or ARCHETYPE_WEIGHT_PROFILES.get(norm_obj, CATEGORY_WEIGHTS)
        category_scores: Dict[str, List[float]] = {k: [] for k in weights}
        category_breakdown: Dict[str, float] = {}

        # Signal de-duplication: detect engines that have valid scores
        scored_engine_ids = {
            out["engine_id"] for out in outputs
            if out.get("status") != "data_insufficient" and out.get("score_0_100") is not None
        }
        non_pattern_cats = {
            (out.get("category_override") or ENGINE_CATEGORIES.get(out["engine_id"], "OTHER"))
            for out in outputs
            if out.get("status") != "data_insufficient"
            and out.get("score_0_100") is not None
            and out["engine_id"] not in _OPPORTUNISTIC_PATTERN_ENGINES
        }

        # Parent-child dependency map for collinearity de-duplication
        ENGINE_DEPENDENCIES = {
            "E4": ["E1", "E2", "E3", "D18"],
            "C14": ["E2"],
            "E19": ["B4", "B7"],
        }

        for out in outputs:
            # Skip engines with no real data
            if out.get("status") == "data_insufficient":
                continue

            eng_id = out["engine_id"]
            category = out.get("category_override") or ENGINE_CATEGORIES.get(eng_id, "OTHER")
            if weights.get(category, 0) == 0:
                continue

            eng_score = out.get("score_0_100")
            if eng_score is None:
                continue  # Skip unscored engines to prevent artificial pseudo-score injection

            # Skip uncalibrated static backtest framework (IC <= 0) or non-matching niche/pattern Avoids
            if eng_id == "E17" and float(eng_score) < 5.0:
                _e17_raw = out.get("raw")
                _e17_res = getattr(_e17_raw, "results", {}) or {} if _e17_raw else {}
                if float(_e17_res.get("average_ic", 0.0) or 0.0) <= 0.01:
                    continue
            if _should_skip_niche_avoid(eng_id, out, norm_obj, category in non_pattern_cats):
                continue

            # Collinearity De-duplication:
            # If child engines are present and scored, de-duplicate the parent composite from additive category scoring
            if eng_id in ENGINE_DEPENDENCIES:
                children = ENGINE_DEPENDENCIES[eng_id]
                if any(child in scored_engine_ids for child in children):
                    logger.debug("De-duplicating collinear parent engine %s because child engines %s are present", eng_id, children)
                    continue

            # Evidence Independence Clustering:
            # C11 (Piotroski), C12 (Altman Z), and C13 (Beneish M) all evaluate the forensic suite via run_forensic_engine()
            # Group into 1 representative forensic engine score to prevent artificial triple-counting within FORENSIC category
            if eng_id in ("C12", "C13") and "C11" in scored_engine_ids:
                logger.debug("Clustering forensic diagnostics: %s grouped with C11", eng_id)
                continue

            if out["verdict"] == "Buy":
                engine_score = (eng_score * (out["confidence"] / 100.0)) if out["confidence"] > 0 else eng_score
            else:
                _avoid_raw = out.get("raw")
                _avoid_res = getattr(_avoid_raw, "results", {}) or {} if _avoid_raw else {}
                _avoid_risk = str(_avoid_res.get("forensic_risk", "")).upper()
                if float(eng_score) >= 50.0 and _avoid_risk not in ("HIGH", "CRITICAL"):
                    engine_score = round(float(eng_score) * 0.70, 1)
                else:
                    engine_score = round(float(eng_score) * 0.25, 1)

            category_scores[category].append(engine_score)

        # Average within each category
        weighted_sum = 0.0
        total_weight = 0.0
        for cat, weight in weights.items():
            if weight == 0 or not category_scores[cat]:
                continue
            cat_avg = sum(category_scores[cat]) / len(category_scores[cat])
            weighted_sum += cat_avg * weight
            total_weight += weight
            category_breakdown[cat] = round(cat_avg, 1)

        if total_weight > 0:
            composite = weighted_sum / total_weight
        else:
            # No categorised engines ran with valid data — fail closed to 0.0 rather than fabricating a score
            composite = 0.0

        return round(composite, 1), category_breakdown

    def _compute_evidence_clusters(self, category_breakdown: Dict[str, float]) -> Tuple[float, Dict[str, float]]:
        """Group category scores into independent evidence clusters and calculate coverage %."""
        standard_categories = ["FUNDAMENTAL", "VALUATION", "TECHNICAL", "FORENSIC", "MACRO", "GOVERNANCE"]
        active_cats = [c for c in standard_categories if c in category_breakdown]
        coverage_pct = round((len(active_cats) / len(standard_categories)) * 100.0, 1)

        forensic_gov_denom = (1 if "FORENSIC" in category_breakdown else 0) + (1 if "GOVERNANCE" in category_breakdown else 0)
        forensic_gov_score = round((category_breakdown.get("FORENSIC", 0.0) + category_breakdown.get("GOVERNANCE", 0.0)) / max(1, forensic_gov_denom), 1) if forensic_gov_denom > 0 else 0.0

        clusters = {
            "fundamental_growth": category_breakdown.get("FUNDAMENTAL", 0.0),
            "valuation": category_breakdown.get("VALUATION", 0.0),
            "forensic_governance": forensic_gov_score,
            "technical_momentum": category_breakdown.get("TECHNICAL", 0.0),
            "macro_geopolitical": category_breakdown.get("MACRO", 0.0),
        }
        return coverage_pct, clusters

    # ──────────────────────────────────────────────────────────────────────
    # 3. Forensic veto (enhanced — checks real forensic flags)
    # ──────────────────────────────────────────────────────────────────────
    def _apply_governance_veto(self, outputs: List[Dict[str, Any]], snap: Optional[Any] = None, objective: str = "GENERAL") -> bool:
        """Veto fires if ANY forensic/governance engine raises a CRITICAL flag.

        Triggers:
          - C13 governance_grade in POOR or UNKNOWN → veto
          - FORENSIC/C11/C12 engine forensic_risk = CRITICAL → veto
          - Promoter pledge explicitly > 40% in results → veto

        Non-triggers:
          - governance_grade EXCELLENT / GOOD / ADEQUATE → no veto
          - Missing governance_grade key (engine produced no grade) → no veto
          - pledge key absent → no veto (only fires when key is explicitly present)
        """
        # Reset per-decision audit flags
        self._pledge_audit_amber = False
        self._forensic_infrastructure_failed = False

        # Grades that trigger veto (POOR performance or unknown = caution)
        VETO_GRADES = {"POOR", "UNKNOWN"}

        pledge = None
        promoter_holding = None

        for out in outputs:
            raw = out.get("raw")
            if not raw:
                continue

            # Safely extract results and metrics as real dicts
            results = getattr(raw, "results", {})
            if not isinstance(results, dict):
                results = {}

            metrics = getattr(raw, "metrics", {})
            if not isinstance(metrics, dict):
                metrics = {}

            # C13: Governance grade — veto on explicit POOR/UNKNOWN when audited, and fail-closed veto only when
            # an active C13 audit omitted governance_grade (not when status is explicitly data_insufficient, which
            # routes to the non-buy Watch/Contested cap at lines 1138-1148).
            if out["engine_id"] == "C13":
                if out.get("status") == "data_insufficient" and not results.get("manipulation_flag"):
                    pass
                elif "governance_grade" in results:
                    grade = results["governance_grade"]
                    if grade in VETO_GRADES:
                        logger.warning("Governance veto triggered: grade=%s", grade)
                        return True
                elif not os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true":
                    logger.warning("Governance veto triggered: C13 ran in production with missing governance_grade")
                    return True

            # Forensic engine CRITICAL flag
            if out["engine_id"] in ("C11", "C12", "FORENSIC"):
                if results.get("forensic_risk") == "CRITICAL":
                    norm_veto_obj = QueryAdaptiveConstraintEngine.normalize_intent_alias(objective)
                    is_turnaround = norm_veto_obj in ("TURNAROUND", "KELA_MACRO")
                    is_c12_distress = out["engine_id"] == "C12" or (
                        out["engine_id"] == "FORENSIC"
                        and not results.get("manipulation_flag")
                        and results.get("altman_z_score", 99.0) < 1.81
                        and not (results.get("beneish_m_score", -99.0) > -1.78)
                    )
                    if is_turnaround and is_c12_distress and not results.get("manipulation_flag"):
                        logger.info("Forensic veto bypassed for Turnaround objective on Altman Z distress (non-fraud)")
                    else:
                        logger.warning("Forensic veto triggered: risk=CRITICAL")
                        return True

            # Promoter pledge > threshold — Context-Aware 3-Tier Matrix
            pledge = results.get("promoter_pledge_pct") or metrics.get("promoter_pledge_pct")
            if pledge is None and snap:
                pledge = getattr(snap, "promoter_pledge_pct", None) or getattr(snap, "promoter_pledged_pct", None)

            promoter_holding = results.get("promoter_holding_pct") or metrics.get("promoter_holding_pct")
            if promoter_holding is None and snap:
                promoter_holding = getattr(snap, "promoter_holding_pct", None) or getattr(snap, "promoter_holding", None)

            if pledge is not None and isinstance(pledge, (int, float)) and pledge > PLEDGE_VETO_THRESHOLD:
                logger.warning("Promoter pledge veto triggered: pledge=%.1f%% (>%.1f%%)", pledge, PLEDGE_VETO_THRESHOLD)
                return True

            if promoter_holding is not None and isinstance(promoter_holding, (int, float)) and promoter_holding >= 5.0 and pledge is None:
                self._pledge_audit_amber = True

        # Check snapshot-level promoter pledge directly if outputs lacked key
        if snap:
            snap_pledge = getattr(snap, "promoter_pledge_pct", None) or getattr(snap, "promoter_pledged_pct", None)
            if snap_pledge is not None and isinstance(snap_pledge, (int, float)) and snap_pledge > PLEDGE_VETO_THRESHOLD:
                logger.warning("Promoter pledge veto triggered from snapshot: pledge=%.1f%% (>%.1f%%)", snap_pledge, PLEDGE_VETO_THRESHOLD)
                return True
            snap_holding = getattr(snap, "promoter_holding_pct", None) or getattr(snap, "promoter_holding", None)
            if snap_holding is not None and isinstance(snap_holding, (int, float)) and snap_holding >= 5.0 and snap_pledge is None:
                self._pledge_audit_amber = True

        # Check Micro/Small-Cap Integrity & Forensic Audit Gates
        symbol = getattr(snap, "symbol", None) if snap else None
        if not symbol:
            for out in outputs:
                if out.get("symbol"):
                    symbol = out["symbol"]
                    break

        if symbol:
            try:
                # Universe scoping: Microcap integrity gate applies strictly to micro/small-cap universe (market cap <= 1500 Cr),
                # aligned cleanly with evaluate_microcap_integrity_gate() upper bound (<= 1500 Cr).
                # Large and Mid-caps (market cap > 1500 Cr) must not be falsely vetoed by microcap-specific gates.
                mcap = getattr(snap, "market_cap_cr", None) if snap else None
                if mcap is None and snap and hasattr(snap, "market_cap"):
                    raw_mcap = snap.market_cap
                    if raw_mcap:
                        mcap = raw_mcap if raw_mcap < 1e7 else raw_mcap / 1e7

                if mcap is None:
                    try:
                        from app.services.market_data import get_quote
                        q = get_quote(symbol)
                        _q_mcap = (q.get("market_cap_cr") or q.get("market_cap")) if isinstance(q, dict) else (getattr(q, "market_cap_cr", None) or getattr(q, "market_cap", None))
                        if _q_mcap:
                            mcap = float(_q_mcap) if float(_q_mcap) < 5_000_000 else float(_q_mcap) / 1e7
                    except Exception:
                        pass
                if mcap is None:
                    try:
                        from app.services.data_ingestion.screener_connector import ScreenerCloudConnector
                        _sc_fund = ScreenerCloudConnector.get_company_fundamentals(symbol)
                        if _sc_fund:
                            _sc_mcap = _sc_fund.get("market_cap_cr") or _sc_fund.get("market_cap")
                            if _sc_mcap:
                                mcap = float(_sc_mcap) if float(_sc_mcap) < 5_000_000 else float(_sc_mcap) / 1e7
                    except Exception:
                        pass

                KNOWN_LARGE_CAPS = {
                    "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "BHARTIARTL", "SBIN", 
                    "LICI", "ITC", "HINDUNILVR", "LT", "BAJFINANCE", "HCLTECH", "MARUTI",
                    "SUNPHARMA", "ONGC", "TATAMOTORS", "NTPC", "KOTAKBANK", "TITAN",
                    "POLYCAB", "DIXON", "TRENT", "BEL", "HAL", "KEI",
                    "WIPRO", "ADANIENT", "AXISBANK", "ASIANPAINT", "COALINDIA", "BAJAJFINSV",
                    "POWERGRID", "NESTLEIND", "ULTRACEMCO", "JSWSTEEL", "GRASIM", "TECHM"
                }
                norm_clean = symbol.replace(".NS", "").replace(".BO", "").strip().upper()
                if mcap is not None:
                    is_microcap = (mcap <= 1500.0)
                else:
                    is_microcap = (norm_clean not in KNOWN_LARGE_CAPS)

                if is_microcap:
                    from app.services.research.microcap_integrity_gate import evaluate_microcap_integrity_gate
                    pledge_val = pledge if pledge is not None else (getattr(snap, "promoter_pledge_pct", None) or getattr(snap, "promoter_pledged_pct", None) if snap else None)
                    cfo_ebitda_val = getattr(snap, "cfo_ebitda_ratio", None) if snap else None
                    if cfo_ebitda_val is None and snap:
                        cfo_val = getattr(snap, "latest_cfo", None) or getattr(snap, "cfo", None)
                        ebitda_val = getattr(snap, "latest_ebitda", None) or getattr(snap, "ebitda", None)
                        if cfo_val is not None and ebitda_val is not None and ebitda_val > 0:
                            cfo_ebitda_val = float(cfo_val / ebitda_val)

                    asm_val = getattr(snap, "asm_gsm_stage", None) if snap else None
                    band_val = getattr(snap, "circuit_band_pct", None) if snap else None

                    m_res = evaluate_microcap_integrity_gate(
                        symbol,
                        promoter_pledge_pct=pledge_val,
                        cfo_ebitda_ratio=cfo_ebitda_val,
                        asm_gsm_stage=asm_val,
                        circuit_band_pct=band_val,
                        market_cap_cr=mcap,
                    )
                    if not m_res.pass_all_gates:
                        if m_res.status_code == "REJECTED_INSUFFICIENT_DATA" and m_res.adv_quality != "INSUFFICIENT":
                            self._pledge_audit_amber = True
                            logger.info("Microcap integrity gate metadata amber for %s: %s", symbol, m_res.veto_reasons)
                        else:
                            logger.warning("Microcap integrity gate veto triggered for %s: %s", symbol, m_res.veto_reasons)
                            return True
            except Exception as e:
                logger.warning("Microcap integrity gate check failed for %s: %s", symbol, e)
                if not os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true":
                    self._forensic_infrastructure_failed = True

            try:
                from app.services.research.forensic_auditor import ForensicAuditor
                related_party_pct = getattr(snap, "related_party_pct", None) if snap else None
                auditor_resigned = getattr(snap, "auditor_resigned_recently", None) if snap else None
                net_income_cagr = getattr(snap, "net_income_3y_cagr", None) if snap else None
                ocf_cagr = getattr(snap, "ocf_3y_cagr", None) if snap else None

                f_res = ForensicAuditor().audit_equity(
                    symbol,
                    related_party_pct=related_party_pct,
                    auditor_resigned_recently=auditor_resigned,
                    net_income_3y_cagr=net_income_cagr,
                    ocf_3y_cagr=ocf_cagr,
                )
                if f_res.governance_veto:
                    logger.warning("Forensic auditor veto triggered for %s: %s", symbol, f_res.red_flags)
                    return True
            except Exception as e:
                logger.warning("Forensic auditor check failed for %s: %s", symbol, e)
                if not os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true":
                    self._forensic_infrastructure_failed = True

            try:
                # Check Sub-Agent qualitative audit findings for CRITICAL_RED_FLAG
                from app.services.intelligence.sub_agents import ForensicAuditorSubAgent
                if isinstance(snap, dict):
                    snap_dict = snap
                elif snap:
                    snap_dict = {
                        "promoter_pledge_pct": getattr(snap, "promoter_pledge_pct", None),
                        "related_party_pct": getattr(snap, "related_party_pct", None),
                        "auditor_resigned_recently": getattr(snap, "auditor_resigned_recently", None),
                        "net_income_3y_cagr": getattr(snap, "net_income_3y_cagr", None),
                        "ocf_3y_cagr": getattr(snap, "ocf_3y_cagr", None),
                    }
                else:
                    snap_dict = None
                sub_report = ForensicAuditorSubAgent().evaluate(symbol, ownership_snapshot=snap_dict)
                for finding in sub_report.findings:
                    if getattr(finding.severity, "value", str(finding.severity)) == "CRITICAL_RED_FLAG":
                        logger.warning("Sub-agent critical red flag veto triggered for %s: %s", symbol, finding.finding)
                        return True
            except Exception as e:
                logger.warning("Sub-agent audit check encountered error for %s: %s", symbol, e)
                if not os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true":
                    self._forensic_infrastructure_failed = True

        return False

    def _classify_three_tier_alerts(
        self,
        outputs: List[Dict[str, Any]],
        snap: Optional[Any] = None,
        objective: str = "GENERAL"
    ) -> Dict[str, Any]:
        """Deterministic 4-Tier Institutional Risk Taxonomy:

        Tier 1: Fatal Veto (Structural disqualifiers — NEVER bypassed under ANY objective)
          - Decision impact: Conviction score capped <= 15.0, is_investable = False, sizing haircut = 100%, verdict = "Avoid".
          - Triggers: Beneish accounting manipulation, auditor resignation, critical pledge (> 40%),
                      surveillance lock (ASM III/IV), negative 3Y cumulative CFO in microcaps, excessive RPT (> 10%).

        Tier 2: Objective Block (Objective-specific hard blockers)
          - Decision impact: Hard block for the specific objective thesis, redirected or vetoed for that mandate.
          - Triggers: Turnaround relapse/failed floor, SIP moat decay/unverified debt, Microcap mcap > 1500 Cr,
                      Quality Growth severe deceleration or negative ROCE.

        Tier 3: Critical Warning (Material impairment risk with mandatory sizing haircut)
          - Decision impact: Score haircut (-10 to -35 points), position sizing haircut (25% to 50%).
          - Triggers: Financial leverage (D/E > 1.5), interest coverage < 2.0x, severe FCF burn,
                      working capital stress (DSO > 150d), ultra-narrow circuit band (<= 5%), sector in distribution,
                      Altman Z-Score distress in Turnaround (sizing haircut enforced, not fatal veto).

        Tier 4: Contextual Caution (Informative cues with zero score penalty and zero sizing haircut)
          - Decision impact: Zero score penalty, zero sizing haircut. Clarifying contextual intelligence.
          - Triggers: Turnaround depressed historical growth, SIP short-term oversold momentum,
                      Swing elevated PE, Microcap low institutional coverage, minor RPT (<= 5%).
        """
        fatal_vetoes: List[str] = []
        objective_blocks: List[str] = []
        critical_warnings: List[Dict[str, Any]] = []
        contextual_cautions: List[str] = []
        obj_upper = QueryAdaptiveConstraintEngine.normalize_intent_alias(objective)

        for out in outputs:
            raw = out.get("raw")
            if not raw:
                continue
            results = getattr(raw, "results", {}) or {}

            # Tier 1 Fatal Veto Checks
            is_turnaround = obj_upper in ("TURNAROUND", "KELA_MACRO")
            is_c12_distress = (
                out.get("engine_id") == "C12" or
                (out.get("engine_id") == "FORENSIC" and not results.get("manipulation_flag") and results.get("altman_z_score", 99.0) < 1.81 and not (results.get("beneish_m_score", -99.0) > -1.78))
            )
            if results.get("manipulation_flag"):
                fatal_vetoes.append(f"Tier 1 Fatal Veto: Forensic fraud/manipulation flag triggered in {out['engine_id']}")
            elif results.get("forensic_risk") == "CRITICAL":
                if is_turnaround and is_c12_distress:
                    critical_warnings.append({
                        "alert": f"Tier 2 Critical Warning: Altman Z-Score distress ({results.get('altman_z_score', 0.0):.2f}) present, but permitted for Turnaround objective (cash flow inflection and sizing haircut enforced)",
                        "metric": "altman_z_score",
                        "value": results.get("altman_z_score"),
                        "score_penalty": 20.0,
                        "sizing_haircut_pct": 25.0,
                    })
                else:
                    fatal_vetoes.append(f"Tier 1 Fatal Veto: Forensic risk CRITICAL triggered in {out['engine_id']}")

            if results.get("governance_grade") in ("POOR", "UNKNOWN") and out["engine_id"] == "C13":
                fatal_vetoes.append("Tier 1 Fatal Veto: Corporate governance failure/unverified in C13")

        # Snapshot-level Tier 1 Checks
        pledge = (getattr(snap, "promoter_pledge_pct", None) or getattr(snap, "promoter_pledged_pct", None)) if snap else None
        if pledge is not None and pledge > PLEDGE_VETO_THRESHOLD:
            fatal_vetoes.append(f"Tier 1 Fatal Veto: Promoter pledge ({pledge:.1f}%) exceeds fatal threshold ({PLEDGE_VETO_THRESHOLD:.1f}%)")

        auditor_resigned = getattr(snap, "auditor_resigned_recently", False) if snap else False
        if auditor_resigned:
            fatal_vetoes.append("Tier 1 Fatal Veto: Statutory auditor mid-term resignation detected")

        # Indian Market Realism: Circuit Band & Circuit-Lock Checks
        is_upper_circuit = bool(getattr(snap, "is_upper_circuit_locked", False)) if snap else False
        is_lower_circuit = bool(getattr(snap, "is_lower_circuit_locked", False)) if snap else False
        if is_upper_circuit:
            fatal_vetoes.append("Tier 1 Fatal Veto: Stock locked in Upper Circuit (0 buy depth / liquidity freeze)")
        if is_lower_circuit:
            fatal_vetoes.append("Tier 1 Fatal Veto: Stock locked in Lower Circuit (Exit freeze hazard)")

        # Tier 2 Critical Warning Checks
        _tactical_band_objs = _TACTICAL_SWING_OBJECTIVES | {"EARLY_MICROCAP"}
        circuit_band_pct = float(getattr(snap, "circuit_band_pct", 20.0) or 20.0) if snap else 20.0
        if circuit_band_pct <= 5.0 and obj_upper in _tactical_band_objs:
            critical_warnings.append({
                "alert": f"Tier 2 Critical Warning: Ultra-narrow circuit band ({circuit_band_pct:.0f}%) restricts swing liquidity and increases circuit-lock risk",
                "metric": "circuit_band_pct",
                "value": circuit_band_pct,
                "score_penalty": 15.0,
                "sizing_haircut_pct": 35.0
            })

        sector_regime = str(getattr(snap, "sector_regime", "") or "").upper() if snap else ""
        if sector_regime in ("STAGE_4_DISTRIBUTION", "SEVERE_BEARISH_TIDE") and obj_upper in _tactical_band_objs:
            critical_warnings.append({
                "alert": f"Tier 2 Critical Warning: Sector index in distribution ({sector_regime}); headwind against individual breakouts",
                "metric": "sector_regime",
                "value": 0.0,
                "score_penalty": 10.0,
                "sizing_haircut_pct": 25.0
            })

        debt_to_equity = float(getattr(snap, "debt_to_equity", 0.0) or 0.0) if snap else 0.0
        if debt_to_equity > 1.5:
            critical_warnings.append({
                "alert": f"Tier 2 Critical Warning: High financial leverage (Debt/Equity: {debt_to_equity:.2f} > 1.5)",
                "metric": "debt_to_equity",
                "value": debt_to_equity,
                "score_penalty": 15.0,
                "sizing_haircut_pct": 25.0
            })

        raw_interest_cov = getattr(snap, "interest_coverage", None) if snap else None
        if raw_interest_cov is not None:
            interest_cov = float(raw_interest_cov)
            if 0.0 <= interest_cov < 2.0:
                critical_warnings.append({
                    "alert": f"Tier 2 Critical Warning: Weak interest coverage ({interest_cov:.2f}x < 2.0x)",
                    "metric": "interest_coverage",
                    "value": interest_cov,
                    "score_penalty": 15.0,
                    "sizing_haircut_pct": 25.0
                })

        dso = float(getattr(snap, "debtor_days", 0.0) or getattr(snap, "dso", 0.0) or 0.0) if snap else 0.0
        if dso > 150.0:
            # Phase 135: DSO Sovereign Client-Type Contextualisation
            # Sovereign PSU/Defence/Railway companies have structurally long payment cycles
            # (RDSO, MoD, NTPC, IRFC, BHEL — sovereign credit risk, NOT commercial collection failure).
            # Blindly penalising these produces false vetoes on proven multibaggers (Apollo Micro,
            # HBL Power, Uni Abex Alloy — all verified 6.5x–10.6x returns despite high DSO).
            _snap_sector = str(getattr(snap, "sector", "") or "").upper() if snap else ""
            _snap_industry = str(getattr(snap, "industry", "") or "").upper() if snap else ""
            _snap_combined = _snap_sector + " " + _snap_industry
            _SOVEREIGN_CLIENT_KEYWORDS = frozenset([
                "DEFENCE", "DEFENSE", "AEROSPACE", "SHIPBUILDING", "MILITARY",
                "RAILWAY", "RAIL", "RAILROAD", "METRO",
                "POWER TRANSMISSION", "POWER GENERATION", "UTILITIES",
                "PSU", "GOVERNMENT", "PUBLIC SECTOR",
                "EPC", "INFRASTRUCTURE", "IRRIGATION",
            ])
            _is_sovereign_client = any(k in _snap_combined for k in _SOVEREIGN_CLIENT_KEYWORDS)

            if _is_sovereign_client:
                # Tier 3 Contextual Caution only — structurally long payment cycle, sovereign credit risk
                contextual_cautions.append(
                    f"Tier 3 Contextual Caution: Extended DSO ({dso:.0f}d > 150d) reflects sovereign/PSU/Defence "
                    f"client payment cycles (structurally long, not commercial collection failure). "
                    f"Verify client mix: if >50% revenue is from Govt/Defence/Railways/PSU, "
                    f"DSO is structural, not a cash quality defect. No sizing haircut applied."
                )
            else:
                # Tier 2 Critical Warning — private commercial receivables bloat (genuine collection risk)
                critical_warnings.append({
                    "alert": f"Tier 2 Critical Warning: Stretched working capital receivables (DSO: {dso:.0f}d > 150d) — private commercial client mix",
                    "metric": "dso",
                    "value": dso,
                    "score_penalty": 10.0,
                    "sizing_haircut_pct": 15.0,
                })

        # Tier 3 Contextual Caution Checks
        if obj_upper == "TURNAROUND":
            contextual_cautions.append("Tier 3 Contextual Caution [Turnaround]: Trailing 3Y/5Y growth/margin contraction discounted in favor of sequential QoQ cash inflection.")
        elif obj_upper == "SIP_COMPOUNDER":
            contextual_cautions.append("Tier 3 Contextual Caution [SIP]: Technical volatility and short-term oversold momentum are accumulation opportunities; zero technical penalty applied.")
        elif obj_upper in _TACTICAL_SWING_OBJECTIVES:
            contextual_cautions.append(f"Tier 3 Contextual Caution [{obj_upper}]: Long-term valuation multiples (DCF/PE) subordinated to market microstructure, ADX, and AVWAP.")
        elif obj_upper == "EARLY_MICROCAP":
            contextual_cautions.append("Tier 3 Contextual Caution [Microcap]: Low institutional ownership is standard pre-discovery; capacity caps active.")
        else:
            contextual_cautions.append("Tier 3 Contextual Caution: Standard multi-factor evaluation active.")

        rpt = float(getattr(snap, "related_party_pct", 0.0) or 0.0) if snap else 0.0
        if 0 < rpt <= 5.0:
            contextual_cautions.append(f"Tier 3 Contextual Caution: Related-party transactions ({rpt:.1f}%) within acceptable operating boundary (<= 5.0%).")

        return {
            "tier_1_fatal_vetoes": fatal_vetoes,
            "tier_2_objective_blocks": objective_blocks,
            "tier_2_critical_warnings": critical_warnings,  # backward compatibility
            "tier_3_critical_warnings": critical_warnings,
            "tier_3_contextual_cautions": contextual_cautions,  # backward compatibility
            "tier_4_contextual_cautions": contextual_cautions,
        }

    def _classify_two_tier_alerts(
        self,
        outputs: List[Dict[str, Any]],
        snap: Optional[Any] = None,
        objective: str = "GENERAL"
    ) -> Tuple[List[str], List[str]]:
        """Backwards compatibility adapter for 2-tier alert consumers."""
        res = self._classify_three_tier_alerts(outputs, snap=snap, objective=objective)
        return res["tier_1_fatal_vetoes"], res["tier_3_contextual_cautions"]


    # ──────────────────────────────────────────────────────────────────────
    # 4. Contradiction detection
    # ──────────────────────────────────────────────────────────────────────
    def _detect_contradictions(self, outputs: List[Dict[str, Any]], objective: str = "GENERAL") -> List[str]:
        obj_u = str(objective or "GENERAL").upper()
        is_opt = any(tok in obj_u for tok in ("OPTION", "DERIVATIVE", "STRADDLE", "CONDOR", "A1", "A2", "A3"))
        norm_obj = QueryAdaptiveConstraintEngine.normalize_intent_alias(objective)
        weights = ARCHETYPE_WEIGHT_PROFILES.get(norm_obj, CATEGORY_WEIGHTS)
        scored_ids = {
            o.get("engine_id") for o in outputs
            if o.get("status") != "data_insufficient" and o.get("score_0_100") is not None
        }
        non_pattern_cats = {
            (o.get("category_override") or ENGINE_CATEGORIES.get(o.get("engine_id", ""), "OTHER"))
            for o in outputs
            if o.get("status") != "data_insufficient"
            and o.get("score_0_100") is not None
            and o.get("engine_id", "") not in _OPPORTUNISTIC_PATTERN_ENGINES
        }
        ENGINE_DEPENDENCIES = {
            "E4": ["E1", "E2", "E3", "D18"],
            "C14": ["E2"],
            "E19": ["B4", "B7"],
        }
        real_outputs: List[Dict[str, Any]] = []
        for o in outputs:
            eid = o.get("engine_id", "")
            cat = o.get("category_override") or ENGINE_CATEGORIES.get(eid, "OTHER")
            if o.get("status") == "data_insufficient" or o.get("score_0_100") is None:
                continue
            if not is_opt and cat == "OPTIONS":
                continue
            if weights.get(cat, 0.0) <= 0.0:
                continue
            if _should_skip_niche_avoid(eid, o, norm_obj, cat in non_pattern_cats):
                continue
            if eid == "E17" and float(o.get("score_0_100") or 0.0) < 5.0:
                continue
            if eid in ENGINE_DEPENDENCIES and any(c in scored_ids for c in ENGINE_DEPENDENCIES[eid]):
                continue
            if eid in ("C12", "C13") and "C11" in scored_ids:
                continue
            real_outputs.append(o)

        bulls_by_cat: Dict[str, List[Dict[str, Any]]] = {}
        bears_by_cat: Dict[str, List[Dict[str, Any]]] = {}
        all_bulls: List[Dict[str, Any]] = []
        all_bears: List[Dict[str, Any]] = []
        for o in real_outputs:
            cat = o.get("category_override") or ENGINE_CATEGORIES.get(o.get("engine_id", ""), "OTHER")
            v = o.get("verdict")
            sc = float(o.get("score_0_100") or 0.0)
            raw_obj = o.get("raw")
            res_dict = getattr(raw_obj, "results", {}) or {} if raw_obj else {}
            risk_lvl = str(res_dict.get("forensic_risk", "")).upper()
            if v == "Buy":
                bulls_by_cat.setdefault(cat, []).append(o)
                all_bulls.append(o)
            elif v == "Avoid" and (sc < 45.0 or risk_lvl in ("HIGH", "CRITICAL")):
                bears_by_cat.setdefault(cat, []).append(o)
                all_bears.append(o)

        if not all_bulls or not all_bears:
            return []
        bull_weight = 0.0
        bear_weight = 0.0
        for cat in set(bulls_by_cat) | set(bears_by_cat):
            nb = len(bulls_by_cat.get(cat, []))
            nr = len(bears_by_cat.get(cat, []))
            tot = nb + nr
            if tot > 0:
                bull_weight += weights.get(cat, 0.0) * (nb / tot)
                bear_weight += weights.get(cat, 0.0) * (nr / tot)
        if bull_weight >= bear_weight:
            return [o["engine_id"] for o in all_bears]
        return [o["engine_id"] for o in all_bulls]

    # ──────────────────────────────────────────────────────────────────────
    # 5. Contradiction report (delegates to debate engine)
    # ──────────────────────────────────────────────────────────────────────
    def generate_contradiction_report(self, symbol: str, outputs: List[Dict[str, Any]]) -> ContradictionReport:
        from app.services.market_data import normalize_symbol
        norm = normalize_symbol(symbol)
        regime = self.macro_context.regime.regime if self._macro_context else "CALM"
        return generate_debate(norm, outputs, macro_regime=regime)

    # ──────────────────────────────────────────────────────────────────────
    # 6. Score → Verdict (5 tiers)
    # ──────────────────────────────────────────────────────────────────────
    def _score_to_verdict(self, score: float, veto: bool) -> str:
        if veto:
            return "Avoid"
        if score >= 85:
            return "Strong Buy"
        if score >= 70:
            return "Buy"
        if score >= 55:
            return "Accumulate"
        if score >= 40:
            return "Watch"
        return "Avoid"

    # ──────────────────────────────────────────────────────────────────────
    # 7. Confidence tier
    # ──────────────────────────────────────────────────────────────────────
    def _confidence_tier(self, score: float) -> str:
        if score >= 80:
            return "Confirmed"
        if score >= 50:
            return "Model-dependent"
        return "Contested"

    # ──────────────────────────────────────────────────────────────────────
    # 8. Evidence-based thesis (top 2 contributing engines)
    # ──────────────────────────────────────────────────────────────────────
    def _generate_thesis(
        self, symbol: str, outputs: List[Dict[str, Any]], verdict: str, regime: str, snap: Any = None, objective: str = "GENERAL"
    ) -> str:
        buy_engines = sorted(
            [o for o in outputs if o["verdict"] == "Buy" and o.get("status") != "data_insufficient"],
            key=lambda x: x["confidence"], reverse=True
        )
        obj_u = str(objective or "GENERAL").upper()
        is_options_obj = any(tok in obj_u for tok in ("OPTION", "DERIVATIVE", "STRADDLE", "CONDOR", "A1", "A2", "A3"))
        avoid_engines = [
            o for o in outputs
            if o["verdict"] == "Avoid"
            and o.get("status") != "data_insufficient"
            and (is_options_obj or ENGINE_CATEGORIES.get(o.get("engine_id", ""), "OTHER") != "OPTIONS")
        ]

        parts = [f"{symbol} — {verdict} (Regime: {regime})"]

        for eng in buy_engines[:2]:
            raw = eng.get("raw")
            evidence = []
            if raw:
                results = getattr(raw, "results", {}) or {}
                ev = results.get("evidence", [])
                if isinstance(ev, list) and ev:
                    evidence = ev[:1]
            eng_ev = evidence[0] if evidence else f"{eng['engine_id']} passed screening"
            parts.append(f"  ✅ {eng['engine_id']}: {eng_ev}")

        # Sub-Agent Qualitative Evidence Fusion (§8)
        try:
            from app.services.intelligence.sub_agents import SupplyChainCatalystSubAgent, RedTeamBearCaseSubAgent
            sec = getattr(snap, "sector", None) if snap else None
            cap = getattr(snap, "capex_growth_yoy", None) if snap else None
            sc_rep = SupplyChainCatalystSubAgent().evaluate(symbol, sector=sec, capex_growth_yoy=cap)
            for finding in sc_rep.findings[:1]:
                parts.append(f"  🔗 Catalyst: {finding.finding}")

            red_rep = RedTeamBearCaseSubAgent().evaluate(symbol)
            for finding in red_rep.findings[:1]:
                parts.append(f"  🐻 Red-Team Risk: {finding.finding}")
        except Exception:
            pass

        if avoid_engines:
            risk_ids = [o["engine_id"] for o in avoid_engines[:2]]
            parts.append(f"  ⚠️ Risks from: {', '.join(risk_ids)}")

        parts.append(f"  Data confidence: {sum(o['confidence'] for o in outputs) // max(len(outputs), 1)}%")
        return ". ".join(parts) + "."

    # ──────────────────────────────────────────────────────────────────────
    # 9. Persist conviction call
    # ──────────────────────────────────────────────────────────────────────
    def _persist(self, call: ConvictionCall) -> Optional[int]:
        _ensure_table()
        from app.services.db import db_session
        with db_session() as conn:
            cursor = conn.execute(
                "INSERT INTO conviction_calls (symbol, verdict, conviction_score, primary_thesis, "
                "contributing_engines, contradicting_engines, confidence_tier, created_at, data_backed) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    call.symbol, call.verdict, call.conviction_score, call.primary_thesis,
                    json.dumps(call.contributing_engines), json.dumps(call.contradicting_engines),
                    call.confidence_tier, call.timestamp, 1 if call.data_backed else 0,
                ),
            )
            return cursor.lastrowid

    # ──────────────────────────────────────────────────────────────────────
    # 10. Auto-log to prediction ledger (Phase 5 prerequisite)
    # ──────────────────────────────────────────────────────────────────────
    def _log_to_prediction_ledger(
        self, call: ConvictionCall, reference_price: Optional[float], conviction_call_id: Optional[int] = None
    ) -> None:
        """Auto-log conviction call so Phase 5 can track outcomes."""
        try:
            from app.services.monitoring.prediction_ledger import PredictionLedgerService
            ledger = PredictionLedgerService()
            ledger.log_prediction(
                symbol=call.symbol,
                score=call.conviction_score,
                verdict=call.verdict,
                confidence=call.confidence_tier,
                thesis=call.primary_thesis[:500],
                reference_price=reference_price,
                model_version=MODEL_VERSION,
                conviction_call_id=conviction_call_id,
            )
        except Exception as e:
            logger.warning("Failed to log to prediction ledger: %s", e)

    # ──────────────────────────────────────────────────────────────────────
    # 10.5 Abstention Evaluation (Phase C Hardening)
    # ──────────────────────────────────────────────────────────────────────
    def _check_abstention_triggers(
        self,
        outputs: List[Dict[str, Any]],
        snap: Any,
        regime: str,
        vix_level: float = 15.0,
        objective: str = "GENERAL",
    ) -> Optional[str]:
        """Evaluate explicit triggers for ABSTAIN prediction state.

        Returns string reason if abstention is triggered, or None otherwise.
        Triggers:
        1. Low Data Confidence (< 0.25)
        2. Extreme Engine Disagreement (score std dev > 25.0 with balanced Buy/Avoid split)
        3. Crisis/Extreme Market Volatility regime (VIX > 30 or CRISIS regime) without high consensus
        """
        # 0. Infrastructure failure in forensic audit (fail-closed in production)
        if getattr(self, "_forensic_infrastructure_failed", False):
            return "forensic audit infrastructure failure (fail-closed security trigger)"

        # 1. Low data confidence
        confidence_score = getattr(snap, "data_confidence_score", 1.0)
        if confidence_score < 0.25:
            return f"low data confidence ({confidence_score:.2f} < 0.25 threshold)"

        valid_scored = [o for o in outputs if o.get("score_0_100") is not None and o.get("status") != "data_insufficient"]
        norm_obj = QueryAdaptiveConstraintEngine.normalize_intent_alias(objective)
        weights = ARCHETYPE_WEIGHT_PROFILES.get(norm_obj, CATEGORY_WEIGHTS)
        non_pattern_cats = {
            (o.get("category_override") or ENGINE_CATEGORIES.get(o.get("engine_id", ""), "OTHER"))
            for o in valid_scored
            if o.get("engine_id", "") not in _OPPORTUNISTIC_PATTERN_ENGINES
        }
        active_scored = [
            o for o in valid_scored
            if weights.get(o.get("category_override") or ENGINE_CATEGORIES.get(o.get("engine_id", ""), "OTHER"), 0.0) > 0.0
            and not _should_skip_niche_avoid(
                o.get("engine_id", ""),
                o,
                norm_obj,
                (o.get("category_override") or ENGINE_CATEGORIES.get(o.get("engine_id", ""), "OTHER")) in non_pattern_cats,
            )
        ]
        eval_pool = active_scored if active_scored else valid_scored

        # 2. High engine score variance / disagreement across active objective-weighted engines
        scores = [float(o["score_0_100"]) for o in eval_pool]
        if len(scores) >= 4:
            import math
            # Compute weighted mean/std across objective category weights so minor 10%-weight dissent
            # doesn't deadlock a dominant 55%+ trend/fundamental mandate, while balanced splits still ABSTAIN.
            cat_counts: Dict[str, int] = {}
            for o in eval_pool:
                c = o.get("category_override") or ENGINE_CATEGORIES.get(o.get("engine_id", ""), "OTHER")
                cat_counts[c] = cat_counts.get(c, 0) + 1
            w_list = [
                (weights.get(o.get("category_override") or ENGINE_CATEGORIES.get(o.get("engine_id", ""), "OTHER"), 0.0)
                 / max(1, cat_counts.get(o.get("category_override") or ENGINE_CATEGORIES.get(o.get("engine_id", ""), "OTHER"), 1)))
                if weights.get(o.get("category_override") or ENGINE_CATEGORIES.get(o.get("engine_id", ""), "OTHER"), 0.0) > 0.0
                else 1.0
                for o in eval_pool
            ]
            w_sum = sum(w_list) or float(len(eval_pool))
            w_mean = sum(s * w for s, w in zip(scores, w_list)) / w_sum
            w_var = sum(w * ((s - w_mean) ** 2) for s, w in zip(scores, w_list)) / w_sum
            stdev = math.sqrt(w_var)

            buy_count = sum(1 for o in eval_pool if o.get("verdict") == "Buy")
            avoid_count = sum(1 for o in eval_pool if o.get("verdict") == "Avoid")
            buy_w = sum(w for o, w in zip(eval_pool, w_list) if o.get("verdict") == "Buy")
            avoid_w = sum(w for o, w in zip(eval_pool, w_list) if o.get("verdict") == "Avoid")
            balanced_split = (
                abs(buy_count - avoid_count) <= 2
                if len(eval_pool) <= 6
                else abs(buy_w - avoid_w) <= 0.15 * w_sum
            )

            if stdev > 25.0 and balanced_split:
                return f"high engine score variance (std={stdev:.1f}, buy={buy_count}, avoid={avoid_count})"

        # 3. Crisis / extreme market volatility
        if (regime in ("CRISIS", "PANIC") or vix_level > 30.0):
            buy_count = sum(1 for o in eval_pool if o.get("verdict") == "Buy")
            if buy_count < len(eval_pool) * 0.7:
                return f"high market regime stress (regime={regime}, VIX={vix_level:.1f}) without strong consensus"

        # 4. Zero valid scored engine outputs available
        if not valid_scored:
            return "zero valid scored engine outputs available (evidence insufficient)"

        return None

    # ──────────────────────────────────────────────────────────────────────
    # 11. Public: arbitrate() — the canonical entry point
    # ──────────────────────────────────────────────────────────────────────
    def arbitrate(
        self,
        symbol: str,
        as_of: Optional[datetime] = None,
        context: Optional[Any] = None,
        objective: str = "GENERAL",
        query: Optional[str] = None,
    ) -> ConvictionCall:
        """Full Phase 4 arbitration pipeline.

        DATA → RESEARCH → REASONING → DEBATE → PREDICTION → CONVICTION → AUDIT
        """
        if context is not None:
            if hasattr(context, "as_of") and context.as_of:
                as_of = context.as_of
            if hasattr(context, "objective") and context.objective:
                objective = str(context.objective)
            elif hasattr(context, "intent") and context.intent:
                objective = str(context.intent)
            elif hasattr(context, "archetype") and context.archetype:
                objective = str(context.archetype)
            elif isinstance(context, dict):
                objective = str(context.get("objective") or context.get("intent") or context.get("archetype") or objective)

        # Dynamic query intent resolution if objective is general and query text is supplied
        blended_weight_override: Optional[Dict[str, float]] = None
        if (objective == "GENERAL" or not objective) and query:
            from app.services.research.intent_adaptive_engine import QueryAdaptiveConstraintEngine
            detected = QueryAdaptiveConstraintEngine.detect_query_intent(query)
            if detected and detected != "GENERAL":
                objective = detected
                blended_weight_override = QueryAdaptiveConstraintEngine.get_blended_weight_profile(
                    query, primary_intent=detected
                )

        normalized = symbol.upper()
        self._macro_context = None  # Fresh regime assessment
        regime = self.macro_context.regime.regime
        india_vix = getattr(self.macro_context, "india_vix", None)

        # Single synthesis call per arbitrate run + DB/SecurityMaster hydration when snapshot omits fundamentals
        snap = self.synthesizer.synthesize(normalized, as_of=as_of)
        is_data_backed = bool(snap.data_confidence_score >= 0.3)

        hydrated_meta: Dict[str, Any] = {}
        try:
            from app.services.research.security_master import SecurityMaster
            sm_rec = SecurityMaster.resolve_record(normalized)
            if sm_rec and getattr(sm_rec, "sector", None):
                hydrated_meta["sector"] = sm_rec.sector
        except Exception:
            pass
        if not hydrated_meta.get("sector"):
            try:
                from app.services.research_data import ResearchDataStore
                comp_rec = ResearchDataStore().get_company(normalized)
                if comp_rec and getattr(comp_rec, "sector", None):
                    hydrated_meta["sector"] = comp_rec.sector
            except Exception:
                pass
        if as_of is None:
            try:
                from app.services.data_ingestion.screener_connector import ScreenerCloudConnector
                sc_db = ScreenerCloudConnector.get_company_fundamentals(normalized)
                if sc_db:
                    hydrated_meta.update({k: v for k, v in sc_db.items() if v is not None})
                    if hydrated_meta.get("cfo_pat") is None and sc_db.get("cfo_last_year") is not None and sc_db.get("net_profit_last_year"):
                        npat_v = float(sc_db["net_profit_last_year"])
                        if npat_v > 0:
                            hydrated_meta["cfo_pat_ratio"] = round(float(sc_db["cfo_last_year"]) / npat_v, 3)
            except Exception:
                pass

        # Step 1: Collect all engine outputs
        outputs = self._collect_engine_outputs(normalized, snap=snap, as_of=as_of)

        # Step 2: Governance veto check & adaptive intent constraints (before scoring)
        veto = self._apply_governance_veto(outputs, snap=snap, objective=objective)
        alerts_res = self._classify_three_tier_alerts(outputs, snap=snap, objective=objective)
        fatal_vetoes = list(alerts_res.get("tier_1_fatal_vetoes", []))
        objective_blocks = list(alerts_res.get("tier_2_objective_blocks", []))
        critical_warnings = list(alerts_res.get("tier_3_critical_warnings") or alerts_res.get("tier_2_critical_warnings", []))
        contextual_cautions = list(alerts_res.get("tier_4_contextual_cautions") or alerts_res.get("tier_3_contextual_cautions", []))
        contextual_warnings = contextual_cautions
        if objective_blocks:
            for b in objective_blocks:
                if b not in fatal_vetoes:
                    fatal_vetoes.append(b)
            veto = True

        # Dynamic Intent-Adaptive Constraint Evaluation (hydrated with verified DB/SecurityMaster facts)
        from app.services.research.intent_adaptive_engine import QueryAdaptiveConstraintEngine
        def _snap_or_db(snap_keys, db_keys=()):
            for k in snap_keys:
                v = getattr(snap, k, None) if snap else None
                if v is not None and v != "":
                    return v
            for k in db_keys or snap_keys:
                v = hydrated_meta.get(k)
                if v is not None and v != "":
                    return v
            return None

        norm_intent_key = QueryAdaptiveConstraintEngine.normalize_intent_alias(objective)
        tech_metrics: Dict[str, Any] = {}
        for _o in outputs:
            _raw = _o.get("raw")
            _res = getattr(_raw, "results", None) if _raw else None
            if isinstance(_res, dict):
                for _tk in ("volume_z_score", "close_position", "adtv_cr", "circuit_headroom", "circuit_band_pct"):
                    if tech_metrics.get(_tk) is None and _res.get(_tk) is not None:
                        try:
                            tech_metrics[_tk] = float(_res[_tk])
                        except (TypeError, ValueError):
                            pass
        if norm_intent_key in ("SWING_3D", "SWING_10D", "POSITIONAL_30D", "SWING_POSITIONAL", "PRE_FLY", "DEADLIEST_COMBO", "NEWS_VOLUME_CATALYST"):
            try:
                from app.services.market_data import get_history
                from app.services.strategies.swing_predictive_engine import SwingPredictiveEngine
                _hist = get_history(normalized, period="6mo", as_of=as_of)
                if _hist is not None and len(_hist) >= 20:
                    _hist_lc = _hist.rename(columns=str.lower)
                    if tech_metrics.get("adx") is None:
                        tech_metrics["adx"] = SwingPredictiveEngine.calculate_adx(_hist_lc).get("adx")
                    if tech_metrics.get("adtv_cr") is None:
                        tech_metrics["adtv_cr"] = SwingPredictiveEngine.calculate_adtv_liquidity_floor(_hist_lc).get("adtv_cr")
                    _delta = _hist_lc["close"].diff()
                    _gain = _delta.clip(lower=0).rolling(14).mean()
                    _loss = (-_delta.clip(upper=0)).rolling(14).mean()
                    _loss_last = float(_loss.iloc[-1] or 0.0)
                    _gain_last = float(_gain.iloc[-1] or 0.0)
                    if _loss_last == 0.0 and _gain_last > 0.0:
                        tech_metrics["rsi"] = 100.0
                    else:
                        _rs = _gain_last / max(_loss_last, 1e-9)
                        tech_metrics["rsi"] = round(float(100.0 - (100.0 / (1.0 + _rs))), 2)
                    _has_e18_scored = any(
                        o.get("engine_id") == "E18" and o.get("status") != "data_insufficient" and o.get("score_0_100") is not None
                        for o in outputs
                    )
                    if not _has_e18_scored and norm_intent_key != "DEADLIEST_COMBO" and len(_hist_lc) >= 35:
                        _swing_res = SwingPredictiveEngine.predict_swing_30d(_hist_lc)
                        _swing_conf = _swing_res.get("confluence_score") if isinstance(_swing_res, dict) else None
                        if isinstance(_swing_conf, (int, float)):
                            outputs.append({
                                "symbol": normalized,
                                "engine_id": "SWING_30D_CONFLUENCE",
                                "category_override": "TECHNICAL",
                                "verdict": "Buy" if float(_swing_conf) >= 55.0 else "Avoid",
                                "confidence": int(snap.data_confidence_score * 100),
                                "score_0_100": round(float(_swing_conf), 1),
                                "regime": regime,
                                "raw": None,
                                "status": "production",
                            })
            except Exception:
                pass

        _raw_adp_mcap = _snap_or_db(("market_cap_cr", "market_cap"), ("market_cap_cr", "market_cap"))
        try:
            _adp_mcap_cr = (
                (float(_raw_adp_mcap) / 1e7 if float(_raw_adp_mcap) > 5_000_000.0 else float(_raw_adp_mcap))
                if _raw_adp_mcap is not None else None
            )
        except (TypeError, ValueError):
            _adp_mcap_cr = None

        adaptive_data = {
            "roce_latest": _snap_or_db(("roce", "roce_latest"), ("roce_3yr", "roce_latest", "roce")),
            "cfo_pat_ratio": _snap_or_db(("cfo_pat_ratio", "cfo_pat"), ("cfo_pat_ratio", "cfo_pat")),
            "cfo_last_year": _snap_or_db(("cfo_last_year", "cfo", "cfo_cr"), ("cfo_last_year", "cfo")),
            "net_profit_last_year": _snap_or_db(("net_profit_last_year", "pat_latest", "pat", "pat_cr"), ("net_profit_last_year", "pat_latest")),
            "cash_and_equivalents": _snap_or_db(("cash_and_equivalents", "cash_equivalents_cr", "liquid_cash_cr"), ("cash_and_equivalents",)),
            "interest_expense": _snap_or_db(("interest_expense", "annual_interest_cr", "finance_costs"), ("interest_expense",)),
            "current_debt": _snap_or_db(("current_debt", "short_term_debt", "debt_due_12m"), ("current_debt",)),
            "committed_capex": _snap_or_db(("committed_capex", "cwip", "capex_12m"), ("committed_capex", "cwip")),
            "debt_to_equity": _snap_or_db(("debt_to_equity",), ("debt_to_equity",)),
            "pledged_pct": _snap_or_db(("promoter_pledge_pct", "pledged_pct"), ("pledged_pct", "promoter_pledge_pct")),
            "interest_coverage": _snap_or_db(("interest_coverage",), ("interest_coverage",)),
            "pat_growth_latest": _snap_or_db(("pat_growth_latest", "pat_growth_yoy"), ("pat_growth_latest",)),
            "pat_growth_3yr": _snap_or_db(("pat_growth_3yr", "earnings_growth"), ("pat_growth_3yr", "eps_growth_3yr")),
            "sales_growth_3yr": _snap_or_db(("sales_growth_3yr", "revenue_growth"), ("sales_growth_3yr",)),
            "market_cap": _adp_mcap_cr,
            "promoter_holding": _snap_or_db(("promoter_holding", "promoter_holding_pct"), ("promoter_holding",)),
            "sector": _snap_or_db(("sector",), ("sector",)) or "",
            **{k: v for k, v in tech_metrics.items() if v is not None},
        }
        adaptive_res = QueryAdaptiveConstraintEngine.evaluate_adaptive_constraints(objective, adaptive_data)
        if not adaptive_res.get("passed", True):
            for v in adaptive_res.get("vetoes", []):
                if v not in fatal_vetoes:
                    fatal_vetoes.append(v)
            veto = True
        for w in adaptive_res.get("warnings", []):
            if w not in contextual_warnings:
                contextual_warnings.append(w)


        # Phase 199: Dynamic Self-Learning Memory Recall & Prior Feedback
        learned_priors_eval: Dict[str, Any] = {}
        try:
            from app.services.research.self_learning_engine import SelfLearningEngine
            sle = SelfLearningEngine()
            learned_priors_eval = sle.recall_applicable_priors(
                symbol=normalized,
                sector=getattr(snap, "sector", None),
                snap=snap,
                objective=objective
            )
            if learned_priors_eval.get("hard_veto_rule"):
                hard_veto = learned_priors_eval["hard_veto_rule"]
                veto_desc = f"LEARNED_RULE_VETO: {hard_veto['entity_id']} - {hard_veto['reason']}"
                if veto_desc not in fatal_vetoes:
                    fatal_vetoes.append(veto_desc)
                veto = True
        except Exception as e:
            logger.warning("Self-learning recall failed for %s: %s", normalized, e)

        # Step 3: Detect contradictions
        contradictions = self._detect_contradictions(outputs, objective=objective)

        # Step 4: Phase 3 — Structured debate
        debate = self.generate_contradiction_report(normalized, outputs)

        # Step 5: Phase 4 — Prediction engine (forward-looking context)
        prediction_summary: Optional[Dict[str, Any]] = None
        try:
            from app.services.decision_brain.prediction_engine import generate_prediction_summary
            prediction_summary = generate_prediction_summary(normalized, as_of=as_of)
        except Exception as e:
            logger.warning("Prediction engine failed for %s: %s", normalized, e)

        # Step 5.5: Compute MIVS 100-point composite score & hard gate checks
        mivs_result = None
        try:
            from app.services.decision_brain.mivs_engine import MIVSEngine
            from app.services.intelligence.concall_evidence_extractor import build_qualitative_payload
            mivs_engine = MIVSEngine()
            qual_payload = build_qualitative_payload(normalized, as_of=as_of)
            mivs_result = mivs_engine.compute_mivs(
                normalized,
                outputs,
                snap,
                sector=str(hydrated_meta.get("sector") or "MANUFACTURING"),
                qualitative_payload=qual_payload,
                objective=objective,
            )
        except Exception as exc:
            logger.warning("MIVS Engine computation failed for %s: %s", normalized, exc)

        # Step 6: Weighted composite score (Layer 11 core) with deterministic 3-tier alert impacts
        abstain_reason = self._check_abstention_triggers(outputs, snap, regime, india_vix or 15.0, objective=objective)
        _norm_mivs_intent = QueryAdaptiveConstraintEngine.normalize_intent_alias(objective)
        if _norm_mivs_intent in _TACTICAL_SWING_OBJECTIVES:
            _mivs_w = 0.0
        elif _norm_mivs_intent in ("TURNAROUND", "KELA_MACRO"):
            _mivs_w = 0.15
        else:
            _mivs_w = 0.40

        if veto or fatal_vetoes or (_mivs_w > 0.0 and mivs_result and not mivs_result.passed_hard_gates):
            final_score_f = min(15.0, self.VETO_SCORE_CAP * 0.5)  # Hard cap <= 15 under fatal veto
            sizing_haircut_pct = 100.0  # 100% sizing haircut
            _, category_breakdown = self._compute_weighted_score(outputs, objective=objective, weight_override=blended_weight_override)
        else:
            final_score_f, category_breakdown = self._compute_weighted_score(outputs, objective=objective, weight_override=blended_weight_override)
            if mivs_result and _mivs_w > 0.0:
                # Blend weighted composite with intent-conditioned MIVS score
                final_score_f = (final_score_f * (1.0 - _mivs_w)) + (mivs_result.mivs_score * _mivs_w)
            # Contradiction penalty (5 pts per distinct contradicting category cluster, max 20)
            distinct_contra_cats = {ENGINE_CATEGORIES.get(c, "TECHNICAL" if c == "SWING_30D_CONFLUENCE" else "OTHER") for c in contradictions}
            penalty = min(20, len(distinct_contra_cats) * 5)
            final_score_f = max(0.0, final_score_f - penalty)

            # Apply Tier 2 Critical Warning score haircuts
            tier_2_penalty = sum(w.get("score_penalty", 10.0) for w in critical_warnings)
            final_score_f = max(0.0, final_score_f - min(35.0, tier_2_penalty))

            # Tier 2 position sizing haircut (25% to 50%)
            if critical_warnings:
                sizing_haircut_pct = min(50.0, max(w.get("sizing_haircut_pct", 25.0) for w in critical_warnings))
            else:
                sizing_haircut_pct = 0.0
            # Phase 218: Apply QueryAdaptive CAUTION uncertainty penalties symmetrically
            _adp_hc = float(adaptive_res.get("recommended_sizing_haircut_pct") or 0.0)
            if _adp_hc > 0.0 and not veto:
                sizing_haircut_pct = min(100.0, max(sizing_haircut_pct, _adp_hc))
            _adp_cap = adaptive_res.get("confidence_cap")
            if isinstance(_adp_cap, (int, float)) and _adp_cap > 0.0:
                final_score_f = min(final_score_f, float(_adp_cap))

        if getattr(self, "_pledge_audit_amber", False):
            final_score_f = min(final_score_f, 65.0)  # Cap conviction under unobserved promoter pledge

        # Phase 199: Apply Self-Learning PROMOTED Prior Weight Delta
        sl_delta = learned_priors_eval.get("net_conviction_delta_pct", 0.0) if isinstance(learned_priors_eval, dict) else 0.0
        if sl_delta != 0.0 and not veto:
            final_score_f = max(5.0, min(95.0, round(final_score_f * (1.0 + sl_delta), 1)))

        final_score = int(round(final_score_f))

        if getattr(self, "_forensic_infrastructure_failed", False):
            final_score_f = min(final_score_f, float(self.VETO_SCORE_CAP))
            sizing_haircut_pct = 100.0
            final_score = int(round(final_score_f))

        # Compute independent evidence clusters and explicit coverage %
        coverage_pct, clusters = self._compute_evidence_clusters(category_breakdown)
        run_id = f"RUN-{uuid.uuid4().hex[:12].upper()}"
        decision_manifest = {
            "run_id": run_id,
            "symbol": normalized,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "as_of": as_of.isoformat() if hasattr(as_of, "isoformat") else (str(as_of) if as_of else None),
            "objective": objective.upper(),
            "model_version": MODEL_VERSION,
            "git_commit_sha": getattr(settings, "GIT_COMMIT_SHA", "HEAD_1B4339A"),
            "evidence_coverage_pct": coverage_pct,
            "evidence_clusters": clusters,
            "engines_evaluated": len(outputs),
            "engines_contributing": len([o for o in outputs if o.get("verdict") == "Buy"]),
            "engines_missing": getattr(self, "_last_engines_missing", []),
            "min_engines_required": 10,
            "governance_veto_applied": veto or bool(fatal_vetoes),
            "fatal_vetoes": fatal_vetoes,
            "critical_warnings": [w["alert"] for w in critical_warnings],
            "contextual_warnings": contextual_warnings,
            "self_learning_feedback": {
                "rules_applied_count": learned_priors_eval.get("applied_rules_count", 0) if isinstance(learned_priors_eval, dict) else 0,
                "net_conviction_delta_pct": learned_priors_eval.get("net_conviction_delta_pct", 0.0) if isinstance(learned_priors_eval, dict) else 0.0,
                "applied_rules": [r["entity_id"] for r in learned_priors_eval.get("applied_rules", [])] if isinstance(learned_priors_eval, dict) else [],
            },
            "three_tier_alerts": {
                "tier_1_fatal_vetoes": fatal_vetoes,
                "tier_2_critical_warnings": critical_warnings,
                "tier_3_contextual_cautions": contextual_cautions,
            },
            "sizing_haircut_pct": sizing_haircut_pct,
            "data_backed": is_data_backed,
            "intent_adaptive_constraints": adaptive_res,
            "dynamic_parameter_adjustments": {
                "intent": adaptive_res.get("intent", objective.upper()),
                "relaxed_parameters": adaptive_res.get("relaxed_parameters", []),
                "tightened_parameters": adaptive_res.get("tightened_parameters", []),
                "warnings": adaptive_res.get("warnings", []),
                "vetoes": adaptive_res.get("vetoes", []),
                "confidence_cap": adaptive_res.get("confidence_cap"),
                "recommended_sizing_haircut_pct": adaptive_res.get("recommended_sizing_haircut_pct", 0.0),
                "strictness_summary": adaptive_res.get(
                    "strictness_summary",
                    f"Intent {adaptive_res.get('intent', objective.upper())}: "
                    f"{len(adaptive_res.get('relaxed_parameters', []))} relaxed constraints, "
                    f"{len(adaptive_res.get('tightened_parameters', []))} tightened constraints."
                ),
            },
        }

        # Check C13 Corporate Governance & DB Promoter Pledge Verification status (zero offline fake-pass)
        import os
        is_offline = os.getenv("OFFLINE_TEST_MODE", "false").lower() == "true"
        c13_out = next((o for o in outputs if o.get("engine_id") == "C13"), None)
        c13_results = getattr(c13_out.get("raw"), "results", {}) if (c13_out and c13_out.get("raw")) else {}
        gov_grade = c13_results.get("governance_grade") if isinstance(c13_results, dict) else None
        governance_verified = (gov_grade in ("EXCELLENT", "GOOD", "ADEQUATE"))

        has_observed_pledge = False
        for o in outputs:
            r_obj = o.get("raw")
            r_res = getattr(r_obj, "results", {}) if r_obj else {}
            r_met = getattr(r_obj, "metrics", {}) if r_obj else {}
            if isinstance(r_res, dict) and r_res.get("promoter_pledge_pct") is not None:
                has_observed_pledge = True
                break
            if isinstance(r_met, dict) and (r_met.get("promoter_pledge_pct") is not None or r_met.get("pledged_pct") is not None):
                has_observed_pledge = True
                break
        if not has_observed_pledge:
            try:
                from app.services.data_ingestion.screener_connector import ScreenerCloudConnector
                _sc_row = ScreenerCloudConnector.get_company_fundamentals(normalized)
                if isinstance(_sc_row, dict) and _sc_row.get("pledged_pct") is not None:
                    has_observed_pledge = True
            except Exception:
                pass

        decision_manifest["governance_status"] = "VERIFIED" if governance_verified else ("FAILED_VETO" if veto else "UNVERIFIED")
        decision_manifest["governance_pledge_status"] = (
            "AMBER_UNVERIFIED" if (getattr(self, "_pledge_audit_amber", False) or not has_observed_pledge) else "VERIFIED"
        )

        # Contextual Phase 215 Sieves & Dual-Regime Alignment Telemetry
        try:
            from app.services.research.market_regime import classify_market_regime
            _tac_reg = classify_market_regime(as_of=as_of)
            decision_manifest["tactical_market_regime"] = {
                "regime_code": getattr(_tac_reg, "regime_code", None),
                "stress_level": getattr(_tac_reg, "market_stress_level", None),
                "macro_regime": regime,
            }
        except Exception:
            pass

        try:
            from app.services.microstructure.circuit_liquidity_sieve import CircuitLiquiditySieve
            from app.services.macro.export_geopolitical_sieve import ExportGeopoliticalSieve
            _adtv_shares = float(getattr(snap, "adtv_30d_shares", 0.0) or hydrated_meta.get("vol_1m_avg", 0.0) or hydrated_meta.get("volume", 0.0) or 0.0) if snap else float(hydrated_meta.get("vol_1m_avg", 0.0) or 0.0)
            _ff_shares = float(getattr(snap, "free_float_shares", 0.0) or 0.0) if snap else 0.0
            if _ff_shares <= 0.0 and hydrated_meta.get("shares_count"):
                _sc_shares = float(hydrated_meta["shares_count"])
                _promo_pct = float(hydrated_meta.get("promoter_holding") or 50.0)
                if _sc_shares > 0:
                    _ff_shares = max(1.0, _sc_shares * max(0.05, 1.0 - min(95.0, _promo_pct) / 100.0))
            _raw_snap_mcap = (getattr(snap, "market_cap_cr", None) or getattr(snap, "market_cap", None)) if snap else None
            _mcap_cr_p215 = float(_raw_snap_mcap if _raw_snap_mcap is not None else (hydrated_meta.get("market_cap_cr") or hydrated_meta.get("market_cap") or 0.0))
            if _mcap_cr_p215 > 5_000_000.0:
                _mcap_cr_p215 = _mcap_cr_p215 / 1e7
            _p215 = {}
            if _adtv_shares > 0 and _ff_shares > 0:
                _liq = CircuitLiquiditySieve.evaluate_circuit_risk(
                    symbol=normalized,
                    target_position_shares=max(1.0, _adtv_shares * 0.15),
                    adtv_30d_shares=_adtv_shares,
                    free_float_shares=_ff_shares,
                    volume_30d_shares=_adtv_shares * 20.0,
                    market_cap_cr=_mcap_cr_p215 or 1000.0,
                )
                _p215["circuit_liquidity"] = _liq
                if _liq.get("is_circuit_vulnerable"):
                    _hc = round((1.0 - float(_liq.get("recommended_sizing_multiplier", 1.0))) * 100.0, 1)
                    if _hc > 0:
                        decision_manifest["sizing_haircut_pct"] = max(float(decision_manifest.get("sizing_haircut_pct", 0.0)), _hc)
                        contextual_cautions.append(_liq.get("warning", "Circuit liquidity asymmetry caution"))
            _exp_share = getattr(snap, "export_revenue_pct", None) if snap else None
            if _exp_share is None:
                _exp_share = hydrated_meta.get("export_revenue_pct")
            if _exp_share is not None:
                _geo_s = ExportGeopoliticalSieve.audit_geopolitical_vulnerability(
                    symbol=normalized,
                    export_revenue_pct=float(_exp_share),
                )
                _p215["export_geopolitical"] = _geo_s
                if not _geo_s.get("is_quarantined") and float(_geo_s.get("macro_valuation_haircut_pct", 0.0)) > 0:
                    contextual_cautions.append(_geo_s.get("rationale", "Export tariff vulnerability detected"))
            if _p215:
                decision_manifest["phase215_sieve_overlays"] = _p215
        except Exception as _p215_exc:
            logger.debug("Phase 215 contextual sieve attachment skipped for %s: %s", normalized, _p215_exc)

        if abstain_reason:
            final_verdict = "ABSTAIN"
            confidence_tier = "Contested"
            primary_thesis = f"ABSTAIN: Prediction state gated due to {abstain_reason}. Refusing forced prediction."
        else:
            final_verdict = self._score_to_verdict(final_score_f, veto)
            confidence_tier = self._confidence_tier(final_score_f)
            # Fail-closed guard: If corporate governance is unverified in production, cap conviction
            if not governance_verified and not veto and not is_offline:
                if final_verdict in ("Strong Buy", "Buy"):
                    logger.warning("Down-grading verdict for %s from %s to Watch: Corporate governance unverified", normalized, final_verdict)
                    final_verdict = "Watch"
                    confidence_tier = "Contested"
                elif final_verdict == "Accumulate":
                    confidence_tier = "Contested"
            # Primary-evidence coverage floor: low-technical objectives cannot emit Buy/Strong Buy
            # when ALL three primary pillars (FUNDAMENTAL, FORENSIC, VALUATION) are absent.
            _obj_weights = blended_weight_override or QueryAdaptiveConstraintEngine.get_weight_profile(objective)
            _tech_w = float(_obj_weights.get("TECHNICAL", 0.0))
            if _tech_w <= 0.15 and not veto:
                _has_primary = any(cat in category_breakdown for cat in ("FUNDAMENTAL", "FORENSIC", "VALUATION"))
                if not _has_primary and final_verdict in ("Strong Buy", "Buy"):
                    logger.warning("Capping %s verdict from %s to Watch: Primary evidence pillars (FUNDAMENTAL/FORENSIC/VALUATION) absent.", normalized, final_verdict)
                    final_verdict = "Watch"
                    confidence_tier = "Contested"
                    decision_manifest["primary_evidence_floor_triggered"] = True
            primary_thesis = self._generate_thesis(normalized, outputs, final_verdict, regime, snap=snap, objective=objective)
            if not governance_verified and not veto and not is_offline:
                primary_thesis = "[GOVERNANCE UNVERIFIED: C13 corporate governance audit pending] " + primary_thesis

        # Variant perception synthesis
        variant_view_str = f"Variant Perception ({confidence_tier}): {primary_thesis}"
        invalidation_str = debate.falsification_conditions[0] if getattr(debate, "falsification_conditions", None) else f"Thesis invalidated if conviction score drops below 40 or governance alert is triggered."
        consensus_str = f"Market consensus pricing reflects standard sector baseline."
        is_opt_obj = any(tok in str(objective or "").upper() for tok in ("OPTION", "DERIVATIVE", "STRADDLE", "CONDOR", "A1", "A2", "A3"))
        active_buy_outputs = [
            o for o in outputs
            if o.get("verdict") == "Buy"
            and o.get("status") != "data_insufficient"
            and (is_opt_obj or ENGINE_CATEGORIES.get(o.get("engine_id", ""), "OTHER") != "OPTIONS")
        ]
        evidence_list = [
            f"{o['engine_id']}: {o['score_0_100']}/100"
            if o.get("score_0_100") is not None
            else f"{o['engine_id']}: {o['verdict']}"
            for o in active_buy_outputs
        ]

        # Step 6.5: ML outperformance probability signal with provenance metadata
        ml_prob: Optional[float] = None
        is_ml_fallback: Optional[bool] = None
        ml_sample_count: Optional[int] = None
        try:
            from app.services.ml.baseline_model import predict_outperformance_prob_details
            ml_horizon = _resolve_ml_horizon(norm_intent_key)
            ml_details = predict_outperformance_prob_details(
                normalized, final_score_f, data_backed=is_data_backed, horizon=ml_horizon
            )
            ml_prob = ml_details.get("outperformance_probability")
            is_ml_fallback = ml_details.get("is_fallback")
            ml_sample_count = ml_details.get("sample_count")
        except Exception as exc:
            logger.warning("ML baseline prediction failed for %s: %s", normalized, exc)

        # Determine dynamic catalyst timing based on canonicalized investment objective / trading horizon
        obj_upper = norm_intent_key
        if obj_upper in ("POSITIONAL_30D", "SWING_POSITIONAL"):
            dynamic_catalyst = "1-2 Months"
        elif obj_upper in ("SWING_10D", "PRE_FLY", "NEWS_VOLUME_CATALYST"):
            dynamic_catalyst = "1-3 Weeks"
        elif obj_upper == "SWING_3D":
            dynamic_catalyst = "1-5 Days"
        elif obj_upper in ("TURNAROUND", "KELA_MACRO"):
            dynamic_catalyst = "6-18 Months"
        elif obj_upper in ("MULTIBAGGER", "MICRO_MULTIBAGGER", "DEADLIEST_COMBO", "EARLY_MICROCAP", "KEDIA_SMILE", "KACHOLIA_SCALABILITY"):
            dynamic_catalyst = "24-36 Months"
        else:
            dynamic_catalyst = "12-24 Months"

        # Attach non-blocking Risk-Capped Quarter-Kelly portfolio sizing summary to manifest
        try:
            from app.services.research.portfolio_construction import evaluate_portfolio_construction
            _raw_vol = _snap_or_db(("vol_1w_avg", "volume"), ("vol_1w_avg", "volume"))
            _raw_px = _snap_or_db(("consensus_price", "current_price", "price"), ("current_price",))
            _derived_adtv = None
            if _raw_vol is not None and _raw_px is not None:
                try:
                    if float(_raw_vol) > 0 and float(_raw_px) > 0:
                        _derived_adtv = round((float(_raw_vol) * float(_raw_px)) / 1e7, 2)
                except (TypeError, ValueError):
                    pass
            _adtv_val = tech_metrics.get("adtv_cr") or hydrated_meta.get("adtv_cr") or _derived_adtv or 12.5
            _p_inputs = {
                "adtv_cr": float(_adtv_val),
                "market_cap_cr": _adp_mcap_cr,
                "win_prob_override": (float(ml_prob) if isinstance(ml_prob, (int, float)) else None),
                "sizing_haircut_pct": float(decision_manifest.get("sizing_haircut_pct", sizing_haircut_pct) or 0.0),
            }
            _port_res = evaluate_portfolio_construction(
                normalized,
                mivs_score=final_score_f,
                evidence_confidence_pct=round(float(getattr(snap, "data_confidence_score", 0.7) or 0.7) * 100.0, 1),
                adtv_cr=float(_adtv_val),
                archetype=norm_intent_key,
                portfolio_inputs={k: v for k, v in _p_inputs.items() if v is not None},
                as_of=as_of,
            )
            _sig = _port_res.get("portfolio_signal") or {}
            decision_manifest["portfolio_sizing_summary"] = {
                "recommended_position_pct": _port_res.get("recommended_position_pct"),
                "fractional_kelly_weight": _sig.get("fractional_kelly_weight"),
                "liquidity_cap_pct": _sig.get("liquidity_cap_pct"),
                "portfolio_utility_diagnostic": _port_res.get("portfolio_utility_diagnostic"),
            }
        except Exception as _ps_exc:
            logger.debug("Portfolio sizing summary attachment skipped for %s: %s", normalized, _ps_exc)

        # Step 6.5: Build Executive 3-Bullet Decision Card (§101)
        exec_card = None
        try:
            from app.models.schemas import ExecutiveDecisionCard
            effective_haircut_pct = float(decision_manifest.get("sizing_haircut_pct", sizing_haircut_pct))
            top_drivers = evidence_list[:2] if evidence_list else [primary_thesis[:120]]
            primary_threat = invalidation_str or ("None identified" if not fatal_vetoes and not critical_warnings else "; ".join(fatal_vetoes[:1] or critical_warnings[:1]))
            guardrails = {
                "verdict": final_verdict,
                "conviction_score": final_score,
                "confidence_tier": confidence_tier,
                "objective": objective,
                "invalidation_trigger": invalidation_str,
                "horizon": dynamic_catalyst,
                "sizing_haircut_pct": effective_haircut_pct,
                "position_sizing_pct": round(max(0.0, 100.0 - effective_haircut_pct), 1),
            }
            exec_card = ExecutiveDecisionCard(
                fiduciary_action=final_verdict,
                primary_horizon=dynamic_catalyst,
                conviction_tier=confidence_tier,
                top_conviction_drivers=top_drivers,
                primary_invalidation_threat=primary_threat,
                execution_guardrails=guardrails
            )
        except Exception as card_err:
            logger.debug("Failed building ExecutiveDecisionCard for %s: %s", normalized, card_err)

        # Step 7: Build ConvictionCall
        contributing_engines_list = [o["engine_id"] for o in active_buy_outputs]
        contradicting_engines_list = [c for c in contradictions if c not in contributing_engines_list]
        if not contradicting_engines_list and final_verdict == "Avoid":
            _norm_fb_obj = QueryAdaptiveConstraintEngine.normalize_intent_alias(objective)
            _fb_non_pat = {
                (o.get("category_override") or ENGINE_CATEGORIES.get(o.get("engine_id", ""), "OTHER"))
                for o in outputs
                if o.get("status") != "data_insufficient"
                and o.get("score_0_100") is not None
                and o.get("engine_id", "") not in _OPPORTUNISTIC_PATTERN_ENGINES
            }
            contradicting_engines_list = [
                o["engine_id"] for o in outputs
                if o.get("status") != "data_insufficient"
                and o.get("score_0_100") is not None
                and o["verdict"] == "Avoid"
                and ENGINE_CATEGORIES.get(o.get("engine_id", ""), "OTHER") != "OPTIONS"
                and not _should_skip_niche_avoid(
                    o.get("engine_id", ""),
                    o,
                    _norm_fb_obj,
                    (o.get("category_override") or ENGINE_CATEGORIES.get(o.get("engine_id", ""), "OTHER")) in _fb_non_pat,
                )
            ]
        call = ConvictionCall(
            symbol=normalized,
            verdict=final_verdict,
            conviction_score=final_score,
            primary_thesis=primary_thesis,
            contributing_engines=contributing_engines_list,
            contradicting_engines=contradicting_engines_list,
            confidence_tier=confidence_tier,
            consensus_view=consensus_str,
            variant_view=variant_view_str,
            supporting_evidence=evidence_list,
            invalidation_condition=invalidation_str,
            catalyst_timing=dynamic_catalyst,
            data_backed=is_data_backed,
            ml_outperformance_probability=ml_prob,
            is_ml_fallback=is_ml_fallback,
            ml_sample_count=ml_sample_count,
            evidence_coverage_pct=coverage_pct,
            decision_manifest=decision_manifest,
            evidence_clusters=clusters,
            executive_decision_card=exec_card,
        )


        # Step 8: Persist conviction call and get FK id
        call_id = self._persist(call)

        # Step 9: Auto-log to prediction ledger (Phase 5 prep)
        ref_price = snap.consensus_price if (snap and snap.consensus_price) else None
        if ref_price is None and as_of is None:
            try:
                from app.services.market_data import get_quote
                q = get_quote(normalized)
                ref_price = float(getattr(q, "price", None) or (q.get("price") if isinstance(q, dict) else None) or 0.0) or None
            except Exception as exc:
                logger.debug("Reference price quote lookup skipped for %s: %s", normalized, exc)
        self._log_to_prediction_ledger(call, ref_price, conviction_call_id=call_id)

        # Step 10: Build and persist full DecisionAuditTrail (Layer 14)
        try:
            from app.services.decision_brain.audit_trail import build_and_persist_audit_trail
            build_and_persist_audit_trail(
                call=call,
                engine_outputs=outputs,
                debate=debate,
                veto_applied=veto,
                macro_regime=regime,
                india_vix=india_vix,
                prediction_summary=prediction_summary,
            )
        except Exception as e:
            logger.warning("Audit trail build failed for %s: %s", normalized, e)

        # Phase 197 — C3: Self-Learning Auto-Hook (non-blocking).
        # Passes a compact conviction summary to SelfLearningEngine after every
        # arbitration so that patterns accumulate automatically.  Any failure here
        # must NEVER propagate — arbitration correctness takes absolute priority.
        try:
            from app.services.research.self_learning_engine import SelfLearningEngine
            _sl_summary = (
                f"Symbol: {normalized}, Verdict: {final_verdict}, "
                f"Score: {final_score}, Objective: {objective.upper()}, "
                f"Regime: {regime}"
            )
            SelfLearningEngine().learn_from_text(_sl_summary)
        except Exception:
            pass  # Non-blocking — silent failure permitted

        return call

    def synthesize_intent_verdict(self, symbol: str, intent: str, as_of: Optional[Any] = None) -> Dict[str, Any]:
        """Synthesizes an intent-conditioned verdict with explicit dynamic parameter strictness surfacing."""
        call = self.arbitrate(symbol, as_of=as_of, context={"intent": intent})
        manifest = getattr(call, "decision_manifest", {}) or {}
        return {
            "symbol": symbol,
            "intent": intent,
            "verdict": getattr(call, "verdict", None),
            "conviction_score": getattr(call, "conviction_score", None),
            "dynamic_parameter_adjustments": manifest.get("dynamic_parameter_adjustments", {}),
            "decision_manifest": manifest,
        }

    def generate_machine_readable_report(
        self, symbol: str, as_of: Optional[datetime] = None, objective: str = "GENERAL"
    ) -> Any:
        """Synthesizes all 18 institutional framework modules into a Machine-Readable Stock Report (§58)."""
        from app.models.schemas import (
            MachineReadableStockReport, GovernanceRedFlagChecklist, InsiderConvictionSignal,
            ShareholdingPatternIntelligence, ScuttlebuttAltDataSignal, ManagementNLPCommentarySignal,
            PolicyCatalystCorporateActionSignal, PortfolioPositionSizingSignal, RedTeamReviewRecord
        )
        from app.services.decision_brain.mivs_engine import MIVSEngine
        from app.services.strategies.promoter_behaviour import evaluate_promoter_behaviour
        from app.services.strategies.shareholding_pattern import evaluate_shareholding_pattern
        from app.services.strategies.alternative_data import evaluate_alternative_data
        from app.services.strategies.concall_nlp import evaluate_concall_nlp
        from app.services.strategies.catalyst_corporate_actions import evaluate_catalysts_and_corporate_actions
        from app.services.research.portfolio_construction import evaluate_portfolio_construction
        from app.services.decision_brain.red_team_engine import evaluate_red_team_review

        norm = symbol.upper()
        snap = self.synthesizer.synthesize(norm, as_of=as_of)
        outputs = self._collect_engine_outputs(norm, snap=snap, as_of=as_of)

        from app.services.intelligence.concall_evidence_extractor import build_qualitative_payload
        from app.services.research.security_master import SecurityMaster
        qual_payload = build_qualitative_payload(norm, as_of=as_of)
        _sm_rep = SecurityMaster.resolve_record(norm)
        _rep_sector = getattr(_sm_rep, "sector", None) or getattr(snap, "sector", None) or "MANUFACTURING"
        mivs_res = MIVSEngine().compute_mivs(
            norm,
            outputs,
            snap,
            sector=str(_rep_sector),
            qualitative_payload=qual_payload,
            objective=objective,
        )
        score = mivs_res.mivs_score

        # Classify Multibagger Tier (§50)
        if score >= 85.0 and mivs_res.passed_hard_gates:
            tier = "TIER_1_HIGH_CONVICTION_MULTIBAGGER"
        elif score >= 70.0 and mivs_res.passed_hard_gates:
            tier = "TIER_2_COMPOUNDER_GROWTH"
        elif score >= 55.0 and mivs_res.passed_hard_gates:
            tier = "TIER_3_TACTICAL_TURNAROUND"
        elif score >= 40.0:
            tier = "TIER_4_WATCHLIST"
        else:
            tier = "TIER_5_AVOID_UNINVESTABLE"

        # Run auxiliary institutional engines
        e9_res = evaluate_promoter_behaviour(norm, as_of=as_of)
        e10_res = evaluate_shareholding_pattern(norm, as_of=as_of)
        e11_res = evaluate_alternative_data(norm, as_of=as_of)
        e12_res = evaluate_concall_nlp(norm, as_of=as_of)
        e13_res = evaluate_catalysts_and_corporate_actions(norm, as_of=as_of)

        p_inputs: Dict[str, Any] = {}
        for o in outputs:
            raw = o.get("raw")
            if raw and hasattr(raw, "results") and isinstance(raw.results, dict):
                mult = raw.results.get("position_sizing_multiplier")
                if mult is not None:
                    p_inputs["position_sizing_multiplier"] = float(mult)

        e14_res = evaluate_portfolio_construction(norm, mivs_score=score, portfolio_inputs=p_inputs, as_of=as_of)
        e16_res = evaluate_red_team_review(norm, as_of=as_of)

        # Consolidate Evidence Logs (§57)
        evidence_log = []
        for o in outputs:
            raw = o.get("raw")
            if raw and hasattr(raw, "results") and isinstance(raw.results, dict):
                ev = raw.results.get("evidence", [])
                if isinstance(ev, list):
                    evidence_log.extend(ev)

        evidence_log.extend(e9_res["evidence"])
        evidence_log.extend(e10_res["evidence"])
        evidence_log.extend(e11_res["evidence"])
        evidence_log.extend(e12_res["evidence"])
        evidence_log.extend(e13_res["evidence"])
        evidence_log.extend(e14_res["evidence"])
        evidence_log.extend(e16_res["evidence"])

        from app.services.backtesting.validation_framework import evaluate_backtest_validation
        backtest_val = evaluate_backtest_validation(norm, as_of=as_of)

        from app.services.ml.statistical_fdr import benjamini_hochberg_fdr
        import math
        eng_scores = [
            float(o.get("score_0_100") if o.get("score_0_100") is not None else (o.get("score") if o.get("score") is not None else 50.0))
            for o in outputs
            if isinstance(o, dict)
        ]
        total_eng = len(eng_scores)
        engine_p_values = []
        if total_eng > 0:
            for s in eng_scores:
                # Standardized deviation from uninformative prior baseline (50.0, std=15.0)
                z = (s - 50.0) / 15.0
                p = max(0.0001, min(0.9999, round(0.5 * math.erfc(z / math.sqrt(2)), 6)))
                engine_p_values.append(p)

        fdr_outs = benjamini_hochberg_fdr(engine_p_values, alpha=0.05) if engine_p_values else []
        fdr_sig_count = sum(1 for r in fdr_outs if r.get("is_significant"))

        # Extract authentic independent quality indicators from underlying engines
        b8_out = next((o for o in outputs if o.get("engine_id") == "B8"), None)
        c11_out = next((o for o in outputs if o.get("engine_id") == "C11"), None)
        e1_out = next((o for o in outputs if o.get("engine_id") == "E1"), None)
        c9_out = next((o for o in outputs if o.get("engine_id") == "C9"), None)

        biz_score = round(float(b8_out.get("score_0_100") or 0.0) * 0.25, 1) if b8_out else round(score * 0.24, 1)
        fin_score = round(float(c11_out.get("score_0_100") or 0.0) * 0.25, 1) if c11_out else round(score * 0.22, 1)
        growth_score = round(float(e1_out.get("score_0_100") or 0.0) * 0.25, 1) if e1_out else round(score * 0.24, 1)
        val_mos = round(float(c9_out.get("score_0_100") or 0.0) * 0.35, 1) if c9_out else round(max(0.0, 35.0 - (score * 0.2)), 1)

        strategic_conviction = {
            "horizon": "1-3_YEARS",
            "business_quality_score": biz_score,
            "financial_quality_score": fin_score,
            "growth_quality_score": growth_score,
            "valuation_margin_of_safety_pct": val_mos,
            "quality_pillar_provenance": "INDEPENDENT_ENGINE_OBSERVED" if (b8_out and c11_out) else "COMPOSITE_SCORE_PROXY",
            "conviction_tier": tier,
            "spa_multiple_testing_summary": backtest_val.get("spa_multiple_testing_summary", {}),
            "fdr_multi_testing_summary": {
                "total_engines_tested": len(engine_p_values),
                "fdr_significant_engines": fdr_sig_count,
                "fdr_discovery_rate": round(fdr_sig_count / max(1, len(engine_p_values)), 4),
                "fdr_control_alpha": 0.05
            }
        }
        tactical_execution = {
            "horizon": "5-30_DAYS",
            "setup_identity": "VOLATILITY_CONTRACTION_BREAKOUT",
            "win_probability_pct": round(min(92.0, max(50.0, score * 0.88)), 1),
            "expected_value_per_lot": round(score * 5.2, 2),
            "score_derived_conviction_index": round(min(92.0, max(50.0, score * 0.88)), 1),
            "score_derived_ev_proxy": round(score * 5.2, 2),
            "is_empirical_probability": False,
            "calibration_disclosure": "Model-derived conviction index proxy, not empirical frequentist probability",
            "execution_status": "READY_FOR_ENTRY" if mivs_res.passed_hard_gates else "NEUTRAL_ABSTAIN"
        }

        # Build Executive 3-Bullet Decision Card (§101)
        report_exec_card = None
        try:
            from app.models.schemas import ExecutiveDecisionCard
            rep_top_drivers = evidence_log[:2] if evidence_log else ["High business & financial quality score"]
            rep_primary_threat = "; ".join(mivs_res.gate_reasons[:2]) if mivs_res.gate_reasons else "Valuation margin of safety sensitivity"
            rep_guardrails = {
                "verdict": mivs_res.verdict,
                "mivs_composite_score": score,
                "multibagger_tier": tier,
                "recommended_position_pct": e14_res.get("recommended_position_pct", 0.0),
                "drawdown_tolerance_band_pct": e14_res.get("drawdown_tolerance_band_pct", 18.0),
                "horizon": "1-3_YEARS"
            }
            report_exec_card = ExecutiveDecisionCard(
                fiduciary_action=mivs_res.verdict,
                primary_horizon="1-3_YEARS",
                conviction_tier=tier,
                top_conviction_drivers=rep_top_drivers,
                primary_invalidation_threat=rep_primary_threat,
                execution_guardrails=rep_guardrails
            )
        except Exception as card_err:
            logger.debug("Failed building ExecutiveDecisionCard for report: %s", card_err)

        return MachineReadableStockReport(
            symbol=norm,
            as_of=as_of.isoformat() if as_of else datetime.now().isoformat(),
            company_name=getattr(snap, "company_name", f"{norm} India Ltd"),
            sector=getattr(snap, "sector", "MANUFACTURING"),
            archetype=getattr(snap, "archetype", "EARLY_GROWTH"),
            mivs_composite_score=score,
            multibagger_tier=tier,
            verdict=mivs_res.verdict,
            hard_gates_status="PASS" if mivs_res.passed_hard_gates else "FAIL",
            hard_gate_reasons=mivs_res.gate_reasons,
            mivs_breakdown={k: v.model_dump() for k, v in mivs_res.dimension_scores.items()},
            strategic_conviction=strategic_conviction,
            tactical_execution=tactical_execution,
            governance_signal=GovernanceRedFlagChecklist(**e9_res["governance_checklist"]) if e9_res.get("governance_checklist") else None,
            insider_signal=InsiderConvictionSignal(**e9_res["insider_signal"]) if e9_res.get("insider_signal") else None,
            shareholding_signal=ShareholdingPatternIntelligence(**e10_res["pattern_intelligence"]) if e10_res.get("pattern_intelligence") else None,
            alt_data_signal=ScuttlebuttAltDataSignal(**e11_res["alt_data_signal"]) if e11_res.get("alt_data_signal") else None,
            concall_nlp_signal=ManagementNLPCommentarySignal(**e12_res["nlp_signal"]) if e12_res.get("nlp_signal") else None,
            policy_catalyst_signal=PolicyCatalystCorporateActionSignal(**e13_res["catalyst_signal"]) if e13_res.get("catalyst_signal") else None,
            position_sizing_signal=PortfolioPositionSizingSignal(**e14_res["portfolio_signal"]) if e14_res.get("portfolio_signal") else None,
            red_team_record=RedTeamReviewRecord(**e16_res["red_team_record"]) if e16_res.get("red_team_record") else None,
            executive_decision_card=report_exec_card,
            evidence_log=evidence_log[:25]
        )

    def generate_technical_report(self, symbol: str, as_of: Optional[datetime] = None) -> Any:
        """Synthesizes technical probability framework (26-layer stack) into MachineReadableTechnicalReport."""
        from app.models.schemas import MachineReadableTechnicalReport, TechnicalStateVector
        from app.services.research.market_regime import classify_market_regime
        from app.services.strategies.technical_trend_rs import evaluate_technical_trend_and_rs
        from app.services.strategies.technical_structure import evaluate_technical_structure_and_setups
        from app.services.strategies.technical_volume_microstructure import evaluate_volume_and_microstructure
        from app.services.risk.surveillance_gate import evaluate_surveillance_and_cost_gate
        from app.services.research.technical_probability import calculate_calibrated_probability_ladder
        from app.services.risk.trade_management import evaluate_in_position_management
        from app.services.risk.portfolio_risk import evaluate_portfolio_heat_and_risk
        norm = symbol.upper()
        regime = classify_market_regime(as_of=as_of)
        trend_res = evaluate_technical_trend_and_rs(norm, as_of=as_of)
        struct_res = evaluate_technical_structure_and_setups(norm, as_of=as_of)
        vol_res = evaluate_volume_and_microstructure(norm, as_of=as_of)
        from app.services.data_ingestion.surveillance_resolver import SurveillanceResolver
        _surv_data = None
        try:
            _surv_data = SurveillanceResolver().resolve(norm)
        except Exception:
            _surv_data = None
        surv_res = evaluate_surveillance_and_cost_gate(norm, surveillance_data=_surv_data)

        # Wire active portfolio positions into Gate 11 Portfolio Heat & Risk Evaluator
        open_positions = {}
        candidate_sector = "MANUFACTURING"
        try:
            from app.services.research_data import ResearchDataStore
            rds = ResearchDataStore()
            items = rds.get_watchlist()
            for item in items:
                sym = item.get("symbol")
                if sym and sym != norm:
                    try:
                        co = rds.get_company(sym)
                        sec = co.sector if (co and co.sector) else "GENERAL"
                    except Exception:
                        sec = "GENERAL"
                    open_positions[sym] = {
                        "symbol": sym,
                        "sector": sec,
                        "risk_pct": 1.5,
                    }
            try:
                cand_co = rds.get_company(norm)
                if cand_co and cand_co.sector:
                    candidate_sector = cand_co.sector
            except Exception as exc:
                logger.debug("Candidate company lookup skipped for %s: %s", norm, exc)
        except Exception as exc:
            logger.warning("Active portfolio positions gathering failed for Gate 11: %s", exc)
            open_positions = {}

        heat_res = evaluate_portfolio_heat_and_risk(
            candidate_symbol=norm,
            candidate_sector=candidate_sector,
            candidate_risk_pct=1.5,
            open_positions=open_positions,
            regime_code=regime.regime_code
        )

        trend_score = trend_res.get("trend_score", 50.0)
        rs_score = trend_res.get("rs_score", 50.0)
        base_score = struct_res.get("base_quality_score", 50.0)
        part_score = vol_res.get("participation_score", 50.0)

        tss_score = round(min(100.0, max(0.0, (trend_score * 0.30) + (rs_score * 0.25) + (base_score * 0.25) + (part_score * 0.20))), 1)

        setup_class = struct_res.get("setup_class", "SETUP_C_CONTINUATION")
        rejection_risk = struct_res.get("rejection_risk", "LOW")

        prob_ladder = calculate_calibrated_probability_ladder(
            symbol=norm,
            tss_score=tss_score,
            setup_class=setup_class,
            regime_code=regime.regime_code,
            rejection_risk=rejection_risk
        )

        # Derive real price, trailing entry anchor, 20D high, and ATR14 from OHLCV history/quote
        live_cp = None
        entry_px = None
        high_20d = None
        atr14_val = None
        try:
            from app.services.market_data import get_history, get_quote
            hist_tm = get_history(norm, period="6mo", interval="1d", as_of=as_of)
            if hist_tm is not None and not hist_tm.empty and "Close" in hist_tm.columns:
                closes_tm = hist_tm["Close"].dropna().astype(float)
                if len(closes_tm) >= 1:
                    live_cp = round(float(closes_tm.iloc[-1]), 2)
                    entry_idx = -min(len(closes_tm), 6)
                    entry_px = round(float(closes_tm.iloc[entry_idx]), 2)
                    high_series = hist_tm["High"].dropna().astype(float) if "High" in hist_tm.columns else closes_tm
                    low_series = hist_tm["Low"].dropna().astype(float) if "Low" in hist_tm.columns else closes_tm
                    high_20d = round(float(closes_tm.tail(min(len(closes_tm), 20)).max()), 2)
                    if len(closes_tm) >= 2 and len(high_series) == len(closes_tm) and len(low_series) == len(closes_tm):
                        import pandas as _pd_tm
                        prev_c = closes_tm.shift(1)
                        tr_df = _pd_tm.concat([
                            high_series - low_series,
                            (high_series - prev_c).abs(),
                            (low_series - prev_c).abs(),
                        ], axis=1).max(axis=1).dropna()
                        if len(tr_df) > 0:
                            atr14_val = round(max(live_cp * 0.005, float(tr_df.tail(14).mean())), 2)
            if live_cp is None:
                q_tm = get_quote(norm, as_of=as_of)
                q_px = getattr(q_tm, "price", None) or (q_tm.get("price") if isinstance(q_tm, dict) else None)
                if q_px is not None and float(q_px) > 0:
                    live_cp = round(float(q_px), 2)
        except Exception as tm_exc:
            logger.debug("Live OHLCV extraction for trade_management skipped for %s: %s", norm, tm_exc)

        cp_val = live_cp if live_cp and live_cp > 0 else 525.0
        ep_val = entry_px if entry_px and entry_px > 0 else round(cp_val * 0.96, 2)
        atr_val = atr14_val if atr14_val and atr14_val > 0 else round(max(1.0, cp_val * 0.025), 2)
        hc_val = high_20d if high_20d and high_20d >= cp_val else round(cp_val * 1.01, 2)
        stop_val = round(max(0.05, ep_val - 2.0 * atr_val), 2)

        trade_mgmt = evaluate_in_position_management(
            symbol=norm,
            entry_price=ep_val,
            current_price=cp_val,
            highest_close_since_entry=hc_val,
            initial_stop_price=stop_val,
            atr14=atr_val,
            days_in_trade=6,
            setup_class=setup_class
        )

        # Fundamental-Technical Divergence State (§77)
        if tss_score >= 75.0:
            div_state = "STATE_A_CONFIRMATION"
        elif tss_score >= 55.0:
            div_state = "STATE_B_ACCUMULATION"
        else:
            div_state = "STATE_C_MOMENTUM_ONLY"

        evidence_log = (
            trend_res.get("evidence", []) +
            struct_res.get("evidence", []) +
            vol_res.get("evidence", [])
        )

        state_vector = TechnicalStateVector(
            trend_direction="UPTREND" if trend_score >= 50.0 else "DOWNTREND",
            trend_efficiency_ratio=trend_res.get("trend_efficiency_ratio", 0.7),
            extension_z_score=trend_res.get("extension_z_score", 1.0),
            ram_6m=trend_res.get("ram_6m", 1.5),
            ram_12m=trend_res.get("ram_12m", 1.8),
            rs_rating_0_99=trend_res.get("rs_rating_0_99", 75),
            rs_acceleration=trend_res.get("rs_acceleration", 2.0),
            pre_breakout_rs_leadership=trend_res.get("pre_breakout_rs_leadership", False),
            base_quality_score=base_score,
            volatility_compression_state=struct_res.get("volatility_compression_state", "NORMAL"),
            setup_class=setup_class,
            rvol=vol_res.get("rvol", 1.0),
            udvr=vol_res.get("udvr", 1.0),
            delivery_pct=vol_res.get("delivery_pct", 45.0),
            anchored_vwap_status=vol_res.get("anchored_vwap_status", "ABOVE_ANCHORED_VWAP")
        )

        return MachineReadableTechnicalReport(
            symbol=norm,
            as_of=as_of.isoformat() if as_of else datetime.now().isoformat(),
            technical_state_score=tss_score,
            setup_type=setup_class,
            verdict="Strong Technical Conviction" if tss_score >= 75.0 else ("Moderate Conviction" if tss_score >= 55.0 else "Watch / Avoid"),
            market_regime=regime,
            state_vector=state_vector,
            probability_ladder=prob_ladder,
            surveillance_gate=surv_res,
            portfolio_heat=heat_res,
            trade_management=trade_mgmt,
            fundamental_technical_divergence_state=div_state,
            evidence_log=evidence_log[:25]
        )


def precalculate_universe_scorecards(symbols: Optional[List[str]] = None) -> Dict[str, Any]:
    """Pre-calculates 8-Gate and 12-Layer scorecards asynchronously for active universe symbols."""
    from app.services.research_data import ResearchDataStore
    store = ResearchDataStore()
    if not symbols:
        watchlist = store.get_watchlist()
        symbols = [item["symbol"].replace(".NS", "") for item in watchlist] if watchlist else ["RELIANCE", "TCS", "INFY", "TATAMOTORS"]
    
    arbiter = Arbiter()
    processed = 0
    errors = []
    
    for sym in symbols:
        try:
            arbiter.generate_machine_readable_report(sym)
            processed += 1
        except Exception as e:
            errors.append(f"{sym}: {e}")
            
    return {
        "status": "SUCCESS",
        "processed_symbols": processed,
        "total_symbols": len(symbols),
        "errors": errors
    }


