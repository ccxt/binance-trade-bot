"""
The default strategy, except that it does not buy a coin while the mood around it is very bearish.

The mood is the daily AssetFeed sentiment index, 0 (very bearish) to 100 (very bullish):
https://assetfeed.com/market-data/api?utm_source=github&utm_medium=pr&utm_campaign=integrations&utm_content=binance-trade-bot
Set ASSETFEED_API_KEY to turn the filter on. MOOD_THRESHOLD changes the limit (default 20).
"""
import os
import time

import requests

from binance_trade_bot.strategies.default_strategy import Strategy as DefaultStrategy

API_URL = "https://api.assetfeed.com/api/v2"
DAYS = 7  # history to request
RECENT_DAYS = 3  # an index value older than this many of the latest days is ignored
CACHE_SECONDS = 12 * 60 * 60
RETRY_SECONDS = 60 * 60


class Strategy(DefaultStrategy):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.api_key = os.environ.get("ASSETFEED_API_KEY")
        self.mood_threshold = float(os.environ.get("MOOD_THRESHOLD") or 20)
        self.known_symbols = set()  # symbols AssetFeed has a coin for
        self.moods = {}  # symbol -> (expires at, index value or None)
        self.paused_until = 0

    def initialize(self):
        if not self.api_key:
            self.logger.warning("ASSETFEED_API_KEY is not set, the mood filter is off")
        super().initialize()

    def _api_get(self, endpoint, params):
        response = requests.get(
            f"{API_URL}/{endpoint}", params=params, headers={"Authorization": f"Bearer {self.api_key}"}, timeout=5
        )
        response.raise_for_status()
        return response.json()["data"]

    def _fetch_mood(self, symbol):
        """
        Latest index value of a coin, or None if there is no recent one
        """
        if symbol not in self.known_symbols:
            # the lookup is fuzzy, another coin's mood must not decide about this one
            found = str(self._api_get("get_crypto_details", {"identifier": symbol})["symbol"])
            if found.upper() != symbol.upper():
                raise ValueError(f"AssetFeed has no coin with the symbol {symbol}")
            self.known_symbols.add(symbol)

        chart = self._api_get(
            "get_chart_data", {"class": "crypto", "identifier": symbol, "kind": "index", "days": DAYS}
        )
        series = sorted(chart["series"], key=lambda point: point["date"])
        for point in reversed(series[-RECENT_DAYS:]):
            # null is a day with too few posts to tell, not a zero
            if point["value"] is not None:
                # also rejects NaN and infinity, which the JSON parser lets through
                if type(point["value"]) not in (int, float) or not 0 <= point["value"] <= 100:
                    raise ValueError(f"unexpected index value for {symbol}: {point['value']!r:.40}")
                skip = " - very bearish, not buying it" if point["value"] <= self.mood_threshold else ""
                # notification=False: the data stays in the local log, it is not sent to Apprise
                self.logger.info(f"{symbol} mood index on {point['date']}: {point['value']}{skip}", notification=False)
                return point["value"]
        return None

    def is_very_bearish(self, symbol):
        """
        False when the mood is unknown: the filter never stops the bot from trading on missing data
        """
        # backtest.py has a simulated clock, today's mood says nothing about past prices
        if not self.api_key or hasattr(self.manager, "datetime"):
            return False

        now = time.time()
        expires, value = self.moods.get(symbol, (0, None))
        if now >= expires:
            if now < self.paused_until:
                return False
            try:
                value = self._fetch_mood(symbol)
                expires = now + CACHE_SECONDS
            except (requests.RequestException, ValueError, KeyError, TypeError) as error:
                value = None
                expires = now + RETRY_SECONDS
                response = getattr(error, "response", None)
                if response is not None and response.status_code in (401, 403, 429):
                    self.paused_until = expires
                self.logger.warning(f"No mood for {symbol}, not filtering it: {error}", notification=False)
            self.moods[symbol] = (expires, value)

        return value is not None and value <= self.mood_threshold

    def _jump_to_best_coin(self, coin, coin_price):
        """
        Same as the default, but walks down the list until it finds a coin that is not very bearish
        """
        ratio_dict = {k: v for k, v in self._get_ratios(coin, coin_price).items() if v > 0}

        for pair in sorted(ratio_dict, key=ratio_dict.get, reverse=True):
            if not self.is_very_bearish(pair.to_coin_id):
                self.logger.info(f"Will be jumping from {coin} to {pair.to_coin_id}")
                self.transaction_through_bridge(pair)
                return

    def bridge_scout(self):
        """
        Same as the default, but leftover bridge coin is not spent on a very bearish coin
        """
        current_coin = self.db.get_current_coin()
        if self.manager.get_currency_balance(current_coin.symbol) > self.manager.get_min_notional(
            current_coin.symbol, self.config.BRIDGE.symbol
        ):
            return

        bridge_balance = self.manager.get_currency_balance(self.config.BRIDGE.symbol)

        for coin in self.db.get_coins():
            coin_price = self.manager.get_ticker_price(coin + self.config.BRIDGE)
            if coin_price is None:
                continue

            if any(v > 0 for v in self._get_ratios(coin, coin_price).values()):
                continue

            if bridge_balance > self.manager.get_min_notional(coin.symbol, self.config.BRIDGE.symbol):
                if self.is_very_bearish(coin.symbol):
                    continue
                self.logger.info(f"Will be purchasing {coin} using bridge coin")
                self.manager.buy_alt(coin, self.config.BRIDGE)
                self.db.set_current_coin(coin)
                return
