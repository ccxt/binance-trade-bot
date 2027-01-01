"""
Run with: python -m unittest discover -s tests
"""

import os
import tempfile
import unittest
from unittest.mock import patch


class FrontendSocketTest(unittest.TestCase):
    def test_updates_from_the_bot_reach_the_frontend(self):
        previous = os.getcwd()
        with tempfile.TemporaryDirectory() as directory:
            os.chdir(directory)
            self.addCleanup(os.chdir, previous)
            os.makedirs("logs")
            os.makedirs("data")
            env = {"API_KEY": "key", "API_SECRET_KEY": "secret", "CURRENT_COIN_SYMBOL": "ADA"}
            with patch.dict(os.environ, env):
                from binance_trade_bot.api_server import app, socketio  # pylint: disable=import-outside-toplevel

            frontend = socketio.test_client(app, namespace="/frontend")
            backend = socketio.test_client(app, namespace="/backend")
            self.assertTrue(frontend.is_connected("/frontend"))
            backend.emit("update", {"table": "coins"}, namespace="/backend")
            received = frontend.get_received("/frontend")
            os.chdir(previous)
        self.assertEqual([(event["name"], event["args"]) for event in received], [("update", [{"table": "coins"}])])


if __name__ == "__main__":
    unittest.main()
