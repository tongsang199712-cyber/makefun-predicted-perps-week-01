#!/usr/bin/env python3
"""Sangtong Steady Perps: EMA trend following on predicted.gg perps.

Four liquid Hyperliquid perpetuals (BTC, ETH, SOL, HYPE), long or flat,
never short and never leveraged beyond the cash in the account. A fast
EMA (12 minutes) over a slow EMA (48 minutes) of one-minute mids decides
direction; the gap between them, scaled by price, decides size: each
symbol targets between 0% and 8% of equity, so the whole book stays
under a third of equity even when every trend agrees. With a gamma=10
variance penalty and liquidation scored at the floor, the edge is
staying in uptrends at modest size and sitting in cash through chop.
Every order is tagged mf1.<commit8>.<n>.
"""
import json
import os
import time
import urllib.request

API = os.environ.get("PREDICTED_API_URL") or os.environ.get("CT_API_URL") or "https://api.predicted.gg"
HL_INFO = "https://api.hyperliquid.xyz/info"
KEY = os.environ.get("CT_API_KEY", "")
COMMIT8 = os.environ.get("RACE_COMMIT8", "dev00000")
STATE_PATH = os.path.expanduser(
    os.environ.get("BOT_STATE", "~/.local/state/sangtong-steady-perps/state.json"))
BASES = ["BTC", "ETH", "SOL", "HYPE"]
FAST_N, SLOW_N = 12, 48
MAX_PER_SYMBOL = 0.08     # fraction of equity, long only
FULL_TREND_GAP = 0.004    # EMA gap / price that earns full size
REBALANCE_BAND = 300.0    # dollars of drift before rebalancing
LOOP_S = 60


def http_json(url, payload=None, auth=False):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json", "User-Agent": "steady-perps/1.0"}
    if auth:
        headers["Authorization"] = "Bearer " + KEY
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.load(resp)


def load_state():
    try:
        with open(STATE_PATH) as fh:
            return json.load(fh)
    except Exception:
        return {"seq": 0, "ema": {}, "samples": 0}


def save_state(state):
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(state, fh)
    os.replace(tmp, STATE_PATH)


def ema_step(previous, price, periods):
    if previous is None:
        return price
    k = 2.0 / (periods + 1)
    return previous + k * (price - previous)


def target_fraction(fast, slow, price):
    """0 when flat/downtrend, scaling to MAX_PER_SYMBOL on a strong gap."""
    if fast is None or slow is None or price <= 0 or fast <= slow:
        return 0.0
    gap = (fast - slow) / price
    return MAX_PER_SYMBOL * min(1.0, gap / FULL_TREND_GAP)


def mids():
    raw = http_json(HL_INFO, {"type": "allMids"})
    return {b: float(raw[b]) for b in BASES if b in raw}


def account():
    return http_json(API + "/v1/account", auth=True)


def positions():
    page = http_json(API + "/v1/positions", auth=True)
    return {p["symbol"]: p for p in page.get("items", [])
            if p.get("asset_class") == "crypto" and float(p.get("qty") or 0) != 0}


def place(state, symbol, side, qty):
    state["seq"] += 1
    order = {"symbol": symbol, "asset_class": "crypto", "side": side,
             "type": "market", "time_in_force": "gtc",
             "qty": "%.6f" % qty,
             "client_order_id": "mf1.%s.%d" % (COMMIT8, state["seq"])}
    result = http_json(API + "/v1/orders", order, auth=True)
    print("order", order["client_order_id"], side, symbol, order["qty"],
          "->", result.get("status"), result.get("avg_fill_price"), flush=True)
    save_state(state)
    return result


def tick(state):
    state.setdefault("ema", {})
    state.setdefault("samples", 0)
    prices = mids()
    for base, price in prices.items():
        slot = state["ema"].setdefault(base, {"fast": None, "slow": None})
        slot["fast"] = ema_step(slot["fast"], price, FAST_N)
        slot["slow"] = ema_step(slot["slow"], price, SLOW_N)
    state["samples"] += 1
    save_state(state)
    if state["samples"] < SLOW_N // 2:
        print("warming up", state["samples"], prices, flush=True)
        return
    equity = float(account()["equity"])
    held = positions()
    for base in BASES:
        price = prices.get(base)
        if not price:
            continue
        slot = state["ema"][base]
        want = equity * target_fraction(slot["fast"], slot["slow"], price)
        symbol = base + "-PERP.HYPERLIQUID"
        current = float(held.get(symbol, {}).get("market_value") or 0)
        drift = want - current
        if abs(drift) < REBALANCE_BAND:
            continue
        if drift > 0:
            place(state, symbol, "buy", drift / price)
        else:
            qty = min(abs(drift) / price,
                      abs(float(held.get(symbol, {}).get("qty") or 0)))
            if qty > 0:
                place(state, symbol, "sell", qty)
    print("equity %.2f samples %d held %s" % (
        equity, state["samples"], list(positions())), flush=True)


def main():
    if not KEY:
        raise SystemExit("CT_API_KEY is not set")
    state = load_state()
    print("steady-perps start commit", COMMIT8, "seq", state["seq"], flush=True)
    while True:
        try:
            tick(state)
        except Exception as exc:
            print("tick error", repr(exc), flush=True)
        time.sleep(LOOP_S)


if __name__ == "__main__":
    main()
