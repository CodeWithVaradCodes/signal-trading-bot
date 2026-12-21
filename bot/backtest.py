"""Historical backtest: replay a set of real signals against real candle data.

Signals are derived with `bot.signals.technical.compute_signals` from real
OHLCV (Binance/Kraken/Coinbase) and replayed through the same paper engine,
so sizing, fees, slippage, SL/TP and risk rules are identical to live mode.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from bot.config import Config
from bot.market.ohlcv import fetch_ohlcv
from bot.models import Signal
from bot.signals.technical import compute_signals
from bot.trading.engine import PaperTradingEngine


class HistoricalFeed:
    """Feed that serves candle close prices as of a simulated current time."""

    def __init__(self, history: Dict[str, List[Dict]]) -> None:
        self.data = {s: sorted(c, key=lambda x: x["time"]) for s, c in history.items()}
        self._idx = {s: -1 for s in self.data}
        self.current_ts = 0

    def set_time(self, ts: float) -> None:
        self.current_ts = ts
        for s, candles in self.data.items():
            i = self._idx[s]
            while i + 1 < len(candles) and candles[i + 1]["time"] <= ts:
                i += 1
            self._idx[s] = i

    def get_price(self, symbol: str) -> float:
        if symbol not in self.data:
            raise KeyError(symbol)
        candles = self.data[symbol]
        i = self._idx.get(symbol, -1)
        if i < 0:
            i = 0
        return candles[min(i, len(candles) - 1)]["close"]

    def get_prices(self, symbols: List[str]) -> Dict[str, float]:
        return {s: self.get_price(s) for s in symbols if s in self.data}


def gather_history(symbols: List[str], interval: str = "1h", limit: int = 400) -> Dict[str, List[Dict]]:
    history: Dict[str, List[Dict]] = {}
    for sym in symbols:
        try:
            history[sym] = fetch_ohlcv(sym, interval, limit)
        except Exception as exc:
            print(f"  skip {sym}: {exc}")
    return history


def collect_signals(history: Dict[str, List[Dict]], max_signals: int = 250, cooldown_bars: int = 6) -> List[Signal]:
    signals: List[Signal] = []
    for sym, candles in history.items():
        signals.extend(compute_signals(candles, sym, cooldown_bars=cooldown_bars))
    signals.sort(key=lambda s: s.timestamp)
    if len(signals) > max_signals:
        signals = signals[-max_signals:]
    return signals


def all_timestamps(history: Dict[str, List[Dict]]) -> List[float]:
    ts = sorted({c["time"] for candles in history.values() for c in candles})
    return ts


def run_backtest(
    symbols: List[str],
    target_signals: int = 250,
    limit: int = 400,
    interval: str = "1h",
    config: Optional[Config] = None,
    check_every: int = 1,
) -> tuple[PaperTradingEngine, List[Signal]]:
    cfg = config or Config(
        symbols=symbols,
        risk_per_trade_pct=1.0,
        default_stop_pct=2.0,
        default_take_profit_pct=4.0,
        fee_pct=0.04,
        slippage_pct=0.02,
        signal_expiry_seconds=10 ** 9,  # historical signals are old
        cooldown_per_symbol_seconds=0,
        max_open_positions=5,
        max_exposure_pct=100.0,
    )
    cfg.symbols = symbols
    history = gather_history(symbols, interval, limit)
    signals = collect_signals(history, target_signals)
    print(f"Backtest: {len(signals)} signals over {len(history)} symbols")

    feed = HistoricalFeed(history)
    engine = PaperTradingEngine(cfg, feed, store=None)

    ts_list = all_timestamps(history)
    if not ts_list:
        raise RuntimeError("no candles")
    # Simulated clock.
    state = {"ts": ts_list[0]}
    engine.clock = lambda: state["ts"]
    engine.portfolio.clock = lambda: datetime.fromtimestamp(state["ts"], tz=timezone.utc)

    sig_iter = iter(signals)
    pending = next(sig_iter, None)
    for step, ts in enumerate(ts_list):
        state["ts"] = ts
        feed.set_time(ts)
        # Process all signals at (or before) this timestamp.
        while pending is not None and pending.timestamp.timestamp() <= ts:
            engine.on_signal(pending)
            pending = next(sig_iter, None)
        # Position management runs every bar (hourly) so exits land on
        # bar boundaries. Within a bar, stop-loss is applied before
        # take-profits (see PaperTradingEngine.update_positions).
        if check_every <= 1 or step % check_every == 0:
            engine.update_positions()
            engine.portfolio.record_equity(feed.get_prices(list({p.symbol for p in engine.portfolio.positions.values()})))

    # Close anything still open at the final simulated time.
    feed.set_time(ts_list[-1])
    for pos in list(engine.portfolio.positions.values()):
        try:
            price = feed.get_price(pos.symbol)
            engine.portfolio.close_position(pos, price, "end_of_backtest", cfg.fee_pct)
        except Exception:
            pass
    # Record the final equity so the last curve point matches the report.
    engine.portfolio.record_equity(feed.get_prices(symbols))

    return engine, signals


def finalize(engine: PaperTradingEngine) -> None:
    """Close any remaining open positions at their latest known price."""
    feed = engine.feed
    if isinstance(feed, HistoricalFeed):
        for pos in list(engine.portfolio.positions.values()):
            try:
                price = feed.get_price(pos.symbol)
                engine.portfolio.close_position(pos, price, "end_of_backtest", engine.config.fee_pct)
            except Exception:
                pass


DEFAULT_SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT",
    "ADAUSDT", "DOGEUSDT", "LINKUSDT", "AVAXUSDT",
]


def main(argv=None) -> None:
    import sys
    from bot.report import write_reports

    symbols = DEFAULT_SYMBOLS
    target = 250
    out_dir = "reports"
    limit = 1000
    interval = "1h"
    args = list(sys.argv[1:]) if argv is None else list(argv)
    i = 0
    while i < len(args):
        if args[i] == "--symbols":
            symbols = args[i + 1].split(",")
            i += 2
        elif args[i] == "--target":
            target = int(args[i + 1])
            i += 2
        elif args[i] == "--limit":
            limit = int(args[i + 1])
            i += 2
        elif args[i] == "--interval":
            interval = args[i + 1]
            i += 2
        elif args[i] == "--out":
            out_dir = args[i + 1]
            i += 2
        else:
            i += 1

    engine, signals = run_backtest(symbols, target_signals=target, limit=limit, interval=interval)
    files = write_reports(engine, out_dir=out_dir)
    print(f"Wrote report files to {out_dir}: {', '.join(files)}")
    print(f"Trades: {len(engine.portfolio.trades)}; Signals: {len(engine.signal_log)}")


if __name__ == "__main__":
    main()
