# Signal Trading Bot — Paper Trading First

A signal-driven crypto trading bot that:

1. **Reads real trading signals** from keyless sources: technical signals computed from real OHLCV (Binance/Kraken/Coinbase), real trader posts from StockTwits, X.com (Twitter API v2, needs a bearer token), a local signal feed (paste signals from *any* platform), a webhook (TradingView / custom platforms), Reddit (best effort), or a mock generator for demos.
2. **Uses real, live coin prices** from public exchange APIs (Binance → Binance US → Kraken → Coinbase → CoinGecko, with automatic fallback). No API key needed for market data.
3. **Executes paper trades** in simulation: simulated fills, fees, slippage, stop-loss / take-profit, position sizing and risk limits — all tracked with a persistent equity curve and trade history.
4. **Only trades crypto** — equities, forex and unknown tickers are rejected.
5. **Goes live only when you explicitly allow it** — live trading is hard-locked behind a flag and real exchange credentials. By default the bot can only simulate.

> This is tooling for your own research. Paper mode never touches a real exchange account. Read the risk notes at the bottom.

---

## Quick start

```bash
cd trading-bot
pip install -r requirements.txt

# Continuous paper mode using the default (technical, real signals) source
python -m bot.main --poll 30

# One cycle only
python -m bot.main --once

# Explicit source: technical | stocktwits | x | reddit | file | webhook | mock | all
python -m bot.main --source stocktwits --poll 60
```

Real market data works even if Binance is geo-blocked; the price feed falls back to Kraken/Coinbase/CoinGecko automatically. The technical source fetches OHLCV the same way.

The web dashboard (with the bot loop) is at http://127.0.0.1:8788 — see "Web dashboard".

---

## Signal format

The parser is heuristic and tolerant of informal language. It understands:

- **Symbols**: `$BTC`, `#SOL`, `BTCUSDT`, `ETH/USDT`, or bare known tickers (`BTC`, `ETH`, `SOL`, ...). Unknown tickers work when written as `$TICKER`, but only crypto assets are traded.
- **Direction**: `LONG`, `BUY`, `BULLISH`, `SHORT`, `SELL`, `BEARISH` (plus common variants).
- **Prices**: labelled numbers such as `entry 42000`, `@ 42000`, `SL 41000`, `stop loss 41000`, `invalidation 41000`, `TP 45000`, `target 45000`. Multiple TPs are supported (`TP 45000 47000 50000`). Percentages work too (`SL 2%`, `TP 5%`) and are computed from entry.
- **Leverage**: `10x`, `leverage 5`.

Examples that parse:

```
$LONG BTC entry 42000 SL 41000 TP 45000 47000 10x
SHORT ETH/USDT @ 3000 stop 3080 target 2800 2700
$SOL breakout — buy above 150, invalidation 142, targets 180 / 200
DOGE long now, sl 4%, tp 9%
```

If a signal has no entry price, the bot opens at the current live price. If it has no stop loss, the configured default stop percentage is used.

---

## Signal sources (`--source`)

| Source | Flag | Needs | Notes |
|---|---|---|---|
| Technical (real, no key) | `technical` | nothing | Signals from real OHLCV via Binance/Kraken/Coinbase (EMA cross, RSI extremes, breakouts). |
| StockTwits (real, no key) | `stocktwits` | nothing | Real trader posts with bullish/bearish sentiment from public crypto symbol streams. |
| X.com / Twitter | `x` | `X_BEARER_TOKEN` | Polls `/2/tweets/search/recent` with a configurable query and de-duplicates by tweet id. |
| Reddit (best effort) | `reddit` | may be blocked | Signals from public crypto subreddits. |
| Local feed | `file` | nothing | Reads newline-delimited JSON (or plain text) from `data/signals.jsonl`. Paste signals from any platform. |
| Webhook | `webhook` | nothing | Small HTTP server accepts `POST /signal` so TradingView or other platforms can push signals. |
| Mock | `mock` | nothing | Synthetic signals for demo/testing only. |
| All | `all` | as needed | Runs every configured source at once. |
| Combined | e.g. `technical,stocktwits` | nothing | `--source` accepts a comma-separated list. |

X.com API note: free/basic tiers have strict rate limits. The bot uses recent-search polling with a configurable interval; increase `--poll` if you hit 429s. For reliable, unrestricted signal intake, the `file` and `webhook` sources are the most practical on free tiers.

---

## Configuration

