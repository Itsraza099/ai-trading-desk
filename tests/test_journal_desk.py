import json

from crypto_desk.desk import TradingDesk
from crypto_desk.journal import Journal
from crypto_desk.risk import TradePlan
from crypto_desk.simulator import Account, PaperExchange
from conftest import SPEC, make_snapshot, trend


class FakeFeed:
    def __init__(self, snaps):
        self.snaps = snaps

    def snapshot(self, sym):
        return self.snaps[sym]

    def oi_change(self, sym, minutes=60):
        return None


def test_journal_roundtrip(tmp_path):
    j = Journal(tmp_path / "j.db")
    a, s = Account("standard", 200, peak_equity=200), PaperExchange(slippage_bps=0)
    p = s.open(a, "X", "long", 0.01, 2, 95, 110, 100, 100, 0.004, 0)
    did = j.log_decision("standard", {"symbol": "X", "playbook": "trend_follow", "direction": "long"}, "opened",
                         analyst={"plan": TradePlan("X", "long", 95, 110).to_dict()})
    tid = j.open_trade(p, "trend_follow", did)
    j.save_account(a, "standard")
    b = j.load_account("standard", 200)
    assert b.balance == a.balance and len(b.positions) == 1 and b.positions[0].trade_id == tid
    f = s.on_candle(a, "X", 100, 111, 100, 110, 60_000)[0]
    j.close_trade(f)
    t = j.trades(status="closed")[0]
    assert t["exit_reason"] == "target" and t["net_pnl"] == f.net_pnl
    assert j.decisions()[0]["trade_id"] == tid


def _desk(cfg, snap):
    cfg.raw["symbols"] = [snap.symbol]
    return TradingDesk(cfg, feed=FakeFeed({snap.symbol: snap}), journal=Journal(cfg.path("db")))


def test_desk_cycle_opens_on_all_accounts_and_journals(cfg):
    m15 = [100.0] * 250 + trend(100, -0.006, 50)
    last = m15[-1]
    snap = make_snapshot({"1m": [last] * 300, "5m": [last] * 300, "15m": m15,
                          "1h": trend(100, 0.0, 300, 0.002, 3), "4h": trend(100, 0.0, 300, 0.002, 4)}, spec=SPEC)
    cfg.raw["scanner"]["chaos_atr_pct"] = 1
    cfg.raw["scanner"]["playbooks"] = ["mean_reversion", "trend_htf"]
    cfg.raw["planner"] = {"exit": "fixed", "entry": "market"}
    d = _desk(cfg, snap)
    s = d.cycle()
    assert any("mean_reversion" in x for x in s["setups"]), s
    assert len(s["opened"]) == 3, s   # standard, aggressive and the no-AI baseline
    trades = d.journal.trades(status="open")
    assert {t["account"] for t in trades} == {"standard", "aggressive", "baseline"}
    assert any(x["account"] == "baseline" and json.loads(x["analyst"])["source"] == "rules"
               for x in d.journal.decisions() if x["outcome"] == "opened")
    dec = [x for x in d.journal.decisions() if x["outcome"] == "opened"]
    assert dec and json.loads(dec[0]["risk"])["approved"] and json.loads(dec[0]["analyst"])["plan"]["stop"]
    # aggressive risks more
    std = next(t for t in trades if t["account"] == "standard")
    agg = next(t for t in trades if t["account"] == "aggressive")
    assert agg["qty"] > std["qty"]
    # cooldown: same setup isn't re-processed next minute
    assert d.cycle()["opened"] == []


def test_desk_kill_switch_flattens(cfg):
    snap = make_snapshot({tf: [100.0] * 300 for tf in ["1m", "5m", "15m", "1h", "4h"]})
    d = _desk(cfg, snap)
    acct = d.accounts["standard"]
    d.sim.open(acct, snap.symbol, "long", 0.5, 2, 50, None, 100, 100, 0.004, 0)
    acct.peak_equity = 400
    d.cycle()
    assert acct.halted and not acct.positions
    kinds = [r["kind"] for r in d.journal.db.execute("SELECT kind FROM events")]
    assert "kill_switch" in kinds
