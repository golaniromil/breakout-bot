# Price Action Breakout Bot

A small Python trading system that uses **one engine for backtesting and paper trading**, so both follow the same rules.

![Trading bot dashboard](cover.png)

- Breaks of confirmed swing highs and lows, entered at the next candle's open
- Position sizing by account risk, with stop loss and reward target
- Daily loss limit, leverage cap and a limit on how far away the stop can be
- Adjustable fees for any broker or country (percentage, fixed or both), plus slippage
- Conservative fills: if a candle touches both stop and target, the stop counts
- Paper mode on live public candles, with saved state that survives a restart
- Light dashboard in a single HTML file

No packages to install. No API keys. It cannot place real orders.

## Use it

```
python bot.py backtest BTCUSDT 1h --days 730
python bot.py paper BTCUSDT 1m
python test_bot.py
```

Set your own broker's costs, for example `--fee-pct 0.1 --fee-fixed 1`. The defaults are only placeholders.

Use your own data with `--csv candles.csv` (columns: `time, open, high, low, close`, time in unix seconds). Open `dashboard.html` to see the result.

The built-in breakout rule is an example to show how the system works. Replace it with your own strategy. This is not financial advice.

Built with AI coding tools.