Defaults live in `config.json` and can be overridden per-run with CLI flags. Environment variables can supply secrets:

- `X_BEARER_TOKEN` — Twitter API v2 bearer token (for `x` source).
- `X_QUERY` — optional override of the recent-search query.

Key settings in `config.json`:

- `starting_balance` — simulated USDT balance (default 10000).
- `risk_per_trade_pct` — % of equity risked per trade (default 1.0). Position size is derived from stop distance.
- `default_stop_pct` / `default_take_profit_pct` — fallback stop/target when a signal has none.
- `max_open_positions`, `max_exposure_pct` — risk caps.
- `fee_pct` / `slippage_pct` — simulated execution costs.
- `min_confidence` — minimum parser confidence to trade a signal (default 0.5).
- `poll_seconds` — poll interval.
- `symbols` / `blacklist` — universe and deny list (crypto only).
- `state_file` — where portfolio state is persisted.

---

## Live trading (disabled by default)

Live trading is intentionally gated. It will refuse to start unless **all** of the following are true:

- You pass `--mode live`
- You pass `--i-understand-live-trading`
- `config.json` → `live.allow_live_trading` is `true`
- Exchange API keys are present in `BINANCE_API_KEY` / `BINANCE_API_SECRET`

Even then, this repo ships only the adapter interface — wire your own execution layer and test it thoroughly in paper mode first. The default and recommended path is `--mode paper` (the default).

---

## Web dashboard (localhost)

```bash
# Dashboard + trading loop together (recommended for a live view)
python -m bot.dashboard --with-bot --poll 5

# Or dashboard only, showing saved state from a bot you run separately
python -m bot.dashboard
```

Open **http://127.0.0.1:8788**. It shows live prices, equity/KPIs, a canvas equity curve, open positions, closed trades and the signal stream — and you can push a signal straight into the engine from the input box (`POST /api/signal`). Use `--port 8789` to change the port and `--host 0.0.0.0` to expose it beyond localhost.

JSON endpoints: `GET /api/state`, `GET /api/prices`, `GET /api/health`, `POST /api/signal`.

---

## Backtest + report

```bash
python -m bot.backtest --target 250 --out reports
```

Fetches real historical OHLCV (Binance/Kraken/Coinbase fallback) for BTC/ETH/SOL/XRP/ADA/DOGE/LINK/AVAX, derives technical signals (EMA cross, RSI extremes, breakouts), replays them through the same paper engine (same sizing, fees, slippage, SL/TP and risk rules), and writes:

- `reports/backtest_report.md` — PnL summary, PnL by symbol/direction, exit reasons, top winners/losers
- `reports/trade_book.csv` — one row per closed trade
- `reports/journal.md` — one narrative entry per trade (signal, entry/exit, PnL, reason, R-multiple)
- `reports/signals.csv`, `reports/equity_curve.csv`
- `reports/index.html` — visual version

---

## Tests

```bash
python -m unittest discover -s tests -v
```

---

## Files

```
trading-bot/
  config.json            # editable defaults
  requirements.txt
  .env.example
  run_paper.py           # convenience launcher
  bot/
    main.py              # CLI + orchestration loop
    backtest.py          # historical replay
    report.py            # backtest report generation
    models.py            # Signal / Position / Trade dataclasses
    config.py            # config loading + env overrides
    market/
      data.py            # live multi-provider price feed
      ohlcv.py           # historical OHLCV (Binance/Kraken/Coinbase)
      crypto.py          # crypto-only asset universe
    signals/
      base.py            # SignalSource interface
      parser.py          # text -> structured signal
      technical.py       # real signals from OHLCV
      stocktwits.py      # real trader signals (StockTwits)
      reddit.py          # real signals (Reddit, best effort)
      x_com.py           # X.com recent-search source
      feed.py            # local JSONL feed source
      webhook.py         # HTTP webhook source
      mock.py            # demo signal generator
    trading/
      portfolio.py       # positions, balance, P&L, equity curve
      engine.py          # paper execution + risk + SL/TP management
    storage/store.py     # JSON state persistence
    utils/logger.py      # logging setup
  data/                  # created at runtime: signals.jsonl + state
  tests/
```

## Risk notes

- Paper results are not live results. Slippage, latency, API outages and partial fills differ in reality.
- Signals from social media are low quality on average. The parser intentionally rejects ambiguous signals and the risk engine caps exposure.
- Never risk money you cannot afford to lose. This software is provided as-is, without warranty.
