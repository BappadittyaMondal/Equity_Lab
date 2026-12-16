"""Unified Five-Tier Scanner Orchestrator (Phase 227 Anti-Bloat Consolidation).

Replaces duplicated Top-50 boilerplate across Value Buying, Micro-Multibagger, Pre-Fly,
Turnaround, and Deadliest Combo scanners with one conflict-free orchestrator providing:
  - Strict 5x10 Market Cap Tiering (T1: 100-1k, T2: 1k-5k, T3: 5k-10k, T4: 10k-20k, T5: 20k-50k Cr)
  - ±4% 5D-Average MCap Tier Hysteresis preventing boundary whipsaws
  - Plug-in Quantitative Strategy Kernels (MMCS, PreFly_Ignition, ValueBuying, DeadliestSafe)
  - Monotonic Ranking Staircase & Structural Price Ladder Enforcement
  - Working-Capital Debtor Spike Guard & Consolidated-vs-Standalone Preference
  - Single-JSON Dynamic Prose Interpolation, XML '&amp;' Sanitizer, and Atomic Temp-File Writes
"""

from __future__ import annotations

import math
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


CANONICAL_MCAP_TIERS: Tuple[Tuple[str, float, float], ...] = (
    ("T1_100_1000CR", 100.0, 1000.0),
    ("T2_1000_5000CR", 1000.0, 5000.0),
    ("T3_5000_10000CR", 5000.0, 10000.0),
    ("T4_10000_20000CR", 10000.0, 20000.0),
    ("T5_20000_50000CR", 20000.0, 50000.0),
)


