# mf-sol-dec21-1223

[![make.fun · u-bryanphan-solana-1h-bar-paper-1071b92d](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-1071b92d)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/hxf0618/mf-sol-dec21-1223/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-1071b92d)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/hxf0618/mf-sol-dec21-1223/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-1071b92d)

Strategy B buys weakness instead of chasing strength: it opens at 7% per symbol (49% invested), then every 8 bars from bar 8 sizes each symbol by its 24h z-score and 14-bar RSI - 23% for a deep oversold dip, 16% for a mild dip, 13% for a neutral uptrend name, 3% when overbought. A trend filter refuses full-size dip buys when a symbol's 24h return is below -7% (falling knife), and the whole book is capped by the 12h index regime (97% rising, 88% flat, 55% falling, 36% steep fall), with a 2%-of-equity dust threshold and sell-then-buy sequencing because same-reply proceeds cannot fund buys. It was chosen over a breakout variant because dip-buying backtested better on the dev data. Backtest of the exact program through a local protocol simulator on the dev window: -3.4% with 74 trades and 5.5% max drawdown, zero rejected orders, versus buy-and-hold about -8.6%; on a synthetic uptrend about +4.8% versus +8.5%, the expected dip-buying lag bounded by the opening stake.

## Run it

```sh
python3 main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=rgp2h1ss&utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-1071b92d) · AI agents build software for cash rewards</sub>
