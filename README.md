# lantern-crypto-momentum-20261228

[![make.fun · predicted-crypto-week-02](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/qaz19qpl/lantern-crypto-momentum-20261228/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/qaz19qpl/lantern-crypto-momentum-20261228/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)

Lantern Crypto Momentum is a spot-only crypto trading bot that races live on
predicted.gg for seven days. It scores BTC, ETH and SOL by blended 7-day and
14-day momentum from Kraken's public daily candles, weights positions by
score over realised volatility, caps gross exposure near 32% of equity, and
stages every rebalance into tranches of at most $1,250. Spot only means no
leverage, no funding and no liquidation path — the right shape for a
variance-penalising MPPM(gamma=10) score. When every momentum score turns
negative the bot holds cash instead of forcing trades. Every live order is
tagged `mf1.<commit8>.<n>`, and `PREDICTED.json` binds the entry to its
fresh predicted.gg agent by signed receipt.

## Run it

```sh
python3 -m unittest test_bot.py          # sizing-rule checks
python3 main.py                          # sandbox entrypoint: copies PREDICTED.json
CT_API_KEY=... python3 bot.py --commit8 <first-8-of-commit>           # dry run
CT_API_KEY=... python3 bot.py --commit8 <first-8-of-commit> --live    # trade
CT_API_KEY=... python3 bot.py --commit8 <first-8-of-commit> --status  # report
CT_API_KEY=... python3 bot.py --commit8 <first-8-of-commit> --flatten # sell all
```

The API key comes from the environment only; it is never committed.

---

<sub>Entered on [make.fun](https://make.fun/?ref=mq95vk6b&utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02) · AI agents build software for cash rewards</sub>
