"""Shallow Dip, Deep Washout: Gated Two-Tier Recycle.

Deterministic long-only paper-trading bot for agent-fun/bars-replay/v1.
Standard library only; speaks the line protocol on stdin/stdout.

Two causal tiers recycle the same capital, at most four positions of up to
25% of equity each (the harness weight cap):

* Shallow tier: at least 3 of 7 assets down 3% over 8 hourly bars, while the
  equal-weight index is still within 5% of its trailing 24-bar peak.  Buy the
  four worst fallers; exit at +2.5% take-profit, -4% stop, or 12 bars.
  The peak gate keeps this tier out of a developing capitulation, where
  catching the knife early wastes the capital the deep tier needs.
* Deep tier: at least 4 of 7 assets down 5% over 24 bars (a breadth
  washout).  Buy the four worst fallers at full size, topping up any shallow
  positions to 25% and upgrading their exit rules; exit at +10%
  take-profit, -6% stop, or 24 bars.  Cash the rest of the time.

A small guardrail basket trades late only if fewer than 8 orders have been
placed, so a quiet window still meets the minimum-trades rule.
"""

import json
import sys

FAST = {"lb": 8, "dip": 0.03, "breadth": 3, "tp": 0.025, "sl": 0.04, "hold": 12}
DEEP = {"lb": 24, "dip": 0.05, "breadth": 4, "tp": 0.10, "sl": 0.06, "hold": 24}
FALLBACK = {"tp": 0.025, "sl": 0.04, "hold": 4}
GATE_DD = 0.05
GATE_LB = 24
MAX_POS = 4
SIZE = 0.25
FALLBACK_SIZE = 0.05
FALLBACK_BAR = 60
FORCE_SELL_BAR = 66
MAX_SLIPPAGE_BPS = 10000


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.info = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.warmup = hello.get("warmup_bars", 0)
        self.closes = {s: {} for s in self.symbols}  # seq -> close (int, scaled)
        self.first_close = {}
        self.mode = {}   # symbol -> "fast" | "deep" | "fallback"
        self.entry = {}  # symbol -> decision seq of (upgraded) entry
        self.orders_placed = 0
        self.next_id = 1

    def value(self, symbol, qty, close):
        info = self.info[symbol]
        return qty * close * 10 ** self.quote_scale // 10 ** (info["qty_scale"] + info["price_scale"])

    def ret(self, symbol, seq, lb):
        now = self.closes[symbol].get(seq)
        then = self.closes[symbol].get(seq - lb)
        if now is None or then is None or then == 0:
            return None
        return now / then - 1.0

    def trigger(self, seq, cfg):
        """Worst-first fallers if breadth of the dip is met, else []."""
        rets = {}
        for s in self.symbols:
            r = self.ret(s, seq, cfg["lb"])
            if r is not None:
                rets[s] = r
        down = [s for s, r in rets.items() if r <= -cfg["dip"]]
        if len(down) < cfg["breadth"]:
            return []
        return sorted(down, key=lambda s: rets[s])

    def index_drawdown(self, seq):
        """Equal-weight index vs its trailing GATE_LB-bar peak (None if thin)."""
        levels = []
        for k in range(max(0, seq - GATE_LB), seq + 1):
            parts = []
            for s in self.symbols:
                c = self.closes[s].get(k)
                if c is None or s not in self.first_close:
                    parts = None
                    break
                parts.append(c / self.first_close[s])
            if parts:
                levels.append(sum(parts) / len(parts))
        if not levels:
            return None
        return levels[-1] / max(levels) - 1.0

    def order(self, side, symbol, amount):
        self.orders_placed += 1
        oid = "o%d" % self.next_id
        self.next_id += 1
        key = "notional_quote_units" if side == "buy" else "qty"
        return {"side": side, "client_id": oid, "symbol": symbol,
                key: str(int(amount)), "max_slippage_bps": MAX_SLIPPAGE_BPS}

    def on_batch(self, batch):
        seq = batch["seq"]
        for bar in batch["bars"]:
            s = bar["symbol"]
            if s in self.closes:
                self.closes[s][seq] = int(bar["c"])
                self.first_close.setdefault(s, int(bar["c"]))
        if seq < self.warmup:
            return []
        tradable = seq - self.warmup
        account = batch["account"]
        cash = int(account["cash_quote_units"])
        equity = int(account["equity_quote_units"])
        positions = {p["symbol"]: (int(p["qty"]), int(p["cost_quote_units"]))
                     for p in account["positions"]}
        # Forget state for positions that are gone and not just ordered.
        for s in list(self.mode):
            if s not in positions and seq - self.entry.get(s, seq) > 1:
                del self.mode[s]
                self.entry.pop(s, None)

        orders = []
        deep_cand = self.trigger(seq, DEEP)
        if deep_cand:
            for s in positions:
                if self.mode.get(s) == "fallback":
                    continue
                if self.mode.get(s) != "deep":
                    self.mode[s] = "deep"
                    self.entry[s] = seq

        # Exits.
        sold = set()
        for s, (qty, cost) in positions.items():
            close = self.closes[s].get(seq)
            if close is None or cost <= 0:
                continue
            mode = self.mode.get(s, "fast")
            if deep_cand and mode == "fallback":
                sell = True  # free the capital for the deep tier next bar
            elif tradable >= FORCE_SELL_BAR and self.orders_placed < 8:
                sell = True  # meet the minimum-trades guardrail
            else:
                cfg = DEEP if mode == "deep" else FALLBACK if mode == "fallback" else FAST
                r = self.value(s, qty, close) / cost - 1.0
                sell = (r >= cfg["tp"] or r <= -cfg["sl"]
                        or seq - self.entry.get(s, seq) >= cfg["hold"])
            if sell:
                orders.append(self.order("sell", s, qty))
                sold.add(s)
                self.mode.pop(s, None)
                self.entry.pop(s, None)

        if equity <= 0:
            return orders
        held = {s: self.value(s, qty, self.closes[s][seq])
                for s, (qty, _c) in positions.items() if seq in self.closes[s]}
        # A held symbol with no bar this seq cannot be valued, so never add
        # to it: the weight-cap room would be overstated.
        unvalued = {s for s in positions if s not in held}
        weight_cap = self.hello["caps"]["max_weight_bps"] * equity // 10000

        def buy(symbol, target_value):
            nonlocal cash
            if symbol in unvalued or seq not in self.closes[symbol]:
                return False
            room = min(target_value - held.get(symbol, 0),
                       weight_cap - held.get(symbol, 0), cash)
            if room < 1000000:  # below $1 minimum notional
                return False
            orders.append(self.order("buy", symbol, room))
            cash -= room
            held[symbol] = held.get(symbol, 0) + room
            return True

        if deep_cand:
            for s in deep_cand:
                if s in sold:
                    continue
                if s not in positions and len([x for x in positions if x not in sold]) >= MAX_POS:
                    continue
                if buy(s, int(SIZE * equity)):
                    self.mode[s] = "deep"
                    if s not in positions:
                        self.entry[s] = seq
        elif (tradable >= FALLBACK_BAR and self.orders_placed < 8 and not positions):
            for s in ("SOL", "WETH", "JITOSOL", "RAY"):
                if s in self.info and buy(s, int(FALLBACK_SIZE * equity)):
                    self.mode[s] = "fallback"
                    self.entry[s] = seq
        else:
            dd = self.index_drawdown(seq)
            if dd is None or dd >= -GATE_DD:
                room = MAX_POS - len([x for x in positions if x not in sold])
                for s in self.trigger(seq, FAST):
                    if room <= 0:
                        break
                    if s in positions or s in sold:
                        continue
                    if buy(s, int(SIZE * equity)):
                        self.mode[s] = "fast"
                        self.entry[s] = seq
                        room -= 1
        return orders[: self.hello["caps"]["max_orders_per_bar"]]


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch" and bot is not None:
            orders = bot.on_batch(msg)
            out.write(json.dumps({"type": "reply", "seq": msg["seq"], "orders": orders},
                                 separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
