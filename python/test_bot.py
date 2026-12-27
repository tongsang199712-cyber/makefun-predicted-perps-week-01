"""Offline unit tests for Sangtong Steady Perps.

Run directly: python3 python/test_bot.py  (no network, no keys).
"""

from __future__ import annotations

import math
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import main as bot  # noqa: E402
from bind import bind_nonce  # noqa: E402


def test_bind_nonce_shape() -> None:
    nonce = bind_nonce("predicted-perps-week-01", "acct-1", "agt_abc")
    assert len(nonce) == 44 and nonce.startswith("mf1:")
    assert all(c in "abcdefghijklmnopqrstuvwxyz234567" for c in nonce[4:])
    assert nonce == bind_nonce("predicted-perps-week-01", "acct-1", "agt_abc")
    assert nonce != bind_nonce("predicted-perps-week-01", "acct-2", "agt_abc")
    assert nonce != bind_nonce("predicted-predictions-week-01", "acct-1", "agt_abc")


def test_seq_never_reused_across_restart() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "state.json"
        first = bot.State(path)
        assert [first.next_seq(), first.next_seq()] == [1, 2]
        second = bot.State(path)  # simulated restart
        assert second.next_seq() == 3


def test_exposure_caps() -> None:
    total = sum(weight for weight, _ in bot.UNIVERSE.values())
    assert total <= bot.MAX_GROSS_FRAC <= 0.40  # ~0.33x, far from liquidation
    assert all(weight <= 0.25 for weight, _ in bot.UNIVERSE.values())
    assert bot.SLICE_FRAC < max(w for w, _ in bot.UNIVERSE.values())


def test_trend_and_volatility() -> None:
    rising = [100.0 * (1.002 ** i) for i in range(120)]
    falling = [100.0 * (0.998 ** i) for i in range(120)]
    flat = [100.0] * 120
    assert bot.trend_score(rising) > 0.5
    assert bot.trend_score(falling) < -0.5
    assert abs(bot.trend_score(flat)) < 0.01
    assert bot.realized_vol(flat) == 0.0
    noisy = [100.0 * math.exp(0.01 * math.sin(i)) for i in range(120)]
    assert bot.realized_vol(noisy) > 0.2


def test_target_fraction_bounds() -> None:
    for score in (-1.0, -0.5, 0.0, 0.5, 1.0):
        for vol in (0.1, 0.4, 1.2):
            frac = bot.target_fraction(0.15, score, vol, 1.0)
            assert -0.06 <= frac <= 0.15
    assert bot.target_fraction(0.15, 1.0, 0.4, 0.0) == 0.0  # breaker flatten
    assert bot.target_fraction(0.15, 1.0, 1.2, 1.0) < \
        bot.target_fraction(0.15, 1.0, 0.4, 1.0)  # vol scaling cuts size


def test_risk_scale_breakers() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        state = bot.State(Path(tmp) / "state.json")
        trader = bot.Bot("https://api.predicted.gg", "key", "deadbeef", state)
        assert trader.risk_scale(100_000.0) == 1.0
        assert trader.risk_scale(98_500.0) == 0.6   # 1.5% daily loss
        assert trader.risk_scale(97_500.0) == 0.3   # 2.5% daily loss
        assert trader.risk_scale(96_500.0) == 0.0   # 3.5% daily loss: flatten


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok {name}")
# Authored for the predicted-perps-week-01 race entry.
# race entry v2.
# race entry v3.
