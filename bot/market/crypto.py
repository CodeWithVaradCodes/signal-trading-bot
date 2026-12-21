"""Crypto-only asset universe.

The bot never trades equities, forex or anything that is not a crypto asset.
A curated list of major coins is always available; when online, the top coins
from CoinGecko are merged in and cached locally so the check stays current.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Dict, Optional, Set

import requests

from bot.utils.logger import get_logger

log = get_logger("bot.market.crypto")

QUOTES = ("USDT", "USDC", "BUSD", "USD", "BTC", "ETH")

# Major crypto assets (static fallback; intentionally excludes stocks/forex).
STATIC_ASSETS: Set[str] = set("""
BTC ETH SOL XRP DOGE ADA BNB AVAX LINK TON DOT MATIC POL LTC TRX ATOM NEAR APT ARB OP
SUI SHIB PEPE UNI AAVE INJ FET RNDR RENDER TAO GRT SAND MANA AXS ETC BCH FIL ICP HBAR
ALGO VET EGLD FLOW CHZ CRV MKR LDO SNX COMP SUSHI YFI GALA ENJ BAT ZEC DASH XMR WIF
BONK JUP PYTH SEI TIA STX IMX ONDO RUNE KAS WLD TIA BNB XLM XMR NEO QTUM EOS DASH ZEC
ETC BSV XEM IOTA NANO VET THETA AAVE 1INCH DYDX GMX LRC OMG ZRX KNC BAND STORJ SXP
RUNE FTM ONE LUNA UST CRO MKR ENS UFO APE LDO CVX FXS FRAX MIM USDD TUSD USDP DAI
WSTETH STETH CBETH RETH EZETH RSWETH WEETH SFRXETH SWETH PKEX CETH JUP JTO BONK MEW
POPCAT BOME MOG FLOKI BABYDOGE BRETT DEGEN AERO TRB ONDO PENDLE ENA SUSDE EIGEN ZK
STRK ALT MINATI COW WALLET LIST VIRTUAL GOAT FARTCOIN CHILLGUY PNUT MOCHU HWORM SPX
BTCB BEP20 ETHW ETHF BDAG INJ TIA SEI SUI TON DOT ADA SOL XRP DOGE
""".split())


class CryptoUniverse:
    def __init__(
        self,
        cache_path: str = "data/crypto_universe.json",
        ttl_days: float = 7.0,
        online: bool = True,
        timeout: float = 8.0,
    ) -> None:
        self.cache_path = Path(cache_path)
        self.ttl = ttl_days * 86400
        self.assets: Set[str] = set(STATIC_ASSETS)
        self.online = online
        self.timeout = timeout
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self.cache_path.exists():
            try:
                data = json.loads(self.cache_path.read_text(encoding="utf-8"))
                if time.time() - data.get("ts", 0) < self.ttl:
                    self.assets.update(str(x).upper() for x in data.get("assets", []))
                    return
            except Exception:
                pass

    def refresh(self) -> int:
        """Fetch the top crypto assets from CoinGecko. Returns count added."""
        try:
            r = requests.get(
                "https://api.coingecko.com/api/v3/coins/markets",
                params={"vs_currency": "usd", "order": "market_cap_desc", "per_page": 250, "page": 1},
                headers={"User-Agent": "signal-trading-bot/1.0"},
                timeout=self.timeout,
            )
            r.raise_for_status()
            symbols = {str(x.get("symbol", "")).upper() for x in r.json() if x.get("symbol")}
            symbols = {s for s in symbols if s.isalnum() and 2 <= len(s) <= 12}
            before = len(self.assets)
            self.assets.update(symbols)
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(
                json.dumps({"ts": time.time(), "assets": sorted(self.assets)}), encoding="utf-8"
            )
            log.info("Crypto universe refreshed: %d assets (+%d)", len(self.assets), len(self.assets) - before)
            return len(self.assets) - before
        except Exception as exc:
            log.debug("CoinGecko universe refresh failed: %s", exc)
            return 0

    def is_crypto(self, base: str) -> bool:
        self._load()
        return str(base).upper() in self.assets

    def resolve(self, symbol: str, quote: str = "USDT") -> Optional[str]:
        """Return a normalized crypto pair, or None if it is not a crypto asset."""
        self._load()
        s = re.sub(r"[^A-Za-z0-9]", "", str(symbol)).upper()
        if not s:
            return None
        base = s
        for q in sorted(QUOTES, key=len, reverse=True):
            if s.endswith(q) and len(s) > len(q):
                base = s[: -len(q)]
                break
        if base in self.assets:
            return f"{base}{quote.upper()}"
        return None
