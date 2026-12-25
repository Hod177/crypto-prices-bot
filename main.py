#!/usr/bin/env python3
"""
Crypto Prices Bot → Telegram

- Watches a list of coins (CoinGecko, free, no API key required)
- Alerts when 24h change crosses your threshold
- Optional periodic price snapshot

Runs anywhere: Railway, Render, VPS, local.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

# ==================== CONFIG ====================
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHANNELS = [
    ch.strip()
    for ch in os.getenv("TELEGRAM_CHANNELS", "").split(",")
    if ch.strip()
]

# CoinGecko ids, comma-separated
# https://api.coingecko.com/api/v3/coins/list
COINS = [
    c.strip().lower()
    for c in os.getenv("COINS", "bitcoin,ethereum,solana").split(",")
    if c.strip()
]
VS_CURRENCY = os.getenv("VS_CURRENCY", "usd").strip().lower()

# Alert when |24h %| >= this (e.g. 5 = ±5%)
ALERT_PERCENT = float(os.getenv("ALERT_PERCENT", "5"))

# Optional: post a full snapshot every N minutes (0 = off)
SNAPSHOT_MINUTES = int(os.getenv("SNAPSHOT_MINUTES", "0"))

CHECK_INTERVAL = max(30, int(os.getenv("CHECK_INTERVAL", "120")))
STATE_FILE = os.getenv("STATE_FILE", "crypto_state.json")

COINGECKO_URL = "https://api.coingecko.com/api/v3/simple/price"
# ================================================


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%S UTC")


def load_state() -> dict[str, Any]:
    path = Path(STATE_FILE)
    if not path.exists():
        return {"last_alert": {}, "last_snapshot": 0}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("last_alert", {})
            data.setdefault("last_snapshot", 0)
            return data
    except (OSError, json.JSONDecodeError, TypeError) as e:
        print(f"[{utc_now()}] Warning: state load: {e}")
    return {"last_alert": {}, "last_snapshot": 0}


def save_state(state: dict[str, Any]) -> None:
    try:
        Path(STATE_FILE).write_text(json.dumps(state), encoding="utf-8")
    except OSError as e:
        print(f"[{utc_now()}] Warning: state save: {e}")


def telegram_post(
    method: str, payload: dict[str, Any], timeout: int = 20, retries: int = 2
) -> tuple[bool, Any]:
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}"
    last_error: Any = None
    for attempt in range(retries + 1):
        try:
            r = requests.post(url, json=payload, timeout=timeout)
            data = r.json() if r.content else {}
            if r.ok and data.get("ok"):
                return True, data
            last_error = data.get("description") or r.text
            if r.status_code == 429:
                retry_after = int(r.headers.get("Retry-After", 5))
                print(f"[{utc_now()}] Telegram rate limit, sleep {retry_after}s")
                time.sleep(retry_after)
                continue
            if 400 <= r.status_code < 500 and r.status_code != 429:
                break
        except requests.RequestException as e:
            last_error = str(e)
        if attempt < retries:
            time.sleep(1.5 * (attempt + 1))
    return False, last_error


def send_message(text: str) -> None:
    for channel in TELEGRAM_CHANNELS:
        ok, result = telegram_post(
            "sendMessage",
            {
                "chat_id": channel,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
        )
        if ok:
            print(f"[{utc_now()}] ✅ Sent to {channel}")
        else:
            print(f"[{utc_now()}] ❌ Failed {channel}: {result}")


def fetch_prices(coin_ids: list[str]) -> dict[str, dict[str, float]]:
    """Return {id: {price, change_24h, ...}}."""
    if not coin_ids:
        return {}
    try:
        r = requests.get(
            COINGECKO_URL,
            params={
                "ids": ",".join(coin_ids),
                "vs_currencies": VS_CURRENCY,
                "include_24hr_change": "true",
                "include_24hr_vol": "true",
            },
            timeout=25,
            headers={"Accept": "application/json"},
        )
        if r.status_code == 429:
            print(f"[{utc_now()}] CoinGecko rate limit — will retry later")
            time.sleep(60)
            return {}
        r.raise_for_status()
        raw = r.json()
        out: dict[str, dict[str, float]] = {}
        for cid, row in (raw or {}).items():
            out[cid] = {
                "price": float(row.get(VS_CURRENCY) or 0),
                "change_24h": float(row.get(f"{VS_CURRENCY}_24h_change") or 0),
                "vol_24h": float(row.get(f"{VS_CURRENCY}_24h_vol") or 0),
            }
        return out
    except requests.RequestException as e:
        print(f"[{utc_now()}] CoinGecko error: {e}")
        return {}


def fmt_price(n: float) -> str:
    if n >= 1000:
        return f"{n:,.2f}"
    if n >= 1:
        return f"{n:,.4f}"
    return f"{n:.6f}"


def fmt_change(pct: float) -> str:
    sign = "+" if pct >= 0 else ""
    return f"{sign}{pct:.2f}%"


def display_name(coin_id: str) -> str:
    return coin_id.replace("-", " ").title()


def process(state: dict[str, Any]) -> dict[str, Any]:
    prices = fetch_prices(COINS)
    if not prices:
        print(f"[{utc_now()}] No price data")
        return state

    last_alert: dict[str, float] = state.setdefault("last_alert", {})
    now_ts = time.time()

    # --- Alerts on big 24h moves ---
    for cid, row in prices.items():
        change = row["change_24h"]
        price = row["price"]
        if abs(change) < ALERT_PERCENT:
            continue

        # Avoid spam: only re-alert if change moved by another full threshold band
        prev = last_alert.get(cid)
        if prev is not None and abs(change - prev) < ALERT_PERCENT:
            continue

        emoji = "🟢" if change >= 0 else "🔴"
        direction = "UP" if change >= 0 else "DOWN"
        msg = (
            f"{emoji} <b>{display_name(cid)} {direction}</b>\n\n"
            f"Price: <b>{fmt_price(price)} {VS_CURRENCY.upper()}</b>\n"
            f"24h: <b>{fmt_change(change)}</b>\n"
            f"Threshold: ±{ALERT_PERCENT}%"
        )
        print(f"[{utc_now()}] Alert {cid}: {fmt_change(change)}")
        send_message(msg)
        last_alert[cid] = change
        time.sleep(0.6)

    # --- Optional periodic snapshot ---
    if SNAPSHOT_MINUTES > 0:
        last_snap = float(state.get("last_snapshot") or 0)
        if now_ts - last_snap >= SNAPSHOT_MINUTES * 60:
            lines = ["📈 <b>Crypto prices</b>", ""]
            for cid in COINS:
                row = prices.get(cid)
                if not row:
                    continue
                lines.append(
                    f"<b>{display_name(cid)}</b>: "
                    f"{fmt_price(row['price'])} {VS_CURRENCY.upper()} "
                    f"({fmt_change(row['change_24h'])})"
                )
            send_message("\n".join(lines))
            state["last_snapshot"] = now_ts
            print(f"[{utc_now()}] Snapshot sent")

    save_state(state)
    print(f"[{utc_now()}] Checked {len(prices)} coin(s)")
    return state


def main() -> None:
    print("=" * 56)
    print("💰 Crypto Prices Bot")
    print(f"Python {sys.version.split()[0]}")
    print("=" * 56)
    print(f"Coins: {', '.join(COINS)}")
    print(f"Currency: {VS_CURRENCY.upper()}")
    print(f"Alert ±{ALERT_PERCENT}% (24h)")
    print(f"Snapshot every: {SNAPSHOT_MINUTES or 'off'} min")
    print(f"Poll every {CHECK_INTERVAL}s")
    print(f"Channels: {TELEGRAM_CHANNELS or '(none)'}")
    print("=" * 56)

    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHANNELS:
        print("❌ Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHANNELS")
        sys.exit(1)
    if not COINS:
        print("❌ Set COINS (e.g. bitcoin,ethereum,solana)")
        sys.exit(1)

    state = load_state()

    while True:
        try:
            state = process(state)
        except Exception as e:
            print(f"[{utc_now()}] Error: {e}")
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
