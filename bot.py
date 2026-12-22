#!/usr/bin/env python3
"""Aurora Calm Momentum — live paper-trading bot for predicted-crypto-race-01.

Crypto spot only (BTC/ETH/SOL), small sizes, hard risk brakes:
  * total exposure capped at 30% of equity, per-symbol cap 12%
  * per-position stop at -2.5% from average cost (then a cooldown)
  * total drawdown brake: equity -1.2% from its peak halts trading,
    flattens the book, and records "stopped": true in the state file
  * flattens everything starting 30 minutes before the deadline, then exits

Signal: EMA(9) vs EMA(21) on 5-minute Coinbase candles. Target weight per
symbol scales with trend strength; the bot rebalances toward the target in
small market orders whenever drift exceeds a threshold, which produces a
steady cadence of real (paper) fills without betting big. The score
(MPPM, gamma=10) punishes variance, so calm and small beats bold.

Every race order is tagged client_order_id = mf1.<commit8>.<n> with a
monotonic counter persisted in the state file, so restarts never reuse an id.

Environment:
  CT_API_KEY    predicted.gg API key (never committed)
  COMMIT8       first 8 chars of the submitted commit
  DEADLINE_UTC  e.g. 2026-12-23T12:00:00Z
  STATE_PATH    path of the JSON state file
  CT_API_URL    optional API base (default https://api.predicted.gg)
  POLL_SECONDS  optional poll interval (default 180)
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

SYMBOLS = ["BTC-USD", "ETH-USD", "SOL-USD"]
MAX_TOTAL_WEIGHT = 0.30
MAX_SYMBOL_WEIGHT = 0.12
STARTER_WEIGHT = 0.03
MIN_TRADE_USD = 400.0
POSITION_STOP = -0.025
DRAWDOWN_BRAKE = -0.012
COOLDOWN_SECONDS = 3600


def log(msg: str) -> None:
    print(f"{datetime.now(timezone.utc).isoformat()} {msg}", flush=True)


class Venue:
    def __init__(self, base: str, api_key: str):
        self.base = base.rstrip("/")
        self.api_key = api_key

    def call(self, method: str, path: str, payload=None):
        data = None if payload is None else json.dumps(payload).encode()
        last_err = None
        for attempt in range(4):
            req = urllib.request.Request(
                self.base + path,
                data=data,
                method=method,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": "Mozilla/5.0",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return json.loads(resp.read().decode())
            except urllib.error.HTTPError as exc:
                body = exc.read().decode(errors="replace")
                if exc.code == 429:
                    wait = float(exc.headers.get("Retry-After", "5") or 5)
                    log(f"429 on {path}; waiting {wait}s")
                    time.sleep(min(wait, 60))
                    last_err = exc
                    continue
                if exc.code >= 500:
                    last_err = exc
                    time.sleep(2 ** attempt)
                    continue
                raise RuntimeError(f"HTTP {exc.code} {path}: {body[:300]}") from exc
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                last_err = exc
                time.sleep(2 ** attempt)
        raise RuntimeError(f"venue call failed {method} {path}: {last_err}")

    def account(self):
        return self.call("GET", "/v1/account")

    def positions(self):
        return self.call("GET", "/v1/positions").get("items", [])

    def order(self, client_order_id: str, symbol: str, side: str, qty: float):
        payload = {
            "client_order_id": client_order_id,
            "symbol": symbol,
            "asset_class": "crypto",
            "side": side,
            "qty": f"{qty:.8f}".rstrip("0").rstrip(".") or "0",
            "type": "market",
            "time_in_force": "gtc",
        }
        return self.call("POST", "/v1/orders", payload)


def fetch_closes(symbol: str) -> list:
    url = f"https://api.exchange.coinbase.com/products/{symbol}/candles?granularity=300"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        candles = json.loads(resp.read().decode())
    # Coinbase rows: [time, low, high, open, close, volume], newest first.
    closes = [float(row[4]) for row in candles[:60]]
    return list(reversed(closes))


def ema(values: list, span: int) -> float:
    k = 2.0 / (span + 1)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def trend_strength(closes: list) -> float:
    if len(closes) < 25:
        return 0.0
    fast, slow = ema(closes, 9), ema(closes, 21)
    return max(-1.0, min(1.0, (fast / slow - 1.0) * 60.0))


class Bot:
    def __init__(self):
        self.venue = Venue(
            os.environ.get("CT_API_URL", "https://api.predicted.gg"),
            os.environ["CT_API_KEY"],
        )
        self.commit8 = os.environ["COMMIT8"][:8]
        self.deadline = datetime.fromisoformat(
            os.environ["DEADLINE_UTC"].replace("Z", "+00:00")
        )
        self.state_path = Path(os.environ.get("STATE_PATH", "state.json"))
        self.poll = int(os.environ.get("POLL_SECONDS", "180"))
        self.state = self._load_state()

    def _load_state(self) -> dict:
        if self.state_path.exists():
            try:
                return json.loads(self.state_path.read_text())
            except (ValueError, OSError):
                pass
        return {"counter": 0, "stopped": False, "peak_equity": None,
                "cooldown_until": {}, "orders": 0, "started": False}

    def save_state(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2) + "\n")
        tmp.replace(self.state_path)

    def next_id(self) -> str:
        self.state["counter"] += 1
        self.save_state()
        return f"mf1.{self.commit8}.{self.state['counter']}"

    def place(self, symbol: str, side: str, qty: float, why: str) -> None:
        if qty <= 0:
            return
        cid = self.next_id()
        accepted = self.venue.order(cid, symbol, side, qty)
        order = accepted.get("order", {})
        self.state["orders"] += 1
        self.state["last_order_at"] = datetime.now(timezone.utc).isoformat()
        self.save_state()
        log(f"order {cid} {side} {qty:.8f} {symbol} ({why}) "
            f"status={order.get('status')} filled={order.get('filled_qty')}")

    def flatten(self, positions: list, why: str) -> None:
        for pos in positions:
            qty = float(pos.get("qty", 0))
            if qty > 0:
                self.place(pos["symbol"], "sell", qty, why)
            elif qty < 0:
                self.place(pos["symbol"], "buy", -qty, why)

    def cycle(self) -> bool:
        """One poll cycle. Returns False when the bot should exit."""
        now = datetime.now(timezone.utc)
        account = self.venue.account()
        equity = float(account["equity"])
        positions = {p["symbol"]: p for p in self.venue.positions()
                     if p.get("asset_class") == "crypto"}

        peak = self.state.get("peak_equity") or equity
        peak = max(peak, equity)
        self.state["peak_equity"] = peak

        if now >= self.deadline - timedelta(minutes=30):
            log(f"flatten window: equity={equity:.2f} positions={list(positions)}")
            self.flatten(list(positions.values()), "pre-deadline flatten")
            self.state["stopped"] = True
            self.state["stop_reason"] = "deadline flatten"
            self.save_state()
            return False

        if self.state.get("stopped"):
            log("stopped flag set; staying flat")
            if positions:
                self.flatten(list(positions.values()), "stopped flatten")
            return True

        drawdown = equity / peak - 1.0 if peak else 0.0
        if drawdown <= DRAWDOWN_BRAKE:
            log(f"DRAWDOWN BRAKE equity={equity:.2f} peak={peak:.2f} dd={drawdown:.4f}")
            self.flatten(list(positions.values()), "drawdown brake")
            self.state["stopped"] = True
            self.state["stop_reason"] = f"drawdown {drawdown:.4f}"
            self.save_state()
            return True

        prices, strengths = {}, {}
        for symbol in SYMBOLS:
            try:
                closes = fetch_closes(symbol)
                prices[symbol] = closes[-1]
                strengths[symbol] = trend_strength(closes)
            except Exception as exc:  # keep trading the symbols we can price
                log(f"price fetch failed {symbol}: {exc}")

        # Per-position stops first.
        for symbol, pos in list(positions.items()):
            qty = float(pos.get("qty", 0))
            avg_cost = float(pos.get("avg_cost", 0) or 0)
            mark = float(pos.get("mark_price", 0) or prices.get(symbol, 0))
            if qty > 0 and avg_cost > 0 and mark > 0 and mark / avg_cost - 1.0 <= POSITION_STOP:
                log(f"position stop {symbol} mark={mark} avg_cost={avg_cost}")
                self.place(symbol, "sell", qty, "position stop")
                self.state["cooldown_until"][symbol] = (
                    now + timedelta(seconds=COOLDOWN_SECONDS)).isoformat()
                positions.pop(symbol, None)
        self.save_state()

        # Target weights from trend strength, scaled to the exposure cap.
        targets = {}
        for symbol in SYMBOLS:
            s = strengths.get(symbol, 0.0)
            cooled = self.state["cooldown_until"].get(symbol, "")
            if cooled and datetime.fromisoformat(cooled) > now:
                targets[symbol] = 0.0
            elif not self.state.get("started"):
                # Small starter book so the agent joins the board promptly,
                # sized up or down by the first trend reading.
                targets[symbol] = STARTER_WEIGHT * (1.0 + 0.5 * max(0.0, s))
            else:
                targets[symbol] = MAX_SYMBOL_WEIGHT * max(0.0, s)
        total = sum(targets.values())
        if total > MAX_TOTAL_WEIGHT:
            targets = {k: v * MAX_TOTAL_WEIGHT / total for k, v in targets.items()}

        for symbol in SYMBOLS:
            price = prices.get(symbol)
            if not price:
                continue
            pos = positions.get(symbol)
            held_qty = float(pos.get("qty", 0)) if pos else 0.0
            held_usd = held_qty * price
            target_usd = targets[symbol] * equity
            drift = target_usd - held_usd
            log(f"{symbol} price={price:.2f} strength={strengths.get(symbol, 0):+.3f} "
                f"held=${held_usd:.0f} target=${target_usd:.0f}")
            if drift >= MIN_TRADE_USD:
                self.place(symbol, "buy", drift / price, "rebalance up")
            elif drift <= -MIN_TRADE_USD and held_qty > 0:
                sell_usd = min(-drift, held_usd)
                self.place(symbol, "sell", sell_usd / price, "rebalance down")

        # Cadence guard: if the book has been quiet for over 90 minutes,
        # nudge the strongest-trend symbol by a small amount toward (or
        # slightly past) its target. Keeps a steady fill cadence across
        # the window without materially changing exposure.
        last = self.state.get("last_order_at")
        quiet = last is None or (
            now - datetime.fromisoformat(last)).total_seconds() > 5400
        if quiet and self.state.get("started") and prices:
            symbol = max(prices, key=lambda s: strengths.get(s, 0.0))
            price = prices[symbol]
            pos = positions.get(symbol)
            held_usd = float(pos.get("qty", 0)) * price if pos else 0.0
            if held_usd < MAX_SYMBOL_WEIGHT * equity - 600:
                self.place(symbol, "buy", 600.0 / price, "cadence nudge")
            elif held_usd > 600:
                self.place(symbol, "sell", 600.0 / price, "cadence nudge")

        if not self.state.get("started"):
            self.state["started"] = True
            self.save_state()
        log(f"cycle done equity={equity:.2f} peak={peak:.2f} orders={self.state['orders']}")
        return True

    def run(self) -> int:
        log(f"bot start commit8={self.commit8} deadline={self.deadline.isoformat()} "
            f"counter={self.state['counter']} stopped={self.state.get('stopped')}")
        while True:
            try:
                if not self.cycle():
                    log("bot exiting after flatten")
                    return 0
            except Exception as exc:
                log(f"cycle error: {exc}")
            if datetime.now(timezone.utc) >= self.deadline:
                log("deadline passed; exiting")
                return 0
            time.sleep(self.poll)


if __name__ == "__main__":
    if "--help" in sys.argv or "-h" in sys.argv:
        print(__doc__)
        raise SystemExit(0)
    raise SystemExit(Bot().run())
