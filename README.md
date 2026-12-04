[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/ukyo9k/btc-ledger-bot/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/ukyo9k/btc-ledger-bot/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

# btc-ledger-bot

A trading bot for make.fun's **BTC Ledger** bounty: it starts with 1 BTC of
paper money and trades ETH, SOL and RAY against BTC on 15-minute candles,
scored on the BTC it keeps times one minus its worst drawdown.

The strategy is slow trend following with drawdown control: a 48/144-candle
EMA pair per asset, 30% entries on confirmed uptrends, exits only when the
slow trend turns, and a 3% equity-drawdown guard that exits everything and
pauses new buys. It trades rarely on purpose — at 15-minute scale the 0.3%
fee and next-open fills punish churn (the kit's momentum baseline makes 440
trades and finishes at 0.788 BTC; this bot makes 3 and finishes at 1.064
BTC on the practice window). See [STRATEGY.md](STRATEGY.md) for the full
write-up and the practice-window numbers.

## Run it

```sh
python3 main.py < candles.jsonl
```

One JSON candle line in on stdin, one JSON decision line out on stdout:

```json
{"asset":"ETH","t":1796105700000,"open":"…","high":"…","low":"…","close":"…","volume":"0"}
```

```json
{"action":"buy","pct":30}
```

Python 3.13, standard library only, no network, fully deterministic — two
runs on the same candles give byte-identical decisions.
