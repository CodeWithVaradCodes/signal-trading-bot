"""Parse informal trading-signal text into structured Signal objects.

The parser is deliberately conservative: it only returns a Signal when it can
identify both a symbol and a direction. Confidence reflects how many of the
other fields were found, and the engine can reject low-confidence signals.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from bot.models import Direction, Signal

_KNOWN = {
    "BTC", "ETH", "SOL", "XRP", "DOGE", "ADA", "BNB", "AVAX", "LINK", "TON",
    "DOT", "MATIC", "POL", "LTC", "TRX", "ATOM", "NEAR", "APT", "ARB", "OP",
    "SUI", "SHIB", "PEPE", "UNI", "AAVE", "INJ", "FET", "RNDR", "RENDER",
    "TAO", "GRT", "SAND", "MANA", "AXS", "ETC", "BCH", "FIL", "ICP", "HBAR",
    "ALGO", "VET", "EGLD", "FLOW", "CHZ", "CRV", "MKR", "LDO", "SNX",
    "COMP", "SUSHI", "YFI", "GALA", "ENJ", "BAT", "ZEC", "DASH", "XMR",
    "WIF", "BONK", "JUP", "PYTH", "SEI", "TIA", "STX", "IMX", "ONDO",
    "RUNE", "KAS", "TIA", "SEI", "ARB", "OP", "AAVE", "WLD", "SUI",
}

LONG_WORDS = [
    "long", "longed", "buy", "buying", "bought", "bullish", "bull",
    "accumulate", "moon", "call", "go long", "enter long",
]
SHORT_WORDS = [
    "short", "shorted", "sell", "selling", "sold", "bearish", "bear",
    "dump", "put", "go short", "enter short",
]

_NUM = r"\$?\d[\d,]*(?:\.\d+)?"
_SYMBOL_PATTERNS = [
    re.compile(r"\$([A-Za-z]{2,12})\b"),
    re.compile(r"#([A-Za-z]{2,12})\b"),
    re.compile(r"\b([A-Za-z]{2,12})\s*/\s*(USDT|USDC|BUSD|USD|BTC|ETH)\b", re.I),
    re.compile(r"\b([A-Za-z]{2,12})(USDT|USDC|BUSD)\b", re.I),
]

_LABEL_RE = re.compile(
    r"\b(entry|enter|at|around|@|open|long|short|buy|sell|sl|stop|stoploss|"
    r"stop loss|invalidation|invalid|below|under|tp|take profit|targets?|goal|moon|above|"
    r"leverage|lev)\b",
    re.I,
)


def _to_float(token: str) -> Optional[float]:
    try:
        return float(token.replace("$", "").replace(",", ""))
    except (ValueError, AttributeError):
        return None


def _first_symbol(text: str) -> Optional[str]:
    # Prefer explicit $/# mentions and pair notation.
    for pattern in _SYMBOL_PATTERNS[:3]:
        m = pattern.search(text)
        if m:
            base = m.group(1).upper()
            if pattern is not _SYMBOL_PATTERNS[2]:
                return base
            return f"{base}{m.group(2).upper()}"
    # Ticker concatenated with quote, e.g. BTCUSDT.
    m = _SYMBOL_PATTERNS[3].search(text)
    if m:
        return f"{m.group(1).upper()}{m.group(2).upper()}"
    # Bare known ticker (word-boundary, uppercase-insensitive).
    words = re.findall(r"\b[A-Za-z]{2,12}\b", text)
    for word in words:
        if word.upper() in _KNOWN:
            return word.upper()
    return None


def _find_direction(text: str, symbol: str) -> Optional[Direction]:
    lower = text.lower()
    symbol_pos = lower.find(symbol.lower())
    candidates: List[Tuple[int, Direction]] = []
    for word in LONG_WORDS + SHORT_WORDS:
        for m in re.finditer(rf"\b{re.escape(word)}\b", lower):
            direction = Direction.LONG if word in LONG_WORDS else Direction.SHORT
            # Prefer words near the symbol mention.
            distance = abs(m.start() - symbol_pos) if symbol_pos >= 0 else m.start()
            candidates.append((distance, direction))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0])
    return candidates[0][1]


def _segment_labels(text: str) -> Dict[str, str]:
    """Split text into labelled segments: {'entry': '42000', 'sl': '...'}."""
    matches = list(_LABEL_RE.finditer(text))
    segments: Dict[str, str] = {}
    for i, m in enumerate(matches):
        label = re.sub(r"\s+", "", m.group(1).lower())
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        segment = text[m.end():end]
        # Merge repeated/alias labels into canonical buckets.
        key = "entry" if label in {"entry", "enter", "at", "around", "@", "open", "buy", "sell", "long", "short", "above", "below"} \
            else "sl" if label in {"sl", "stop", "stoploss", "stop loss", "invalidation", "invalid", "under"} \
            else "tp" if label in {"tp", "takeprofit", "take profit", "target", "targets", "goal", "moon"} \
            else "lev" if label in {"leverage", "lev"} \
            else label
        existing = segments.get(key, "")
        segments[key] = (existing + " " + segment).strip()
    return segments


def parse_signal(
    text: str,
    source: str = "unknown",
    author: Optional[str] = None,
    url: Optional[str] = None,
    timestamp=None,
    quote: str = "USDT",
) -> Optional[Signal]:
    """Parse signal text. Returns None if no symbol/direction can be found."""
    if not text or not isinstance(text, str):
        return None
    raw = text.strip()
    if not raw:
        return None

    symbol = _first_symbol(raw)
    if not symbol:
        return None

    # Normalize pair symbols but keep bare tickers as-is; the engine normalizes.
    direction = _find_direction(raw, symbol)
    if direction is None:
        # Some signals imply direction via 'above'/'below' without explicit words.
        lower = raw.lower()
        if "above" in lower or "breakout" in lower:
            direction = Direction.LONG
        elif "below" in lower or "breakdown" in lower:
            direction = Direction.SHORT
    if direction is None:
        return None

    segments = _segment_labels(raw)

    def prices_in(key: str, limit: int = 3) -> List[float]:
        seg = segments.get(key, "")
        seg = re.sub(r"\d+(?:\.\d+)?\s*%", "", seg)
        seg = re.sub(r"\b\d{1,3}\s*x\b", "", seg, flags=re.I)
        vals = []
        for token in re.findall(_NUM, seg):
            val = _to_float(token)
            if val is not None and val > 0:
                vals.append(val)
        return vals[:limit]

    entry_vals = prices_in("entry", 1)
    entry = entry_vals[0] if entry_vals else None

    sl_vals = prices_in("sl", 1)
    stop_loss = sl_vals[0] if sl_vals else None

    tp_list = prices_in("tp", 4)

    # Percentage-based stops/targets: "sl 2%", "tp 5%".
    def pct_from(seg: str, base: Optional[float], is_stop: bool) -> Optional[float]:
        m = re.search(r"(\d+(?:\.\d+)?)\s*%", seg or "")
        if not m or not base:
            return None
        pct = float(m.group(1)) / 100.0
        if is_stop:
            return base * (1 - pct) if direction is Direction.LONG else base * (1 + pct)
        return base * (1 + pct) if direction is Direction.LONG else base * (1 - pct)

    if stop_loss is None:
        sl_pct = pct_from(segments.get("sl", ""), entry, True)
        if sl_pct:
            stop_loss = round(sl_pct, 8)
    if not tp_list:
        tp_pct = pct_from(segments.get("tp", ""), entry, False)
        if tp_pct:
            tp_list = [round(tp_pct, 8)]

    # Leverage.
    leverage = 1
    lev_seg = segments.get("lev", "")
    m = re.search(r"(\d{1,2})\s*x\b", raw, re.I)
    if not m:
        m = re.search(r"(\d{1,2})", lev_seg)
    if m:
        leverage = max(1, min(125, int(m.group(1))))

    confidence = 0.30
    if symbol:
        confidence += 0.25
    if direction:
        confidence += 0.20
    if entry is not None:
        confidence += 0.15
    if stop_loss is not None or tp_list:
        confidence += 0.10
    confidence = min(1.0, confidence)

    return Signal(
        symbol=symbol if any(
            symbol.endswith(q) and len(symbol) > len(q)
            for q in ("USDT", "USDC", "BUSD", "USD", "BTC", "ETH")
        ) else f"{symbol}{quote}",
        direction=direction,
        raw_text=raw,
        source=source,
        author=author,
        url=url,
        entry=entry,
        stop_loss=stop_loss,
        take_profits=tp_list,
        leverage=leverage,
        confidence=confidence,
        timestamp=timestamp or __import__("datetime").datetime.now(__import__("datetime").timezone.utc),
    )
