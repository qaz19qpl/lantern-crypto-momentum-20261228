"""Unit checks for the Lantern Crypto Momentum sizing rules."""

import unittest

from bot import (MAX_GROSS, MAX_SINGLE, interleave, momentum_score,
                 plan_orders, target_weights)


class MomentumTests(unittest.TestCase):
    def test_rising_series_scores_positive(self):
        closes = [100.0 * (1.01 ** i) for i in range(20)]
        self.assertGreater(momentum_score(closes), 0)

    def test_falling_series_scores_negative(self):
        closes = [100.0 * (0.99 ** i) for i in range(20)]
        self.assertLess(momentum_score(closes), 0)

    def test_short_series_scores_zero(self):
        self.assertEqual(momentum_score([100.0, 101.0]), 0.0)


class WeightTests(unittest.TestCase):
    def test_all_negative_means_cash(self):
        signals = {"BTC-USD": (-0.02, 0.03), "ETH-USD": (-0.01, 0.03),
                   "SOL-USD": (-0.05, 0.04)}
        self.assertEqual(sum(target_weights(signals).values()), 0.0)

    def test_caps_hold_under_strong_momentum(self):
        signals = {"BTC-USD": (0.20, 0.02), "ETH-USD": (0.18, 0.02),
                   "SOL-USD": (0.15, 0.02)}
        weights = target_weights(signals)
        self.assertLessEqual(sum(weights.values()), MAX_GROSS + 1e-9)
        for weight in weights.values():
            self.assertLessEqual(weight, MAX_SINGLE + 1e-9)

    def test_higher_score_gets_more_weight(self):
        signals = {"BTC-USD": (0.08, 0.03), "ETH-USD": (0.02, 0.03),
                   "SOL-USD": (-0.01, 0.03)}
        weights = target_weights(signals)
        self.assertGreater(weights["BTC-USD"], weights["ETH-USD"])
        self.assertEqual(weights["SOL-USD"], 0.0)


class PlanTests(unittest.TestCase):
    def test_entry_is_staged_in_tranches(self):
        weights = {"BTC-USD": 0.12, "ETH-USD": 0.10, "SOL-USD": 0.06}
        prices = {"BTC-USD": 50000.0, "ETH-USD": 1600.0, "SOL-USD": 60.0}
        holdings = {"BTC-USD": 0.0, "ETH-USD": 0.0, "SOL-USD": 0.0}
        orders = plan_orders(100000.0, weights, prices, holdings)
        self.assertGreaterEqual(len(orders), 10)
        for _, side, usd in orders:
            self.assertEqual(side, "buy")
            self.assertLessEqual(usd, 700.0)

    def test_inside_band_means_no_trade(self):
        weights = {"BTC-USD": 0.10, "ETH-USD": 0.0, "SOL-USD": 0.0}
        prices = {"BTC-USD": 50000.0, "ETH-USD": 1600.0, "SOL-USD": 60.0}
        holdings = {"BTC-USD": 0.2, "ETH-USD": 0.0, "SOL-USD": 0.0}
        self.assertEqual(plan_orders(100000.0, weights, prices, holdings), [])

    def test_interleave_rotates_symbols(self):
        orders = [("ETH-USD", "buy", 700.0), ("ETH-USD", "buy", 700.0),
                  ("SOL-USD", "buy", 700.0), ("SOL-USD", "buy", 700.0)]
        rotated = interleave(orders)
        self.assertEqual([o[0] for o in rotated],
                         ["ETH-USD", "SOL-USD", "ETH-USD", "SOL-USD"])

    def test_sell_never_exceeds_holding(self):
        weights = {"BTC-USD": 0.0, "ETH-USD": 0.0, "SOL-USD": 0.0}
        prices = {"BTC-USD": 50000.0, "ETH-USD": 1600.0, "SOL-USD": 60.0}
        holdings = {"BTC-USD": 0.1, "ETH-USD": 0.0, "SOL-USD": 0.0}
        orders = plan_orders(100000.0, weights, prices, holdings)
        self.assertAlmostEqual(sum(u for _, _, u in orders), 5000.0)


if __name__ == "__main__":
    unittest.main()
