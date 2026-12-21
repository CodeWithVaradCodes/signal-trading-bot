import unittest

from bot.config import Config
from bot.market.crypto import CryptoUniverse
from bot.models import Direction, Signal
from bot.signals.parser import parse_signal
from bot.trading.engine import PaperTradingEngine


class FakeFeed:
    def get_price(self, symbol):
        return 100.0

    def get_prices(self, symbols):
        return {s: 100.0 for s in symbols}


class CryptoTests(unittest.TestCase):
    def test_universe_resolve(self):
        u = CryptoUniverse(online=False)
        self.assertEqual(u.resolve("BTC"), "BTCUSDT")
        self.assertEqual(u.resolve("BTCUSDT"), "BTCUSDT")
        self.assertIsNone(u.resolve("AAPL"))
        self.assertIsNone(u.resolve("TSLA"))

    def test_engine_rejects_non_crypto(self):
        cfg = Config(symbols=["BTCUSDT"], crypto_universe_online=False)
        eng = PaperTradingEngine(cfg, FakeFeed())
        sig = parse_signal("$AAPL long entry 100 sl 90")
        self.assertIsNotNone(sig)
        ok = eng.on_signal(sig)
        self.assertFalse(ok)
        self.assertEqual(len(eng.portfolio.positions), 0)
        self.assertTrue(any("not a crypto asset" in r.reason for r in eng.rejections))

    def test_engine_accepts_crypto(self):
        cfg = Config(symbols=["BTCUSDT"], crypto_universe_online=False)
        eng = PaperTradingEngine(cfg, FakeFeed())
        sig = parse_signal("$BTC long entry 100 sl 98")
        self.assertTrue(eng.on_signal(sig))
        self.assertEqual(len(eng.portfolio.positions), 1)


if __name__ == "__main__":
    unittest.main()
