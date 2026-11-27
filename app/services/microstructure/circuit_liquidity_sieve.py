"""Phase 215: Circuit-Risk Liquidity Sieve & Daily Volume Spread Absorption Engine.

Provides:
1. Days-to-Liquidate (DTL) under circuit-down lock-in stress for micro/small-caps.
2. Free Float Turnover Ratio (FFTR) diagnostics to detect trapped capital risks.
3. Daily Volume Spread Analysis (VSA) lower-wick absorption scoring on EOD bars.
"""

from __future__ import annotations

from typing import Dict, Any, Optional


class CircuitLiquiditySieve:
    """Evaluates liquidity risk in small/micro-caps and detects Daily VSA absorption."""

    @staticmethod
    def evaluate_circuit_risk(
        symbol: str,
        target_position_shares: float,
        adtv_30d_shares: float,
        free_float_shares: float,
        volume_30d_shares: float,
        market_cap_cr: float = 1000.0,
        promoter_holding_pct: float = 60.0,
        institutional_holding_pct: float = 5.0,
    ) -> Dict[str, Any]:
        """Calculate Days-to-Liquidate under circuit lock-in stress and Free Float Turnover Ratio."""
        if adtv_30d_shares <= 0 or free_float_shares <= 0:
            return {
                "symbol": symbol.upper(),
                "status": "DATA_INSUFFICIENT",
                "is_circuit_vulnerable": True,
                "dtl_stress_days": 99.0,
                "fftr": 0.0,
                "recommended_sizing_multiplier": 0.5,
                "warning": "DATA_INSUFFICIENT_ENFORCE_50_PCT_HAIRCUT",
            }

        # Stressed liquidation assumption: Fund can only participate in 10% of ADTV without triggering circuit crash
        dtl_stress = round(target_position_shares / (0.10 * adtv_30d_shares), 2)
        fftr = round(volume_30d_shares / free_float_shares, 4)

        # High risk threshold: DTL under stress > 5 trading days OR FFTR < 0.05
        is_circuit_vulnerable = bool(dtl_stress > 5.0 or fftr < 0.05 or (market_cap_cr < 2000.0 and institutional_holding_pct < 2.0))

        if is_circuit_vulnerable:
            warning_msg = f"LIQUIDITY_ASYMMETRY_WARNING: Stressed liquidation takes {dtl_stress} days; Free Float Turnover is {fftr*100:.1f}%."
            recommended_sizing_multiplier = 0.50 if dtl_stress > 8.0 else 0.70
        else:
            warning_msg = "LIQUIDITY_ADEQUATE: Continuous auction depth verified."
            recommended_sizing_multiplier = 1.0

        return {
            "symbol": symbol.upper(),
            "status": "CIRCUIT_VULNERABLE" if is_circuit_vulnerable else "LIQUID_PASS",
            "is_circuit_vulnerable": is_circuit_vulnerable,
            "dtl_stress_days": dtl_stress,
            "fftr": fftr,
            "recommended_sizing_multiplier": recommended_sizing_multiplier,
            "warning": warning_msg,
            "metadata": {
                "market_cap_cr": market_cap_cr,
                "promoter_holding_pct": promoter_holding_pct,
                "institutional_holding_pct": institutional_holding_pct,
            },
        }

    @staticmethod
    def evaluate_daily_vsa_absorption(
        open_price: float,
        high_price: float,
        low_price: float,
        close_price: float,
        volume: float,
        avg_volume_50d: float,
    ) -> Dict[str, Any]:
        """Detect institutional absorption wicks on daily EOD bars without intraday tick dependency."""
        spread = high_price - low_price
        if spread <= 0 or avg_volume_50d <= 0:
            return {
                "absorption_detected": False,
                "absorption_ratio": 0.0,
                "rvol": 1.0,
                "vsa_signal": "INSUFFICIENT_SPREAD",
            }

        rvol = round(volume / avg_volume_50d, 2)
        lower_wick = min(open_price, close_price) - low_price
        absorption_ratio = round(lower_wick / spread, 4)

        # Bullish absorption: Lower wick constitutes >45% of total bar spread with volume >= 1.4x 50DMA
        # and price closes in the upper 40% of the bar
        close_location = (close_price - low_price) / spread
        is_bullish_absorption = bool(absorption_ratio >= 0.45 and rvol >= 1.40 and close_location >= 0.55)

        # Bearish distribution wick: Upper wick >45% of spread on elevated volume
        upper_wick = high_price - max(open_price, close_price)
        distribution_ratio = round(upper_wick / spread, 4)
        is_bearish_distribution = bool(distribution_ratio >= 0.45 and rvol >= 1.40 and close_location <= 0.45)

        if is_bullish_absorption:
            signal = "BULLISH_STOPPING_ABSORPTION"
        elif is_bearish_distribution:
            signal = "BEARISH_EXHAUSTION_DISTRIBUTION"
        else:
            signal = "NORMAL_PRICE_ACTION"

        return {
            "absorption_detected": is_bullish_absorption,
            "distribution_detected": is_bearish_distribution,
            "absorption_ratio": absorption_ratio,
            "distribution_ratio": distribution_ratio,
            "rvol": rvol,
            "close_location": round(close_location, 2),
            "vsa_signal": signal,
        }
