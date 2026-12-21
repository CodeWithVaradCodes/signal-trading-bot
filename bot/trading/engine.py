"""Paper trading engine: validation, sizing, execution and position management."""

from __future__ import annotations

import functools
import hashlib
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional

from bot.config import Config
from bot.market.crypto import CryptoUniverse
from bot.market.data import PriceFeed, normalize_symbol
from bot.models import Direction, Signal, SignalStatus, Trade
from bot.storage.store import StateStore
from bot.trading.portfolio import Portfolio
from bot.utils.logger import get_logger

log = get_logger("bot.engine")


def _locked(fn):
    """Serialize engine mutations between the trading loop and the dashboard."""
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return fn(self, *args, **kwargs)
    return wrapper


@dataclass
class Rejection:
    signal: Signal
    reason: str


class PaperTradingEngine:
    """Simulates fills using real live prices. No orders reach an exchange."""

    def __init__(self, config: Config, feed: PriceFeed, store: Optional[StateStore] = None) -> None:
        self.config = config
        self.feed = feed
        self.store = store
        self.universe = CryptoUniverse(online=getattr(config, "crypto_universe_online", False))
        if self.universe.online:
            try:
                self.universe.refresh()
            except Exception:
                pass
        self.clock = time.time
        self._lock = threading.RLock()
        state = store.load() if store else {}
        self.portfolio = Portfolio.from_dict(state["portfolio"]) if state.get("portfolio") else \
            Portfolio(config.starting_balance, config.quote)
        self.seen_signals: set[str] = set(state.get("seen_signals", []))
        self.last_trade_ts: Dict[str, float] = dict(state.get("last_trade_ts", {}))
        self.rejections: List[Rejection] = []
        self.signal_log: List[Signal] = [Signal.from_dict(x) for x in (state.get("signal_log") or [])]

    # ---- persistence -------------------------------------------------------
    def persist(self) -> None:
        if not self.store:
            return
        self.store.save({
            "portfolio": self.portfolio.to_dict(),
            "seen_signals": list(self.seen_signals)[-5000:],
            "last_trade_ts": self.last_trade_ts,
            "signal_log": [s.to_dict() for s in self.signal_log[-200:]],
        })

    # ---- helpers -----------------------------------------------------------
    def _fill_price(self, price: float, direction: Direction, is_entry: bool, salt: str = "") -> float:
        slip = self.config.slippage_pct / 100.0
        if not salt:
            salt = direction.value + ("entry" if is_entry else "exit")
        digest = hashlib.md5(salt.encode()).hexdigest()
        frac = (int(digest[:8], 16) % 10000) / 10000.0
        slip_amt = slip * frac
        if is_entry:
            return price * (1 + slip_amt) if direction is Direction.LONG else price * (1 - slip_amt)
        return price * (1 - slip_amt) if direction is Direction.LONG else price * (1 + slip_amt)

    def _valid_stop(self, direction: Direction, stop: float, price: float) -> bool:
        return stop < price if direction is Direction.LONG else stop > price

    def validate(self, signal: Signal) -> Optional[str]:
        if signal.status != SignalStatus.NEW:
            return "already processed"
        if signal.confidence < self.config.min_confidence:
            return f"confidence {signal.confidence:.2f} < {self.config.min_confidence}"
        # Crypto only: equities, forex and unknown tickers are rejected here.
        crypto_symbol = self.universe.resolve(signal.symbol, self.config.quote)
        if not crypto_symbol:
            return f"'{signal.symbol}' is not a crypto asset — crypto only"
        symbol = crypto_symbol
        if self.config.blacklist and symbol in {normalize_symbol(s) for s in self.config.blacklist}:
            return "symbol blacklisted"
        allowed = {normalize_symbol(s) for s in self.config.symbols}
        if allowed and symbol not in allowed:
            return f"symbol {symbol} not in configured universe"
        if signal.id in self.seen_signals:
            return "duplicate signal"
        age = self.clock() - signal.timestamp.timestamp()
        if age > self.config.signal_expiry_seconds:
            return "signal expired"
        if len(self.portfolio.positions) >= self.config.max_open_positions:
            return "max open positions reached"
        # Opposite-direction signal on a symbol we already hold = exit signal.
        return None

    # ---- signal handling ----------------------------------------------------
    @_locked
    def on_signal(self, signal: Signal) -> bool:
        """Validate and act on one signal. Returns True if a position was opened."""
        self.signal_log.append(signal)
        if len(self.signal_log) > 1000:
            self.signal_log = self.signal_log[-1000:]
        reason = self.validate(signal)
        if reason:
            signal.status = SignalStatus.REJECTED
            signal.reject_reason = reason
            self.rejections.append(Rejection(signal, reason))
            log.info("REJECT %s %s %s — %s", signal.symbol, signal.direction.value, signal.source, reason)
            return False

        self.seen_signals.add(signal.id)
        symbol = self.universe.resolve(signal.symbol, self.config.quote) or \
            normalize_symbol(signal.symbol, self.config.quote)

        # Exit signal: opposite direction closes any open position on the symbol.
        for pos in list(self.portfolio.positions.values()):
            if pos.symbol == symbol and pos.direction != signal.direction:
                try:
                    price = self.feed.get_price(symbol)
                    trade = self.portfolio.close_position(
                        pos, self._fill_price(price, pos.direction, False, salt=signal.id or pos.id),
                        f"exit signal from {signal.source}", self.config.fee_pct,
                    )
                    log.info("EXIT  %s %s @ %.8f  PnL %+.2f (%s)", symbol,
                             pos.direction.value, trade.exit_price, trade.pnl, trade.reason)
                except Exception as exc:
                    log.warning("Could not close %s on exit signal: %s", symbol, exc)

        # Cooldown after the most recent trade on this symbol.
        last = self.last_trade_ts.get(symbol, 0.0)
        if self.clock() - last < self.config.cooldown_per_symbol_seconds:
            signal.status = SignalStatus.REJECTED
            signal.reject_reason = "symbol cooldown"
            return False

        try:
            raw_price = self.feed.get_price(symbol)
        except Exception as exc:
            signal.status = SignalStatus.REJECTED
            signal.reject_reason = f"no live price: {exc}"
            log.warning("No live price for %s: %s", symbol, exc)
            return False

        entry = self._fill_price(raw_price, signal.direction, True, salt=signal.id)

        # Stop loss: prefer signal value if it is on the correct side of entry.
        stop = signal.stop_loss
        if stop is None or not self._valid_stop(signal.direction, stop, entry):
            stop_pct = self.config.default_stop_pct / 100.0
            stop = entry * (1 - stop_pct) if signal.direction is Direction.LONG else entry * (1 + stop_pct)
        risk_per_unit = abs(entry - stop)
        if risk_per_unit <= 0:
            signal.status = SignalStatus.REJECTED
            signal.reject_reason = "invalid stop distance"
            return False

        # Take profits: keep only targets on the profitable side.
        tps = [tp for tp in signal.take_profits if self._valid_tp(signal.direction, tp, entry)]
        if not tps:
            tp_pct = self.config.default_take_profit_pct / 100.0
            tps = [entry * (1 + tp_pct) if signal.direction is Direction.LONG else entry * (1 - tp_pct)]

        # Position sizing from account risk, exposure cap and available margin.
        equity = self.portfolio.equity({symbol: raw_price})
        risk_amount = equity * (self.config.risk_per_trade_pct / 100.0)
        qty = risk_amount / risk_per_unit

        exposure_used = sum(p.notional for p in self.portfolio.positions.values())
        exposure_cap = equity * (self.config.max_exposure_pct / 100.0)
        max_notional = max(0.0, exposure_cap - exposure_used)
        qty = min(qty, max_notional / entry if entry else 0.0)

        leverage = max(1, min(125, signal.leverage or 1))
        buying_power = max(0.0, self.portfolio.cash) * leverage
        qty = min(qty, buying_power / entry if entry else 0.0)

        # Minimum notional avoids dust positions.
        if qty * entry < 10.0:
            signal.status = SignalStatus.REJECTED
            signal.reject_reason = "position too small"
            log.info("REJECT %s — position too small (qty %.6f)", symbol, qty)
            return False

        pos = self.portfolio.open_position(
            symbol=symbol,
            direction=signal.direction,
            entry_price=entry,
            quantity=qty,
            leverage=leverage,
            stop_loss=stop,
            take_profits=tps,
            fee_pct=self.config.fee_pct,
            signal_id=signal.id,
            source=signal.source,
        )
        self.last_trade_ts[symbol] = self.clock()
        signal.status = SignalStatus.OPENED
        log.info("OPEN  %s %-5s qty %.6f @ %.8f | SL %.8f | TP %s | %dx | %s",
                 symbol, pos.direction.value, qty, entry, stop,
                 "/".join(f"{t:.8f}" for t in tps), leverage, signal.source)
        self.persist()
        return True

    @staticmethod
    def _valid_tp(direction: Direction, tp: float, entry: float) -> bool:
        return tp > entry if direction is Direction.LONG else tp < entry

    # ---- position management ----------------------------------------------
    @_locked
    def update_positions(self) -> List[Trade]:
        """Poll live prices and close/trim positions whose SL/TP was reached."""
        if not self.portfolio.positions:
            return []
        symbols = list({p.symbol for p in self.portfolio.positions.values()})
        prices = self.feed.get_prices(symbols)
        closed: List[Trade] = []

        for pos in list(self.portfolio.positions.values()):
            price = prices.get(pos.symbol)
            if price is None:
                continue
            pos.highest_price = max(pos.highest_price, price)
            pos.lowest_price = min(pos.lowest_price, price) or price

            # Stop loss first (conservative when SL and TP are both touched).
            hit_sl = (pos.direction is Direction.LONG and price <= pos.stop_loss) or \
                     (pos.direction is Direction.SHORT and price >= pos.stop_loss)
            if hit_sl:
                fill = self._fill_price(pos.stop_loss, pos.direction, False, salt=f"{pos.symbol}:{pos.id}")
                trade = self.portfolio.close_position(pos, fill, "stop_loss", self.config.fee_pct)
                closed.append(trade)
                log.warning("STOP  %s %s @ %.8f  PnL %+.2f", pos.symbol,
                            pos.direction.value, trade.exit_price, trade.pnl)
                self.last_trade_ts[pos.symbol] = self.clock()
                continue

            # Staged take-profits: close an equal slice at each reached target.
            while pos.id in self.portfolio.positions and pos.tp_index < len(pos.take_profits):
                tp = pos.take_profits[pos.tp_index]
                hit = (pos.direction is Direction.LONG and price >= tp) or \
                      (pos.direction is Direction.SHORT and price <= tp)
                if not hit:
                    break
                remaining = len(pos.take_profits) - pos.tp_index
                fraction = 1.0 / remaining
                fill = self._fill_price(tp, pos.direction, False, salt=f"{pos.symbol}:{pos.id}")
                trade = self.portfolio.reduce_position(
                    pos, fill, fraction, f"take_profit_{pos.tp_index + 1}", self.config.fee_pct,
                )
                closed.append(trade)
                log.info("TP%d   %s %s @ %.8f  PnL %+.2f", pos.tp_index + 1,
                         pos.symbol, pos.direction.value, trade.exit_price, trade.pnl)
                pos.tp_index += 1
                # Move stop to break-even after the first target is banked.
                if pos.tp_index == 1 and pos.id in self.portfolio.positions:
                    pos.stop_loss = pos.entry_price

        if closed:
            self.persist()
        return closed

    def summary(self) -> Dict[str, object]:
        prices = self.feed.get_prices(list({p.symbol for p in self.portfolio.positions.values()}))
        return self.portfolio.stats(prices)

    @_locked
    def snapshot(self, extra_symbols: Optional[List[str]] = None) -> Dict[str, object]:
        """Thread-safe state snapshot for the dashboard."""
        symbols = {p.symbol for p in self.portfolio.positions.values()}
        symbols.update(extra_symbols or [])
        prices = self.feed.get_prices(sorted(symbols))
        return {
            "stats": self.portfolio.stats(prices),
            "positions": [p.to_dict() for p in reversed(list(self.portfolio.positions.values()))],
            "trades": [t.to_dict() for t in reversed(self.portfolio.trades[-100:])],
            "equity_curve": [e.to_dict() for e in self.portfolio.equity_curve[-300:]],
            "signals": [s.to_dict() for s in reversed(self.signal_log[-250:])],
            "prices": prices,
            "rejections": [
                {"symbol": r.signal.symbol, "reason": r.reason, "source": r.signal.source}
                for r in reversed(self.rejections[-20:])
            ],
        }
