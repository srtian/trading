"""宏观利率面板：只展示、不改规则指纹、不阻断信号、无前视、负利率不误判。"""
import numpy as np
import pandas as pd
import pytest

from etflab.config import config_hash
from etflab.data.quality import run_gates
from etflab.macro import STATE_DOWN, STATE_UP, indicator, macro_snapshot, regime
from etflab.pipeline import build_signal, write_outputs
from etflab.site import build_site


def _frame(values, start="2016-01-01"):
    idx = pd.bdate_range(start, periods=len(values))
    return pd.DataFrame({"close": values, "dividends": 0.0, "splits": 0.0, "adj_close": np.nan}, index=idx)


def _macro_raw(end, rising=True, n=2600):
    idx = pd.bdate_range(end=end, periods=n)
    t = np.linspace(0, 1, n)
    sign = 1 if rising else -1
    real = -1.0 + 3.5 * t if rising else 2.5 - 3.5 * t          # 实际利率穿越 0：负值必须允许
    return {
        "macro:fed_upper": pd.DataFrame({"close": np.round(4 * (t if rising else 1 - t) * 4) / 4 + 0.25},
                                        index=idx).assign(dividends=0.0, splits=0.0, adj_close=np.nan),
        "macro:ust10y": pd.DataFrame({"close": 3 + sign * 2 * t}, index=idx).assign(dividends=0.0, splits=0.0, adj_close=np.nan),
        "macro:real10y": pd.DataFrame({"close": real}, index=idx).assign(dividends=0.0, splits=0.0, adj_close=np.nan),
        "macro:dxy": pd.DataFrame({"close": 95 + sign * 10 * t}, index=idx).assign(dividends=0.0, splits=0.0, adj_close=np.nan),
    }


def test_macro_does_not_change_rule_fingerprint(cfg):
    without = {k: v for k, v in cfg.items() if k != "macro"}
    assert "macro" in cfg
    assert config_hash(without) == config_hash(cfg)


def test_indicator_states_and_negative_rates():
    up = indicator({"id": "real10y", "kind": "rate", "role": "tightening"}, _frame(np.linspace(-1, 2.5, 600)), "2030-01-01")
    down = indicator({"id": "x", "kind": "rate", "role": "tightening"}, _frame(np.linspace(2.5, -1, 600)), "2030-01-01")
    assert up["state"] == STATE_UP and down["state"] == STATE_DOWN
    assert up["chg_3m"] > 0 and up["pct_rank_10y"] > 0.95
    assert indicator({"id": "x"}, None, "2030-01-01")["status"] == "missing"


def test_regime_labels():
    mk = lambda st: [{"id": f"m{i}", "status": "ok", "role": "tightening", "state": st, "last": 1.0} for i in range(4)]  # noqa: E731
    assert regime(mk(STATE_UP))["label"] == "收紧"
    assert regime(mk(STATE_DOWN))["label"] == "放松"
    mixed = mk(STATE_UP)[:2] + mk(STATE_DOWN)[:2]
    assert regime(mixed)["label"] == "中性"
    assert regime([])["label"] == "数据不足"


def test_macro_no_lookahead(cfg):
    raw = _macro_raw("2026-12-09")
    asof = pd.Timestamp("2026-06-30")
    cut = {k: v[v.index <= asof] for k, v in raw.items()}
    a, b = macro_snapshot(cfg, raw, asof), macro_snapshot(cfg, cut, asof)
    assert a == b
    assert all(x["last_date"] <= "2026-06-30" for x in a["items"])


def test_macro_failure_never_blocks(raw, cfg):
    asof = raw["asset:eq_us"].index[-1]
    sig, health = build_signal(cfg, raw, asof, bootstrap=0)       # 夹具里没有任何宏观数据
    assert sig["status"] in ("pass", "warn") and "assets" in sig
    macro_checks = [c for c in health["checks"] if c["key"].startswith("macro:")]
    assert macro_checks and not any(c["required"] for c in macro_checks)
    assert sig["macro"]["regime"]["label"] == "数据不足"


def test_negative_real_yield_passes_gate(raw, cfg):
    asof = raw["asset:eq_us"].index[-1]
    full = {**raw, **_macro_raw(asof)}
    h = run_gates(cfg, full, asof)
    real = next(c for c in h["checks"] if c["key"] == "macro:real10y")
    assert real["status"] == "pass", real


def test_site_shows_macro(raw, cfg, tmp_path):
    asof = raw["asset:eq_us"].index[-1]
    sig, health = build_signal(cfg, {**raw, **_macro_raw(asof)}, asof, bootstrap=0)
    assert sig["macro"]["regime"]["label"] == "收紧"
    write_outputs(sig, health, tmp_path / "signals")
    html = (build_site(cfg, tmp_path / "signals", tmp_path / "none", tmp_path / "_site") / "index.html").read_text(encoding="utf-8")
    assert "宏观利率环境" in html and "10 年期实际利率" in html and "不参与仓位" in html
