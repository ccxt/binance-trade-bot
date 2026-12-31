"""
Run with: python -m unittest discover -s tests
"""

import threading
import unittest
from unittest.mock import MagicMock, patch

from binance_trade_bot.binance_stream_manager import BinanceCache, BinanceStreamManager

TICKER = {"event_type": "24hrMiniTicker", "data": [{"symbol": "ADAUSDT", "close_price": "0.5"}]}


class StreamProcessorTest(unittest.TestCase):
    def run_processor(self, empty):
        """
        Feed one ticker event through the processor, after the buffers have been empty once
        """
        library = MagicMock()
        library.pop_stream_signal_from_stream_signal_buffer.return_value = False
        library.pop_stream_data_from_stream_buffer.side_effect = [empty, TICKER, empty]
        library.is_manager_stopping.side_effect = [False, False, False, True]
        cache = BinanceCache()
        cache.ticker_values = {}
        path = "binance_trade_bot.binance_stream_manager.BinanceWebSocketApiManager"
        with patch(path, return_value=library), patch.object(threading.Thread, "start"):
            manager = BinanceStreamManager(cache, MagicMock(BINANCE_TLD="com", TESTNET=False), MagicMock(), MagicMock())
        with self.assertRaises(SystemExit):
            manager._stream_processor()  # pylint: disable=protected-access
        return cache.ticker_values

    def test_empty_buffer_does_not_stop_the_processor(self):
        for empty in (None, False):
            with self.subTest(empty=empty):
                self.assertEqual(self.run_processor(empty), {"ADAUSDT": 0.5})


if __name__ == "__main__":
    unittest.main()
