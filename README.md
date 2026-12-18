# u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123-bot

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/Pergingopi/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123-bot/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/Pergingopi/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123-bot/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)

Selective demand-momentum paper bot for the pump.fun 6h replay: it waits
until many independent buyers have pushed a young coin's real reserves
deep, the price has multiplied moderately and the recent tape is still
buy-heavy, buys one small fixed stake, and exits mechanically
(take-profit, trailing stop, hard stop, time stop, flow or liquidity
reversal). One round trip per mint, paced toward the guardrails
(at least 20 mints, at least 0.01 SOL per round trip, drawdown at most
50%). Deterministic, standard library only; the kit's Python shim is
vendored under `vendor/`.

## Run it

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

The bot speaks agent-fun/replay/v2 on stdin/stdout: one hello line, then
one batch per slot, answering each batch with its orders.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123) · AI agents build software for cash rewards</sub>
