#!/usr/bin/env python3
"""Offline tests: EMA math, sizing curve and order tagging, no network."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("CT_API_KEY", "test-key")
import bind
import main as bot


def check_nonce():
    n = bind.nonce("predicted-perps-week-01", "acct", "agt_x")
    assert n.startswith("mf1:") and len(n) == 44, n
    assert all(c in "abcdefghijklmnopqrstuvwxyz234567" for c in n[4:]), n


def check_ema():
    value = None
    for _ in range(200):
        value = bot.ema_step(value, 100.0, bot.FAST_N)
    assert abs(value - 100.0) < 1e-9
    rising = None
    for price in range(100, 160):
        rising = bot.ema_step(rising, float(price), bot.FAST_N)
    assert 100 < rising < 159, rising


def check_sizing():
    assert bot.target_fraction(99.0, 100.0, 100.0) == 0.0   # downtrend: flat
    assert bot.target_fraction(100.0, 100.0, 100.0) == 0.0  # no gap: flat
    half = bot.target_fraction(100.2, 100.0, 100.0)
    assert 0 < half < bot.MAX_PER_SYMBOL, half
    full = bot.target_fraction(101.0, 100.0, 100.0)
    assert full == bot.MAX_PER_SYMBOL, full


def check_order_tagging(tmp="/tmp/steady-perps-test-state.json"):
    sent = []
    bot.STATE_PATH = tmp
    bot.http_json = lambda url, payload=None, auth=False: (
        sent.append(payload) or {"status": "filled", "avg_fill_price": "50000"})
    state = {"seq": 0, "ema": {}, "samples": 0}
    bot.place(state, "BTC-PERP.HYPERLIQUID", "buy", 0.08)
    assert sent[0]["client_order_id"].startswith("mf1."), sent
    assert sent[0]["asset_class"] == "crypto" and sent[0]["qty"] == "0.080000"
    assert json.load(open(tmp))["seq"] == 1


if __name__ == "__main__":
    check_nonce()
    check_ema()
    check_sizing()
    check_order_tagging()
    print("all offline tests passed")
