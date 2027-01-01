"""
Run with: python -m unittest discover -s tests
"""

# pylint: disable=protected-access
import threading
import unittest
from unittest.mock import MagicMock, patch

from binance_trade_bot.binance_api_manager import BinanceAPIManager
from binance_trade_bot.binance_stream_manager import BinanceCache, BinanceStreamManager, OrderGuard
from binance_trade_bot.models import Coin


class RejectedOrdersTest(unittest.TestCase):
    def setUp(self):
        self.client = MagicMock()
        self.client.get_symbol_info.return_value = {"quotePrecision": 8, "baseAssetPrecision": 8}
        with patch("binance_trade_bot.binance_api_manager.Client", return_value=self.client), patch.object(
            BinanceAPIManager, "setup_websockets"
        ):
            self.manager = BinanceAPIManager(MagicMock(), MagicMock(), MagicMock())
        self.manager.cache = BinanceCache()
        streams = BinanceStreamManager.__new__(BinanceStreamManager)
        streams.pending_orders = set()
        streams.pending_orders_mutex = threading.Lock()
        self.manager.stream_manager = streams
        self.manager.get_ticker_price = MagicMock(return_value=0.5)
        self.manager.get_alt_tick = MagicMock(return_value=1)
        self.manager.wait_for_order = MagicMock(return_value=MagicMock(cumulative_quote_qty=50.0))
        # the balance goes down once the coin is sold
        self.manager.get_currency_balance = MagicMock(side_effect=lambda symbol, force=False: 0.0 if force else 100.0)
        sleep = patch("binance_trade_bot.binance_api_manager.time.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def trade(self, method):
        """
        Trade in a thread, so that a bot that hangs fails the test instead of blocking it
        """
        result = []
        thread = threading.Thread(target=lambda: result.append(method(Coin("ADA"), Coin("USDT"))), daemon=True)
        thread.start()
        thread.join(5)
        self.assertFalse(thread.is_alive(), "the bot hangs after a rejected order")
        self.assertFalse(self.manager.stream_manager.pending_orders_mutex.locked())
        self.assertEqual(self.manager.stream_manager.pending_orders, set())
        return result[0]

    def test_order_accepted_after_one_rejection(self):
        for method, order in (
            (self.manager.sell_alt, self.client.order_limit_sell),
            (self.manager.buy_alt, self.client.order_limit_buy),
        ):
            with self.subTest(method=method.__name__):
                order.side_effect = [Exception("Filter failure: LOT_SIZE"), {"orderId": 1}]
                self.assertIsNotNone(self.trade(method))
                self.assertEqual(order.call_count, 2)

    def test_gives_up_when_every_order_is_rejected(self):
        for method, order in (
            (self.manager.sell_alt, self.client.order_limit_sell),
            (self.manager.buy_alt, self.client.order_limit_buy),
        ):
            with self.subTest(method=method.__name__):
                order.side_effect = Exception("Market is closed.")
                self.assertIsNone(self.trade(method))
                self.assertEqual(order.call_count, 20)


class OrderGuardTest(unittest.TestCase):
    def test_order_is_pending_until_the_guard_exits(self):
        pending, mutex = set(), threading.Lock()
        with OrderGuard(pending, mutex) as guard:
            self.assertTrue(mutex.locked())
            guard.set_order("ADA", "USDT", 1)
            self.assertFalse(mutex.locked())
            self.assertEqual(pending, {("ADAUSDT", 1)})
        self.assertEqual(pending, set())


if __name__ == "__main__":
    unittest.main()
