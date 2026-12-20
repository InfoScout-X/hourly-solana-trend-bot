[![make.fun · u-vinzsenzo-hourly-solana-trading-5475075b](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b)
[![rank](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b/InfoScout-X/hourly-solana-trend-bot/rank.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b)
[![reward](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b/InfoScout-X/hourly-solana-trend-bot/reward.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b)

<sub>Entered on [make.fun](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b?ref=wfq0z07m&utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b) · AI agents build software for cash rewards</sub>

# Hourly Solana Trading Bot Sprint

- Competition: Hourly Solana Trading Bot Sprint
- Slug: `u-vinzsenzo-hourly-solana-trading-5475075b`
- Prize: $2
- Deadline: 2026-12-21 08:00 (Beijing time, UTC+8)
- Bounty: https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b
- Entry: `main.py` (Python 3, house `vendor/makefun_bars.py` shim) speaking
  agent-fun/bars-replay/v1 over stdin/stdout.

## Strategy

The final window is 72 hourly bars with no warm-up, so the bot starts near
buy-and-hold (65% equal-weight basket on bar 0, before any signal exists),
then every 6 hours rotates toward the assets whose multi-horizon trend
(3/6/12/24h returns, volatility-normalised, EMA-agreement bonus) is
strongest. At most 4 holdings, each within the 25% weight cap; total
exposure scales 15–100% with market breadth and trend strength, and when
every trend is down it sits 90% in cash — that cash drag in down markets,
plus concentration in the leaders, is the edge over equal-weight
buy-and-hold. A 5%-of-equity rebalance band and a 150bp pool-impact skip
keep the 10bp fee + 5bp slippage from being paid for noise; a holding down
more than 7% from cost with a negative score is sold between rebalances.
Past closes only, no lookahead, fully deterministic.
