"""
Run with: python -m unittest discover -s tests
"""

import unittest
from unittest.mock import MagicMock, patch

from binance_trade_bot.binance_api_manager import MARKET_STATUS_TTL, BinanceAPIManager
from binance_trade_bot.models import Coin
from binance_trade_bot.strategies import get_strategy


def exchange_info(**statuses):
    return {"symbols": [{"symbol": symbol, "status": status} for symbol, status in statuses.items()]}


class HaltedCoinsTest(unittest.TestCase):
    def setUp(self):
        self.client = MagicMock()
        self.client.get_exchange_info.return_value = exchange_info(ADAUSDT="TRADING", XMRUSDT="BREAK")
        with patch("binance_trade_bot.binance_api_manager.Client", return_value=self.client), patch.object(
            BinanceAPIManager, "setup_websockets"
        ):
            self.manager = BinanceAPIManager(MagicMock(), MagicMock(), MagicMock())
        self.manager.cache.ticker_values = {"ADAUSDT": 0.5, "XMRUSDT": 118.7}
        clock = patch("binance_trade_bot.binance_api_manager.time.monotonic", return_value=1000.0)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def test_halted_market_has_no_price(self):
        self.assertIsNone(self.manager.get_ticker_price("XMRUSDT"))
        self.assertEqual(self.manager.get_ticker_price("ADAUSDT"), 0.5)
        self.assertEqual(self.client.get_exchange_info.call_count, 1)

    def test_status_changes_are_noticed(self):
        self.manager.get_ticker_price("ADAUSDT")
        self.client.get_exchange_info.return_value = exchange_info(ADAUSDT="BREAK", XMRUSDT="TRADING")
        self.clock.return_value += MARKET_STATUS_TTL
        self.assertIsNone(self.manager.get_ticker_price("ADAUSDT"))
        self.assertEqual(self.manager.get_ticker_price("XMRUSDT"), 118.7)

    def test_last_known_status_is_kept_on_errors(self):
        self.manager.get_ticker_price("ADAUSDT")
        self.client.get_exchange_info.side_effect = Exception("timeout")
        self.clock.return_value += MARKET_STATUS_TTL
        self.assertIsNone(self.manager.get_ticker_price("XMRUSDT"))
        self.assertEqual(self.manager.get_ticker_price("ADAUSDT"), 0.5)

    def test_random_first_coin_can_be_traded(self):
        config = MagicMock(CURRENT_COIN_SYMBOL="", SUPPORTED_COIN_LIST=["XMR", "ADA"], BRIDGE=Coin("USDT"))
        for _ in range(20):
            database = MagicMock()
            database.get_current_coin.side_effect = [None, Coin("ADA")]
            self.manager.buy_alt = MagicMock()
            get_strategy("default")(self.manager, database, MagicMock(), config).initialize_current_coin()
            database.set_current_coin.assert_called_once_with("ADA")


if __name__ == "__main__":
    unittest.main()
