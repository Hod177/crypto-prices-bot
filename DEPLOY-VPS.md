# Deploy crypto-prices-bot on any Linux VPS

## Docker Compose

```bash
git clone https://github.com/Hod177/crypto-prices-bot.git && cd crypto-prices-bot
mkdir -p data
cp .env.example .env && nano .env
# MODE=binance, COINS=BTC,ETH,SOL, SNAPSHOT_MINUTES=1, etc.
docker compose up -d --build
docker compose logs -f
```

## systemd

```bash
sudo useradd -r -m -d /opt/crypto-prices-bot -s /bin/bash bot || true
sudo git clone https://github.com/Hod177/crypto-prices-bot.git /opt/crypto-prices-bot
cd /opt/crypto-prices-bot
sudo -u bot python3 -m venv .venv
sudo -u bot .venv/bin/pip install -r requirements.txt
sudo -u bot cp .env.example .env && sudo -u bot nano .env
sudo cp deploy/crypto-prices-bot.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now crypto-prices-bot
sudo journalctl -u crypto-prices-bot -f
```

Required env: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHANNELS`, plus mode/coins settings.
