"""
Run with: python -m unittest discover -s tests
"""

import asyncio
import contextlib
import functools
import json
import os
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

import websockets
from unicorn_binance_websocket_api import BinanceWebSocketApiManager

from binance_trade_bot.binance_stream_manager import BinanceCache, BinanceStreamManager

TICKER = {
    "e": "24hrMiniTicker",
    "E": 1,
    "s": "ADAUSDT",
    "c": "0.5",
    "o": "0.5",
    "h": "0.5",
    "l": "0.5",
    "v": "1",
    "q": "1",
}
TICKERS = {"stream": "!miniTicker@arr", "data": [TICKER]}
BALANCES = {"e": "outboundAccountPosition", "E": 1, "u": 1, "B": [{"a": "ADA", "f": "20.0", "l": "0.0"}]}
FILL = {
    **{"e": "executionReport", "E": 1, "s": "ADAUSDT", "c": "x", "S": "BUY", "o": "LIMIT", "f": "GTC", "q": "20.0"},
    **{"p": "0.5", "P": "0.0", "F": "0.0", "g": -1, "C": "", "x": "TRADE", "X": "FILLED", "r": "NONE", "i": 42},
    **{"l": "20.0", "z": "20.0", "L": "0.5", "n": "0", "N": None, "T": 1, "t": 1, "I": 1, "w": False, "m": False},
    **{"M": False, "O": 1, "Z": "10.0", "Y": "10.0", "Q": "0.0"},
}


class FakeBinance:
    """
    Serves the ticker stream, and the websocket API that replaced the listen keys for order updates
    """

    def __init__(self):
        self.methods = []
        self.loop = asyncio.new_event_loop()
        self.server = None
        self.port = None
        ready = threading.Event()
        threading.Thread(target=self._run, args=(ready,), daemon=True).start()
        ready.wait(10)

    def _run(self, ready):
        async def start():
            self.server = await websockets.serve(self._serve, "127.0.0.1", 0)
            self.port = self.server.sockets[0].getsockname()[1]
            ready.set()

        self.loop.run_until_complete(start())
        self.loop.run_forever()

    async def _serve(self, connection):
        with contextlib.suppress(websockets.ConnectionClosed):
            await self._answer(connection)

    async def _answer(self, connection):
        if connection.request.path.startswith("/ws-api"):
            async for message in connection:
                request = json.loads(message)
                self.methods.append(request["method"])
                await connection.send(json.dumps({"id": request["id"], "status": 200, "result": {"subscriptionId": 0}}))
                while True:
                    for event in (BALANCES, FILL):
                        await connection.send(json.dumps({"subscriptionId": 0, "event": event}))
                    await asyncio.sleep(0.1)
        else:
            await connection.send(json.dumps(TICKERS))
            await connection.wait_closed()


class OrderUpdatesTest(unittest.TestCase):
    def wait_for(self, condition):
        deadline = time.time() + 20
        while not condition():
            self.assertLess(time.time(), deadline, "the expected update did not arrive")
            time.sleep(0.05)

    @staticmethod
    def balances(cache):
        with cache.open_balances() as balances:
            return dict(balances)

    def test_fills_and_balances_arrive_without_listen_key(self):
        server = FakeBinance()
        library = functools.partial(
            BinanceWebSocketApiManager,
            websocket_base_uri=f"ws://127.0.0.1:{server.port}/",
            websocket_api_base_uri=f"ws://127.0.0.1:{server.port}/ws-api/v3",
        )
        cache = BinanceCache()
        config = MagicMock(
            BINANCE_TLD="com", TESTNET=False, BINANCE_API_KEY="key" * 20, BINANCE_API_SECRET_KEY="secret" * 10
        )
        with patch("binance_trade_bot.binance_stream_manager.BinanceWebSocketApiManager", library), patch.dict(
            os.environ, {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
        ):
            manager = BinanceStreamManager(cache, config, MagicMock(), MagicMock())
            self.addCleanup(manager.close)
            self.wait_for(lambda: 42 in cache.orders and "ADAUSDT" in cache.ticker_values)
            self.wait_for(lambda: self.balances(cache).get("ADA") == 20.0)

        self.assertIn("userDataStream.subscribe.signature", server.methods)
        self.assertIn(42, cache.orders)
        self.assertEqual(cache.orders[42].status, "FILLED")
        self.assertEqual(cache.orders[42].cumulative_quote_qty, 10.0)
        self.assertEqual(cache.ticker_values["ADAUSDT"], 0.5)


if __name__ == "__main__":
    unittest.main()
