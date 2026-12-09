"""Milestone 4: risk layer. Plain code. Agents produce a TradePlan (data only);
nothing an agent returns can change the profile, the limits or the sizing here.

Position size = equity x risk_per_trade / (stop distance + estimated costs).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

from .config import RiskProfile
from .simulator import Account, liquidation_price, round_qty


@dataclass
class TradePlan:
    symbol: str
    side: str                  # long | short
    stop: float
    target: float | None
    entry: float | None = None  # reference only; fills happen at live prices
    playbook: str = ""
    thesis: str = ""
    confidence: float = 0.0
    source: str = "stub"
    max_hold_h: float | None = None   # time exit; None = hold until stop/target
    trail_mult: float | None = None   # trailing stop in ATRs (None = fixed stop)
    trail_atr: float = 0.0
    limit_price: float | None = None  # maker entry; None = market
    limit_expiry_h: float = 0.0
    tp1: float | None = None          # partial take-profit price
    tp1_frac: float = 0.0             # fraction closed at tp1 (then stop -> breakeven)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class RiskDecision:
    approved: bool
    reasons: list[str]
    qty: float = 0.0
    leverage: float = 0.0
    est_entry: float = 0.0
    liq: float = 0.0
    risk_usd: float = 0.0
    reward_risk: float | None = None
    checks: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def _iso_week(now: datetime) -> str:
    y, w, _ = now.isocalendar()
    return f"{y}-W{w:02d}"


class RiskManager:
    def __init__(self, profile: RiskProfile, taker_fee: float = 0.0006, slippage_bps: float = 3.0,
                 maker_fee: float = 0.0002, min_notional: float = 0.0):
        self.profile = profile
        self.taker = taker_fee
        self.maker = maker_fee
        self.min_notional = min_notional
        self.slip = slippage_bps / 1e4

    # --- account state ---------------------------------------------------------
    def update_state(self, acct: Account, equity: float, now: datetime) -> list[str]:
        """Roll day/week anchors, track peak, trip the kill switch. Returns new event names."""
        events = []
        day, week = now.astimezone(timezone.utc).strftime("%Y-%m-%d"), _iso_week(now)
        if acct.day_key != day:
            acct.day_key, acct.day_start_equity = day, equity
        if acct.week_key != week:
            acct.week_key, acct.week_start_equity = week, equity
        acct.peak_equity = max(acct.peak_equity, equity)
        if not acct.halted and equity <= acct.peak_equity * (1 - self.profile.kill_switch_drawdown):
            acct.halted = True
            acct.halt_reason = (f"kill switch: equity {equity:.2f} is {1 - equity / acct.peak_equity:.1%} "
                                f"below peak {acct.peak_equity:.2f}")
            events.append("kill_switch")
        return events

    def blackout(self, now: datetime, events: list[tuple[str, datetime]]) -> str | None:
        win = timedelta(minutes=self.profile.news_blackout_minutes)
        for name, t in events:
            if abs(now - t) <= win:
                return f"{name} at {t:%H:%M} UTC"
        return None

    # --- pre-trade evaluation -------------------------------------------------
    def evaluate(self, plan: TradePlan, acct: Account, equity: float, bid: float, ask: float,
                 contract_size: float, mmr: float, exchange_max_lev: float, now: datetime,
                 events: list[tuple[str, datetime]] = (), risk_scale: float = 1.0) -> RiskDecision:
        p = self.profile
        fail: list[str] = []
        chk: dict = {}

        def rule(name: str, ok: bool, msg: str):
            chk[name] = ok
            if not ok:
                fail.append(msg)

        rule("not_halted", not acct.halted, acct.halt_reason or "account halted")
        day_dd = 1 - equity / acct.day_start_equity if acct.day_start_equity else 0
        week_dd = 1 - equity / acct.week_start_equity if acct.week_start_equity else 0
        rule("daily_loss", day_dd < p.daily_loss_stop, f"daily loss {day_dd:.1%} hit the {p.daily_loss_stop:.0%} stop")
        rule("weekly_loss", week_dd < p.weekly_loss_pause, f"weekly loss {week_dd:.1%} hit the {p.weekly_loss_pause:.0%} pause")
        bo = self.blackout(now, list(events))
        rule("news_blackout", bo is None, f"news blackout: {bo}")
        n_open = len(acct.positions) + len(acct.orders)
        rule("max_positions", n_open < p.max_positions, f"already {n_open} positions/orders open")
        rule("one_per_symbol", all(x.symbol != plan.symbol for x in [*acct.positions, *acct.orders]),
             f"already in {plan.symbol}")
        rule("side_valid", plan.side in ("long", "short"), f"bad side {plan.side!r}")

        if plan.limit_price:
            est, entry_fee = plan.limit_price, self.maker
        else:
            est, entry_fee = (ask * (1 + self.slip) if plan.side == "long" else bid * (1 - self.slip)), self.taker
        sign = 1 if plan.side == "long" else -1
        stop_ok = plan.stop is not None and plan.stop > 0 and (est - plan.stop) * sign > 0
        rule("stop_required", stop_ok, "stop missing or on the wrong side of entry")
        if not stop_ok or plan.side not in ("long", "short"):
            return RiskDecision(False, fail, est_entry=est, checks=chk)

        dist = abs(est - plan.stop)
        rr = None
        if plan.target is not None:
            tgt_ok = (plan.target - est) * sign > 0
            rule("target_side", tgt_ok, "target on the wrong side of entry")
            rr = abs(plan.target - est) / dist if tgt_ok else 0.0
            rule("reward_risk", rr >= p.min_reward_risk, f"reward:risk {rr:.2f} < {p.min_reward_risk}")

        # Size: equity x risk / per-unit loss at the stop (price distance + both fees + stop slippage).
        per_unit_loss = dist + est * entry_fee + plan.stop * (self.taker + self.slip)
        scale = min(max(risk_scale, 0.0), 1.0)          # can only shrink risk, never grow it
        chk["risk_scale"] = scale
        risk_usd = equity * p.risk_per_trade * scale
        qty = round_qty(risk_usd / per_unit_loss, contract_size)

        # Leverage: profile leverage, capped; step down if liquidation sits too close to the stop.
        lev = min(p.leverage, p.max_leverage, exchange_max_lev)
        liq = liquidation_price(plan.side, est, lev, mmr)
        while lev > 1 and dist > p.min_stop_to_liq_fraction * abs(est - liq):
            lev -= 1
            liq = liquidation_price(plan.side, est, lev, mmr)
        rule("stop_before_liq", dist <= p.min_stop_to_liq_fraction * abs(est - liq),
             f"stop is {dist / abs(est - liq):.0%} of the way to liquidation (max {p.min_stop_to_liq_fraction:.0%})")

        # Margin must fit in free balance; shrink if needed (never grow).
        free = acct.free()
        max_qty = round_qty(free / (est / lev + est * entry_fee) * 0.98, contract_size)
        if qty > max_qty:
            qty = max_qty
            chk["shrunk_to_fit_margin"] = True
        rule("min_size", qty >= contract_size,
             f"size below one contract ({contract_size}) for this stop distance and balance")
        rule("min_notional", qty * est >= self.min_notional,
             f"order value {qty * est:.2f} below venue minimum {self.min_notional}")

        return RiskDecision(not fail, fail, qty=qty, leverage=lev, est_entry=est, liq=liq,
                            risk_usd=round(qty * per_unit_loss, 4), reward_risk=rr, checks=chk)
