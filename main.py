#!/usr/bin/env python3
"""Hourly Solana trend bot (agent-fun/bars-replay/v1, Python).

Idea, in one breath: the final window is only 72 hourly bars with no
warm-up, so the bot starts near buy-and-hold (65% equal-weight basket on
bar 0, before any signal exists) and then, every 6 hours, rotates toward
the assets whose multi-horizon trend is strongest per unit of volatility,
scaling total exposure by market breadth and sitting mostly in cash when
every trend is down. That is the whole edge over buy-and-hold: same
upside participation early, less of the drawdown later, and concentration
in the leaders instead of equal weight in the laggards.

Signals (past closes only, no lookahead):
  score = sum over lookbacks 3/6/12/24h of w_L * return_L / (vol*sqrt(L))
  with vol the stdev of hourly log returns (last 24), plus a small bonus
  when the 6h EMA sits above the 18h EMA. Volatility-normalising keeps a
  wild memecoin's noise from outranking a steady climb.

Risk / cost controls:
  - at most 4 holdings, each capped by caps.max_weight_bps (25% here,
    so a strong broad uptrend can still reach full exposure);
  - exposure 15%..100% by breadth (fraction of assets scoring > 0) and
    trend strength; all trends down -> 10% in the least-bad asset;
  - rebalance band: ignore target changes under 5% of equity, so
    10bp fee + 5bp slippage + pool impact is not paid for noise;
  - buys skipped when estimated pool impact exceeds 150bp;
  - a holding down >7% from cost with a negative score is sold outright
    between rebalances (drawdown guardrail is 25%);
  - sells settle before buys: buys the cash cannot fund wait one bar.

Deterministic: no clock, no randomness, sorted iteration everywhere.
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

LOOKBACKS = ((3, 0.20), (6, 0.30), (12, 0.30), (24, 0.20))
REBALANCE_EVERY = 6
FIRST_REBALANCE = 5
TOP_N = 4
INITIAL_EXPOSURE = 0.65
BAND = 0.05           # min |target - current| weight worth trading
STOP_LOSS = 0.93      # sell if value < 93% of cost and score < 0
MAX_IMPACT_BPS = 150
SLIPPAGE_BPS = 300

history = {}          # symbol -> [close, ...] in batch order (floats)
pending_target = None  # weights to finish buying next bar, after sells settle
started = False


def _ema(values, span):
    k = 2.0 / (span + 1)
    out = values[0]
    for v in values[1:]:
        out += k * (v - out)
    return out


def score(closes):
    """Volatility-normalised multi-horizon trend score from past closes."""
    n = len(closes)
    if n < 2 or closes[-1] <= 0:
        return 0.0
    rets = [math.log(closes[i] / closes[i - 1])
            for i in range(max(1, n - 24), n) if closes[i - 1] > 0]
    if len(rets) >= 2:
        mean = sum(rets) / len(rets)
        vol = math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))
    else:
        vol = 0.01
    vol = max(vol, 0.002)
    total, wsum = 0.0, 0.0
    for look, w in LOOKBACKS:
        if n > look and closes[-1 - look] > 0:
            total += w * math.log(closes[-1] / closes[-1 - look]) / (vol * math.sqrt(look))
            wsum += w
    if wsum == 0:
        return 0.0
    total /= wsum
    if n >= 8:  # EMA trend agreement bonus/penalty, small on purpose
        total += 0.15 if _ema(closes, 6) > _ema(closes, min(18, n)) else -0.15
    return total


def target_weights(symbols, cap):
    """Desired weight per symbol (sums to <= 1, each <= cap)."""
    scores = {s: score(history.get(s, [])) for s in symbols}
    ranked = sorted(symbols, key=lambda s: (-scores[s], s))
    positive = [s for s in ranked if scores[s] > 0][:TOP_N]
    if not positive:
        return {ranked[0]: min(0.10, cap)} if ranked else {}
    breadth = sum(1 for s in symbols if scores[s] > 0) / max(1, len(symbols))
    strength = math.tanh(sum(scores[s] for s in positive) / len(positive))
    exposure = min(1.0, max(0.15, 0.10 + 0.55 * breadth + 0.35 * strength))
    raw = {s: max(scores[s], 0.05) for s in positive}
    weights = {s: exposure * raw[s] / sum(raw.values()) for s in positive}
    # cap and redistribute the excess once (enough with <= 4 names)
    excess = sum(max(0.0, w - cap) for w in weights.values())
    weights = {s: min(w, cap) for s, w in weights.items()}
    room = [s for s in positive if weights[s] < cap]
    if excess > 0 and room:
        for s in room:
            weights[s] = min(cap, weights[s] + excess / len(room))
    return weights


def _orders_toward(state, target, allow_buys=True):
    """Sell overweight / buy underweight beyond BAND; buys limited to cash."""
    equity = state.equity
    if equity <= 0:
        return [], False
    min_notional = int(state.hello["fees"]["min_notional_quote_units"])
    current = {}
    for s in state.hello["symbols"]:
        sym = s["symbol"]
        held = state.positions.get(sym)
        current[sym] = state.value(sym, held.qty) / equity if held else 0.0
    orders, deferred = [], False
    cash = state.cash
    for sym in sorted(current):  # sells first
        diff = target.get(sym, 0.0) - current[sym]
        held = state.positions.get(sym)
        if held and diff < -BAND:
            frac = min(1.0, -diff / current[sym]) if current[sym] > 0 else 1.0
            qty = held.qty if frac > 0.92 else int(held.qty * frac)
            if qty > 0 and state.value(sym, qty) >= min_notional:
                orders.append({"side": "sell", "symbol": sym, "qty": qty,
                               "max_slippage_bps": SLIPPAGE_BPS})
    if allow_buys:
        for sym in sorted(target, key=lambda s: (-target[s], s)):
            diff = target[sym] - current.get(sym, 0.0)
            if diff <= BAND or state.close(sym) is None:
                continue
            want = int(diff * equity)
            spend = min(want, cash, state.weight_room(sym))
            if spend < want * 0.6:
                deferred = True  # sells have not settled yet; finish next bar
            if spend < min_notional:
                continue
            impact = state.impact_bps(sym, spend)
            if impact is not None and impact > MAX_IMPACT_BPS:
                continue
            orders.append({"side": "buy", "symbol": sym,
                           "notional_quote_units": spend,
                           "max_slippage_bps": SLIPPAGE_BPS})
            cash -= spend
    cap_orders = state.hello["caps"]["max_orders_per_bar"]
    return orders[:cap_orders], deferred


def on_batch(state, batch):
    global pending_target, started
    symbols = [s["symbol"] for s in state.hello["symbols"]]
    for sym in symbols:
        close = state.close(sym)
        hist = history.setdefault(sym, [])
        hist.append(float(close) if close else (hist[-1] if hist else 0.0))
    if state.warming_up:
        return []
    cap = state.hello["caps"]["max_weight_bps"] / 10000.0

    if not started:
        started = True
        priced = [s for s in symbols if state.close(s) is not None]
        if priced:
            w = min(cap, INITIAL_EXPOSURE / len(priced))
            orders, _ = _orders_toward(state, {s: w for s in priced})
            return orders
        return []

    if pending_target is not None:
        target, pending_target = pending_target, None
        orders, deferred = _orders_toward(state, target)
        if deferred:
            pending_target = target
        return orders

    seq = state.seq - state.warmup_bars
    if seq >= FIRST_REBALANCE and (seq - FIRST_REBALANCE) % REBALANCE_EVERY == 0:
        target = target_weights(symbols, cap)
        orders, deferred = _orders_toward(state, target)
        if deferred:
            pending_target = target
        return orders

    # between rebalances: only the drawdown guard
    orders = []
    for sym in sorted(state.positions):
        held = state.positions[sym]
        if held.cost > 0 and state.value(sym, held.qty) < STOP_LOSS * held.cost \
                and score(history.get(sym, [])) < 0:
            orders.append({"side": "sell", "symbol": sym, "qty": held.qty,
                           "max_slippage_bps": SLIPPAGE_BPS})
    return orders[: state.hello["caps"]["max_orders_per_bar"]]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
