import os
import json
import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import sys
# Ensure the project root is on PYTHONPATH for absolute imports
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if project_root not in sys.path:
    sys.path.append(project_root)

from app.services.orchestration.orchestrator import Orchestrator
from app.services.market_data import AutoRefreshMarketDataService


def _score_of(payload: Dict[str, Any]) -> float:
    for key in ("conviction_score", "score", "overall_score"):
        val = payload.get(key)
        if val is not None:
            try:
                return float(val)
            except (TypeError, ValueError):
                pass
    return 0.0


def _ranked_symbols(digest: Dict[str, Dict[str, Any]]) -> List[str]:
    return sorted(digest.keys(), key=lambda sym: (-_score_of(digest[sym]), sym))


def compute_weekly_digest_diff(
    current_digest: Dict[str, Dict[str, Any]],
    previous_digest: Optional[Dict[str, Dict[str, Any]]],
    previous_generated_at: Optional[str] = None,
    current_generated_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute stateful week-over-week / scan-over-scan changes across watchlist scores, ranks, and verdicts."""
    if not previous_digest:
        return {
            "has_previous_snapshot": False,
            "previous_snapshot_at": None,
            "current_snapshot_at": current_generated_at,
            "new_entries": sorted(current_digest.keys()),
            "removed_entries": [],
            "rank_changes": [],
            "score_deltas": [],
            "verdict_changes": [],
            "catalyst_triggers": [],
        }

    prev_ranks = {sym: idx + 1 for idx, sym in enumerate(_ranked_symbols(previous_digest))}
    curr_ranks = {sym: idx + 1 for idx, sym in enumerate(_ranked_symbols(current_digest))}

    prev_syms = set(previous_digest.keys())
    curr_syms = set(current_digest.keys())

    new_entries = sorted(curr_syms - prev_syms)
    removed_entries = sorted(prev_syms - curr_syms)

    rank_changes: List[Dict[str, Any]] = []
    score_deltas: List[Dict[str, Any]] = []
    verdict_changes: List[Dict[str, Any]] = []
    catalyst_triggers: List[Dict[str, Any]] = []

    for sym in sorted(curr_syms & prev_syms):
        prev_p = previous_digest[sym]
        curr_p = current_digest[sym]
        p_rank, c_rank = prev_ranks[sym], curr_ranks[sym]
        rank_delta = p_rank - c_rank  # positive = improved rank (moved toward #1)
        if rank_delta != 0:
            rank_changes.append({
                "symbol": sym,
                "prev_rank": p_rank,
                "new_rank": c_rank,
                "rank_delta": rank_delta,
            })

        p_score, c_score = round(_score_of(prev_p), 2), round(_score_of(curr_p), 2)
        s_delta = round(c_score - p_score, 2)
        p_verdict = str(prev_p.get("verdict") or "UNVERIFIED")
        c_verdict = str(curr_p.get("verdict") or "UNVERIFIED")
        if abs(s_delta) > 0.01:
            score_deltas.append({
                "symbol": sym,
                "prev_score": p_score,
                "new_score": c_score,
                "score_delta": s_delta,
                "prev_verdict": p_verdict,
                "new_verdict": c_verdict,
            })

        if p_verdict != c_verdict:
            verdict_changes.append({
                "symbol": sym,
                "from_verdict": p_verdict,
                "to_verdict": c_verdict,
                "score_delta": s_delta,
            })

        if abs(s_delta) >= 2.0 or p_verdict != c_verdict:
            thesis = str(curr_p.get("primary_thesis") or "")[:180]
            catalyst_triggers.append({
                "symbol": sym,
                "trigger": f"Verdict {p_verdict} -> {c_verdict}" if p_verdict != c_verdict else f"Score delta {s_delta:+.2f}",
                "thesis_excerpt": thesis,
            })

    rank_changes.sort(key=lambda x: (-abs(x["rank_delta"]), x["symbol"]))
    score_deltas.sort(key=lambda x: (-abs(x["score_delta"]), x["symbol"]))

    return {
        "has_previous_snapshot": True,
        "previous_snapshot_at": previous_generated_at,
        "current_snapshot_at": current_generated_at,
        "new_entries": new_entries,
        "removed_entries": removed_entries,
        "rank_changes": rank_changes[:25],
        "score_deltas": score_deltas[:25],
        "verdict_changes": verdict_changes,
        "catalyst_triggers": catalyst_triggers[:25],
    }


def _load_previous_snapshot(history_dir: str, out_path: str, today_key: str) -> tuple[Optional[Dict[str, Dict[str, Any]]], Optional[str]]:
    if os.path.isdir(history_dir):
        candidates = sorted(
            f for f in os.listdir(history_dir)
            if f.endswith(".json") and f != f"{today_key}.json"
        )
        if candidates:
            latest_hist = os.path.join(history_dir, candidates[-1])
            try:
                with open(latest_hist, "r", encoding="utf-8") as f:
                    payload = json.load(f)
                return payload.get("data"), payload.get("generated_at")
            except Exception:
                pass
        today_hist = os.path.join(history_dir, f"{today_key}.json")
        if os.path.exists(today_hist):
            try:
                with open(today_hist, "r", encoding="utf-8") as f:
                    payload = json.load(f)
                return payload.get("data"), payload.get("generated_at")
            except Exception:
                pass

    if os.path.exists(out_path):
        try:
            with open(out_path, "r", encoding="utf-8") as f:
                payload = json.load(f)
            return payload.get("data"), payload.get("generated_at")
        except Exception:
            pass
    return None, None


def main() -> None:
    """Iterate the watchlist, auto-refresh market data (<72h gap), refresh conviction calls, archive history, and persist digest + weekly diff."""
    print("Executing automated nightly market data refresh...")
    refresh_result = asyncio.run(AutoRefreshMarketDataService.auto_refresh_universe(max_age_hours=72))
    print(f"Auto-refresh complete: {refresh_result['refreshed_count']} refreshed out of {refresh_result['stale_count']} stale symbols.")

    orchestrator = Orchestrator()
    symbols = orchestrator._watchlist_symbols()

    digest: dict[str, dict] = {}
    for symbol in symbols:
        conviction = orchestrator.get_conviction(symbol)
        digest[symbol] = conviction.dict() if hasattr(conviction, "dict") else conviction.model_dump()

    now_utc = datetime.now(timezone.utc)
    now_iso = now_utc.isoformat()
    today_key = now_utc.strftime("%Y-%m-%d")

    out_dir = os.path.join(project_root, "frontend_deploy", "data", "digests")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "watchlist_digest.json")

    history_dir = os.path.join(project_root, "data", "digests", "weekly_history")
    os.makedirs(history_dir, exist_ok=True)

    prev_digest, prev_ts = _load_previous_snapshot(history_dir, out_path, today_key)
    weekly_diff = compute_weekly_digest_diff(
        current_digest=digest,
        previous_digest=prev_digest,
        previous_generated_at=prev_ts,
        current_generated_at=now_iso,
    )

    payload = {
        "generated_at": now_iso,
        "auto_refresh_summary": refresh_result,
        "weekly_diff": weekly_diff,
        "data": digest,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    hist_path = os.path.join(history_dir, f"{today_key}.json")
    with open(hist_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    print(f"Watchlist digest successfully written to {out_path} (history archived at {hist_path})")


if __name__ == "__main__":
    main()

