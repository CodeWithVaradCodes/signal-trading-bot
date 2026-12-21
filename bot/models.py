"""Domain models: signals, positions and closed trades."""

from __future__ import annotations

import itertools
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:12]}"


class Direction(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"

    @property
    def sign(self) -> int:
        return 1 if self is Direction.LONG else -1

    @classmethod
    def parse(cls, value: Any) -> "Direction":
        v = str(value).upper()
        if v in {"SHORT", "SELL", "BEARISH", "BEAR", "PUT", "-1"}:
            return cls.SHORT
        return cls.LONG


class SignalStatus(str, Enum):
    NEW = "NEW"
    OPENED = "OPENED"
    REJECTED = "REJECTED"
    IGNORED = "IGNORED"
    EXPIRED = "EXPIRED"


@dataclass
class Signal:
    """A parsed trading signal ready for the risk/execution engine."""

    symbol: str
    direction: Direction
    raw_text: str
    source: str = "unknown"
    author: Optional[str] = None
    url: Optional[str] = None
    entry: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profits: List[float] = field(default_factory=list)
    leverage: int = 1
    confidence: float = 0.0
    timestamp: datetime = field(default_factory=utcnow)
    status: SignalStatus = SignalStatus.NEW
    id: str = field(default_factory=lambda: new_id("sig_"))
    reject_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "symbol": self.symbol,
            "direction": self.direction.value,
            "raw_text": self.raw_text,
            "source": self.source,
            "author": self.author,
            "url": self.url,
            "entry": self.entry,
            "stop_loss": self.stop_loss,
            "take_profits": self.take_profits,
            "leverage": self.leverage,
            "confidence": round(self.confidence, 3),
            "timestamp": self.timestamp.isoformat(),
            "status": self.status.value,
            "reject_reason": self.reject_reason,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Signal":
        ts = d.get("timestamp")
        return cls(
            id=d.get("id", new_id("sig_")),
            symbol=str(d["symbol"]).upper(),
            direction=Direction.parse(d.get("direction", "LONG")),
            raw_text=d.get("raw_text", ""),
            source=d.get("source", "unknown"),
            author=d.get("author"),
            url=d.get("url"),
            entry=d.get("entry"),
            stop_loss=d.get("stop_loss"),
            take_profits=list(d.get("take_profits") or []),
            leverage=int(d.get("leverage") or 1),
            confidence=float(d.get("confidence") or 0.0),
            timestamp=datetime.fromisoformat(ts) if ts else utcnow(),
            status=SignalStatus(d.get("status", SignalStatus.NEW.value)),
            reject_reason=d.get("reject_reason"),
        )


@dataclass
class Position:
    """An open simulated position."""

    id: str
    symbol: str
    direction: Direction
    entry_price: float
    quantity: float          # units of the base asset (e.g. BTC)
    notional: float          # entry_price * quantity, in quote asset
    margin: float            # capital locked for this position (notional / leverage)
    leverage: int
    stop_loss: float
    take_profits: List[float]
    opened_at: datetime
    signal_id: Optional[str] = None
    source: str = "unknown"
    fee_paid: float = 0.0
    tp_index: int = 0        # how many take-profit targets were hit
    highest_price: float = 0.0
    lowest_price: float = 0.0
    initial_risk: float = 0.0

    def unrealized_pnl(self, price: float) -> float:
        return (price - self.entry_price) * self.quantity * self.direction.sign

    def unrealized_pnl_pct(self, price: float) -> float:
        return (self.unrealized_pnl(price) / self.notional * 100.0) if self.notional else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "symbol": self.symbol,
            "direction": self.direction.value,
            "entry_price": self.entry_price,
            "quantity": self.quantity,
            "notional": self.notional,
            "margin": self.margin,
            "leverage": self.leverage,
            "stop_loss": self.stop_loss,
            "take_profits": self.take_profits,
            "opened_at": self.opened_at.isoformat(),
            "signal_id": self.signal_id,
            "source": self.source,
            "fee_paid": self.fee_paid,
            "tp_index": self.tp_index,
            "highest_price": self.highest_price,
            "lowest_price": self.lowest_price,
            "initial_risk": self.initial_risk,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Position":
        return cls(
            id=d["id"],
            symbol=d["symbol"],
            direction=Direction.parse(d.get("direction", "LONG")),
            entry_price=float(d["entry_price"]),
            quantity=float(d["quantity"]),
            notional=float(d["notional"]),
            margin=float(d.get("margin", float(d["notional"]) / max(1, int(d.get("leverage", 1))))),
            leverage=int(d.get("leverage", 1)),
            stop_loss=float(d["stop_loss"]),
            take_profits=[float(x) for x in (d.get("take_profits") or [])],
            opened_at=datetime.fromisoformat(d["opened_at"]),
            signal_id=d.get("signal_id"),
            source=d.get("source", "unknown"),
            fee_paid=float(d.get("fee_paid", 0.0)),
            tp_index=int(d.get("tp_index", 0)),
            highest_price=float(d.get("highest_price", 0.0)),
            lowest_price=float(d.get("lowest_price", 0.0)),
            initial_risk=float(d.get("initial_risk", 0.0)),
        )


@dataclass
class Trade:
    """A closed trade record."""

    id: str
    symbol: str
    direction: Direction
    entry_price: float
    exit_price: float
    quantity: float
    notional: float
    entry_time: datetime
    exit_time: datetime
    pnl: float
    pnl_pct: float
    fees: float
    reason: str
    signal_id: Optional[str] = None
    source: str = "unknown"
    r_multiple: float = 0.0

    @property
    def won(self) -> bool:
        return self.pnl > 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "symbol": self.symbol,
            "direction": self.direction.value,
            "entry_price": self.entry_price,
            "exit_price": self.exit_price,
            "quantity": self.quantity,
            "notional": self.notional,
            "entry_time": self.entry_time.isoformat(),
            "exit_time": self.exit_time.isoformat(),
            "pnl": self.pnl,
            "pnl_pct": self.pnl_pct,
            "fees": self.fees,
            "reason": self.reason,
            "signal_id": self.signal_id,
            "source": self.source,
            "r_multiple": round(self.r_multiple, 4),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Trade":
        return cls(
            id=d["id"],
            symbol=d["symbol"],
            direction=Direction.parse(d.get("direction", "LONG")),
            entry_price=float(d["entry_price"]),
            exit_price=float(d["exit_price"]),
            quantity=float(d["quantity"]),
            notional=float(d["notional"]),
            entry_time=datetime.fromisoformat(d["entry_time"]),
            exit_time=datetime.fromisoformat(d["exit_time"]),
            pnl=float(d["pnl"]),
            pnl_pct=float(d["pnl_pct"]),
            fees=float(d.get("fees", 0.0)),
            reason=d.get("reason", "unknown"),
            signal_id=d.get("signal_id"),
            source=d.get("source", "unknown"),
            r_multiple=float(d.get("r_multiple", 0.0)),
        )


@dataclass
class EquityPoint:
    timestamp: datetime
    equity: float

    def to_dict(self) -> Dict[str, Any]:
        return {"timestamp": self.timestamp.isoformat(), "equity": round(self.equity, 4)}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "EquityPoint":
        return cls(
            timestamp=datetime.fromisoformat(d["timestamp"]),
            equity=float(d["equity"]),
        )


# Stable id generator counter helper (kept separate from uuid ids above).
_counter = itertools.count(1)
