# Strategies
You can add your own strategy to this folder. The filename must end with `_strategy.py`,
and contain the following:

```python
from binance_trade_bot.auto_trader import AutoTrader

class Strategy(AutoTrader):

    def scout(self):
        # Your custom scout method

```

Then, set your `strategy` configuration to your strategy name. If you named your file
`custom_strategy.py`, you'd need to put `strategy=custom` in your config file.

You can put your strategy in a subfolder, and the bot will still find it. If you'd like to
share your strategy with others, try using git submodules.

Some premade strategies are listed below:
## `default`

## `multiple_coins`
The bot is less likely to get stuck

## `mood`
The default strategy with one extra check: it does not buy a coin while the news and social mood around it is very
bearish. If the best coin to jump to is filtered out, it takes the next profitable one, or stays where it is.

The mood is the daily [AssetFeed](https://assetfeed.com/market-data/api?utm_source=github&utm_medium=pr&utm_campaign=integrations&utm_content=binance-trade-bot) sentiment index, from 0 (very bearish) to 100
(very bullish). It is not a price and not a trading signal. Set `strategy=mood` and your key in the environment:

```shell
export ASSETFEED_API_KEY=your_key
export MOOD_THRESHOLD=20  # optional, skip coins at or below this value
```

- The data is daily and can lag by a day or two. The latest value among the last three days of the series is used.
- A coin with no recent value, an API error or no key means no filtering: the bot behaves like `default`.
- Only coins the bot is about to buy are looked up, and the answer is cached for 12 hours.
- The first purchase made when `current_coin` is empty is not filtered.
- `backtest.py` ignores the filter.
- Mood values are written to the local log only. They are not sent as Apprise notifications.
