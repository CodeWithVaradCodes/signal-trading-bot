"""Real technical signals computed from real historical/live OHLCV data.

This is the keyless, always-on signal engine: EMA cross, RSI extremes and
20-candle breakouts on real candles from Binance / Kraken / Coinbase.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from bot.market.data import normalize_symbol
from bot.market.ohlcv import fetch_ohlcv
from bot.models import Direction, Signal
from bot.signals.base import SignalSource
from bot.utils.logger import get_logger

log = get_logger("bot.signals.technical")


def ema(values: List[float], period: int) -> List[float]:
    k = 2.0 / (period + 1)
    out: List[float] = []
    for v in values:
        out.append(v if not out else v * k + out[-1] * (1 - k))
    return out


def rsi(closes: List[float], period: int = 14) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(closes)
    if len(closes) < period + 1:
        return out
    gains = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, len(closes))]
    losses = [max(0.0, closes[i - 1] - closes[i]) for i in range(1, len(closes))]
    ag = sum(gains[:period]) / period
    al = sum(losses[:period]) / period
    out[period] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(period + 1, len(closes)):
        ag = (ag * (period - 1) + gains[i - 1]) / period
        al = (al * (period - 1) + losses[i - 1]) / period
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def atr(candles: List[Dict], period: int = 14) -> List[float]:
    trs: List[float] = []
    for i, c in enumerate(candles):
        prev = candles[i - 1]["close"] if i else c["open"]
        trs.append(max(c["high"] - c["low"], abs(c["high"] - prev), abs(c["low"] - prev)))
    out: List[float] = []
    for i in range(len(trs)):
        start = max(0, i - period + 1)
        out.append(sum(trs[start:i + 1]) / (i - start + 1))
    return out


def compute_signals(
    candles: List[Dict],
    symbol: str,
    cooldown_bars: int = 6,
    source: str = "technical",
    stop_mult: float = 0.5,
    tp_mult: float = 1.5,
) -> List[Signal]:
    """Derive trade signals from real candles. One event per cooldown window."""
    if len(candles) < 25:
        return []
    closes = [c["close"] for c in candles]
    highs = [c["high"] for c in candles]
    lows = [c["low"] for c in candles]
    e9, e21 = ema(closes, 9), ema(closes, 21)
    rsi_vals = rsi(closes, 14)
    atr_vals = atr(candles, 14)
    sym = normalize_symbol(symbol)
    signals: List[Signal] = []
    last_i = -999

    for i in range(21, len(candles)):
        if i - last_i < cooldown_bars:
            continue
        price = closes[i]
        a = atr_vals[i] or price * 0.01
        r = rsi_vals[i]
        kind = None
        direction: Optional[Direction] = None

        if e9[i - 1] <= e21[i - 1] and e9[i] > e21[i]:
            kind, direction = "ema_cross_up", Direction.LONG
        elif e9[i - 1] >= e21[i - 1] and e9[i] < e21[i]:
            kind, direction = "ema_cross_down", Direction.SHORT
        elif r is not None and r < 30:
            kind, direction = "rsi_oversold", Direction.LONG
        elif r is not None and r > 70:
            kind, direction = "rsi_overbought", Direction.SHORT
        elif price > max(highs[i - 20:i]):
            kind, direction = "breakout_high", Direction.LONG
        elif price < min(lows[i - 20:i]):
            kind, direction = "breakout_low", Direction.SHORT

        if not direction:
            continue
        last_i = i
        sign = direction.sign
        stop = price - sign * stop_mult * a
        tp = price + sign * tp_mult * a
        if stop <= 0:
            continue
        ts = datetime.fromtimestamp(candles[i]["time"], tz=timezone.utc)
        r_disp = r if r is not None else 50.0
        signals.append(Signal(
            symbol=sym,
            direction=direction,
            entry=round(price, 8),
            stop_loss=round(stop, 8),
            take_profits=[round(tp, 8)],
            leverage=2,
            confidence=0.82,
            timestamp=ts,
            source=source,
            author=source,
            raw_text=f"{sym} {direction.value.lower()} {kind} @ {price:.6f} "
                     f"RSI {r_disp:.1f} ATR {a:.6f}",
        ))
    return signals


class TechnicalSignalSource(SignalSource):
    name = "technical"

    def __init__(
        self,
        symbols: List[str],
        interval: str = "15m",
        limit: int = 200,
        cooldown_bars: int = 6,
    ) -> None:
        self.symbols = symbols
        self.interval, self.limit, self.cooldown_bars = interval, limit, cooldown_bars
        self._last_ts: Dict[str, int] = {}

    def poll(self) -> List[Signal]:
        out: List[Signal] = []
        for symbol in self.symbols:
            try:
                candles = fetch_ohlcv(symbol, self.interval, self.limit)
            except Exception as exc:
                log.debug("OHLCV %s failed: %s", symbol, exc)
                continue
            if not candles:
                continue
            newest = candles[-1]["time"]
            if symbol not in self._last_ts:  # don't replay history on first poll
                self._last_ts[symbol] = newest
                continue
            if newest <= self._last_ts[symbol]:
                continue
            self._last_ts[symbol] = newest
            for sig in compute_signals(candles, symbol, self.cooldown_bars):
                if sig.timestamp.timestamp() > newest - 3600:  # recent signals only
                    out.append(sig)
        if out:
            log.info("Technical source: %d new signal(s)", len(out))
        return out
