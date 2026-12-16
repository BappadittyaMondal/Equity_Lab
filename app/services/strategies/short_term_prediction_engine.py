"""High-Precision Multi-Horizon Short-Term Prediction Engine (Phase 3 — Institutional Truth-Plane).

Integrates:
  1. Multi-Anchor VWAP (52W High, 52W Low, Volume Peak, Pinch Spread)
  2. Wilder's RSI & Stochastic RSI Momentum Exhaustion Engine
  3. Bollinger-Keltner Volatility Squeeze (TTM Compression & Expansion)
  4. Moving Average Multiples & Overhead Traffic Ribbon
  5. Calibrated Conformal Volatility Prediction Cones (3D, 5D, 10D Horizons at 80% and 95% Confidence)
"""

import math
from typing import Dict, Any, Optional, List
from datetime import datetime, timedelta, date
import pandas as pd
import numpy as np

from app.services.market_data import normalize_symbol, get_history, create_meta_header, get_ist_now_str
from app.services.strategies.short_term_indicators import (
    calculate_wilder_rsi,
    calculate_stochastic_rsi,
    calculate_multi_anchor_vwap,
    calculate_bollinger_keltner_squeeze,
    calculate_moving_average_ribbon,
    clean_series
)


class ShortTermPredictionEngine:
    """Master short-term predictive engine for 3 to 10 session horizons."""

    @classmethod
    def calculate_atr_14(cls, df: pd.DataFrame) -> float:
        """Calculates 14-period Average True Range."""
        for col in ('close', 'high', 'low'):
            if col not in df.columns and col.capitalize() in df.columns:
                df[col] = df[col.capitalize()]

        highs = clean_series(df['high'])
        lows = clean_series(df['low'])
        closes = clean_series(df['close'])

        if len(closes) < 15:
            return float((highs.iloc[-1] - lows.iloc[-1]) if len(closes) > 0 else 0.0)

        tr1 = highs - lows
        tr2 = (highs - closes.shift(1)).abs()
        tr3 = (lows - closes.shift(1)).abs()
        tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
        atr = tr.rolling(14).mean().iloc[-1]
        return float(atr) if not np.isnan(atr) and atr > 0 else float(tr.iloc[-1])

    @classmethod
    def _fetch_outcome_ledger_residuals(
        cls,
        horizon_days: int,
        symbol: Optional[str] = None,
        max_per_symbol: int = 25,
    ) -> List[float]:
        """Fetches absolute percentage return residuals from settled outcome_ledger records.

        If ``symbol`` has >= 20 settled outcomes at ``horizon_days``, uses symbol-specific
        residuals; otherwise builds a stratified cross-sectional pool capped at
        ``max_per_symbol`` observations per ticker so no single stock dominates.
        """
        try:
            from app.services.db import get_db_connection
            conn = get_db_connection()
            rows = conn.execute(
                """
                SELECT symbol, actual_return_pct FROM outcome_ledger
                WHERE (horizon_days = ? OR (horizon_days = 0 AND horizon_months = ?))
                  AND (pre_fix_unverified IS NULL OR pre_fix_unverified = 0)
                  AND actual_return_pct IS NOT NULL
                ORDER BY id DESC
                """,
                (horizon_days, max(1, round(horizon_days / 30.0)))
            ).fetchall()
            conn.close()

            target_sym = normalize_symbol(symbol) if symbol else None
            per_symbol: Dict[str, List[float]] = {}
            for r in rows:
                raw_sym = r[0] if isinstance(r, tuple) else r["symbol"]
                raw_val = r[1] if isinstance(r, tuple) else r["actual_return_pct"]
                if raw_val is None:
                    continue
                sym_key = normalize_symbol(str(raw_sym or "UNKNOWN"))
                per_symbol.setdefault(sym_key, []).append(abs(float(raw_val)))

            if target_sym and len(per_symbol.get(target_sym, [])) >= 20:
                return per_symbol[target_sym][:200]

            stratified: List[float] = []
            for sym_vals in per_symbol.values():
                stratified.extend(sym_vals[:max_per_symbol])
            return stratified
        except Exception:
            return []

    @classmethod
    def check_event_proximity(
        cls,
        symbol: str,
        as_of: Optional[datetime] = None,
        upcoming_events: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        """Checks for scheduled earnings announcements or board meetings within <= 3 trading days."""
        norm_sym = normalize_symbol(symbol)
        now_dt = as_of or datetime.now()
        now_date = now_dt.date() if hasattr(now_dt, "date") else now_dt

        events_to_check = []
        if upcoming_events is not None:
            events_to_check = upcoming_events
        else:
            try:
                from app.services.research_data import ResearchDataStore
                store = ResearchDataStore()
                _, _, b_events, c_actions, _, _ = store.get_timeline(norm_sym, as_of=as_of)
                for b in b_events:
                    events_to_check.append({
                        "event_type": getattr(b, "event_type", ""),
                        "title": getattr(b, "title", ""),
                        "date": getattr(b, "effective_date", None) or getattr(b, "announced_at", None)
                    })
                for c in c_actions:
                    events_to_check.append({
                        "event_type": getattr(c, "action_type", ""),
                        "title": getattr(c, "notes", "") or getattr(c, "action_type", ""),
                        "date": getattr(c, "ex_date", None) or getattr(c, "announced_at", None)
                    })
            except Exception:
                pass

        imminent_events = []
        is_binary_risk = False

        for evt in events_to_check:
            evt_type = str(evt.get("event_type", "")).lower()
            evt_title = str(evt.get("title", "")).lower()
            raw_date = evt.get("date") or evt.get("event_date")
            if not raw_date:
                continue

            try:
                if isinstance(raw_date, date) and not isinstance(raw_date, datetime):
                    dt_val = raw_date
                elif hasattr(raw_date, "date"):
                    dt_val = raw_date.date()
                elif isinstance(raw_date, str):
                    clean_str = raw_date.replace("Z", "+00:00")
                    dt_val = datetime.fromisoformat(clean_str).date()
                else:
                    continue
            except Exception:
                continue

            try:
                trading_days_diff = int(np.busday_count(now_date, dt_val))
            except Exception:
                if dt_val >= now_date:
                    cur = now_date
                    days = 0
                    while cur < dt_val:
                        cur += timedelta(days=1)
                        if cur.weekday() < 5:
                            days += 1
                    trading_days_diff = days
                else:
                    cur = now_date
                    days = 0
                    while cur > dt_val:
                        cur -= timedelta(days=1)
                        if cur.weekday() < 5:
                            days += 1
                    trading_days_diff = -days

            if -1 <= trading_days_diff <= 3:
                binary_keywords = ("earnings", "results", "board_meeting", "agm", "financial_results")
                if any(kw in evt_type for kw in binary_keywords) or any(kw in evt_title for kw in ("board meeting", "financial results", "quarterly results", "earnings")):
                    is_binary_risk = True
                    imminent_events.append({
                        "event_type": evt.get("event_type"),
                        "title": evt.get("title"),
                        "event_date": str(dt_val),
                        "days_ahead": trading_days_diff,
                        "calendar_days_diff": (dt_val - now_date).days
                    })

        if is_binary_risk:
            return {
                "event_risk": "HIGH_BINARY_EVENT_RISK",
                "event_risk_warning": "Scheduled board meeting/earnings within <= 3 trading days or recent release within 24h PEAD digestion window. Elevated overnight gap risk; technical stop levels may slip.",
                "position_sizing_multiplier": 0.50,
                "upcoming_events_count": len(imminent_events),
                "imminent_events": imminent_events
            }
        else:
            return {
                "event_risk": "NORMAL_PROXIMITY",
                "event_risk_warning": None,
                "position_sizing_multiplier": 1.0,
                "upcoming_events_count": len(imminent_events),
                "imminent_events": imminent_events
            }

    @classmethod
    def generate_conformal_prediction_cones(
        cls,
        current_price: float,
        atr_14: float,
        directional_bias_pct: float = 0.0,
        empirical_residuals_by_horizon: Optional[Dict[int, List[float]]] = None,
        symbol: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Generates parametric Gaussian ATR volatility prediction cones (80% z=1.28, 95% z=1.96)
        for 3-day, 5-day, 10-day, and 30-day forward horizons with backward-compatible conformal keys,
        and layers ATR-normalized finite-sample split-conformal non-conformity quantiles if outcome history >= 20.
        """
        horizons = [3, 5, 10, 15, 30]
        cones = {}

        atr_pct = (atr_14 / current_price) * 100.0 if current_price > 0 and atr_14 > 0 else 1.8

        for h in horizons:
            # Time-scaled volatility step: ATR * sqrt(h)
            vol_expansion = atr_14 * math.sqrt(h)
            
            # Directional drift component tilted by confluence bias
            expected_drift = current_price * (directional_bias_pct / 100.0) * math.sqrt(h / 10.0)
            center_price = current_price + expected_drift

            # 80% Conformal Interval (z = 1.28)
            upper_80 = round(center_price + (1.28 * vol_expansion), 2)
            lower_80 = round(max(0.1, center_price - (1.28 * vol_expansion)), 2)

            # 95% Conformal Interval (z = 1.96)
            upper_95 = round(center_price + (1.96 * vol_expansion), 2)
            lower_95 = round(max(0.1, center_price - (1.96 * vol_expansion)), 2)

            # Check for empirical residuals
            residuals = None
            is_explicit_input = empirical_residuals_by_horizon is not None
            if is_explicit_input:
                residuals = empirical_residuals_by_horizon.get(h, [])
                vol_scale = 1.0
                pool_mode = "EXPLICIT_INPUT"
            else:
                residuals = cls._fetch_outcome_ledger_residuals(h, symbol=symbol)
                # Scale cross-sectional empirical move distribution by target stock's relative ATR% regime
                vol_scale = round(max(0.6, min(2.2, atr_pct / 1.8)), 3)
                pool_mode = "STRATIFIED_MULTI_STOCK_ATR_SCALED"

            has_empirical = residuals is not None and len(residuals) >= 20
            if has_empirical:
                n_res = len(residuals)
                p80_finite = min(100.0, 80.0 * (n_res + 1) / n_res)
                p95_finite = min(100.0, 95.0 * (n_res + 1) / n_res)
                q80 = float(np.percentile(residuals, p80_finite)) * vol_scale
                q95 = float(np.percentile(residuals, p95_finite)) * vol_scale
                emp_upper_80 = round(center_price * (1.0 + q80 / 100.0), 2)
                emp_lower_80 = round(max(0.1, center_price * (1.0 - q80 / 100.0)), 2)
                emp_upper_95 = round(center_price * (1.0 + q95 / 100.0), 2)
                emp_lower_95 = round(max(0.1, center_price * (1.0 - q95 / 100.0)), 2)

                empirical_cone_payload = {
                    "sample_size": n_res,
                    "conformal_80_pct": {
                        "lower_bound": emp_lower_80,
                        "upper_bound": emp_upper_80,
                        "empirical_quantile_pct": round(q80, 2),
                        "spread_pct": round(((emp_upper_80 - emp_lower_80) / current_price) * 100, 2)
                    },
                    "conformal_95_pct": {
                        "lower_bound": emp_lower_95,
                        "upper_bound": emp_upper_95,
                        "empirical_quantile_pct": round(q95, 2),
                        "spread_pct": round(((emp_upper_95 - emp_lower_95) / current_price) * 100, 2)
                    },
                    "finite_sample_adjusted": True,
                    "volatility_scale_factor": vol_scale,
                    "pool_mode": pool_mode,
                    "calibration_status": "EMPIRICALLY_CALIBRATED",
                    "methodology": "EMPIRICAL_SPLIT_CONFORMAL_NONCONFORMITY_QUANTILE"
                }
                calib_note = f"Empirical split-conformal quantiles calibrated from {n_res} stratified outcomes (vol_scale={vol_scale:.2f})."
            else:
                empirical_cone_payload = {
                    "sample_size": len(residuals) if residuals else 0,
                    "status": "INSUFFICIENT_DATA",
                    "minimum_required": 20,
                    "fallback": "PARAMETRIC_GAUSSIAN_ATR_CONE"
                }
                calib_note = "Parametric ATR volatility step-scaling (ATR*sqrt(h)); empirical conformal residual quantile requires outcome ledger history (min 20 settled outcomes)."

            top_lower_80 = min(lower_80, emp_lower_80) if has_empirical else lower_80
            top_upper_80 = max(upper_80, emp_upper_80) if has_empirical else upper_80
            top_lower_95 = min(lower_95, emp_lower_95) if has_empirical else lower_95
            top_upper_95 = max(upper_95, emp_upper_95) if has_empirical else upper_95
            top_spread_80 = round(((top_upper_80 - top_lower_80) / current_price) * 100, 2)
            top_spread_95 = round(((top_upper_95 - top_lower_95) / current_price) * 100, 2)
            gauss_spread_80 = round(((upper_80 - lower_80) / current_price) * 100, 2)
            gauss_spread_95 = round(((upper_95 - lower_95) / current_price) * 100, 2)

            cones[f"horizon_{h}d"] = {
                "horizon_days": h,
                "projected_center_price": round(center_price, 2),
                "conformal_80_pct": {"lower_bound": top_lower_80, "upper_bound": top_upper_80, "spread_pct": top_spread_80},
                "conformal_95_pct": {"lower_bound": top_lower_95, "upper_bound": top_upper_95, "spread_pct": top_spread_95},
                "parametric_atr_volatility_cone_80": {"lower_bound": lower_80, "upper_bound": upper_80, "spread_pct": gauss_spread_80, "z_multiplier": 1.28},
                "parametric_atr_volatility_cone_95": {"lower_bound": lower_95, "upper_bound": upper_95, "spread_pct": gauss_spread_95, "z_multiplier": 1.96},
                "volatility_cone_80_pct": {"lower_bound": lower_80, "upper_bound": upper_80, "spread_pct": gauss_spread_80, "z_multiplier": 1.28},
                "volatility_cone_95_pct": {"lower_bound": lower_95, "upper_bound": upper_95, "spread_pct": gauss_spread_95, "z_multiplier": 1.96},
                "empirical_conformal_cone": empirical_cone_payload,
                "cone_methodology": "EMPIRICAL_SPLIT_CONFORMAL_QUANTILE" if has_empirical else "GAUSSIAN_PARAMETRIC_ATR_CONE",
                "statistical_type": "EMPIRICAL_NONPARAMETRIC_CONFORMAL_CONE" if has_empirical else "PARAMETRIC_GAUSSIAN_VOLATILITY_CONE",
                "is_empirically_calibrated": has_empirical,
                "calibration_note": calib_note
            }

        return cones

    @classmethod
    def evaluate_short_term_prediction(
        cls,
        symbol: str,
        df: Optional[pd.DataFrame] = None,
        as_of: Optional[datetime] = None,
        upcoming_events: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        """Executes full short-term prediction pipeline for a given stock."""
        norm_sym = normalize_symbol(symbol)
        
        hist_df = df
        if hist_df is None:
            hist_df = get_history(norm_sym, period="1y", interval="1d", as_of=as_of)

        if hist_df is None or hist_df.empty or len(hist_df) < 30:
            meta = create_meta_header(source="Short-Term Prediction Engine")
            meta["data_mode"] = "DATA_INSUFFICIENT"
            return {
                "symbol": norm_sym,
                "status": "DATA_INSUFFICIENT",
                "evaluated_at": get_ist_now_str(),
                "reason": "Insufficient empirical price/volume history for multi-day prediction (min 30 bars required).",
                "meta": meta
            }

        for col in ('close', 'high', 'low', 'volume', 'open'):
            if col not in hist_df.columns and col.capitalize() in hist_df.columns:
                hist_df[col] = hist_df[col.capitalize()]

        closes = clean_series(hist_df['close'])
        cp = float(closes.iloc[-1])
        atr = cls.calculate_atr_14(hist_df)

        # 1. Indicator Evaluations
        stoch_res = calculate_stochastic_rsi(closes)
        avwap_res = calculate_multi_anchor_vwap(hist_df)
        squeeze_res = calculate_bollinger_keltner_squeeze(hist_df)
        ma_res = calculate_moving_average_ribbon(hist_df)

        # 2. Scenario Probability Assessment
        p_pullback = 50.0
        p_breakout = 20.0
        p_rangebound = 30.0

        # Adjust for Stoch RSI exhaustion
        if stoch_res["is_bearish_exhaustion"]:
            p_pullback += 20.0
            p_breakout -= 10.0
            p_rangebound -= 10.0
        elif stoch_res["is_bullish_exhaustion"]:
            p_pullback -= 15.0
            p_breakout += 20.0
            p_rangebound -= 5.0

        # Adjust for Overhead Moving Average Traffic
        if ma_res["overhead_traffic_tier"] == "HEAVY_OVERHEAD_RESISTANCE_CEILING":
            p_pullback += 15.0
            p_breakout -= 15.0
        elif ma_res["overhead_traffic_tier"] == "CLEAR_SKY_NO_IMMEDIATE_MA_OVERHEAD":
            p_breakout += 15.0
            p_pullback -= 10.0

        # Adjust for Squeeze state
        if squeeze_res["is_squeeze_on"]:
            p_rangebound += 20.0
            p_pullback -= 10.0
            p_breakout -= 10.0

        # Normalize probabilities to sum to 100%
        total_p = p_pullback + p_breakout + p_rangebound
        p_pullback = round((p_pullback / total_p) * 100.0, 1)
        p_breakout = round((p_breakout / total_p) * 100.0, 1)
        p_rangebound = round(100.0 - p_pullback - p_breakout, 1)

        # 3. Directional Bias & Conformal Prediction Cones
        directional_bias = (p_breakout - p_pullback) * 0.05  # tilt in %
        cones = cls.generate_conformal_prediction_cones(
            current_price=cp,
            atr_14=atr,
            directional_bias_pct=directional_bias,
            symbol=norm_sym,
        )

        # 4. Critical Support & Resistance Levels
        immediate_support = round(min(squeeze_res["bb_middle"], avwap_res["avwap_low"]), 2)
        major_floor = round(min(squeeze_res["bb_lower"], immediate_support), 2)
        overhead_resistance = round(max(avwap_res["avwap_high"], ma_res["moving_averages"].get("sma_50") or cp * 1.04), 2)

        # 5. Recommendation Formulation
        if p_pullback >= 60.0:
            recommended_action = "PULLBACK_WATCH_WAIT_FOR_SUPPORT"
            primary_verdict = f"High probability of near-term mean-reversion test toward support zone ({immediate_support} - {round(cp - (1.0 * atr), 2)})."
            target_1 = round(cp - (0.8 * atr), 2)
            target_2 = round(min(immediate_support, target_1 - (0.5 * atr)), 2)
            invalidation_level = round(cp + (1.2 * atr), 2)
        elif p_breakout >= 50.0:
            recommended_action = "MOMENTUM_BREAKOUT_SETUP"
            primary_verdict = f"Bullish momentum expansion favored. Target overhead resistance zone ({overhead_resistance})."
            target_1 = round(cp + (1.0 * atr), 2)
            target_2 = round(max(cp + (1.5 * atr), overhead_resistance), 2)
            invalidation_level = round(cp - (1.0 * atr), 2)
        else:
            recommended_action = "RANGEBOUND_CONSOLIDATION"
            primary_verdict = f"Consolidation inside trading box [{immediate_support}, {overhead_resistance}]. Trade bounds or await squeeze firing."
            target_1 = round(cp + (0.8 * atr), 2)
            target_2 = round(max(target_1 + (0.5 * atr), overhead_resistance), 2)
            invalidation_level = major_floor

        # 6. Event Proximity Gate (Corporate Earnings / Board Meetings)
        event_gate = cls.check_event_proximity(norm_sym, as_of=as_of, upcoming_events=upcoming_events)
        if event_gate["event_risk"] == "HIGH_BINARY_EVENT_RISK":
            primary_verdict += " [CAUTION: HIGH_BINARY_EVENT_RISK - scheduled board meeting/earnings within <= 3 days; tactical swing position sizing halved (0.50x).]"

        meta = create_meta_header(source="Short-Term Quantitative Prediction Engine")
        data_mode_val = hist_df.attrs.get("data_mode", "LIVE") if hasattr(hist_df, "attrs") else "LIVE"
        meta["data_mode"] = data_mode_val

        return {
            "symbol": norm_sym,
            "current_price": round(cp, 2),
            "evaluated_at": get_ist_now_str(),
            "recommended_action": recommended_action,
            "primary_verdict": primary_verdict,
            "atr_14": round(atr, 2),
            "key_levels": {
                "immediate_support": immediate_support,
                "major_floor": major_floor,
                "overhead_resistance": overhead_resistance,
                "target_1": target_1,
                "target_2": target_2,
                "invalidation_stop": invalidation_level
            },
            "scenario_probabilities_pct": {
                "pullback_to_support": p_pullback,
                "rangebound_chop": p_rangebound,
                "breakout_expansion": p_breakout
            },
            "event_proximity": event_gate,
            "event_risk": event_gate["event_risk"],
            "event_risk_warning": event_gate["event_risk_warning"],
            "position_sizing_multiplier": event_gate["position_sizing_multiplier"],
            "conformal_prediction_cones": cones,
            "stochastic_rsi": stoch_res,
            "multi_anchor_vwap": avwap_res,
            "bollinger_keltner_squeeze": squeeze_res,
            "moving_average_ribbon": ma_res,
            "news_spike_backtest": cls.evaluate_news_spike_backtest(hist_df),
            "meta": meta
        }

    @staticmethod
    def evaluate_news_spike_backtest(hist_df: pd.DataFrame, threshold_pct: float = 7.0) -> Dict[str, Any]:
        """Compute empirical post-spike forward win rates and ATH rejection-wick proximity."""
        if hist_df is None or len(hist_df) < 35:
            return {"status": "INSUFFICIENT_DATA", "spike_count": 0, "ath_proximity_pct": None}
        df_lc = hist_df.copy()
        df_lc.columns = [str(c[0] if isinstance(c, tuple) else c).lower() for c in df_lc.columns]
        df_lc = df_lc.loc[:, ~df_lc.columns.duplicated()]
        closes = clean_series(df_lc["close"]).astype(float).reset_index(drop=True)
        if len(closes) < 35:
            return {"status": "INSUFFICIENT_DATA", "spike_count": 0, "ath_proximity_pct": None}
        pct_ret = closes.pct_change() * 100.0
        spike_idxs = [int(i) for i in pct_ret[pct_ret >= float(threshold_pct)].index if int(i) + 15 < len(closes)]
        wins_5d = sum(1 for i in spike_idxs if float(closes.iloc[i + 5]) > float(closes.iloc[i]))
        wins_15d = sum(1 for i in spike_idxs if float(closes.iloc[i + 15]) > float(closes.iloc[i]))
        ath = float(clean_series(df_lc["high"]).astype(float).max()) if "high" in df_lc.columns else float(closes.max())
        cp = float(closes.iloc[-1])
        ath_dist_pct = round(((ath - cp) / ath) * 100.0, 2) if ath > 0 else None
        return {
            "status": "COMPUTED",
            "spike_count": len(spike_idxs),
            "win_rate_5d_pct": round((wins_5d / len(spike_idxs)) * 100.0, 1) if spike_idxs else None,
            "win_rate_15d_pct": round((wins_15d / len(spike_idxs)) * 100.0, 1) if spike_idxs else None,
            "ath_proximity_pct": ath_dist_pct,
            "near_ath_wick_caution": bool(ath_dist_pct is not None and ath_dist_pct < 2.0),
        }
