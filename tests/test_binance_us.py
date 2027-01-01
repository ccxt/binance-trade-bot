"""
Run with: python -m unittest discover -s tests
"""

import unittest
from unittest.mock import MagicMock, patch

from binance_trade_bot.binance_api_manager import BinanceAPIManager
from binance_trade_bot.models import Coin


class BinanceUsTest(unittest.TestCase):
    def make_manager(self, tld, filters):
        client = MagicMock()
        client.get_symbol_info.return_value = {"filters": filters}
        client.get_bnb_burn_spot_margin.return_value = {"spotBNBBurn": True}
        with patch("binance_trade_bot.binance_api_manager.Client", return_value=client), patch.object(
            BinanceAPIManager, "setup_websockets"
        ):
            return BinanceAPIManager(MagicMock(BINANCE_TLD=tld), MagicMock(), MagicMock()), client

    def test_min_notional_filter_of_both_sites(self):
        for tld, name in (("com", "NOTIONAL"), ("us", "MIN_NOTIONAL")):
            with self.subTest(tld=tld):
                filters = [{"filterType": "LOT_SIZE"}, {"filterType": name, "minNotional": "5.0"}]
                self.assertEqual(self.make_manager(tld, filters)[0].get_min_notional("ADA", "USDT"), 5.0)

    def test_bnb_fee_setting_is_only_requested_where_it_exists(self):
        manager, client = self.make_manager("us", [])
        self.assertFalse(manager.get_using_bnb_for_fees())
        client.get_bnb_burn_spot_margin.assert_not_called()
        self.assertTrue(self.make_manager("com", [])[0].get_using_bnb_for_fees())

    def test_full_fee_is_used_on_binance_us(self):
        manager, client = self.make_manager("us", [])
        client.get_trade_fee.return_value = [{"symbol": "ADAUSDT", "takerCommission": "0.0002"}]
        client.get_bnb_burn_spot_margin.side_effect = Exception("404 Not Found: /sapi/v1/bnbBurn")
        for selling in (True, False):
            self.assertEqual(manager.get_fee(Coin("ADA"), Coin("USDT"), selling), 0.0002)


if __name__ == "__main__":
    unittest.main()
