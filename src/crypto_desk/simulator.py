"""Milestone 3: paper futures simulator. Isolated margin, USDT-margined perps.

Fills: market orders at the live best bid/ask plus slippage, taker fee.
Stops: taker fee + slippage (gaps fill at the candle open). Targets: maker fee.
Funding every 8h (00/08/16 UTC): longs pay shorts when the rate is positive.
Liquidation: isolated margin is lost in full.

There is no exchange client in here. Nothing in this file can reach a real account.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

_ids = itertools.count(1)


@dataclass
class Position:
    account: str
    symbol: str
    side: str                 # long | short
    qty: float                # base units (e.g. BTC)
    entry: float
    leverage: float
    margin: float
    stop: float
    target: float | None
    liq: float
    opened_ts: int
    entry_fee: float
    funding: float = 0.0      # positive = paid by us
    id: int = field(default_factory=lambda: next(_ids))
    trade_id: int | None = None   # journal row id
    expires_ts: int | None = None  # time exit
    trail_mult: float | None = None  # trailing stop: best price -/+ trail_mult x trail_atr (stop only ever tightens)
    trail_atr: float = 0.0
    best: float | None = None
    initial_stop: float | None = None
    playbook: str = ""
    tp1: float | None = None
    tp1_frac: float = 0.0
    partial_pnl: float = 0.0       # realised at tp1, net of its maker fee

    @property
    def sign(self) -> int:
        return 1 if self.side == "long" else -1

    def notional(self, price: float) -> float:
        return self.qty * price

    def upnl(self, price: float) -> float:
        return max((price - self.entry) * self.qty * self.sign, -self.margin)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Order:
    """Resting limit entry. Fills only if price trades THROUGH the limit (queue-position proxy)."""
    account: str
    symbol: str
    side: str
    qty: float
    leverage: float
    price: float
    stop: float
    target: float | None
    mmr: float
    placed_ts: int
    expires_ts: int
    max_hold_h: float | None = None
    trail_mult: float | None = None
    trail_atr: float = 0.0
    playbook: str = ""
    tp1: float | None = None
    tp1_frac: float = 0.0
    meta: dict = field(default_factory=dict)
    id: int = field(default_factory=lambda: next(_ids))


@dataclass
class Fill:
    position: Position
    exit_price: float
    reason: str               # stop | target | liquidation | flatten | manual
    ts: int
    exit_fee: float
    gross_pnl: float

    @property
    def net_pnl(self) -> float:
        p = self.position
        return self.gross_pnl - p.entry_fee - self.exit_fee - p.funding + p.partial_pnl


@dataclass
class Account:
    name: str
    balance: float                                # wallet: realised cash incl. locked margin
    positions: list[Position] = field(default_factory=list)
    orders: list[Order] = field(default_factory=list)
    # risk bookkeeping (maintained by the risk layer)
    peak_equity: float = 0.0
    day_key: str = ""
    day_start_equity: float = 0.0
    week_key: str = ""
    week_start_equity: float = 0.0
    halted: bool = False
    halt_reason: str = ""

    def locked_margin(self) -> float:
        return sum(p.margin for p in self.positions)

    def free(self) -> float:
        return self.balance - self.locked_margin()

    def equity(self, prices: dict[str, float]) -> float:
        return self.balance + sum(p.upnl(prices.get(p.symbol, p.entry)) for p in self.positions)


def liquidation_price(side: str, entry: float, leverage: float, mmr: float) -> float:
    """Isolated-margin liquidation price (fees ignored)."""
    if side == "long":
        return entry * (1 - 1 / leverage + mmr)
    return entry * (1 + 1 / leverage - mmr)


def round_qty(qty: float, contract_size: float) -> float:
    n = math.floor(qty / contract_size + 1e-9)
    return round(n * contract_size, 10)


class PaperExchange:
    def __init__(self, maker_fee=0.0002, taker_fee=0.0006, slippage_bps=3.0, funding_hours=(0, 8, 16)):
        self.maker, self.taker = maker_fee, taker_fee
        self.slip = slippage_bps / 1e4
        self.funding_hours = set(funding_hours)
        self.last_funding_key: dict[str, str] = {}
        self.filled: list[tuple[Order, Position]] = []    # limit orders filled (caller drains)
        self.cancelled: list[tuple[Order, str]] = []

    # --- entries -------------------------------------------------------------
    def open(self, acct: Account, symbol: str, side: str, qty: float, leverage: float, stop: float,
             target: float | None, bid: float, ask: float, mmr: float, ts: int,
             max_hold_h: float | None = None, trail_mult: float | None = None, trail_atr: float = 0.0,
             playbook: str = "", fill_price: float | None = None, tp1: float | None = None,
             tp1_frac: float = 0.0) -> Position:
        """Market entry at bid/ask + slippage (taker), or at `fill_price` as a maker (limit fill)."""
        if qty <= 0:
            raise ValueError("qty must be positive")
        if stop is None:
            raise ValueError("stop required")
        if fill_price is not None:
            price, fee_rate = fill_price, self.maker
        else:
            price = ask * (1 + self.slip) if side == "long" else bid * (1 - self.slip)
            fee_rate = self.taker
        notional = qty * price
        fee = notional * fee_rate
        margin = notional / leverage
        if margin + fee > acct.free():
            raise ValueError(f"insufficient free balance: need {margin + fee:.2f}, have {acct.free():.2f}")
        acct.balance -= fee
        pos = Position(account=acct.name, symbol=symbol, side=side, qty=qty, entry=price, leverage=leverage,
                       margin=margin, stop=stop, target=target, liq=liquidation_price(side, price, leverage, mmr),
                       opened_ts=ts, entry_fee=fee,
                       expires_ts=ts + int(max_hold_h * 3_600_000) if max_hold_h else None,
                       trail_mult=trail_mult, trail_atr=trail_atr, best=price, initial_stop=stop, playbook=playbook,
                       tp1=tp1, tp1_frac=tp1_frac)
        acct.positions.append(pos)
        return pos

    def place_limit(self, acct: Account, symbol: str, side: str, qty: float, leverage: float, price: float,
                    stop: float, target: float | None, mmr: float, ts: int, expiry_h: float, **kw) -> Order:
        if qty <= 0 or stop is None:
            raise ValueError("bad limit order")
        o = Order(acct.name, symbol, side, qty, leverage, price, stop, target, mmr, ts,
                  ts + int(expiry_h * 3_600_000), **kw)
        acct.orders.append(o)
        return o

    def cancel_orders(self, acct: Account, symbol: str | None = None, reason: str = "cancelled"):
        for o in [o for o in acct.orders if symbol is None or o.symbol == symbol]:
            acct.orders.remove(o)
            self.cancelled.append((o, reason))

    def _process_orders(self, acct: Account, symbol: str, o: float, h: float, l: float, ts: int):
        for od in [x for x in acct.orders if x.symbol == symbol and ts >= x.placed_ts]:
            if ts >= od.expires_ts:
                acct.orders.remove(od)
                self.cancelled.append((od, "expired"))
                continue
            through = l < od.price if od.side == "long" else h > od.price
            if not through:
                continue
            acct.orders.remove(od)
            px = min(od.price, o) if od.side == "long" else max(od.price, o)
            try:
                pos = self.open(acct, symbol, od.side, od.qty, od.leverage, od.stop, od.target, px, px, od.mmr, ts,
                                od.max_hold_h, od.trail_mult, od.trail_atr, od.playbook, fill_price=px,
                                tp1=od.tp1, tp1_frac=od.tp1_frac)
                self.filled.append((od, pos))
            except ValueError as e:
                self.cancelled.append((od, f"fill failed: {e}"))

    # --- exits ---------------------------------------------------------------
    def _close(self, acct: Account, pos: Position, price: float, reason: str, ts: int, fee_rate: float) -> Fill:
        if reason == "liquidation":
            gross, fee = -pos.margin, 0.0
        else:
            gross = (price - pos.entry) * pos.qty * pos.sign
            fee = pos.qty * price * fee_rate
        acct.balance += gross - fee
        acct.positions.remove(pos)
        return Fill(pos, price, reason, ts, fee, gross)

    def flatten(self, acct: Account, symbol: str | None, bid: float, ask: float, ts: int,
                reason: str = "flatten") -> list[Fill]:
        fills = []
        for p in [p for p in acct.positions if symbol is None or p.symbol == symbol]:
            px = bid * (1 - self.slip) if p.side == "long" else ask * (1 + self.slip)
            fills.append(self._close(acct, p, px, reason, ts, self.taker))
        return fills

    def on_candle(self, acct: Account, symbol: str, o: float, h: float, l: float, c: float, ts: int,
                  bar_ms: int = 60_000) -> list[Fill]:
        """Process one closed candle: limit entries, then stops/targets/liquidation, then trailing stops.

        Worst-case ordering inside a candle: stop before target; a limit filled in this candle can be
        stopped in the same candle; trailing stops move only AFTER the candle's stop check.
        """
        fills = []
        if acct.orders:
            self._process_orders(acct, symbol, o, h, l, ts)
        for p in [p for p in acct.positions if p.symbol == symbol and ts >= p.opened_ts]:
            if p.side == "long":
                stop_hit, liq_hit = l <= p.stop, l <= p.liq
                tgt_hit = p.target is not None and h >= p.target
                if liq_hit and p.liq >= p.stop:
                    fills.append(self._close(acct, p, p.liq, "liquidation", ts, 0))
                elif stop_hit:
                    px = min(p.stop, o) * (1 - self.slip)
                    fills.append(self._close(acct, p, px, "stop", ts, self.taker))
                elif tgt_hit:
                    fills.append(self._close(acct, p, max(p.target, o), "target", ts,
                                             self.maker))
            else:
                stop_hit, liq_hit = h >= p.stop, h >= p.liq
                tgt_hit = p.target is not None and l <= p.target
                if liq_hit and p.liq <= p.stop:
                    fills.append(self._close(acct, p, p.liq, "liquidation", ts, 0))
                elif stop_hit:
                    px = max(p.stop, o) * (1 + self.slip)
                    fills.append(self._close(acct, p, px, "stop", ts, self.taker))
                elif tgt_hit:
                    fills.append(self._close(acct, p, min(p.target, o), "target", ts,
                                             self.maker))
            if p in acct.positions and p.tp1 is not None and p.tp1_frac > 0:
                hit = h >= p.tp1 if p.side == "long" else l <= p.tp1
                if hit:                       # partial take-profit as a maker limit, then stop to breakeven
                    px = max(p.tp1, o) if p.side == "long" else min(p.tp1, o)
                    q = round_qty(p.qty * p.tp1_frac, 1e-8)
                    pnl = (px - p.entry) * q * p.sign
                    fee = q * px * self.maker
                    acct.balance += pnl - fee
                    p.partial_pnl += pnl - fee
                    p.margin *= (p.qty - q) / p.qty
                    p.qty -= q
                    p.tp1 = None
                    p.stop = max(p.stop, p.entry) if p.side == "long" else min(p.stop, p.entry)
            if p in acct.positions and p.expires_ts is not None and ts + bar_ms >= p.expires_ts:
                px = c * (1 - self.slip) if p.side == "long" else c * (1 + self.slip)
                fills.append(self._close(acct, p, px, "time_exit", ts, self.taker))
            if p in acct.positions and p.trail_mult:
                if p.side == "long":
                    p.best = max(p.best or p.entry, h)
                    p.stop = max(p.stop, p.best - p.trail_mult * p.trail_atr)
                else:
                    p.best = min(p.best or p.entry, l)
                    p.stop = min(p.stop, p.best + p.trail_mult * p.trail_atr)
        return fills

    # --- funding -------------------------------------------------------------
    def apply_funding(self, acct: Account, symbol: str, rate: float | None, mark: float, now: datetime) -> float:
        """Charge funding once per funding hour. Returns the amount paid (+) or received (-)."""
        if rate is None or now.hour not in self.funding_hours:
            return 0.0
        key = f"{acct.name}:{symbol}:{now.astimezone(timezone.utc):%Y-%m-%dT%H}"
        if self.last_funding_key.get(f"{acct.name}:{symbol}") == key:
            return 0.0
        self.last_funding_key[f"{acct.name}:{symbol}"] = key
        total = 0.0
        funding_ms = int(now.replace(minute=0, second=0, microsecond=0).timestamp() * 1000)
        for p in acct.positions:
            if p.symbol != symbol or p.opened_ts > funding_ms:
                continue
            pay = p.qty * mark * rate * p.sign
            p.funding += pay
            acct.balance -= pay
            total += pay
        return total
