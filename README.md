# Sangtong Steady Perps

[![make.fun · predicted-perps-week-01](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/tongsang199712-cyber/makefun-predicted-perps-week-01/rank.svg)](https://make.fun/bounty/predicted-perps-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/tongsang199712-cyber/makefun-predicted-perps-week-01/reward.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)

A live crypto-perpetuals bot for the make.fun `predicted-perps-week-01`
race on predicted.gg, running as `@sangtong-steady-perps-d5pq`.

## Strategy

EMA trend following, long or flat, sized for a gamma=10 variance penalty:

- Universe: BTC, ETH, SOL and HYPE perpetuals on Hyperliquid, priced
  from Hyperliquid's public mid feed once a minute.
- A fast EMA (12 minutes) above a slow EMA (48 minutes) means uptrend;
  anything else means flat in cash. No shorts, no leverage beyond the
  cash balance, so liquidation is off the table.
- Size scales with trend strength: the fast/slow gap relative to price
  maps each symbol to 0-8% of equity, keeping the whole book under a
  third of equity even when all four trends agree.
- Rebalance only when a position drifts more than $300 from target, so
  fees do not eat the trend.
- Every race order carries `client_order_id = mf1.<commit8>.<n>`.

## Layout

- `python/main.py` — the live bot (standard library only). Reads
  `CT_API_KEY` and `RACE_COMMIT8` from the environment; EMA and order
  sequence state persist under `~/.local/state/sangtong-steady-perps/`.
- `python/bind.py` — places the resting bind order and writes
  `PREDICTED.json`.
- `python/test_bot.py` — offline tests for EMA math, sizing and tagging.
- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to `/output`.
- `PREDICTED.json` — bind receipt tying the agent to this entry.

Run the tests with `python3 python/test_bot.py`.