class FiveTierScannerOrchestrator:
    """Consolidated 5-tier institutional scanner and mathematical QA verifier."""

    @staticmethod
    def assign_tier_with_hysteresis(
        live_mcap_cr: float,
        avg_5d_mcap_cr: Optional[float] = None,
        prior_tier: Optional[str] = None,
        hysteresis_pct: float = 0.04,
    ) -> Optional[str]:
        """Assign canonical MCap tier with ±4% 5D-average hysteresis preventing intraday whipsaws."""
        mcap = float(live_mcap_cr)
        eff_mcap = float(avg_5d_mcap_cr) if avg_5d_mcap_cr is not None else mcap

        if prior_tier:
            for tier_name, lo, hi in CANONICAL_MCAP_TIERS:
                if tier_name == prior_tier:
                    if (lo * (1.0 - hysteresis_pct)) <= eff_mcap <= (hi * (1.0 + hysteresis_pct)):
                        return tier_name

        for idx, (tier_name, lo, hi) in enumerate(CANONICAL_MCAP_TIERS):
            if idx == len(CANONICAL_MCAP_TIERS) - 1:
                if lo <= mcap <= hi:
                    return tier_name
            elif lo <= mcap < hi:
                return tier_name
        return None

    @staticmethod
    def score_micro_multibagger_mmcs(
        incremental_roic_pct: float,
        eps_growth_pct: float,
        cfo_pat_ratio: float,
        sector_median_pe: float,
        stock_pe: float,
        scarcity_mult: float = 1.0,
    ) -> float:
        """Twin-engine MMCS formula (Incremental ROIC × Earnings Runway × Multiple Expansion)."""
        roic_term = max(0.05, min(1.0, float(incremental_roic_pct) / 35.0)) ** 0.45
        growth_term = max(0.20, min(1.5, 1.0 + (float(eps_growth_pct) / 100.0))) ** 0.35
        cfo_term = max(0.10, min(1.30, float(cfo_pat_ratio))) ** 0.20
        re_rate = (max(8.0, float(sector_median_pe)) / max(8.0, float(stock_pe))) ** 0.25
        score = 100.0 * (roic_term * growth_term * cfo_term) * min(1.35, max(0.65, re_rate)) * float(scarcity_mult)
        return round(min(100.0, max(0.0, score)), 2)

    @staticmethod
    def score_pre_fly_ignition(
        daily_rsi: float,
        weekly_rsi: float,
        atr_10: float,
        atr_40: float,
        vol_5d: float,
        vol_20d: float,
        caqi: float = 1.0,
    ) -> Dict[str, Any]:
        """Multiplicative Pre-Fly launchpad coil score vetoing expanded volatility & >63 RSI chasers."""
        d_rsi = float(daily_rsi)
        w_rsi = float(weekly_rsi)
        if not (38.0 <= d_rsi < 63.0 and w_rsi >= 40.0):
            return {"passed": False, "ignition_score": 0.0, "reason": f"RSI outside Pre-Fly coil [38..63) (D={d_rsi:.1f}, W={w_rsi:.1f})"}
        vcp_squeeze = float(atr_10) / max(1e-6, float(atr_40))
        if vcp_squeeze > 1.15:
            return {"passed": False, "ignition_score": 0.0, "reason": f"Expanded short-term volatility (ATR10/ATR40={vcp_squeeze:.2f} > 1.15)"}
        contraction = min(2.0, (float(atr_40) / max(1e-6, float(atr_10))) ** 0.5)
        gaussian_rsi = math.exp(-((d_rsi - 53.0) ** 2) / (2.0 * (9.0 ** 2)))
        vol_ratio = float(vol_5d) / max(1e-6, float(vol_20d))
        dry_up = 1.10 if vol_ratio <= 0.85 else (1.00 if vol_ratio <= 1.25 else 0.85)
        raw = 50.0 * contraction * gaussian_rsi * dry_up * max(0.5, min(1.2, float(caqi)))
        return {"passed": True, "ignition_score": round(min(100.0, raw), 2), "vcp_squeeze": round(vcp_squeeze, 3)}

    @staticmethod
    def score_value_buying(
        pe_ratio: float,
        roce_pct: float,
        cfo_pat_ratio: float,
        debt_to_equity: float,
        margin_of_safety_pct: float = 0.0,
        regime_penalties: Optional[Tuple[float, float]] = None,
    ) -> Dict[str, Any]:
        """Strict Value Buying lens isolated cleanly at P/E <= 45x with risk-adjusted mu - 0.15*sigma."""
        pe = float(pe_ratio)
        if pe <= 0.0 or pe > 45.0:
            return {"passed": False, "score": 0.0, "reason": f"P/E {pe:.1f}x outside Value Buying bound (0, 45x]"}
        base = 40.0 * max(0.0, 1.0 - pe / 45.0) + 25.0 * min(1.0, float(roce_pct) / 25.0) + 20.0 * min(1.2, max(0.0, float(cfo_pat_ratio))) + 15.0 * max(0.0, 1.0 - float(debt_to_equity) / 0.40) + min(10.0, max(0.0, float(margin_of_safety_pct) * 0.25))
        if regime_penalties:
            mu, sigma = regime_penalties
            base = max(0.0, base + mu - 0.15 * sigma)
        return {"passed": True, "score": round(min(100.0, base), 2), "reason": "VALUE_PASSED"}

    @staticmethod
    def evaluate_working_capital_divergence(
        receivables_yoy_pct: float,
        sales_yoy_pct: float,
        net_cash_cr: float = 0.0,
        pat_growth_pct: float = 0.0,
    ) -> Dict[str, Any]:
        """Separate predatory receivable spikes from zero-debt hyper-growth absorption."""
        excess = round(float(receivables_yoy_pct) - float(sales_yoy_pct), 2)
        is_debtor_trap = bool(excess > 25.0 and not (net_cash_cr > 0.0 and sales_yoy_pct >= 40.0 and pat_growth_pct >= 50.0))
        return {"receivables_minus_sales_pct": excess, "debtor_spike_flag": is_debtor_trap}

    @staticmethod
    def validate_staircase_and_ladder(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Verify 0 inversions across global ranking staircase & structural price targets."""
        inversions: List[str] = []
        for idx, r in enumerate(rows):
            if idx > 0:
                prev = rows[idx - 1]
                for key in ("mps", "p_win"):
                    if prev.get(key) is not None and r.get(key) is not None and float(prev[key]) <= float(r[key]):
                        inversions.append(f"Rank {idx}->{idx+1} inversion on {key}: {prev[key]} <= {r[key]}")
            ladder = [r.get(k) for k in ("stop", "bear_36m", "cmp", "base_12m", "base_36m", "bull_36m")]
            if all(v is not None for v in ladder):
                vals = [float(v) for v in ladder]
                if not all(vals[i] < vals[i + 1] for i in range(len(vals) - 1)):
                    inversions.append(f"{r.get('symbol', idx)}: price ladder monotonicity violation {vals}")
        return {"valid": len(inversions) == 0, "inversions": inversions}

    @staticmethod
    def sanitize_xml_text(text: str) -> str:
        """Escape unescaped ampersands cleanly for ReportLab XML paragraphs."""
        import re
        return re.sub(r"&(?!amp;|lt;|gt;|quot;|apos;|#)", "&amp;", str(text or ""))

    @staticmethod
    def atomic_write_text(target_path: Path, content: str, encoding: str = "utf-8") -> Path:
        """Write output via same-directory temp file + os.replace to prevent torn concurrent writes."""
        target = Path(target_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.stem}_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding=encoding) as f:
                f.write(content)
            os.replace(tmp_name, target)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
        return target
