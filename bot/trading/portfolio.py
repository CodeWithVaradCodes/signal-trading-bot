"""Simulated portfolio: cash, positions, realized trades and equity curve."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from bot.models import Direction, EquityPoint, Position, Trade, new_id, utcnow


class Portfolio:
    def __init__(self, starting_balance: float, quote: str = "USDT") -> None:
        self.starting_balance = float(starting_balance)
        self.cash = float(starting_balance)
        self.quote = quote
        self.positions: Dict[str, Position] = {}
        self.trades: List[Trade] = []
        self.equity_curve: List[EquityPoint] = []
        self.clock = utcnow  # overridable for historical replay

    # ---- accounting -------------------------------------------------------
    def locked_margin(self) -> float:
        return sum(p.margin for p in self.positions.values())

    def unrealized_pnl(self, prices: Dict[str, float]) -> float:
        total = 0.0
        for p in self.positions.values():
            price = prices.get(p.symbol, p.entry_price)
            total += p.unrealized_pnl(price)
        return total

    def equity(self, prices: Optional[Dict[str, float]] = None) -> float:
        prices = prices or {}
        return self.cash + self.locked_margin() + self.unrealized_pnl(prices)

    def record_equity(self, prices: Optional[Dict[str, float]] = None) -> EquityPoint:
        point = EquityPoint(self.clock(), self.equity(prices))
        self.equity_curve.append(point)
        if len(self.equity_curve) > 5000:
            self.equity_curve = self.equity_curve[-5000:]
        return point

    # ---- position lifecycle -----------------------------------------------
    def open_position(
        self,
        symbol: str,
        direction: Direction,
        entry_price: float,
        quantity: float,
        leverage: int,
        stop_loss: float,
        take_profits: List[float],
        fee_pct: float,
        signal_id: Optional[str] = None,
        source: str = "unknown",
    ) -> Position:
        notional = entry_price * quantity
        margin = notional / max(1, leverage)
        fee = notional * (fee_pct / 100.0)
        # The entry fee is booked on the trade at close (see close_position /
        # reduce_position), so it is not deducted here to keep
        # sum(trade.pnl) == final_equity - starting_balance.
        self.cash -= margin
        pos = Position(
            id=new_id("pos_"),
            symbol=symbol,
            direction=direction,
            entry_price=entry_price,
            quantity=quantity,
            notional=notional,
            margin=margin,
            leverage=leverage,
            stop_loss=stop_loss,
            take_profits=list(take_profits),
            opened_at=self.clock(),
            signal_id=signal_id,
            source=source,
            fee_paid=fee,
            highest_price=entry_price,
            lowest_price=entry_price,
            initial_risk=abs(entry_price - stop_loss) * quantity,
        )
        self.positions[pos.id] = pos
        return pos

    def close_position(
        self,
        position: Position,
        exit_price: float,
        reason: str,
        fee_pct: float,
    ) -> Trade:
        gross = (exit_price - position.entry_price) * position.quantity * position.direction.sign
        exit_fee = exit_price * position.quantity * (fee_pct / 100.0)
        fees = position.fee_paid + exit_fee
        net = gross - fees
        self.cash += position.margin + net
        trade = Trade(
            id=new_id("trd_"),
            symbol=position.symbol,
            direction=position.direction,
            entry_price=position.entry_price,
            exit_price=exit_price,
            quantity=position.quantity,
            notional=position.notional,
            entry_time=position.opened_at,
            exit_time=self.clock(),
            pnl=net,
            pnl_pct=(net / position.margin * 100.0) if position.margin else 0.0,
            fees=fees,
            reason=reason,
            signal_id=position.signal_id,
            source=position.source,
            r_multiple=(net / position.initial_risk) if position.initial_risk else 0.0,
        )
        self.trades.append(trade)
        self.positions.pop(position.id, None)
        return trade

    def reduce_position(
        self,
        position: Position,
        exit_price: float,
        fraction: float,
        reason: str,
        fee_pct: float,
    ) -> Trade:
        """Close a fraction of a position (used for staged take-profits)."""
        fraction = min(max(float(fraction), 0.0), 1.0)
        qty = position.quantity * fraction
        notional_closed = exit_price * qty
        margin_closed = position.margin * fraction
        gross = (exit_price - position.entry_price) * qty * position.direction.sign
        exit_fee = notional_closed * (fee_pct / 100.0)
        entry_fee_portion = position.fee_paid * fraction

        self.cash += margin_closed + gross - exit_fee - entry_fee_portion
        trade = Trade(
            id=new_id("trd_"),
            symbol=position.symbol,
            direction=position.direction,
            entry_price=position.entry_price,
            exit_price=exit_price,
            quantity=qty,
            notional=notional_closed,
            entry_time=position.opened_at,
            exit_time=self.clock(),
            pnl=gross - (entry_fee_portion + exit_fee),
            pnl_pct=((gross - (entry_fee_portion + exit_fee)) / margin_closed * 100.0) if margin_closed else 0.0,
            fees=entry_fee_portion + exit_fee,
            reason=reason,
            signal_id=position.signal_id,
            source=position.source,
            r_multiple=((gross - (entry_fee_portion + exit_fee)) / (position.initial_risk * fraction)) if position.initial_risk else 0.0,
        )
        self.trades.append(trade)

        position.initial_risk -= position.initial_risk * fraction
        position.quantity -= qty
        position.notional -= notional_closed
        position.margin -= margin_closed
        position.fee_paid -= entry_fee_portion
        if position.quantity <= 1e-12:
            self.positions.pop(position.id, None)
        return trade

    # ---- stats ------------------------------------------------------------
    def stats(self, prices: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        wins = [t for t in self.trades if t.won]
        losses = [t for t in self.trades if not t.won]
        gross_profit = sum(t.pnl for t in wins)
        gross_loss = abs(sum(t.pnl for t in losses))
        eq = self.equity(prices)
        return {
            "equity": round(eq, 4),
            "cash": round(self.cash, 4),
            "starting_balance": self.starting_balance,
            "total_return_pct": round((eq / self.starting_balance - 1) * 100, 4) if self.starting_balance else 0.0,
            "open_positions": len(self.positions),
            "closed_trades": len(self.trades),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate_pct": round(len(wins) / len(self.trades) * 100, 2) if self.trades else 0.0,
            "profit_factor": round(gross_profit / gross_loss, 3) if gross_loss else (float("inf") if gross_profit else 0.0),
            "total_fees": round(sum(t.fees for t in self.trades), 4),
            "unrealized_pnl": round(self.unrealized_pnl(prices or {}), 4),
        }

    # ---- persistence -------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return {
            "starting_balance": self.starting_balance,
            "cash": self.cash,
            "quote": self.quote,
            "positions": [p.to_dict() for p in self.positions.values()],
            "trades": [t.to_dict() for t in self.trades],
            "equity_curve": [e.to_dict() for e in self.equity_curve],
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Portfolio":
        p = cls(float(d.get("starting_balance", 10000.0)), d.get("quote", "USDT"))
        p.cash = float(d.get("cash", p.cash))
        p.positions = {x["id"]: Position.from_dict(x) for x in (d.get("positions") or [])}
        p.trades = [Trade.from_dict(x) for x in (d.get("trades") or [])]
        p.equity_curve = [EquityPoint.from_dict(x) for x in (d.get("equity_curve") or [])]
        return p
