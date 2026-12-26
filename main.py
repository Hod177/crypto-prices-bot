#!/usr/bin/env python3
"""
Crypto Prices Bot → Telegram

Modes (env MODE):
  coingecko  — poll CoinGecko (default, no key, good for 1–5 min)
  binance    — Binance public WebSocket (fast ticks, no key)

Alerts on % moves; optional periodic snapshots.
Runs on Railway, Render, VPS, or local.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

# ==================== CONFIG ====================
MODE = os.getenv("MODE", "coingecko").strip().lower()  # coingecko | binance

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHANNELS = [
    ch.strip()
    for ch in os.getenv("TELEGRAM_CHANNELS", "").split(",")
    if ch.strip()
]

# CoinGecko ids OR Binance base assets depending on mode
# coingecko: bitcoin,ethereum,solana
# binance:   BTC,ETH,SOL  (paired with quote, default USDT)
COINS = [
    c.strip()
    for c in os.getenv("COINS", "bitcoin,ethereum,solana").split(",")
    if c.strip()
]
VS_CURRENCY = os.getenv("VS_CURRENCY", "usd").strip().lower()
BINANCE_QUOTE = os.getenv("BINANCE_QUOTE", "USDT").strip().upper()

# Alert when move from last-alert baseline exceeds this %
ALERT_PERCENT = float(os.getenv("ALERT_PERCENT", "5"))
# Binance: also alert on short move from session open / last snapshot price
TICK_ALERT_PERCENT = float(os.getenv("TICK_ALERT_PERCENT", "1.0"))

SNAPSHOT_MINUTES = int(os.getenv("SNAPSHOT_MINUTES", "0"))
CHECK_INTERVAL = max(15, int(os.getenv("CHECK_INTERVAL", "120")))
STATE_FILE = os.getenv("STATE_FILE", "crypto_state.json")

# Min seconds between Telegram alerts per symbol (anti-spam)
ALERT_COOLDOWN = max(10, int(os.getenv("ALERT_COOLDOWN", "60")))

COINGECKO_URL = "https://api.coingecko.com/api/v3/simple/price"
BINANCE_WS = "wss://stream.binance.com:9443/stream"
BINANCE_REST = "https://api.binance.com/api/v3/ticker/24hr"
# ================================================

# Shared live book for Binance mode: symbol -> {price, open, change_24h, last_alert_ts, baseline}
_live: dict[str, dict[str, Any]] = {}
_live_lock = threading.Lock()


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%S UTC")


def load_state() -> dict[str, Any]:
    path = Path(STATE_FILE)
    if not path.exists():
        return {"last_alert": {}, "last_snapshot": 0, "baselines": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("last_alert", {})
            data.setdefault("last_snapshot", 0)
            data.setdefault("baselines", {})
            return data
    except (OSError, json.JSONDecodeError, TypeError) as e:
        print(f"[{utc_now()}] Warning: state load: {e}")
    return {"last_alert": {}, "last_snapshot": 0, "baselines": {}}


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


def fmt_price(n: float) -> str:
    if n >= 1000:
        return f"{n:,.2f}"
    if n >= 1:
        return f"{n:,.4f}"
    return f"{n:.8f}".rstrip("0").rstrip(".")


def fmt_change(pct: float) -> str:
    sign = "+" if pct >= 0 else ""
    return f"{sign}{pct:.2f}%"


def display_name(coin_id: str) -> str:
    return coin_id.replace("-", " ").upper() if len(coin_id) <= 6 else coin_id.replace("-", " ").title()


# -------------------- CoinGecko --------------------

def fetch_coingecko(coin_ids: list[str]) -> dict[str, dict[str, float]]:
    if not coin_ids:
        return {}
    try:
        r = requests.get(
            COINGECKO_URL,
            params={
                "ids": ",".join(c.lower() for c in coin_ids),
                "vs_currencies": VS_CURRENCY,
                "include_24hr_change": "true",
                "include_24hr_vol": "true",
            },
            timeout=25,
            headers={"Accept": "application/json"},
        )
        if r.status_code == 429:
            print(f"[{utc_now()}] CoinGecko rate limit")
            time.sleep(60)
            return {}
        r.raise_for_status()
        raw = r.json()
        out: dict[str, dict[str, float]] = {}
        for cid, row in (raw or {}).items():
            out[cid] = {
                "price": float(row.get(VS_CURRENCY) or 0),
                "change_24h": float(row.get(f"{VS_CURRENCY}_24h_change") or 0),
            }
        return out
    except requests.RequestException as e:
        print(f"[{utc_now()}] CoinGecko error: {e}")
        return {}


def process_coingecko(state: dict[str, Any]) -> dict[str, Any]:
    prices = fetch_coingecko(COINS)
    if not prices:
        print(f"[{utc_now()}] No price data")
        return state

    last_alert: dict[str, float] = state.setdefault("last_alert", {})
    now_ts = time.time()

    for cid, row in prices.items():
        change = row["change_24h"]
        price = row["price"]
        if abs(change) < ALERT_PERCENT:
            continue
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

    if SNAPSHOT_MINUTES > 0:
        last_snap = float(state.get("last_snapshot") or 0)
        if now_ts - last_snap >= SNAPSHOT_MINUTES * 60:
            lines = ["📈 <b>Crypto prices</b> (CoinGecko)", ""]
            for cid in COINS:
                row = prices.get(cid.lower())
                if not row:
                    continue
                lines.append(
                    f"<b>{display_name(cid)}</b>: "
                    f"{fmt_price(row['price'])} {VS_CURRENCY.upper()} "
                    f"({fmt_change(row['change_24h'])})"
                )
            send_message("\n".join(lines))
            state["last_snapshot"] = now_ts

    save_state(state)
    print(f"[{utc_now()}] Checked {len(prices)} coin(s)")
    return state


# -------------------- Binance --------------------

def binance_symbols() -> list[str]:
    """Map COINS to Binance symbols like BTCUSDT."""
    symbols = []
    for c in COINS:
        base = c.upper().replace("USDT", "").replace("BUSD", "")
        # allow full symbol already
        if c.upper().endswith(BINANCE_QUOTE):
            symbols.append(c.upper())
        else:
            symbols.append(f"{base}{BINANCE_QUOTE}")
    return symbols


def seed_binance_24h(symbols: list[str]) -> None:
    """REST seed for open price / 24h change."""
    for sym in symbols:
        try:
            r = requests.get(BINANCE_REST, params={"symbol": sym}, timeout=15)
            if not r.ok:
                print(f"[{utc_now()}] Binance REST {sym}: {r.status_code}")
                continue
            row = r.json()
            price = float(row.get("lastPrice") or 0)
            open_p = float(row.get("openPrice") or price)
            change = float(row.get("priceChangePercent") or 0)
            with _live_lock:
                _live[sym] = {
                    "price": price,
                    "open": open_p,
                    "change_24h": change,
                    "baseline": price,
                    "last_alert_ts": 0.0,
                }
            print(f"[{utc_now()}] Seeded {sym} @ {fmt_price(price)} ({fmt_change(change)})")
        except (requests.RequestException, ValueError, TypeError) as e:
            print(f"[{utc_now()}] Seed error {sym}: {e}")


def maybe_alert_binance(sym: str, price: float, change_24h: float) -> None:
    with _live_lock:
        row = _live.get(sym) or {}
        baseline = float(row.get("baseline") or price)
        last_ts = float(row.get("last_alert_ts") or 0)

    if baseline <= 0:
        return
    move = ((price - baseline) / baseline) * 100.0
    now = time.time()

    # Tick alert vs baseline OR large 24h move
    fire = abs(move) >= TICK_ALERT_PERCENT or abs(change_24h) >= ALERT_PERCENT
    if not fire:
        return
    if now - last_ts < ALERT_COOLDOWN:
        return

    emoji = "🟢" if move >= 0 else "🔴"
    direction = "UP" if move >= 0 else "DOWN"
    msg = (
        f"{emoji} <b>{sym} {direction}</b> · Binance live\n\n"
        f"Price: <b>{fmt_price(price)} {BINANCE_QUOTE}</b>\n"
        f"Since alert baseline: <b>{fmt_change(move)}</b>\n"
        f"24h: <b>{fmt_change(change_24h)}</b>"
    )
    print(f"[{utc_now()}] Alert {sym}: tick {fmt_change(move)} / 24h {fmt_change(change_24h)}")
    send_message(msg)

    with _live_lock:
        if sym not in _live:
            _live[sym] = {}
        _live[sym]["baseline"] = price  # reset baseline after alert
        _live[sym]["last_alert_ts"] = now
        _live[sym]["price"] = price
        _live[sym]["change_24h"] = change_24h


def on_binance_message(symbol_hint: str, data: dict[str, Any]) -> None:
    """Handle miniTicker or trade-like payload."""
    try:
        # combined stream: {"stream":"btcusdt@miniTicker","data":{...}}
        payload = data.get("data") if "data" in data else data
        sym = (payload.get("s") or symbol_hint or "").upper()
        if not sym:
            return
        price = float(payload.get("c") or payload.get("p") or 0)  # close or price
        if price <= 0:
            return
        open_p = float(payload.get("o") or 0)
        with _live_lock:
            prev = _live.get(sym) or {}
            if open_p <= 0:
                open_p = float(prev.get("open") or price)
            change_24h = ((price - open_p) / open_p * 100.0) if open_p else float(prev.get("change_24h") or 0)
            baseline = float(prev.get("baseline") or price)
            _live[sym] = {
                "price": price,
                "open": open_p,
                "change_24h": change_24h,
                "baseline": baseline,
                "last_alert_ts": float(prev.get("last_alert_ts") or 0),
            }
        maybe_alert_binance(sym, price, change_24h)
    except (TypeError, ValueError, KeyError) as e:
        print(f"[{utc_now()}] WS parse error: {e}")


def binance_snapshot(state: dict[str, Any]) -> None:
    if SNAPSHOT_MINUTES <= 0:
        return
    now_ts = time.time()
    last_snap = float(state.get("last_snapshot") or 0)
    if now_ts - last_snap < SNAPSHOT_MINUTES * 60:
        return
    with _live_lock:
        items = list(_live.items())
    if not items:
        return
    lines = ["📈 <b>Crypto prices</b> (Binance live)", ""]
    for sym, row in sorted(items):
        lines.append(
            f"<b>{sym}</b>: {fmt_price(float(row.get('price') or 0))} {BINANCE_QUOTE} "
            f"({fmt_change(float(row.get('change_24h') or 0))})"
        )
    send_message("\n".join(lines))
    state["last_snapshot"] = now_ts
    save_state(state)
    print(f"[{utc_now()}] Snapshot sent")


def run_binance(state: dict[str, Any]) -> None:
    try:
        import websocket  # type: ignore
    except ImportError:
        print("❌ Install websocket-client: pip install websocket-client")
        sys.exit(1)

    symbols = binance_symbols()
    seed_binance_24h(symbols)

    streams = "/".join(f"{s.lower()}@miniTicker" for s in symbols)
    url = f"{BINANCE_WS}?streams={streams}"
    print(f"[{utc_now()}] Connecting Binance WS: {', '.join(symbols)}")

    def on_message(_ws: Any, message: str) -> None:
        try:
            data = json.loads(message)
            on_binance_message("", data)
        except json.JSONDecodeError:
            pass

    def on_error(_ws: Any, error: Any) -> None:
        print(f"[{utc_now()}] WS error: {error}")

    def on_close(_ws: Any, *args: Any) -> None:
        print(f"[{utc_now()}] WS closed: {args}")

    def on_open(_ws: Any) -> None:
        print(f"[{utc_now()}] WS connected")

    def snapshot_loop() -> None:
        while True:
            try:
                binance_snapshot(state)
            except Exception as e:
                print(f"[{utc_now()}] Snapshot error: {e}")
            time.sleep(15)

    if SNAPSHOT_MINUTES > 0:
        threading.Thread(target=snapshot_loop, daemon=True).start()

    while True:
        try:
            ws = websocket.WebSocketApp(
                url,
                on_message=on_message,
                on_error=on_error,
                on_close=on_close,
                on_open=on_open,
            )
            ws.run_forever(ping_interval=20, ping_timeout=10)
        except Exception as e:
            print(f"[{utc_now()}] WS crashed: {e}")
        print(f"[{utc_now()}] Reconnecting in 5s...")
        time.sleep(5)


def main() -> None:
    print("=" * 56)
    print("💰 Crypto Prices Bot")
    print(f"Mode: {MODE}")
    print(f"Python {sys.version.split()[0]}")
    print("=" * 56)
    print(f"Coins: {', '.join(COINS)}")
    print(f"Alert ±{ALERT_PERCENT}% (24h) | tick ±{TICK_ALERT_PERCENT}%")
    print(f"Snapshot every: {SNAPSHOT_MINUTES or 'off'} min")
    print(f"Channels: {TELEGRAM_CHANNELS or '(none)'}")
    print("=" * 56)

    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHANNELS:
        print("❌ Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHANNELS")
        sys.exit(1)
    if not COINS:
        print("❌ Set COINS")
        sys.exit(1)

    state = load_state()

    if MODE == "binance":
        run_binance(state)
        return

    # default: coingecko poll loop
    while True:
        try:
            state = process_coingecko(state)
        except Exception as e:
            print(f"[{utc_now()}] Error: {e}")
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
