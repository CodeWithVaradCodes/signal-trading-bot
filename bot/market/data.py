"""Live public market data with multi-provider fallback.

No API key is required. Prices are fetched from public REST endpoints and
cached briefly to avoid hammering free-tier rate limits.
"""

from __future__ import annotations

import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, List, Optional

import requests

from bot.utils.logger import get_logger

log = get_logger("bot.market")

_QUOTE_ASSETS = ("USDT", "USDC", "BUSD", "USD", "BTC", "ETH")
_COINGECKO_IDS = {
    "BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana", "XRP": "ripple",
    "DOGE": "dogecoin", "ADA": "cardano", "BNB": "binancecoin",
    "AVAX": "avalanche-2", "LINK": "chainlink", "TON": "the-open-network",
    "DOT": "polkadot", "MATIC": "matic-network", "LTC": "litecoin",
    "SHIB": "shiba-inu", "PEPE": "pepe", "UNI": "uniswap", "ATOM": "cosmos",
    "NEAR": "near", "APT": "aptos", "ARB": "arbitrum", "OP": "optimism",
    "SUI": "sui", "INJ": "injective-protocol", "FET": "fetch-ai",
}


class PriceUnavailable(Exception):
    """Raised when every provider failed for a symbol."""


def normalize_symbol(symbol: str, quote: str = "USDT") -> str:
    """Normalize BTC, BTC/USDT, BTCUSDT, btc-usdt -> BTCUSDT."""
    s = re.sub(r"[^A-Za-z0-9]", "", str(symbol)).upper()
    if not s:
        return s
    for q in _QUOTE_ASSETS:
        if s.endswith(q) and len(s) > len(q):
            return s
    return f"{s}{quote.upper()}"


def split_symbol(symbol: str, quote: str = "USDT") -> tuple[str, str]:
    """Return (base, quote) for a normalized symbol."""
    s = normalize_symbol(symbol, quote)
    for q in sorted(_QUOTE_ASSETS, key=len, reverse=True):
        if s.endswith(q) and len(s) > len(q):
            return s[: -len(q)], q
    return s, quote.upper()


class PriceProvider(ABC):
    name = "base"

    def __init__(self, timeout: float = 6.0) -> None:
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "signal-trading-bot/1.0"})

    @abstractmethod
    def get_price(self, symbol: str) -> float:
        ...


class BinanceProvider(PriceProvider):
    name = "Binance"

    def get_price(self, symbol: str) -> float:
        s = normalize_symbol(symbol)
        r = self.session.get(
            "https://api.binance.com/api/v3/ticker/price",
            params={"symbol": s}, timeout=self.timeout,
        )
        r.raise_for_status()
        return float(r.json()["price"])


class BinanceUSProvider(PriceProvider):
    name = "BinanceUS"

    def get_price(self, symbol: str) -> float:
        s = normalize_symbol(symbol)
        r = self.session.get(
            "https://api.binance.us/api/v3/ticker/price",
            params={"symbol": s}, timeout=self.timeout,
        )
        r.raise_for_status()
        return float(r.json()["price"])


class KrakenProvider(PriceProvider):
    name = "Kraken"

    _ALIASES = {"BTC": "XBT", "BTCUSDT": "XBTUSDT", "BTCUSD": "XBTUSD"}

    def get_price(self, symbol: str) -> float:
        base, _ = split_symbol(symbol)
        pair = self._ALIASES.get(symbol, f"{base}USDT")
        pair = self._ALIASES.get(pair, pair)
        r = self.session.get(
            "https://api.kraken.com/0/public/Ticker",
            params={"pair": pair}, timeout=self.timeout,
        )
        r.raise_for_status()
        data = r.json()
        if data.get("error"):
            raise ValueError(str(data["error"]))
        result = data["result"]
        key = next(iter(result))
        return float(result[key]["c"][0])


class CoinbaseProvider(PriceProvider):
    name = "Coinbase"

    def get_price(self, symbol: str) -> float:
        base, _ = split_symbol(symbol)
        r = self.session.get(
            f"https://api.coinbase.com/v2/prices/{base}-USD/spot",
            timeout=self.timeout,
        )
        r.raise_for_status()
        return float(r.json()["data"]["amount"])


class CoinGeckoProvider(PriceProvider):
    name = "CoinGecko"

    def get_price(self, symbol: str) -> float:
        base, quote = split_symbol(symbol)
        coin_id = _COINGECKO_IDS.get(base)
        if not coin_id:
            raise ValueError(f"no CoinGecko id for {base}")
        vs = "usd" if quote in ("USD", "USDT", "USDC", "BUSD") else quote.lower()
        r = self.session.get(
            "https://api.coingecko.com/api/v3/simple/price",
            params={"ids": coin_id, "vs_currencies": vs}, timeout=self.timeout,
        )
        r.raise_for_status()
        return float(r.json()[coin_id][vs])


@dataclass
class _CacheEntry:
    price: float
    ts: float


class PriceFeed:
    """Fetches a live price, trying each provider in order until one succeeds."""

    def __init__(
        self,
        providers: Optional[List[PriceProvider]] = None,
        cache_ttl: float = 4.0,
        timeout: float = 6.0,
    ) -> None:
        self.providers: List[PriceProvider] = providers or [
            BinanceProvider(timeout),
            BinanceUSProvider(timeout),
            KrakenProvider(timeout),
            CoinbaseProvider(timeout),
            CoinGeckoProvider(timeout),
        ]
        self.cache_ttl = cache_ttl
        self._cache: Dict[str, _CacheEntry] = {}
        self._working: set[str] = set()

    def get_price(self, symbol: str) -> float:
        s = normalize_symbol(symbol)
        cached = self._cache.get(s)
        if cached and time.time() - cached.ts <= self.cache_ttl:
            return cached.price

        providers = sorted(
            self.providers,
            key=lambda p: 0 if p.name in self._working else 1,
        )
        errors: List[str] = []
        for provider in providers:
            try:
                price = provider.get_price(s)
                if not isinstance(price, (int, float)) or price <= 0:
                    raise ValueError(f"invalid price {price}")
                self._cache[s] = _CacheEntry(price, time.time())
                self._working.add(provider.name)
                return float(price)
            except Exception as exc:  # provider-specific failures are expected
                errors.append(f"{provider.name}: {type(exc).__name__}")

        # Cache still-usable stale value if the network is momentarily down.
        if cached:
            log.warning("All providers failed for %s (%s); using stale price %.8f",
                        s, ", ".join(errors), cached.price)
            return cached.price
        raise PriceUnavailable(f"no live price for {s} ({', '.join(errors)})")

    def get_prices(self, symbols: List[str]) -> Dict[str, float]:
        out: Dict[str, float] = {}
        for sym in symbols:
            try:
                out[normalize_symbol(sym)] = self.get_price(sym)
            except PriceUnavailable as exc:
                log.debug("Skipping %s: %s", sym, exc)
        return out
