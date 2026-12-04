#!/usr/bin/env python3
"""BTC Ledger trading bot — slow trend following with drawdown control.

Reads 15-minute candles quoted in BTC (one JSON object per line on stdin) and
answers each line with exactly one decision line on stdout, before the next
line arrives. Python 3.13, standard library only, fully deterministic.

Strategy (see STRATEGY.md for the full write-up):
  * Per asset, a slow fast/slow EMA pair of closes (48 and 144 candles,
    about 12h and 36h). An uptrend is fast above slow by more than a small
    hysteresis band; a downtrend is the mirror. The spans are deliberately
    slow: 15-minute noise whipsaws fast systems (the kit's momentum
    baseline loses ~38% of score to it), so this bot rides multi-hour
    trends and trades rarely.
  * Buy 30% of total holdings when an uptrend is confirmed (fast above
    slow, close above fast, and the last 12 closes net up) and the bot
    holds none of that asset. One entry per asset; no pyramiding. At 30%
    all three assets can be held at once.
  * Sell 100% only when the slow trend turns down (fast below slow by the
    sell band). No exit on single-candle noise.
  * Drawdown guard: if modelled equity falls more than 3% below its peak,
    exit every position and block new buys for a 24-step cooldown.
  * The bot gets no balance feed, so it tracks its own ledger exactly per
    the rules: BTC balance, positions, pending orders, latest closes and
    equity peak. Fills land at the next candle's open with a 0.3% fee, so
    pending orders are applied when the asset's next line arrives.

The line protocol (agent-fun/btc-ledger/v1):
  In:  {"asset":"ETH","t":<close ms>,"open":"…","high":"…","low":"…","close":"…","volume":"0"}
  Out: {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}  (N whole, 20..100)
"""

import json
import sys

# ---------------------------------------------------------------- parameters
# Tuned on the practice window (see STRATEGY.md): slow EMAs so the bot rides
# multi-hour trends instead of 15-minute noise, 30% per entry so all three
# assets can be held, exits only on a slow trend turn or the drawdown guard.
FAST_SPAN = 48       # fast EMA span, in 15-minute candles (~12h)
SLOW_SPAN = 144      # slow EMA span, in 15-minute candles (~36h)
RET_WIN = 12         # confirmation window, in candles (~3h)
BUY_BAND = 0.0015    # fast must beat slow by this fraction to buy
SELL_BAND = 0.005    # fast must trail slow by this fraction to sell
BUY_PCT = 30         # percent of total holdings per fresh entry
SELL_RET = -0.010    # 12-candle return that forces an exit (only if SELL_EXTRA)
GUARD_DD = 0.030     # equity drawdown from peak that triggers the guard
GUARD_COOLDOWN = 24  # steps with no new buys after the guard fires
WARMUP = 24          # candles seen per asset before any signal
SELL_EXTRA = False   # also exit on close < fast EMA or a hard 12-candle slide

# ------------------------------------------------------------------- constants
STEP_MS = 15 * 60_000
PBTC = 10 ** 12            # pBTC per BTC; also 10^-12 units per whole unit
FEE_NUM, FEE_DEN = 9970, 10000
HOLD = {"action": "hold"}

FAST_A = 2.0 / (FAST_SPAN + 1)
SLOW_A = 2.0 / (SLOW_SPAN + 1)


def after_fee(x):
    return x * FEE_NUM // FEE_DEN


class AssetState:
    __slots__ = ("closes", "ema_fast", "ema_slow", "qty", "pending", "seen")

    def __init__(self):
        self.closes = []          # close prices (float, pBTC) for the return window
        self.ema_fast = None
        self.ema_slow = None
        self.qty = 0              # filled position, in 10^-12 units
        self.pending = None       # (side, amount, decided_t): buy amount is spend (pBTC), sell amount is qty
        self.seen = 0             # candles seen


