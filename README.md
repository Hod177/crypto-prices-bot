# crypto-prices-bot

Telegram bot for **crypto prices**:

- Alerts when a coin moves ±X% in 24h  
- Optional periodic price snapshot  
- **Free** data via [CoinGecko](https://www.coingecko.com) (no API key)  
- Runs on **Railway, Render, VPS, or local** — no host lock-in  

## Example alerts

```text
🟢 Bitcoin UP
Price: 97,250.00 USD
24h: +6.12%
Threshold: ±5%
```

```text
🔴 Ethereum DOWN
Price: 3,210.50 USD
24h: -5.40%
```

## Env vars

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `TELEGRAM_BOT_TOKEN` | yes | | BotFather token |
| `TELEGRAM_CHANNELS` | yes | | `@channel` or chat id |
| `COINS` | no | `bitcoin,ethereum,solana` | CoinGecko ids |
| `VS_CURRENCY` | no | `usd` | usd, eur, gbp, … |
| `ALERT_PERCENT` | no | `5` | Alert if \|24h %\| ≥ this |
| `SNAPSHOT_MINUTES` | no | `0` | Full list every N min (`0` = off) |
| `CHECK_INTERVAL` | no | `120` | Seconds between checks |

Coin ids: [api.coingecko.com/api/v3/coins/list](https://api.coingecko.com/api/v3/coins/list)  
Examples: `bitcoin`, `ethereum`, `solana`, `ripple`, `cardano`, `dogecoin`, `binancecoin`

## Railway

1. New Project → GitHub → `Hod177/crypto-prices-bot`  
2. Variables: token, channels, coins, thresholds  
3. Start command: `python main.py`  
4. Logs: `💰 Crypto Prices Bot`

## Local / VPS / Docker

```bash
pip install -r requirements.txt
export TELEGRAM_BOT_TOKEN=...
export TELEGRAM_CHANNELS=@yourchannel
export COINS=bitcoin,ethereum,solana
export ALERT_PERCENT=5
export SNAPSHOT_MINUTES=60
python main.py
```

```bash
docker build -t crypto-prices-bot .
docker run -d --env-file .env --name crypto crypto-prices-bot
```

## Notes

- CoinGecko free tier has rate limits; `CHECK_INTERVAL=120` is safe.  
- Bot must be **admin** of the Telegram channel.  

## License

MIT
