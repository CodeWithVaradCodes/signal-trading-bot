import unittest

from bot.models import Direction
from bot.signals.parser import parse_signal


class ParserTests(unittest.TestCase):
    def test_full_signal(self):
        s = parse_signal("$BTC long entry 42000 SL 41000 TP 45000 47000 10x", source="x")
        self.assertIsNotNone(s)
        self.assertEqual(s.symbol, "BTCUSDT")
        self.assertEqual(s.direction, Direction.LONG)
        self.assertEqual(s.entry, 42000)
        self.assertEqual(s.stop_loss, 41000)
        self.assertEqual(s.take_profits, [45000, 47000])
        self.assertEqual(s.leverage, 10)
        self.assertGreaterEqual(s.confidence, 0.9)

    def test_short_pair(self):
        s = parse_signal("SHORT ETH/USDT @ 3000 stop 3080 target 2800 2700")
        self.assertEqual(s.symbol, "ETHUSDT")
        self.assertEqual(s.direction, Direction.SHORT)
        self.assertEqual(s.entry, 3000)
        self.assertEqual(s.stop_loss, 3080)
        self.assertEqual(s.take_profits, [2800, 2700])

    def test_trigger_and_targets_plural(self):
        s = parse_signal("$SOL breakout — buy above 150, invalidation 142, targets 180 / 200")
        self.assertEqual(s.symbol, "SOLUSDT")
        self.assertEqual(s.direction, Direction.LONG)
        self.assertEqual(s.entry, 150)
        self.assertEqual(s.stop_loss, 142)
        self.assertEqual(s.take_profits, [180, 200])

    def test_percentage_stop(self):
        s = parse_signal("DOGE long entry 0.2 sl 2% tp 5%")
        self.assertEqual(s.direction, Direction.LONG)
        self.assertAlmostEqual(s.stop_loss, 0.196, places=6)
        self.assertAlmostEqual(s.take_profits[0], 0.21, places=6)

    def test_no_direction_rejected(self):
        self.assertIsNone(parse_signal("$BTC something interesting at 42000"))

    def test_unknown_ticker_with_dollar(self):
        s = parse_signal("$WIF short @ 2.5 stop 2.8 target 2.0")
        self.assertEqual(s.symbol, "WIFUSDT")
        self.assertEqual(s.direction, Direction.SHORT)


if __name__ == "__main__":
    unittest.main()
