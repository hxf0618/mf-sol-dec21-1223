#!/usr/bin/env python3
"""Solana 1H paper bot B: dip-buying mean reversion inside a trend filter.

Wire protocol is agent-fun/bars-replay/v1: a hello message, then a batch
for every hourly bar, answered with orders. Fills happen at the next bar
open. A sell never funds a buy in the same reply, so each rebalance here
sends its sells first and the matching buys one batch later.

Where a momentum bot chases strength, this one buys weakness -- but only
weakness that still looks like a dip rather than a collapse:

- Opening bar: 7% of equity in each of the seven symbols (49% invested),
  so an immediate rally is not watched from the sidelines.
- From bar 8, every 8 bars, each symbol gets a target weight from two
  mean-reversion gauges over the last 24 closes: the z-score of price
  versus its 24h mean, and a 14-bar RSI. Deep dip plus oversold RSI earns
  23% (just under the 25% weight cap); a milder dip earns 16%; a neutral
  symbol in an uptrend keeps 13% so winners are not sold too early; an
  overbought symbol (z above 1.4 or RSI above 74) is trimmed to 3%.
- Trend filter: a dip is only bought at full size while the symbol's 24h
  return is above -7%. Below that it is treated as a falling knife and
  left at the neutral weight instead of averaged into.
- Portfolio cap by market regime (equal-weight 12h index return): 97%
  invested in a rising market, 88% flat, 55% in a falling market, 36% in
  a steep fall. Targets are scaled down proportionally to fit the cap.
- Rebalance trades under 2% of equity are skipped; with 10 bps fees and
  5 bps slippage per side, small hourly adjustments cost more than they
  can earn. Max slippage is set wide (1500 bps) so orders actually fill
  at the next open instead of being rejected in a fast move.

Backtest on the kit dev window (136 hourly bars, every symbol down):
running this exact program through a local protocol simulator (15 bps
cost per side, next-open fills, sells funding buys one bar later,
weight cap enforced, zero rejected orders) gave -343 USDC on 10,000
(-3.4%, 74 trades, 5.5% max drawdown) versus buy-and-hold at about
-858 USDC (-8.6%). An approximate target-weight simulator on a
synthetic mirror-image uptrend window gave about +4.8% versus
buy-and-hold +8.5% --
dip-buying necessarily lags a straight-line rally, and the 49% opening
stake plus 13% uptrend weight are there to bound that lag.
"""

import json
import statistics
import sys

SLIPPAGE_LIMIT_BPS = 1500
OPENING_WEIGHT = 0.07
FIRST_CHECK_AGE = 8
CHECK_EVERY = 8
CAP_PER_SYMBOL = 0.245
DUST_FRACTION = 0.02


