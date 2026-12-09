from crypto_desk.scanner import Scanner
from conftest import make_snapshot, trend
from crypto_desk.config import load_config

from crypto_desk.scanner import PLAYBOOKS

# exercise every playbook, including the ones switched off in config
P = {**load_config().scanner, "playbooks": list(PLAYBOOKS[:-1])}


def flat(n, p=100.0):
    return [p] * n


def test_stand_aside_on_wide_spread():
    s = make_snapshot({tf: trend(100, 0.0, 300, 0.001, i) for i, tf in enumerate(["1m", "5m", "15m", "1h", "4h"])},
                      bid=99.0, ask=101.0)
    out = Scanner(P).scan(s)
    assert len(out) == 1 and out[0].playbook == "stand_aside" and "spread" in out[0].reasons[0]


def test_stand_aside_on_blackout():
    s = make_snapshot({tf: trend(100, 0.0, 300, 0.001, i) for i, tf in enumerate(["1m", "5m", "15m", "1h", "4h"])})
    out = Scanner(P).scan(s, blackout="CPI at 13:30 UTC")
    assert out[0].playbook == "stand_aside"


def test_mean_reversion_long_after_dump():
    m15 = flat(250) + trend(100, -0.006, 50)
    s = make_snapshot({"1m": flat(300, m15[-1]), "5m": flat(300, m15[-1]), "15m": m15,
                       "1h": trend(100, 0.0, 300, 0.002, 3), "4h": trend(100, 0.0, 300, 0.002, 4)})
    pbs = {x.playbook: x for x in Scanner({**P, "chaos_atr_pct": 1}).scan(s)}
    assert "mean_reversion" in pbs and pbs["mean_reversion"].direction == "long"


def test_trend_follow_long():
    up = trend(100, 0.002, 300)
    base = up[:292]
    pullback = [base[-1] * 0.997 ** (i + 1) for i in range(6)]          # dip into the 15m EMA20
    m15 = base + pullback + [pullback[-1] * 1.005] * 2                  # bounce closes back above it
    s = make_snapshot({"1m": flat(300, m15[-1]), "5m": flat(300, m15[-1]), "15m": m15, "1h": up, "4h": up})
    found = [x for x in Scanner({**P, "chaos_atr_pct": 1}).scan(s) if x.playbook == "trend_follow"]
    assert found and found[0].direction == "long"


def test_no_trend_follow_without_pullback():
    up = trend(100, 0.002, 300)  # straight up, RSI ~88: chasing, not a pullback
    s = make_snapshot({"1m": flat(300, up[-1]), "5m": flat(300, up[-1]), "15m": up, "1h": up, "4h": up})
    assert not [x for x in Scanner({**P, "chaos_atr_pct": 1}).scan(s) if x.playbook == "trend_follow"]


def test_news_reaction_on_volume_spike():
    s = make_snapshot({"1m": flat(300), "5m": flat(300), "15m": flat(300), "1h": flat(300), "4h": flat(300)})
    df = s.candles["5m"]
    i = df.index[-2]  # last CLOSED candle
    df.loc[i, ["open", "close", "high", "low", "volume"]] = [100, 103, 103.2, 99.9, 1000]
    out = {x.playbook: x for x in Scanner(P).scan(s, news_hot=True)}
    assert out["news_reaction"].direction == "long" and "fresh news item" in out["news_reaction"].reasons


def test_squeeze_watch_from_funding_and_oi():
    s = make_snapshot({tf: flat(300) for tf in ["1m", "5m", "15m", "1h", "4h"]}, funding=0.001)
    out = {x.playbook: x for x in Scanner(P).scan(s, {"oi_change_1h": 0.05})}
    assert out["squeeze_watch"].direction == "short"
