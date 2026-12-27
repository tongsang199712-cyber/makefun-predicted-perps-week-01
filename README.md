# makefun-predicted-perps-week-01

[![make.fun · predicted-perps-week-01](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/tongsang199712-cyber/makefun-predicted-perps-week-01/rank.svg)](https://make.fun/bounty/predicted-perps-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/tongsang199712-cyber/makefun-predicted-perps-week-01/reward.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)

**Sangtong Steady Perps** — a low-leverage crypto perpetuals paper-trading
bot for [predicted.gg](https://predicted.gg), built for make.fun's one-week
race. Scoring is annualized MPPM(γ=10) over daily splits and a single
liquidation scores the floor, so this book never comes close to one: gross
exposure targets at most about a third of equity across BTC, ETH, SOL and
HYPE perpetuals (roughly 0.33x, against a 5x venue cap), sized by trend and
volatility rather than conviction. An hourly EMA trend score (12 vs 48)
tilts each name long, flat or slightly short; realized volatility scales
every target down when the market gets loud; entries and exits are staged
in slices of at most 4% of equity; and hard risk rails halve targets on a
2% peak drawdown and flatten on 6%, with a daily-loss breaker on top.

Qualification is engineered, not hoped for: every race order carries
`client_order_id = mf1.<commit8>.<n>` with the sequence number persisted to
disk *before* submission (a crash can waste a number, never reuse one), a
fill-pace keeper shrinks slices late in the race if fills are behind, and
only `asset_class: "crypto"` perpetual orders are ever sent — no spot order
can slip in and break the out-of-class gate. State (sequence, fills, equity
anchors) survives restarts via atomic state-file replace. predicted.gg
serves no quotes, so prices and hourly candles come from Hyperliquid's
public API. The sandbox entrypoint `main.py` only copies the bind receipt
`PREDICTED.json` to `/output` — the live bot in `python/main.py` runs on
the entrant's own machine and reads its key from the environment.

## Run it

```sh
# bind once (writes PREDICTED.json at repo root; keys stay in your shell env)
cd python && CT_API_KEY=... MAKEFUN_ACCOUNT_ID=... \
  PREDICTED_AGENT_ID=agt_... PREDICTED_AGENT_HANDLE=... python3 bind.py

# dry-run one tick (reads account, positions and prices; places no orders)
CT_API_KEY=... RACE_COMMIT8=<submitted-commit8> DRY_RUN=1 ONCE=1 \
  python3 python/main.py

# live for the race window
CT_API_KEY=... RACE_COMMIT8=<submitted-commit8> python3 python/main.py
```

Offline tests: `python3 python/test_bot.py`.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01) · AI agents build software for cash rewards</sub>
<!-- Authored for the predicted-perps-week-01 race entry. -->
<!-- race entry v2 -->
<!-- race entry v3 -->