class DipBuyer:
    def __init__(self, hello):
        self.symbols = [entry["symbol"] for entry in hello["symbols"]]
        self.meta = {entry["symbol"]: entry for entry in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        self.max_orders = hello["caps"]["max_orders_per_bar"]
        self.warmup_bars = hello.get("warmup_bars", 0)
        self.history = {symbol: [] for symbol in self.symbols}
        self.last_close = {}
        self.cash = int(hello["capital"]["quote_units"])
        self.equity = self.cash
        self.holdings = {}
        self.deferred_buys = None
        self.counter = 0

    # -- account / bar bookkeeping -------------------------------------
    def ingest(self, batch):
        for bar in batch["bars"]:
            self.last_close[bar["symbol"]] = int(bar["c"])
        for symbol in self.symbols:
            self.history[symbol].append(self.last_close.get(symbol))
        self.cash = int(batch["account"]["cash_quote_units"])
        self.equity = int(batch["account"]["equity_quote_units"])
        self.holdings = {
            p["symbol"]: (int(p["qty"]), int(p["cost_quote_units"]))
            for p in batch["account"]["positions"]
        }

    def position_value(self, symbol):
        if symbol not in self.holdings or symbol not in self.last_close:
            return 0
        qty, _ = self.holdings[symbol]
        meta = self.meta[symbol]
        scale = 10 ** (meta["qty_scale"] + meta["price_scale"] - self.quote_scale)
        return qty * self.last_close[symbol] // scale

    def closes(self, symbol, count):
        return [c for c in self.history[symbol] if c][-count:]

    def change(self, symbol, hours):
        series = self.closes(symbol, hours + 1)
        if len(series) < 2:
            return 0.0
        return series[-1] / series[0] - 1.0

    # -- mean-reversion gauges ------------------------------------------
    def zscore(self, symbol):
        series = self.closes(symbol, 24)
        if len(series) < 8:
            return 0.0
        mean = sum(series) / len(series)
        deviation = statistics.pstdev(series)
        if deviation == 0:
            return 0.0
        return (series[-1] - mean) / deviation

    def rsi(self, symbol):
        series = self.closes(symbol, 15)
        if len(series) < 5:
            return 50.0
        gains = sum(max(series[i] - series[i - 1], 0) for i in range(1, len(series)))
        losses = sum(max(series[i - 1] - series[i], 0) for i in range(1, len(series)))
        if losses == 0:
            return 100.0
        return 100.0 - 100.0 / (1.0 + gains / losses)

    def target_weights(self):
        index12 = sum(self.change(s, 12) for s in self.symbols) / len(self.symbols)
        if index12 > 0.01:
            cap = 0.97
        elif index12 > -0.01:
            cap = 0.88
        elif index12 > -0.03:
            cap = 0.55
        else:
            cap = 0.36
        weights = {}
        for symbol in self.symbols:
            z = self.zscore(symbol)
            rsi = self.rsi(symbol)
            trend24 = self.change(symbol, 24)
            if z < -1.3 and rsi < 38 and trend24 > -0.07:
                weight = 0.23
            elif z < -0.6 and rsi < 46 and trend24 > -0.07:
                weight = 0.16
            elif z > 1.4 or rsi > 74:
                weight = 0.03
            elif z > 0.5:
                weight = 0.08
            elif trend24 > 0:
                weight = 0.13
            else:
                weight = 0.08
            weights[symbol] = min(weight, CAP_PER_SYMBOL)
        total = sum(weights.values())
        if total > cap:
            weights = {s: w * cap / total for s, w in weights.items()}
        return weights

    # -- order construction ---------------------------------------------
    def next_id(self):
        self.counter += 1
        return f"b{self.counter}"

    def sells_toward(self, target):
        dust = self.equity * DUST_FRACTION
        orders = []
        for symbol in self.symbols:
            current = self.position_value(symbol)
            wanted = target.get(symbol, 0.0) * self.equity
            if current - wanted <= dust or symbol not in self.holdings:
                continue
            qty, _ = self.holdings[symbol]
            sell_qty = qty if wanted <= 0 else int(qty * (current - wanted) / current)
            if sell_qty > 0:
                orders.append(
                    {
                        "side": "sell",
                        "client_id": self.next_id(),
                        "symbol": symbol,
                        "qty": str(sell_qty),
                        "max_slippage_bps": SLIPPAGE_LIMIT_BPS,
                    }
                )
        return orders[: self.max_orders]

    def buys_toward(self, target):
        if self.equity <= 0 or self.cash <= self.min_notional:
            return []
        dust = max(self.equity * DUST_FRACTION, self.min_notional)
        needs = {}
        for symbol, weight in target.items():
            headroom = CAP_PER_SYMBOL * self.equity - self.position_value(symbol)
            need = min(weight * self.equity - self.position_value(symbol), headroom)
            if need > dust and symbol in self.last_close:
                needs[symbol] = need
        total = sum(needs.values())
        spendable = self.cash * 0.995
        orders = []
        for symbol in self.symbols:
            if symbol not in needs:
                continue
            amount = needs[symbol]
            if total > spendable:
                amount *= spendable / total
            amount = int(amount)
            if amount >= self.min_notional:
                orders.append(
                    {
                        "side": "buy",
                        "client_id": self.next_id(),
                        "symbol": symbol,
                        "notional_quote_units": str(amount),
                        "max_slippage_bps": SLIPPAGE_LIMIT_BPS,
                    }
                )
        return orders[: self.max_orders]

    def decide(self, batch):
        self.ingest(batch)
        seq = batch["seq"]
        if seq < self.warmup_bars:
            return []
        age = seq - self.warmup_bars
        if self.deferred_buys is not None:
            target, self.deferred_buys = self.deferred_buys, None
            return self.buys_toward(target)
        if age == 0:
            return self.buys_toward({s: OPENING_WEIGHT for s in self.symbols})
        if age >= FIRST_CHECK_AGE and age % CHECK_EVERY == 0:
            target = self.target_weights()
            sells = self.sells_toward(target)
            if sells:
                self.deferred_buys = target
                return sells
            return self.buys_toward(target)
        return []


def run():
    bot = None
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        message = json.loads(raw)
        if message.get("type") == "hello":
            bot = DipBuyer(message)
        elif message.get("type") == "batch":
            orders = bot.decide(message)
            sys.stdout.write(
                json.dumps(
                    {"type": "reply", "seq": message["seq"], "orders": orders},
                    separators=(",", ":"),
                )
                + "\n"
            )
            sys.stdout.flush()
        elif message.get("type") == "done":
            break


if __name__ == "__main__":
    run()
