# crypto-prices-bot

Telegram crypto price bot with two modes:

| Mode | Source | Speed | API key |
|------|--------|-------|---------|
| `coingecko` | CoinGecko REST poll | ~1–2 min | None |
| **`binance`** | Binance **WebSocket** | Live ticks | None |

## Binance live mode (fast)

```text
MODE=binance
COINS=BTC,ETH,SOL
BINANCE_QUOTE=USDT
TICK_ALERT_PERCENT=1.0
ALERT_PERCENT=5
ALERT_COOLDOWN=60
SNAPSHOT_MINUTES=15
```

- Streams `miniTicker` over public WebSocket (no Binance account).
- Alerts when price moves **±TICK_ALERT_PERCENT** from the last-alert baseline, or **±ALERT_PERCENT** on 24h.
- `ALERT_COOLDOWN` stops Telegram spam (default 60s per symbol).
- Optional snapshot every N minutes.

## CoinGecko mode (simple)

```text
MODE=coingecko
COINS=bitcoin,ethereum,solana
CHECK_INTERVAL=120
ALERT_PERCENT=5
```

## Railway

1. Deploy `Hod177/crypto-prices-bot`
2. Set env vars (at least token, channels, `MODE=binance`, `COINS=BTC,ETH,SOL`)
3. Start: `python main.py`

## Local

```bash
pip install -r requirements.txt
export TELEGRAM_BOT_TOKEN=...
export TELEGRAM_CHANNELS=@channel
export MODE=binance
export COINS=BTC,ETH,SOL
python main.py
```

## Notes

- Every **second** Telegram posts are still a bad idea (flood limits). Live **detection** is fast; alerts are rate-limited.
- For “post every minute”, set `SNAPSHOT_MINUTES=1`.
- Bot must be admin of the channel.

## License

MIT
