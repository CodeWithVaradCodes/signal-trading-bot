import unittest

from bot.config import Config
from bot.models import Direction, Signal
from bot.signals.parser import parse_signal
from bot.trading.engine import PaperTradingEngine


class FakeFeed:
    def __init__(self, prices):
        self.prices = dict(prices)

    def get_price(self, symbol):
        return self.prices[symbol]

    def get_prices(self, symbols):
        return {s: self.prices[s] for s in symbols if s in self.prices}


def make_engine(price=100.0):
    cfg = Config(
        starting_balance=10000.0,
        risk_per_trade_pct=1.0,
        default_stop_pct=2.0,
        default_take_profit_pct=4.0,
        fee_pct=0.0,
        slippage_pct=0.0,
        symbols=["BTCUSDT"],
        min_confidence=0.5,
    )
    return PaperTradingEngine(cfg, FakeFeed({"BTCUSDT": price}))


class EngineTests(unittest.TestCase):
    def test_open_and_take_profit(self):
        eng = make_engine(100.0)
        sig = parse_signal("$BTC long entry 100 sl 98 tp 104")
        self.assertTrue(eng.on_signal(sig))
        pos = next(iter(eng.portfolio.positions.values()))
        self.assertEqual(pos.direction, Direction.LONG)
        self.assertAlmostEqual(pos.quantity, 50.0)  # 100 risk / 2 risk-per-unit
        self.assertAlmostEqual(pos.margin, 5000.0)

        eng.feed.prices["BTCUSDT"] = 104.0
        trades = eng.update_positions()
        self.assertEqual(len(trades), 1)
        self.assertAlmostEqual(trades[0].pnl, 200.0)
        self.assertAlmostEqual(eng.portfolio.equity({"BTCUSDT": 104.0}), 10200.0)
        self.assertEqual(len(eng.portfolio.positions), 0)

    def test_stop_loss(self):
        eng = make_engine(100.0)
        sig = parse_signal("$BTC long entry 100 sl 98 tp 104")
        eng.on_signal(sig)
        eng.feed.prices["BTCUSDT"] = 97.5
        trades = eng.update_positions()
        self.assertEqual(len(trades), 1)
        self.assertAlmostEqual(trades[0].pnl, -100.0)
        self.assertEqual(trades[0].reason, "stop_loss")

    def test_low_confidence_rejected(self):
        eng = make_engine(100.0)
        sig = parse_signal("$BTC long entry 100")
        sig.confidence = 0.1
        self.assertFalse(eng.on_signal(sig))
        self.assertEqual(len(eng.portfolio.positions), 0)

    def test_default_stop_when_missing(self):
        eng = make_engine(100.0)
        sig = parse_signal("$BTC long")  # no prices
        self.assertTrue(eng.on_signal(sig))
        pos = next(iter(eng.portfolio.positions.values()))
        self.assertAlmostEqual(pos.stop_loss, 98.0)

    def test_persistence_roundtrip(self):
        import json, tempfile, os
        path = os.path.join(tempfile.mkdtemp(), "state.json")
        from bot.storage.store import StateStore
        store = StateStore(path)
        eng = PaperTradingEngine(Config(symbols=["BTCUSDT"]), FakeFeed({"BTCUSDT": 100}), store)
        eng.on_signal(parse_signal("$BTC long entry 100 sl 98 tp 104"))
        eng.persist()
        restored = PaperTradingEngine(Config(symbols=["BTCUSDT"]), FakeFeed({"BTCUSDT": 100}), store)
        self.assertEqual(len(restored.portfolio.positions), 1)
        with open(path, encoding="utf-8") as fh:
            json.load(fh)


if __name__ == "__main__":
    unittest.main()
