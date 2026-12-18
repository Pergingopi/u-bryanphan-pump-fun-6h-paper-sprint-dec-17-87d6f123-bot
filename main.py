"""Selective demand-momentum paper bot for the pump.fun 6h replay.

Protocol notes (agent-fun/replay/v2): the harness sends one hello line, then
one batch per slot; this bot answers every batch with its orders for that
slot.  Capital is 10 SOL of paper money.  Guardrails that shape the design:
a round trip of at least 0.01 SOL on at least 20 distinct mints, maximum
drawdown at most 50%, and net PnL above zero after fees to take a prize.

Idea: most new pump.fun coins die within minutes.  Instead of sniping
creates, wait until many independent buyers have already pushed a coin's
real reserves deep, the price has multiplied moderately (proof of demand,
not yet a blow-off), and the recent tape is still buy-heavy.  Buy one small
fixed stake, then leave mechanically: take-profit, trailing stop, hard
stop, time stop, or a flow/liquidity reversal.  One round trip per mint.
Candidates are ranked by a demand score (buyer breadth, curve depth, flow)
so the five position slots go to the strongest tapes first, and the entry
filters relax in steps when the round-trip pace falls behind schedule.

Deterministic: no clock, no environment, no randomness; every decision is
a pure function of the hello, the batches and the orders already sent.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL


class Params:
    """Every tunable in one place; relaxation steps derive from these."""

    # entry filters
    min_trades = 22               # trades seen before a coin is considered
    min_unique_buyers = 13        # distinct buyers: breadth, not one whale
    min_real_reserves = 11 * SOL  # real SOL in curve (also lifts size cap)
    min_price_multiple = 1.25     # vs create price: demand confirmed
    max_price_multiple = 2.40     # above this we chase a blow-off top
    flow_window_slots = 300       # recent-tape window for buy/sell flow
    min_buy_share = 0.65          # buy volume share inside the flow window
    max_age_slots = 9000          # only young coins (about an hour)
    creator_sell_limit = 0.35     # creator dumped past this share: skip

    # sizing / pacing
    stake_lamports = SOL // 20          # 0.05 SOL per trade
    min_stake_lamports = 15_000_000     # 0.015 SOL, over the 0.01 floor
    target_round_trips = 30             # guardrail is 20; aim above it
    window_slots = 54_000               # six hours at roughly 0.4 s/slot
    stop_buying_fraction = 0.92         # no fresh buys near the end

    # exits
    take_profit = 1.45            # sell at +45% over the entry mark
    trailing_arm = 1.25           # trailing stop arms at +25%
    trailing_drop = 0.88          # ...and fires 12% below the peak mark
    stop_loss = 0.88              # hard stop at -12%
    max_hold_slots = 4_500        # about thirty minutes
    liquidity_drain = 0.62        # real reserves at 62% of entry: leave
    reversal_buy_share = 0.30     # recent flow flipped sell-heavy: leave

    slippage_bps = 800


P = Params()


class MintTape:
    """Per-mint tape statistics folded from the batch events."""

    __slots__ = (
        "created_slot", "creator", "create_price", "trades", "buyers",
        "creator_sold", "buy_volume", "flow",
    )

    def __init__(self, slot, creator, create_price):
        self.created_slot = slot
        self.creator = creator
        self.create_price = create_price
        self.trades = 0
        self.buyers = set()
        self.creator_sold = 0
        self.buy_volume = 0
        self.flow = deque()  # (slot, signed lamports): buys +, sells -

    def add_trade(self, slot, user, is_buy, lamports):
        self.trades += 1
        if is_buy:
            self.buyers.add(user)
            self.buy_volume += lamports
            self.flow.append((slot, lamports))
        else:
            if user == self.creator:
                self.creator_sold += lamports
            self.flow.append((slot, -lamports))

    def buy_share(self, now):
        """Buy share of volume inside the recent flow window (0..1)."""
        cutoff = now - P.flow_window_slots
        while self.flow and self.flow[0][0] < cutoff:
            self.flow.popleft()
        buy = sum(v for _, v in self.flow if v > 0)
        sell = -sum(v for _, v in self.flow if v < 0)
        total = buy + sell
        if total <= 0:
            return 0.0
        return buy / total


class OpenTrade:
    """One open round trip: entry mark, peak mark, entry liquidity, age."""

    __slots__ = ("mint", "entry_slot", "entry_price", "peak_price",
                 "entry_real", "tokens", "sell_sent")

    def __init__(self, mint, slot, price, real_reserves):
        self.mint = mint
        self.entry_slot = slot
        self.entry_price = price
        self.peak_price = price
        self.entry_real = real_reserves
        self.tokens = 0
        self.sell_sent = False


class DemandBot:
    def __init__(self):
        self.tapes = {}
        self.open_trades = {}
        self.traded = set()        # mints already round-tripped or in flight
        self.first_slot = None
        self.round_trips = 0

    # -- tape folding ------------------------------------------------------
    def fold_events(self, batch):
        for e in batch["events"]:
            mint = e["mint"]
            kind = e["event"]
            if kind == "CreateEvent":
                vq = int(e["virtual_quote_reserves"])
                vt = int(e["virtual_token_reserves"])
                price = vq / vt if vt > 0 else 0.0
                self.tapes[mint] = MintTape(e["slot"], e.get("creator"), price)
            elif kind == "TradeEvent":
                tape = self.tapes.get(mint)
                if tape is None:
                    tape = MintTape(e["slot"], e.get("creator"), 0.0)
                    self.tapes[mint] = tape
                amount = int(e.get("quote_amount") or e.get("sol_amount") or 0)
                tape.add_trade(e["slot"], e["user"], bool(e["is_buy"]), amount)

    def prune_tapes(self, slot):
        """Drop tapes too old to enter and not held: bounds memory."""
        stale = [
            mint for mint, tape in self.tapes.items()
            if slot - tape.created_slot > P.max_age_slots
            and mint not in self.open_trades
        ]
        for mint in stale:
            del self.tapes[mint]

    @staticmethod
    def price_of(curve):
        if curve is None or curve.virtual_token_reserves <= 0:
            return 0.0
        return curve.virtual_quote_reserves / curve.virtual_token_reserves

    # -- pacing ------------------------------------------------------------
    def relaxation(self, slot):
        """0 = strict filters; higher steps loosen them when behind pace."""
        if self.first_slot is None:
            return 0
        elapsed = slot - self.first_slot
        expected = P.target_round_trips * elapsed / P.window_slots
        done = self.round_trips + len(self.open_trades)
        if done >= expected:
            return 0
        if done >= expected - 4:
            return 1
        if done >= expected - 9:
            return 2
        return 3

    # -- entry -------------------------------------------------------------
    def demand_score(self, state, mint, slot, relax):
        """Score a candidate tape, or None when it fails a hard filter."""
        tape = self.tapes.get(mint)
        curve = state.curves.get(mint)
        if tape is None or curve is None or curve.complete:
            return None
        if mint in self.traded or mint in self.open_trades:
            return None
        if slot - tape.created_slot > P.max_age_slots:
            return None
        if tape.trades < P.min_trades - 5 * relax:
            return None
        if len(tape.buyers) < P.min_unique_buyers - 3 * relax:
            return None
        if curve.real_quote_reserves < P.min_real_reserves - relax * 2 * SOL:
            return None
        price = self.price_of(curve)
        if price <= 0 or tape.create_price <= 0:
            return None
        multiple = price / tape.create_price
        if multiple < P.min_price_multiple - 0.08 * relax:
            return None
        if multiple > P.max_price_multiple + 0.35 * relax:
            return None
        if tape.buy_volume > 0 and tape.creator_sold > P.creator_sell_limit * tape.buy_volume:
            return None
        share = tape.buy_share(slot)
        if share < P.min_buy_share - 0.07 * relax:
            return None
        # Breadth dominates, then depth, then flow, then a mild multiple.
        return (
            len(tape.buyers) * 3.0
            + curve.real_quote_reserves / SOL
            + share * 10.0
            + min(multiple, 2.0) * 2.0
        )

    # -- exits -------------------------------------------------------------
    def exit_due(self, state, trade, slot):
        curve = state.curves.get(trade.mint)
        if curve is None or curve.complete:
            return True
        price = self.price_of(curve)
        if price <= 0 or trade.entry_price <= 0:
            return False
        trade.peak_price = max(trade.peak_price, price)
        ratio = price / trade.entry_price
        if ratio >= P.take_profit:
            return True
        if ratio <= P.stop_loss:
            return True
        if trade.peak_price >= P.trailing_arm * trade.entry_price:
            if price <= P.trailing_drop * trade.peak_price:
                return True
        if slot - trade.entry_slot >= P.max_hold_slots:
            return True
        if trade.entry_real > 0 and curve.real_quote_reserves <= P.liquidity_drain * trade.entry_real:
            return True
        tape = self.tapes.get(trade.mint)
        if tape is not None and slot - trade.entry_slot > 150:
            if tape.buy_share(slot) <= P.reversal_buy_share and ratio < 1.10:
                return True
        return False

    # -- main callback -----------------------------------------------------
    def on_batch(self, state, batch):
        slot = batch["slot"]
        if self.first_slot is None:
            self.first_slot = slot
        self.fold_events(batch)
        if batch["seq"] % 500 == 499:
            self.prune_tapes(slot)

        # Reconcile open trades with the account: a filled buy shows
        # tokens, a filled sell (or a harness close) removes the mint.
        for mint in list(self.open_trades):
            holding = state.positions.get(mint)
            trade = self.open_trades[mint]
            if holding is not None:
                trade.tokens = holding.token_amount
            elif trade.sell_sent or trade.tokens > 0:
                del self.open_trades[mint]
                self.round_trips += 1

        caps = state.hello["caps"]
        orders = []

        # Exits first: freeing a slot matters more than a fresh entry.
        for mint in list(self.open_trades):
            trade = self.open_trades[mint]
            if trade.sell_sent or trade.tokens <= 0:
                continue
            if len(orders) >= caps["max_orders_per_batch"]:
                break
            if self.exit_due(state, trade, slot):
                orders.append({
                    "side": "sell",
                    "mint": mint,
                    "token_amount": trade.tokens,
                    "max_slippage_bps": P.slippage_bps,
                })
                trade.sell_sent = True

        # Entries, strongest demand score first.
        elapsed = slot - self.first_slot
        if elapsed < P.stop_buying_fraction * P.window_slots:
            relax = self.relaxation(slot)
            free = state.free_cash_lamports()
            tx = state.tx_fee_lamports()
            slots_open = caps["max_open_positions"] - state.committed_position_count()
            scored = []
            for mint in self.tapes:
                score = self.demand_score(state, mint, slot, relax)
                if score is not None:
                    scored.append((-score, mint))
            scored.sort()
            for _, mint in scored:
                if len(orders) >= caps["max_orders_per_batch"] or slots_open <= 0:
                    break
                cap = state.max_buy_lamports(mint)
                amount = min(P.stake_lamports, cap)
                if amount < P.min_stake_lamports or free < amount + tx:
                    continue
                curve = state.curves[mint]
                orders.append({
                    "side": "buy",
                    "mint": mint,
                    "quote_lamports": amount,
                    "max_slippage_bps": P.slippage_bps,
                })
                self.traded.add(mint)
                self.open_trades[mint] = OpenTrade(
                    mint, slot, self.price_of(curve), curve.real_quote_reserves)
                free -= amount + tx
                slots_open -= 1
        return orders


_BOT = DemandBot()


def on_batch(state, batch):
    return _BOT.on_batch(state, batch)


if __name__ == "__main__":
    makefun_bot.run(on_batch)
