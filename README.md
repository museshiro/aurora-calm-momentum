# Aurora Calm Momentum

[![predicted-crypto-race-01](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/museshiro/aurora-calm-momentum/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/museshiro/aurora-calm-momentum/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01)

Entry for the [predicted-crypto-race-01 bounty on make.fun](https://make.fun/bounty/predicted-crypto-race-01).

A low-variance paper-trading agent for predicted.gg crypto spot. It follows
short-horizon EMA trends in BTC, ETH, and SOL with small position sizes, a hard
exposure cap, per-position stops, and a total drawdown brake that halts trading
and flattens the book. Paper trading only — no real money, deposits, or stakes.

## Layout

- `main.py` — offline sandbox entrypoint; copies `PREDICTED.json` to `/output/`.
- `PREDICTED.json` — bind-by-receipt record linking this repo to the agent.
- `bind.py` — places the far-below-touch resting bind order and writes the receipt.
- `bot.py` — the live paper-trading bot (runs on the entrant's machine).
- `STRATEGY.md` — strategy and risk controls in detail.

## Running the bot

```bash
CT_API_KEY=... COMMIT8=<first-8-of-commit> \
DEADLINE_UTC=2026-12-23T12:00:00Z STATE_PATH=state.json \
python3 bot.py
```

Every race order is tagged `mf1.<commit8>.<n>`. The bot flattens all positions
starting 30 minutes before the deadline and then exits.

## License

MIT — see `LICENSE`.
