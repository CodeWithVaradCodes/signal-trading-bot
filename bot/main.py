"""CLI entry point and orchestration loop.

    python -m bot.main --source mock --once
    python -m bot.main --source file --poll 30
    python -m bot.main --source x --poll 60
    python -m bot.main --source webhook --webhook-port 8787
    python -m bot.dashboard --with-bot --source mock
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from typing import List, Optional

from bot import __version__
from bot.config import Config
from bot.market.data import PriceFeed
from bot.signals.base import SignalSource
from bot.signals.feed import FileSignalSource
from bot.signals.mock import MockSignalSource
from bot.signals.reddit import RedditSignalSource
from bot.signals.rss import RSSSignalSource
from bot.signals.stocktwits import StockTwitsSignalSource
from bot.signals.technical import TechnicalSignalSource
from bot.signals.webhook import WebhookSignalSource
from bot.signals.x_com import XSignalSource
from bot.storage.store import StateStore
from bot.trading.engine import PaperTradingEngine
from bot.utils.logger import get_logger, setup_logger

log = get_logger("bot")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="signal-trading-bot",
        description="Paper-trade crypto signals from X.com, a local feed, a webhook or a mock generator, using real live prices.",
    )
    p.add_argument("--config", default=None, help="path to config.json (default: ./config.json)")
    p.add_argument("--mode", choices=["paper", "live"], default=None, help="default: paper")
    p.add_argument("--source",
                   default="stocktwits", help="default: stocktwits; comma-separated list to combine sources (e.g. stocktwits,technical)")
    p.add_argument("--symbols", default=None, help="comma-separated universe, e.g. BTCUSDT,ETHUSDT")
    p.add_argument("--balance", type=float, default=None, help="starting simulated balance")
    p.add_argument("--risk", type=float, default=None, help="risk per trade in %% of equity")
    p.add_argument("--poll", type=int, default=None, help="poll interval in seconds")
    p.add_argument("--once", action="store_true", help="run one cycle and exit")
    p.add_argument("--mock-interval", type=float, default=20.0, help="seconds between mock signals")
    p.add_argument("--webhook-port", type=int, default=None)
    p.add_argument("--reset-state", action="store_true", help="ignore saved portfolio state")
    p.add_argument("--i-understand-live-trading", action="store_true", help="required for live mode")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def apply_overrides(cfg: Config, args: argparse.Namespace) -> Config:
    if args.mode:
        cfg.mode = args.mode
    if args.symbols:
        cfg.symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    if args.balance is not None:
        cfg.starting_balance = args.balance
    if args.risk is not None:
        cfg.risk_per_trade_pct = args.risk
    if args.poll is not None:
        cfg.poll_seconds = args.poll
    if args.webhook_port is not None:
        cfg.webhook_port = args.webhook_port
    return cfg


def build_sources(cfg: Config, args: argparse.Namespace) -> List[SignalSource]:
    sources: List[SignalSource] = []
    choice = args.source
    if choice == "all":
        choices = ["technical", "stocktwits", "rss", "x", "reddit", "file", "webhook", "mock"]
    else:
        choices = [c.strip() for c in choice.split(",") if c.strip()]
    valid = {"technical", "stocktwits", "rss", "x", "reddit", "file", "webhook", "mock", "all"}
    for c in choices:
        if c not in valid:
            raise ValueError(f"unknown source: {c}")
    for c in choices:
        if c in ("technical", "all"):
            sources.append(TechnicalSignalSource(cfg.symbols, interval="15m", limit=200))
        elif c == "stocktwits":
            sources.append(StockTwitsSignalSource(cfg.symbols, limit=40))
        elif c == "rss":
            sources.append(RSSSignalSource(cfg.symbols))
        elif c == "x":
            sources.append(XSignalSource(query=cfg.x_query))
        elif c == "reddit":
            sources.append(RedditSignalSource())
        elif c == "file":
            sources.append(FileSignalSource(cfg.signal_file))
        elif c == "webhook":
            wh = WebhookSignalSource(cfg.webhook_port)
            wh.start()
            sources.append(wh)
        elif c == "mock":
            sources.append(MockSignalSource(cfg.symbols, interval=args.mock_interval))
    return sources


def build_engine(cfg: Config, reset_state: bool = False) -> PaperTradingEngine:
    store = StateStore(cfg.state_file)
    if reset_state:
        store.save({"portfolio": {}, "seen_signals": [], "last_trade_ts": {}, "signal_log": []})
    return PaperTradingEngine(cfg, PriceFeed(), store)


def check_live_gate(cfg: Config, args: argparse.Namespace) -> None:
    """Live execution is locked. Fail closed unless every gate is satisfied."""
    problems = []
    if not args.i_understand_live_trading:
        problems.append("missing --i-understand-live-trading")
    if not cfg.live.get("allow_live_trading"):
        problems.append("config.json -> live.allow_live_trading is not true")
    if not (os.getenv("BINANCE_API_KEY") and os.getenv("BINANCE_API_SECRET")):
        problems.append("BINANCE_API_KEY / BINANCE_API_SECRET not set")
    if problems:
        log.critical("LIVE MODE REFUSED: %s", "; ".join(problems))
        log.critical("Stay in paper mode: python -m bot.main --source file")
        raise SystemExit(2)
    log.critical("LIVE GATES PASSED, but no live execution adapter is wired in this build. "
                 "Wire your broker adapter in bot/trading/engine.py before trading real funds. Exiting.")
    raise SystemExit(2)


def run_cycle(feed: PriceFeed, engine: PaperTradingEngine, sources: List[SignalSource], cycle: int) -> None:
    """Poll sources, act on signals, manage positions, record and persist state."""
    new_signals = []
    for source in sources:
        try:
            new_signals.extend(source.poll())
        except Exception as exc:
            log.warning("Source %s poll failed: %s", source.name, exc)

    for signal in new_signals:
        log.info("SIGNAL [%s] %s %s | conf %.2f | %s",
                 signal.source, signal.symbol, signal.direction.value,
                 signal.confidence, signal.raw_text[:110])
        engine.on_signal(signal)

    engine.update_positions()
    engine.portfolio.record_equity(
        feed.get_prices(list({p.symbol for p in engine.portfolio.positions.values()}))
    )
    engine.persist()

    stats = engine.summary()
    log.info("CYCLE %d | equity %.2f (%+.2f%%) | open %d | trades %d | win %.1f%%",
             cycle, stats["equity"], stats["total_return_pct"], stats["open_positions"],
             stats["closed_trades"], stats["win_rate_pct"])


def run_bot(
    cfg: Config,
    feed: PriceFeed,
    engine: PaperTradingEngine,
    sources: List[SignalSource],
    once: bool = False,
    stop_event: Optional[threading.Event] = None,
) -> None:
    """Continuous trading loop (also used by the dashboard's background thread)."""
    cycle = 0
    try:
        while True:
            if stop_event is not None and stop_event.is_set():
                break
            cycle += 1
            run_cycle(feed, engine, sources, cycle)
            if once:
                break
            if stop_event is not None:
                if stop_event.wait(max(1, cfg.poll_seconds)):
                    break
            else:
                time.sleep(max(1, cfg.poll_seconds))
    except KeyboardInterrupt:
        log.info("Stopped by user. State saved.")
    finally:
        for source in sources:
            source.close()
        engine.persist()


def main(argv=None) -> None:
    args = build_parser().parse_args(argv)
    cfg = Config.load(args.config)
    cfg = apply_overrides(cfg, args)
    setup_logger(cfg.log_level)

    log.info("Signal Trading Bot v%s — mode=%s source=%s", __version__, cfg.mode, args.source)
    if cfg.mode == "live":
        check_live_gate(cfg, args)

    feed = PriceFeed()
    engine = build_engine(cfg, reset_state=args.reset_state)

    probe = cfg.symbols[0] if cfg.symbols else "BTCUSDT"
    try:
        log.info("Live data check: %s = %.8f", probe, feed.get_price(probe))
    except Exception as exc:
        log.error("Live market data unavailable (%s). The bot needs internet access to price paper trades.", exc)

    sources = build_sources(cfg, args)
    log.info("Active signal sources: %s", ", ".join(s.name for s in sources) or "none")
    run_bot(cfg, feed, engine, sources, once=args.once)


if __name__ == "__main__":
    main()
