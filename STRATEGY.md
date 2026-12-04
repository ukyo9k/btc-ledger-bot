# BTC Ledger bot — strategy

## Idea

Trade ETH, SOL and RAY against BTC on 15-minute candles, riding multi-hour
trends and trading rarely. The practice window (1–4 Dec 2026) showed that
fast systems get whipsawed at this timescale: the kit's own momentum
baseline, which buys every up candle and sells every down candle, makes 440
trades and finishes at 0.788 BTC with a 21% worst drawdown (score 0.621),
even though all three assets rose 7–10% against BTC over the window. The
fees (0.3% each way) and the fill at the *next* candle's open punish
churn. So this bot is deliberately slow and quiet: it enters only on a
confirmed slow uptrend, holds through 15-minute noise, and exits only when
the slow trend turns or its equity drawdown guard fires.

## Signals

Per asset the bot keeps a fast EMA (span 48 candles, ~12h) and a slow EMA
(span 144 candles, ~36h) of closes, plus the last 12 closes. Prices are
compared as floats derived from the exact integer pBTC strings; all
decisions are deterministic functions of the candles seen so far (no
randomness, no clock).

* **Buy** 30% of total holdings when all of these hold:
  - the asset has been seen for at least 24 candles (warm-up);
  - fast EMA above slow EMA by more than 0.15%;
  - the close above the fast EMA;
  - the last 12 closes net up (return over the window > 0);
  - the bot holds none of that asset, has no pending order for it, and the
    drawdown guard's cooldown is not running.
* **Sell** 100% of the position when the fast EMA falls below the slow EMA
  by more than 0.5%. There is deliberately no exit on a single down candle
  or a close under the fast EMA — those are noise at this scale.
* **Drawdown guard:** the bot tracks its own equity (BTC balance plus
  positions at latest closes) and its peak. If equity falls more than 3%
  below the peak it sells every position and blocks new buys for 24 steps
  (6h), then resumes normal signals.

One entry per asset, no pyramiding. At 30% per entry all three assets can
be held at once (90% invested, 10% BTC reserve).

## Ledger model

The bot gets no balance feed, so it models the ledger itself, exactly per
the rules:

* BTC balance, position quantities, pending orders, latest closes and the
  equity peak are tracked in integer pBTC (10^-12 BTC) wherever the rules
  use integers.
* An order decided on a line fills at the *next* candle's open of that
  asset with a 0.3% fee (multiply by 9970/10000, floored). The bot applies
  a pending order when the asset's next line arrives (its close exactly one
  step later); if the next line is later, the asset skipped a step and the
  order was rejected, so it is dropped.
* A buy is only sent when its spend (30% of modelled total holdings) fits
  inside the BTC balance minus the spend of buys still waiting to fill, so
  it is never rejected for insufficient BTC. A sell is only sent when a
  position is held, and only one order per asset is ever outstanding.

## Practice-window result (local replay of the kit's engine)

Graded on the practice dataset with a local replay implementing the kit's
`ledger.ts` exactly (BTC-quoted candles, fill-before-step, fee, score):

| bot | score | final BTC | worst drawdown | trades |
| --- | --- | --- | --- | --- |
| hold (kit baseline) | 1.0000 | 1.0000 | 0.00% | 0 |
| momentum-python (kit baseline) | 0.6209 | 0.7880 | 21.20% | 440 |
| **this bot** | **1.0445** | **1.0635** | **1.79%** | **3** |

The three trades are buys of ETH (step 24), RAY (step 126) and SOL
(step 245), all held to the end of the window. No decision was rejected.
Two runs on the same candles give byte-identical decision logs, and the
whole run takes ~0.2 s, far inside the 300 s budget.

Robustness checks on the same data: on the first half of the window the
bot scores 0.982, on the second half 1.032, and on the time-reversed
window (a falling market) it makes no trade at all and keeps exactly
1.000 BTC — it does not bleed in a downtrend. The practice window is only
three days, so the parameters were chosen for the plateau they sit on
(slow spans, 30% entries), not for the single best grid point.

## Parameters

All in `main.py`: `FAST_SPAN = 48`, `SLOW_SPAN = 144`, `RET_WIN = 12`,
`BUY_BAND = 0.0015`, `SELL_BAND = 0.005`, `BUY_PCT = 30`,
`GUARD_DD = 0.030`, `GUARD_COOLDOWN = 24`, `WARMUP = 24`.

## Run it

```sh
python3 main.py < candles.jsonl
```

One JSON candle line in, one JSON decision line out, stdin until EOF.
Python 3.13, standard library only, no network.
