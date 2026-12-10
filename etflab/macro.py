"""宏观利率背景：联邦基金利率、10 年期名义/实际利率、美元指数。

只用于展示，不参与仓位计算（规则已预注册，见 PREREGISTRATION.md）。
所有计算只用 asof 当天及之前的数据。

每个指标给出：最新值、1/3 个月变化、近 10 年分位、相对 200 期均线的趋势状态。
综合判断只做三档：收紧 / 中性 / 放松。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

M1, M3, SMA, YEARS_10 = 21, 63, 200, 2520
STATE_UP, STATE_DOWN, STATE_FLAT = "上行", "下行", "震荡"


def _f(x, nd=4):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return None
    return round(float(x), nd)


def _state(s: pd.Series) -> str:
    """高于 200 期均线且 3 个月上升 → 上行；低于且下降 → 下行；其余 → 震荡。"""
    if len(s) < SMA:
        return STATE_FLAT
    last, sma = s.iloc[-1], s.iloc[-SMA:].mean()
    chg3 = s.iloc[-1] - s.iloc[-1 - M3] if len(s) > M3 else 0.0
    if last > sma and chg3 > 0:
        return STATE_UP
    if last < sma and chg3 < 0:
        return STATE_DOWN
    return STATE_FLAT


def _change(s: pd.Series, n: int, kind: str):
    if len(s) <= n:
        return None
    a, b = s.iloc[-1 - n], s.iloc[-1]
    return b - a if kind == "rate" else b / a - 1


def _weekly(s: pd.Series, years: int = 3) -> dict:
    s = s[s.index > s.index[-1] - pd.DateOffset(years=years)]
    w = s.resample("W-FRI").last().dropna()
    if len(w) and w.index[-1] != s.index[-1]:
        w.iloc[-1] = s.iloc[-1]
    return {"dates": [str(d.date()) for d in w.index], "values": [_f(v, 3) for v in w]}


def indicator(spec: dict, raw: pd.DataFrame | None, asof) -> dict:
    kind = spec.get("kind", "rate")
    out = {"id": spec["id"], "name": spec.get("name", spec["id"]), "kind": kind,
           "unit": "%" if kind == "rate" else "", "role": spec.get("role", "")}
    if raw is None or raw.empty:
        out["status"] = "missing"
        return out
    s = raw["close"].dropna()
    s = s[s.index <= pd.Timestamp(asof)]
    if len(s) < 30:
        out["status"] = "missing"
        return out
    hist = s.iloc[-YEARS_10:]
    out.update({
        "status": "ok",
        "last": _f(s.iloc[-1]), "last_date": str(s.index[-1].date()),
        "chg_1m": _f(_change(s, M1, kind)), "chg_3m": _f(_change(s, M3, kind)),
        "pct_rank_10y": _f((hist < s.iloc[-1]).mean() + 0.5 * (hist == s.iloc[-1]).mean(), 3),
        "sma200": _f(s.iloc[-SMA:].mean()) if len(s) >= SMA else None,
        "state": _state(s),
        "series_3y": _weekly(s),
    })
    return out


def regime(items: list) -> dict:
    """收紧分：每个指标 上行 +1、下行 -1（role=tightening 的指标才计分）。"""
    scored = [x for x in items if x.get("status") == "ok" and x.get("role") == "tightening"]
    if not scored:
        return {"label": "数据不足", "score": None, "n": 0, "text": "宏观数据缺失，暂不判断。"}
    sc = sum({STATE_UP: 1, STATE_DOWN: -1}.get(x["state"], 0) for x in scored)
    n = len(scored)
    real = next((x for x in scored if x["id"] == "real10y"), None)
    high_real = real is not None and real["last"] is not None and real["last"] >= 2.0
    if sc >= max(2, n - 1):
        label, cls = "收紧", "bad"
        text = ("利率与美元整体走强：长久期资产（长债、纳指）和黄金承压，现金和短债的收益占优。"
                "分批买入的节奏可以放慢，等收益率见顶的迹象。")
    elif sc <= -max(2, n - 1):
        label, cls = "放松", "ok"
        text = "利率与美元整体走弱：长债、黄金和成长股的环境改善，短债收益会逐步下降。"
    else:
        label, cls = "中性", "warn"
        text = "各指标方向不一致，没有明确的宏观顺风或逆风，按原计划执行即可。"
    if high_real:
        text += f"10 年期实际利率 {real['last']:.2f}%，处于 2% 以上的高位，持有不生息资产的机会成本高。"
    return {"label": label, "cls": cls, "score": sc, "n": n, "text": text}


def macro_snapshot(cfg: dict, raw: dict, asof) -> dict | None:
    specs = cfg.get("macro") or []
    if not specs:
        return None
    items = [indicator(m, raw.get(f"macro:{m['id']}"), asof) for m in specs]
    return {"items": items, "regime": regime(items),
            "note": "只作背景参考，不参与仓位计算。"}
