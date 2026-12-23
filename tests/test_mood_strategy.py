"""
Run with: python -m unittest discover -s tests
No network and no real key: AssetFeed replies are mocked.
"""
# pylint: disable=protected-access,unused-argument
import os
import unittest
from datetime import date, timedelta
from unittest.mock import MagicMock, patch

import requests

from binance_trade_bot.strategies import get_strategy

Strategy = get_strategy("mood")
requests_get = "requests.get"


def series(values):
    """
    Seven daily points ending the day before yesterday
    """
    last = date.today() - timedelta(days=2)
    return [{"date": str(last - timedelta(days=len(values) - 1 - i)), "value": v} for i, v in enumerate(values)]


def fake_api(moods):
    def get(url, params, headers, timeout):
        response = MagicMock()
        if url.endswith("/get_crypto_details"):
            data = {"symbol": params["identifier"], "name": params["identifier"].title()}
        else:
            data = {"kind": "index", "days": 7, "series": series(moods[params["identifier"]])}
        response.json.return_value = {"success": True, "data": data}
        return response

    return get


def http_error(status):
    response = MagicMock()
    response.raise_for_status.side_effect = requests.HTTPError(
        f"{status} error", response=MagicMock(status_code=status)
    )
    return response


def pair(symbol):
    mock = MagicMock()
    mock.to_coin_id = symbol
    return mock


class MoodStrategyTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"ASSETFEED_API_KEY": "test-key", "MOOD_THRESHOLD": ""})
        env.start()
        self.addCleanup(env.stop)

    def make_trader(self):
        manager = MagicMock(spec=["get_ticker_price", "get_currency_balance", "get_min_notional", "buy_alt"])
        trader = Strategy(manager, MagicMock(), MagicMock(), MagicMock())
        trader.initialize_trade_thresholds = MagicMock()
        trader.initialize()
        trader.transaction_through_bridge = MagicMock()
        return trader

    def jump(self, trader, ratios):
        trader._get_ratios = MagicMock(return_value=ratios)
        trader._jump_to_best_coin("ADA", 1.0)
        return [call.args[0].to_coin_id for call in trader.transaction_through_bridge.call_args_list]

    def test_request_uses_symbol_key_and_seven_days(self):
        with patch(requests_get, side_effect=fake_api({"TRX": [50] * 7})) as get:
            self.assertFalse(self.make_trader().is_very_bearish("TRX"))

        url, kwargs = get.call_args.args[0], get.call_args.kwargs
        self.assertEqual(url, "https://api.assetfeed.com/api/v2/get_chart_data")
        self.assertEqual(kwargs["params"], {"class": "crypto", "identifier": "TRX", "kind": "index", "days": 7})
        self.assertEqual(kwargs["headers"], {"Authorization": "Bearer test-key"})

        # a fuzzy match to another coin is not used
        other = MagicMock()
        other.json.return_value = {"success": True, "data": {"symbol": "WTRX", "name": "Wrapped Tron"}}
        with patch(requests_get, return_value=other) as get:
            self.assertFalse(self.make_trader().is_very_bearish("TRX"))

        self.assertEqual(get.call_count, 1)

    def test_very_bearish_best_coin_is_skipped(self):
        moods = {"TRX": [40, 35, 30, 25, 22, 21, 12], "XLM": [50] * 7}
        with patch(requests_get, side_effect=fake_api(moods)):
            jumps = self.jump(self.make_trader(), {pair("TRX"): 0.5, pair("XLM"): 0.2, pair("EOS"): -0.1})

        self.assertEqual(jumps, ["XLM"])

    def test_no_jump_when_every_candidate_is_very_bearish(self):
        with patch(requests_get, side_effect=fake_api({"TRX": [20] * 7})):
            self.assertEqual(self.jump(self.make_trader(), {pair("TRX"): 0.5}), [])

    def test_null_days_are_not_read_as_zero(self):
        moods = {
            "TRX": [10, 10, 10, 10, 60, None, None],  # latest value that exists: 60
            "XLM": [50, 50, 50, 50, 50, 15, None],  # latest value that exists: 15
            "EOS": [5, 5, 5, 5, None, None, None],  # nothing recent
        }
        with patch(requests_get, side_effect=fake_api(moods)):
            trader = self.make_trader()
            self.assertEqual([trader.is_very_bearish(s) for s in ("TRX", "XLM", "EOS")], [False, True, False])

    def test_threshold_from_environment(self):
        with patch.dict(os.environ, {"MOOD_THRESHOLD": "40"}):
            with patch(requests_get, side_effect=fake_api({"TRX": [33] * 7})):
                self.assertTrue(self.make_trader().is_very_bearish("TRX"))

    def test_answer_is_cached_between_scouts(self):
        with patch(requests_get, side_effect=fake_api({"TRX": [10] * 7})) as get:
            trader = self.make_trader()
            for _ in range(100):
                self.assertTrue(trader.is_very_bearish("TRX"))

        self.assertEqual(get.call_count, 2)

    def test_no_key_or_backtest_means_no_requests(self):
        with patch(requests_get) as get:
            with patch.dict(os.environ, {"ASSETFEED_API_KEY": ""}):
                self.assertFalse(self.make_trader().is_very_bearish("TRX"))
            trader = self.make_trader()
            trader.manager.datetime = date(2021, 1, 1)  # MockBinanceManager in backtest.py
            self.assertFalse(trader.is_very_bearish("TRX"))

        get.assert_not_called()

    def test_network_error_does_not_block_and_is_not_retried_at_once(self):
        with patch(requests_get, side_effect=requests.ConnectionError("offline")) as get:
            trader = self.make_trader()
            self.assertEqual(self.jump(trader, {pair("TRX"): 0.5}), ["TRX"])
            self.assertFalse(trader.is_very_bearish("TRX"))

        self.assertEqual(get.call_count, 1)

    def test_refused_key_or_limit_pauses_all_requests(self):
        for status in (401, 429):
            with patch(requests_get, return_value=http_error(status)) as get:
                trader = self.make_trader()
                self.assertFalse(trader.is_very_bearish("TRX"))
                self.assertFalse(trader.is_very_bearish("XLM"))

            self.assertEqual(get.call_count, 1)

    def test_reply_in_an_unexpected_shape_does_not_stop_the_bot(self):
        replies = ({"symbol": None}, {"symbol": 7}, None, [], "TRX")
        for data in replies:
            reply = MagicMock()
            reply.json.return_value = {"success": True, "data": data}
            with patch(requests_get, return_value=reply):
                self.assertFalse(self.make_trader().is_very_bearish("TRX"), data)

    def test_value_outside_the_index_scale_is_not_a_mood(self):
        for value in (-5, float("-inf"), float("nan"), 101, True, "10"):
            with patch(requests_get, side_effect=fake_api({"TRX": [value] * 7})):
                self.assertFalse(self.make_trader().is_very_bearish("TRX"), value)

    def test_mood_values_are_not_sent_as_notifications(self):
        # logger.info and logger.warning also post to Apprise unless told not to
        for moods in ({"TRX": [12] * 7}, {"TRX": [101] * 7}):
            with patch(requests_get, side_effect=fake_api(moods)):
                trader = self.make_trader()
                trader.is_very_bearish("TRX")

            calls = trader.logger.info.call_args_list + trader.logger.warning.call_args_list
            mood_calls = [call for call in calls if "TRX" in call.args[0]]
            self.assertEqual([call.kwargs for call in mood_calls], [{"notification": False}])

    def test_leftover_bridge_is_not_spent_on_very_bearish_coin(self):
        with patch(requests_get, side_effect=fake_api({"TRX": [8] * 7, "XLM": [55] * 7})):
            trader = self.make_trader()
            coins = [MagicMock(symbol="TRX"), MagicMock(symbol="XLM")]
            trader.db.get_coins.return_value = coins
            trader.manager.get_currency_balance.side_effect = lambda symbol: 0 if symbol == "ADA" else 100
            trader.manager.get_min_notional.return_value = 10
            trader.manager.get_ticker_price.return_value = 1.0
            trader.db.get_current_coin.return_value = MagicMock(symbol="ADA")
            trader.config.BRIDGE.symbol = "USDT"
            trader._get_ratios = MagicMock(return_value={})
            trader.bridge_scout()

        trader.manager.buy_alt.assert_called_once_with(coins[1], trader.config.BRIDGE)
        trader.db.set_current_coin.assert_called_with(coins[1])


if __name__ == "__main__":
    unittest.main()
