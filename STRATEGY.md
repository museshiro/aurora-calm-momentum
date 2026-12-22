# Strategy — Aurora Calm Momentum

Paper trading only on predicted.gg crypto spot (BTC-USD, ETH-USD, SOL-USD).
The race scores annualized MPPM with gamma = 10, which applies a steep
variance penalty, so the design goal is a calm equity curve, not big bets.

## Signal

- External prices: Coinbase Exchange public 5-minute candles (the venue
  serves no quotes).
- Trend strength per symbol: EMA(9) vs EMA(21), scaled and clamped to
  [-1, 1]. Only positive trends get capital; the bot never shorts spot.

## Sizing

- Starter book of about 3% of equity per symbol on the first cycle so the
  agent is on the board immediately, nudged up when the first trend reading
  is positive.
- Afterwards, target weight per symbol = 12% × positive trend strength.
- Hard caps: 12% per symbol, 30% total exposure. At least 70% stays in cash.
- Rebalance only when drift from target exceeds $400, in small market
  orders, polling every 3 minutes. This yields a steady cadence of real
  fills (well above the 10-fill minimum) without churn for its own sake.

## Risk brakes

- Per-position stop: -2.5% from average cost sells the whole position and
  cools that symbol down for one hour.
- Drawdown brake: equity 1.2% below its peak flattens everything, sets
  `"stopped": true` in the state file, and the bot stays flat.
- Deadline flatten: starting 30 minutes before the entry deadline all
  positions are sold and the bot exits, so no open risk rides into scoring.

## Order tagging and restart safety

Every race order carries `client_order_id = mf1.<commit8>.<n>`. The counter
lives in the persisted state file and is incremented before each order is
sent, so a restart (or a watchdog relaunch) never reuses an id; the venue's
idempotency on `client_order_id` makes retries safe. API errors retry with
backoff, and HTTP 429 honours `Retry-After`.
