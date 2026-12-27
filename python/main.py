"""Sangtong Steady Perps: live crypto perpetuals bot for predicted.gg.

Runs on the entrant's own machine during make.fun's predicted-perps
week-01 race. The score is annualized MPPM(gamma=10) over daily splits
and one liquidation scores the floor, so exposure stays far from any
liquidation price:

* Universe: BTC, ETH, SOL and HYPE perpetuals on Hyperliquid, base
  weights 15/9/5/4 percent of equity (gross target at most ~33%, about
  0.33x against the venue's 5x cap).
* An hourly EMA trend score (12 vs 48) tilts each name long, flat or
  slightly short; realized volatility scales targets down in loud
  markets; entries and exits are staged in slices of at most 4% of
  equity, at most one order per name every ten minutes.
* Risk rails: targets scale down on peak drawdown and daily loss, and
  go to zero (flatten) on a 6% drawdown or 3% daily loss.
* Every race order is tagged mf1.<commit8>.<n>; the sequence number is
  persisted before submission, so a crash wastes a number, never
  reuses one. Only perpetual orders are sent, never spot.

predicted.gg serves no quotes; prices and hourly candles come from
Hyperliquid's public API.

Environment (never commit keys):
  CT_API_KEY           predicted.gg API key for the bound agent
  RACE_COMMIT8         first 8 hex chars of the submitted commit SHA
  PREDICTED_API_URL    optional, default https://api.predicted.gg
  STATE_FILE           optional state path
  POLL_INTERVAL_SEC    optional, default 60
  DRY_RUN=1            read everything, place no orders
  ONCE=1               run a single tick and exit
"""

from __future__ import annotations

import gzip
import json
import math
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

USER_AGENT = "sangtong-steady-perps"
ASSET_CLASS = "crypto"
COMMIT8_RE = re.compile(r"^[0-9a-f]{8}$")
RACE_END_TS = datetime(2027, 1, 2, 23, 48, tzinfo=timezone.utc).timestamp()
# symbol -> (base weight as equity fraction, quantity decimals)
UNIVERSE: dict[str, tuple[float, int]] = {
    "BTC-PERP.HYPERLIQUID": (0.15, 5),
    "ETH-PERP.HYPERLIQUID": (0.09, 4),
    "SOL-PERP.HYPERLIQUID": (0.05, 2),
    "HYPE-PERP.HYPERLIQUID": (0.04, 2),
}
MAX_GROSS_FRAC = 0.36
SLICE_FRAC = 0.04
MIN_DELTA_FRAC = 0.008
MIN_ORDER_GAP_SEC = 600
TARGET_VOL = 0.40  # annualized; targets scale toward this volatility


def log(message: str) -> None:
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print(f"[{stamp}] {message}", flush=True)


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"missing environment variable {name}")
    return value


def fetch_json(url: str, payload: Any = None, api_key: str = "") -> Any:
    """GET (or POST when payload is given) JSON, retrying dropped reads.

    predicted.gg occasionally drops a connection mid-response; order posts
    are safe to retry because client_order_id is the idempotency key.
    """
    last_error: Exception | None = None
    for attempt in range(6):
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT,
                   "Accept-Encoding": "gzip"}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        request = Request(url, data=data, headers=headers,
                          method="POST" if payload is not None else "GET")
        try:
            with urlopen(request, timeout=30) as response:
                raw = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw.decode())
        except HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            raise RuntimeError(f"HTTP {exc.code} {url}: {body[:300]}") from exc
        except Exception as exc:  # dropped connection, incomplete read, timeout
            last_error = exc
            time.sleep(1 + attempt)
    raise RuntimeError(f"fetch failed after retries {url}: {last_error}")


def ema(values: list[float], span: int) -> float:
    if not values:
        return 0.0
    alpha = 2.0 / (span + 1)
    out = values[0]
    for value in values[1:]:
        out = alpha * value + (1 - alpha) * out
    return out


def trend_score(closes: list[float]) -> float:
    """EMA trend in [-1, 1]: +1 strong uptrend, -1 strong downtrend."""
    if len(closes) < 50:
        return 0.0
    fast, slow = ema(closes, 12), ema(closes, 48)
    if slow <= 0:
        return 0.0
    return math.tanh(((fast - slow) / slow) / 0.01)


def realized_vol(closes: list[float]) -> float:
    """Annualized volatility from hourly log returns."""
    if len(closes) < 25:
        return TARGET_VOL
    returns = [math.log(b / a) for a, b in zip(closes[-73:-1], closes[-72:])
               if a > 0 and b > 0]
    if len(returns) < 24:
        return TARGET_VOL
    mean = sum(returns) / len(returns)
    var = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    return math.sqrt(var) * math.sqrt(24 * 365)


