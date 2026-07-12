"""백테스트 — 전략을 캔들(OHLC 봉)에 돌려 성과를 추정. 라이브와 동일한 on_bar/on_price 사용.

각 봉마다: on_bar(진입 평가, 종가 체결) → on_price(청산 평가, 종가 기준).
⚠️ 한계: 체결은 종가·슬리피지 0 가정의 단순 모델(실제는 호가·슬리피지·부분체결 존재).
백테스트는 로직 검증·파라미터 감(感) 용도이며 라이브 성과를 보장하지 않습니다.
"""
from __future__ import annotations

import statistics

from .bars import Bar
from .strategy import BarStrategy


def simulate(bars: list[Bar], strategy: BarStrategy, *, symbol: str = "BT",
             lot: int = 1, fee: float = 0.00015) -> dict:
    """OHLC 봉 리스트를 순서대로 전략에 먹여 롱온리 매매를 시뮬레이션."""
    held = 0
    avg = 0.0
    equity = 1.0
    curve: list[float] = []
    trades: list[dict] = []
    open_t: dict | None = None

    def fill_buy(px: float, q: int, reason: str):
        nonlocal held, avg, open_t
        avg = (avg * held + px * q) / (held + q)
        held += q
        strategy.set_entry(symbol, avg)            # 실체결 평단으로 보정(라이브와 동일)
        open_t = {"entry": px, "entry_reason": reason}

    def fill_sell(px: float, reason: str):
        nonlocal held, avg, equity, open_t
        ret_net = (px - avg) / avg - 2 * fee
        equity *= (1 + ret_net)
        trades.append({**(open_t or {}), "exit": px, "exit_reason": reason, "ret": ret_net})
        held, avg, open_t = 0, 0.0, None

    for bar in bars:
        for sig in strategy.on_bar(symbol, bar, held):
            if sig.side == "BUY":
                fill_buy(bar.close, sig.quantity or lot, sig.reason)
        for sig in strategy.on_price(symbol, bar.close, held):
            if sig.side == "SELL" and held > 0:
                fill_sell(bar.close, sig.reason)
        curve.append(equity * (1 + (bar.close - avg) / avg - fee) if held > 0 else equity)

    return _summarize(trades, curve, equity)


def _summarize(trades: list[dict], curve: list[float], equity: float) -> dict:
    n = len(trades)
    wins = sum(1 for t in trades if t["ret"] > 0)
    rets = [t["ret"] for t in trades]
    peak, mdd = -1e18, 0.0
    for e in curve:
        peak = max(peak, e)
        if peak > 0:
            mdd = min(mdd, e / peak - 1)
    return {
        "trades": n,
        "win_rate": (wins / n) if n else 0.0,
        "total_return": equity - 1,
        "avg_return": statistics.mean(rets) if rets else 0.0,
        "best": max(rets) if rets else 0.0,
        "worst": min(rets) if rets else 0.0,
        "max_drawdown": mdd,
        "detail": trades,
    }


def format_report(symbol: str, params_name: str, n_bars: int, rep: dict) -> str:
    lines = [
        f"━━ 백테스트: {symbol} · 전략={params_name} · 봉 {n_bars}개 ━━",
        f"  체결 트레이드 : {rep['trades']}",
        f"  승률          : {rep['win_rate']*100:.1f}%",
        f"  총수익(복리)  : {rep['total_return']*100:+.2f}%",
        f"  평균/트레이드 : {rep['avg_return']*100:+.3f}%",
        f"  최고 / 최악   : {rep['best']*100:+.2f}% / {rep['worst']*100:+.2f}%",
        f"  최대낙폭(MDD) : {rep['max_drawdown']*100:.2f}%",
    ]
    if rep["trades"]:
        lines.append("  최근 트레이드(최대 8개):")
        for t in rep["detail"][-8:]:
            lines.append(f"    {t['entry']:.4g} → {t['exit']:.4g}  "
                         f"{t['ret']*100:+.2f}%  [{t.get('exit_reason','')}]")
    else:
        lines.append("  (조건 충족 진입이 없었습니다 — 파라미터/기간을 조정해 보세요)")
    return "\n".join(lines)


def _result(payload):
    return payload.get("result") if isinstance(payload, dict) else payload


async def fetch_bars(client, symbol: str, interval: str, count: int) -> list[Bar]:
    """캔들을 페이지네이션으로 모아 OHLC 봉 리스트(과거→현재)로 반환."""
    raw: list[dict] = []
    before: str | None = None
    while len(raw) < count:
        res = _result(await client.get_candles(symbol, interval=interval, count=200, before=before)) or {}
        candles = res.get("candles", []) if isinstance(res, dict) else []
        if not candles:
            break
        raw += candles
        before = res.get("nextBefore") if isinstance(res, dict) else None
        if not before:
            break
    raw.sort(key=lambda c: c.get("timestamp", ""))

    def f(x):
        return float(str(x).replace(",", ""))

    bars: list[Bar] = []
    for i, c in enumerate(raw[-count:]):
        try:
            bars.append(Bar(i, f(c["openPrice"]), f(c["highPrice"]), f(c["lowPrice"]),
                            f(c["closePrice"]), f(c.get("volume", 0) or 0)))
        except (KeyError, ValueError):
            continue
    return bars