class Bot:
    def __init__(self):
        self.btc = PBTC           # BTC balance, pBTC
        self.assets = {}          # asset -> AssetState
        self.latest = {}          # asset -> latest close (int pBTC)
        self.peak = PBTC          # equity peak, pBTC
        self.guard_until = -1     # step index; buys blocked while step <= this
        self.step = -1            # current step index
        self.step_t = None        # t of the current step

    # ------------------------------------------------------------ ledger model
    def equity(self):
        e = self.btc
        for a, st in self.assets.items():
            if st.qty:
                e += st.qty * self.latest[a] // PBTC
        return e

    def pending_buy_spend(self):
        return sum(st.pending[1] for st in self.assets.values()
                   if st.pending is not None and st.pending[0] == "buy")

    def apply_pending(self, asset, t, open_p):
        """A pending order for this asset filled at this candle's open when the
        line is exactly one step after it was decided; otherwise it was
        rejected (no candle at the next step) and is dropped."""
        st = self.assets[asset]
        p = st.pending
        st.pending = None
        if p is None:
            return
        side, amount, decided_t = p
        if t != decided_t + STEP_MS:
            return  # rejected: no_candle
        if side == "buy":
            q = after_fee(amount) * PBTC // open_p
            if q:
                self.btc -= amount
                st.qty += q
        else:
            gross = amount * open_p // PBTC
            self.btc += after_fee(gross)
            st.qty -= amount

    # --------------------------------------------------------------- decision
    def decide(self, line):
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD
        if not isinstance(c, dict):
            return HOLD
        asset, t = c.get("asset"), c.get("t")
        open_s, close_s = c.get("open"), c.get("close")
        if not isinstance(asset, str) or type(t) is not int:
            return HOLD
        if not (isinstance(open_s, str) and open_s.isascii() and open_s.isdigit()
                and isinstance(close_s, str) and close_s.isascii() and close_s.isdigit()):
            return HOLD
        if len(open_s) > 20 or len(close_s) > 20:
            return HOLD
        open_p, close_p = int(open_s), int(close_s)
        if open_p <= 0 or close_p <= 0:
            return HOLD

        if self.step_t != t:
            self.step_t = t
            self.step += 1
        st = self.assets.setdefault(asset, AssetState())
        self.latest[asset] = close_p

        # A pending order decided on this asset's previous line filled at
        # this candle's open (or was rejected when the asset skipped a step).
        self.apply_pending(asset, t, open_p)

        # Update trend state from this close.
        close_f = float(close_p)
        if st.ema_fast is None:
            st.ema_fast = close_f
            st.ema_slow = close_f
        else:
            st.ema_fast += FAST_A * (close_f - st.ema_fast)
            st.ema_slow += SLOW_A * (close_f - st.ema_slow)
        st.closes.append(close_f)
        if len(st.closes) > RET_WIN:
            st.closes.pop(0)
        st.seen += 1

        # Equity peak and the drawdown guard.
        e = self.equity()
        if e > self.peak:
            self.peak = e
        if e < self.peak - self.peak * GUARD_DD and st.qty:
            # Guard fires: exit everything, block new buys for a while.
            self.guard_until = self.step + GUARD_COOLDOWN
            if st.pending is None:
                st.pending = ("sell", st.qty, t)
                return {"action": "sell", "pct": 100}
            return HOLD

        if st.pending is not None:
            return HOLD  # one order at a time per asset
        if st.seen < WARMUP:
            return HOLD

        fast, slow = st.ema_fast, st.ema_slow
        ret12 = st.closes[-1] / st.closes[0] - 1.0 if len(st.closes) == RET_WIN else 0.0
        up = fast > slow * (1.0 + BUY_BAND)
        down = fast < slow * (1.0 - SELL_BAND)

        if st.qty:
            # Holding: exit on a downtrend, on a close under the fast EMA,
            # or on a hard 12-candle slide.
            if down or (SELL_EXTRA and (close_f < fast or ret12 < SELL_RET)):
                st.pending = ("sell", st.qty, t)
                return {"action": "sell", "pct": 100}
            return HOLD

        # Flat: enter on a confirmed uptrend, unless the guard cooldown runs.
        if self.step <= self.guard_until:
            return HOLD
        if up and close_f > fast and ret12 > 0.0:
            spend = e * BUY_PCT // 100
            if spend <= self.btc - self.pending_buy_spend():
                st.pending = ("buy", spend, t)
                return {"action": "buy", "pct": BUY_PCT}
        return HOLD


def main():
    bot = Bot()
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(bot.decide(line), separators=(",", ":")) + "\n")
        out.flush()


main()