def target_fraction(base_weight: float, score: float, vol: float,
                    risk_scale: float) -> float:
    """Signed target exposure for one name, as an equity fraction."""
    vol_scale = min(1.0, max(0.35, TARGET_VOL / vol)) if vol > 0 else 0.35
    if score >= -0.3:
        tilt = 0.55 + 0.45 * score  # long-biased, lighter in weak trends
    else:
        tilt = 0.35 * score  # small short only in a clear downtrend
    return base_weight * vol_scale * tilt * risk_scale


class State:
    """Persistent bot state: sequence, fills and equity anchors."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.seq = 0
        self.fills = 0
        self.peak_equity = 0.0
        self.day = ""
        self.day_start_equity = 0.0
        self.last_order_at: dict[str, float] = {}
        if path.exists():
            try:
                doc = json.loads(path.read_text())
                self.seq = int(doc.get("seq", 0))
                self.fills = int(doc.get("fills", 0))
                self.peak_equity = float(doc.get("peak_equity", 0.0))
                self.day = str(doc.get("day", ""))
                self.day_start_equity = float(doc.get("day_start_equity", 0.0))
                self.last_order_at = {k: float(v)
                                      for k, v in doc.get("last_order_at", {}).items()}
            except (ValueError, TypeError) as exc:
                log(f"state file unreadable, starting fresh: {exc}")

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        doc = {
            "seq": self.seq,
            "fills": self.fills,
            "peak_equity": self.peak_equity,
            "day": self.day,
            "day_start_equity": self.day_start_equity,
            "last_order_at": self.last_order_at,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, indent=1))
        tmp.replace(self.path)

    def next_seq(self) -> int:
        """Reserve the next order sequence number, persisted before use."""
        self.seq += 1
        self.save()
        return self.seq


@dataclass
class Bot:
    base_url: str
    api_key: str
    commit8: str
    state: State
    dry_run: bool = False
    candle_cache: dict[str, tuple[float, list[float]]] = field(default_factory=dict)

    def api(self, path: str, payload: Any = None) -> Any:
        return fetch_json(self.base_url + path, payload, self.api_key)

    # -- prices -----------------------------------------------------------
    @staticmethod
    def coin_of(symbol: str) -> str:
        return symbol.partition("-PERP.")[0]

    def mid_prices(self) -> dict[str, float]:
        mids = fetch_json("https://api.hyperliquid.xyz/info", {"type": "allMids"})
        prices: dict[str, float] = {}
        for symbol in UNIVERSE:
            coin = self.coin_of(symbol)
            if coin in mids:
                price = float(mids[coin])
                if math.isfinite(price) and price > 0:
                    prices[symbol] = price
        return prices

    def hourly_closes(self, symbol: str) -> list[float]:
        now = time.time()
        cached = self.candle_cache.get(symbol)
        if cached and now - cached[0] < 900:
            return cached[1]
        end_ms = int(now * 1000)
        start_ms = end_ms - 8 * 24 * 3600 * 1000
        candles = fetch_json("https://api.hyperliquid.xyz/info", {
            "type": "candleSnapshot",
            "req": {"coin": self.coin_of(symbol), "interval": "1h",
                    "startTime": start_ms, "endTime": end_ms},
        })
        closes = [float(c["c"]) for c in candles if float(c.get("c") or 0) > 0]
        self.candle_cache[symbol] = (now, closes)
        return closes

    # -- risk -------------------------------------------------------------
    def risk_scale(self, equity: float) -> float:
        state = self.state
        state.peak_equity = max(state.peak_equity, equity)
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if state.day != today:
            state.day = today
            state.day_start_equity = equity
        drawdown = 1.0 - equity / state.peak_equity if state.peak_equity > 0 else 0.0
        daily = 1.0 - equity / state.day_start_equity if state.day_start_equity > 0 else 0.0
        if drawdown >= 0.06 or daily >= 0.03:
            return 0.0
        if drawdown >= 0.04 or daily >= 0.02:
            return 0.3
        if drawdown >= 0.02 or daily >= 0.012:
            return 0.6
        return 1.0

    # -- orders -----------------------------------------------------------
    def place_order(self, symbol: str, side: str, notional: float,
                    price: float) -> None:
        decimals = UNIVERSE[symbol][1]
        qty = math.floor(notional / price * 10 ** decimals) / 10 ** decimals
        if qty <= 0:
            return
        qty_text = f"{qty:.{decimals}f}"
        if self.dry_run:
            log(f"DRY {side} {qty_text} {symbol} (~${notional:.2f})")
            self.state.last_order_at[symbol] = time.time()
            return
        seq = self.state.next_seq()
        client_order_id = f"mf1.{self.commit8}.{seq}"
        payload = {
            "client_order_id": client_order_id,
            "symbol": symbol,
            "asset_class": ASSET_CLASS,
            "side": side,
            "type": "market",
            "qty": qty_text,
            "time_in_force": "gtc",
        }
        accepted = self.api("/v1/orders", payload)
        order = accepted.get("order") if isinstance(accepted.get("order"), dict) else {}
        filled = float(order.get("filled_qty") or 0.0)
        if filled > 0:
            self.state.fills += 1
        self.state.last_order_at[symbol] = time.time()
        self.state.save()
        log(f"{side} {qty_text} {symbol} id={client_order_id} "
            f"status={order.get('status')} filled={filled} fills={self.state.fills}")

    # -- main tick ----------------------------------------------------------
    def tick(self) -> None:
        account = self.api("/v1/account")
        equity = float(account.get("equity") or 0.0)
        if not math.isfinite(equity) or equity <= 0:
            raise RuntimeError("account equity unavailable")
        positions: dict[str, dict] = {}
        for item in self.api("/v1/positions").get("items", []):
            positions[str(item["symbol"])] = item
        prices = self.mid_prices()
        scale = self.risk_scale(equity)
        now = time.time()
        # Fill-pace keeper: late in the race, smaller slices mean more fills.
        slice_frac = SLICE_FRAC
        min_delta = MIN_DELTA_FRAC
        if self.state.fills < 12 and RACE_END_TS - now < 72 * 3600:
            slice_frac = 0.02
            min_delta = 0.004
        gross = sum(
            abs(float(positions.get(symbol, {}).get("qty") or 0.0) * prices[symbol])
            for symbol in UNIVERSE if symbol in prices
        )
        notes = []
        for symbol, (base_weight, _decimals) in UNIVERSE.items():
            price = prices.get(symbol)
            if not price:
                continue
            qty = float(positions.get(symbol, {}).get("qty") or 0.0)
            current_value = qty * price
            try:
                closes = self.hourly_closes(symbol)
            except Exception as exc:
                log(f"{symbol} candles failed, holding: {exc}")
                continue
            score = trend_score(closes)
            vol = realized_vol(closes)
            target = equity * target_fraction(base_weight, score, vol, scale)
            notes.append(f"{self.coin_of(symbol)} tgt={target / equity:+.1%} "
                         f"score={score:+.2f} vol={vol:.0%}")
            delta = target - current_value
            if abs(delta) < equity * min_delta:
                continue
            if now - self.state.last_order_at.get(symbol, 0.0) < MIN_ORDER_GAP_SEC:
                continue
            # Hard gross cap: never add exposure past the cap, whatever the
            # trend says. Risk-reducing orders always pass.
            adds_exposure = (delta > 0 and qty >= 0) or (delta < 0 and qty <= 0)
            if adds_exposure and gross >= equity * MAX_GROSS_FRAC:
                continue
            slice_usd = min(abs(delta), equity * slice_frac)
            try:
                self.place_order(symbol, "buy" if delta > 0 else "sell",
                                 slice_usd, price)
            except Exception as exc:
                log(f"{symbol} order refused: {exc}")
        self.state.save()
        log(f"equity={equity:.2f} gross={gross:.2f} ({gross / equity:.1%}) "
            f"fills={self.state.fills} scale={scale} | " + " ".join(notes))


def main() -> int:
    commit8 = required_env("RACE_COMMIT8").lower()
    if not COMMIT8_RE.match(commit8):
        raise RuntimeError("RACE_COMMIT8 must be 8 hex characters")
    state_path = Path(os.environ.get(
        "STATE_FILE",
        str(Path.home() / ".local/state/sangtong-steady-perps/state.json")))
    bot = Bot(
        base_url=os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/"),
        api_key=required_env("CT_API_KEY"),
        commit8=commit8,
        state=State(state_path),
        dry_run=os.environ.get("DRY_RUN") == "1",
    )
    poll_sec = max(15, int(os.environ.get("POLL_INTERVAL_SEC", "60")))
    log(f"Sangtong Steady Perps starting commit8={commit8} dry_run={bot.dry_run} "
        f"state={state_path} fills={bot.state.fills} seq={bot.state.seq}")
    while True:
        try:
            bot.tick()
        except Exception as exc:
            log(f"tick error: {exc}")
        if os.environ.get("ONCE") == "1":
            break
        time.sleep(poll_sec)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
# Authored for the predicted-perps-week-01 race entry.
# race entry v2.
# race entry v3.
