"""전략 — 봉(bar) 기반 진입 + 틱(price) 기반 청산. 라이브와 백테스트가 동일 로직.

핵심 설계(REST 폴링·WebSocket 없음 환경의 현실적 최적점):
  - **진입**은 1분봉이 '마감'될 때만 평가 (on_bar) → 백테스트(캔들 종가)와 동일.
  - **청산**(익절/손절/트레일링/타임스톱)은 매 현재가 틱마다 평가 (on_price) → 빠른 반응.
  - 손절·익절 거리는 **ATR(평균 진폭)** 기반 → 종목/변동성에 자동 적응.

⚠️ 면책: 검증된 '위험관리 골격'이지 수익 보장 로직이 아닙니다. 롱온리. 백테스트로 파라미터를
맞추고 본인 엣지로 교체하세요. 투자 판단·손실 책임은 이용자에게 있습니다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

from .bars import Bar
from .indicators import ATR, EMA, RSI, Rolling

Side = Literal["BUY", "SELL"]
OrderType = Literal["LIMIT", "MARKET"]


@dataclass
class Signal:
    symbol: str
    side: Side
    order_type: OrderType = "MARKET"
    quantity: int | None = None
    order_amount: int | None = None
    price: float | None = None
    reason: str = ""


@dataclass
class StrategyParams:
    name: str = "reversion"          # "reversion" | "momentum"
    lot: int = 1
    ema_fast: int = 9
    ema_slow: int = 26
    rsi_period: int = 14
    rsi_overbought: float = 70.0
    rsi_oversold: float = 30.0
    window: int = 20                 # 고저/z-score 윈도우(봉 수)
    atr_period: int = 14
    entry_z: float = 1.5
    tp_k: float = 1.5                # 익절 = 진입가 + tp_k × ATR
    sl_k: float = 1.0                # 손절 = 진입가 - sl_k × ATR
    trail_k: float = 1.2             # 트레일링 = 고점 - trail_k × ATR
    max_hold_bars: int = 30          # 타임스톱(봉 수)
    min_vol_frac: float = 0.001      # ATR 하한(가격 대비)


@dataclass
class _SymState:
    ema_fast: EMA
    ema_slow: EMA
    rsi: RSI
    roll: Rolling
    atr: ATR
    atr_val: float | None = None
    last_close: float = 0.0
    last_rsi: float | None = None
    entry_price: float | None = None
    max_since_entry: float = 0.0
    hold_bars: int = 0


class BarStrategy:
    """봉 기반 진입 + 틱 기반 청산 베이스. 진입조건만 서브클래스가 구현."""

    def __init__(self, params: StrategyParams):
        self.p = params
        self._st: dict[str, _SymState] = {}

    def _state(self, symbol: str) -> _SymState:
        if symbol not in self._st:
            p = self.p
            self._st[symbol] = _SymState(
                ema_fast=EMA(p.ema_fast), ema_slow=EMA(p.ema_slow),
                rsi=RSI(p.rsi_period), roll=Rolling(p.window), atr=ATR(p.atr_period),
            )
        return self._st[symbol]

    # 서브클래스 구현: 무포지션일 때 진입(BUY) 조건
    def _entry(self, st: _SymState, close: float) -> bool:
        raise NotImplementedError

    def _entry_reason(self, st: _SymState, close: float) -> str:
        return "진입"

    # ── 워밍업: 과거 봉으로 지표만 채움(신호 없음) ──
    def warmup(self, symbol: str, bars: list[Bar]) -> None:
        st = self._state(symbol)
        for b in bars:
            st.ema_fast.update(b.close)
            st.ema_slow.update(b.close)
            st.last_rsi = st.rsi.update(b.close)
            st.roll.update(b.close)
            st.atr_val = st.atr.update(b.high, b.low, b.close)
            st.last_close = b.close

    # ── 봉 마감: 진입 평가 ──
    def on_bar(self, symbol: str, bar: Bar, held: int) -> list[Signal]:
        st = self._state(symbol)
        st.ema_fast.update(bar.close)
        st.ema_slow.update(bar.close)
        st.last_rsi = st.rsi.update(bar.close)
        st.roll.update(bar.close)
        st.atr_val = st.atr.update(bar.high, bar.low, bar.close)
        st.last_close = bar.close

        if held > 0:
            if st.entry_price is None:           # 외부/재시작 포지션 → 임시 채택(엔진이 실체결가로 보정)
                self.set_entry(symbol, bar.close)
            st.hold_bars += 1
            return []                            # 청산은 on_price 에서

        # 무포지션 → 진입 평가
        self.clear(symbol)
        if not (st.roll.full and st.last_rsi is not None and st.atr_val is not None
                and st.ema_fast.value is not None and st.ema_slow.value is not None):
            return []                            # 워밍업 중
        if self._entry(st, bar.close):
            return [Signal(symbol, "BUY", "MARKET", quantity=self.p.lot,
                           reason=self._entry_reason(st, bar.close))]
        return []

    # ── 매 틱: 청산 평가 ──
    def on_price(self, symbol: str, price: float, held: int) -> list[Signal]:
        if held <= 0:
            return []
        st = self._state(symbol)
        if st.entry_price is None:
            self.set_entry(symbol, price)
        st.max_since_entry = max(st.max_since_entry, price)
        vol = self._volatility(price, st)
        entry = st.entry_price
        if entry is None:            # 바로 위 set_entry 로 항상 설정됨 — 방어적 타입 좁힘
            return []
        reason = None
        if price >= entry + self.p.tp_k * vol:
            reason = f"익절 +{(price-entry)/entry*100:.2f}%"
        elif price <= entry - self.p.sl_k * vol:
            reason = f"손절 {(price-entry)/entry*100:.2f}%"
        elif price > entry and price <= st.max_since_entry - self.p.trail_k * vol:
            reason = f"트레일링 (고점 {st.max_since_entry:.4g}→{price:.4g})"
        elif st.hold_bars >= self.p.max_hold_bars:
            reason = f"타임스톱 {st.hold_bars}봉"
        if reason:
            self.clear(symbol)
            return [Signal(symbol, "SELL", "MARKET", quantity=held, reason=reason)]
        return []

    def _volatility(self, price: float, st: _SymState) -> float:
        return max(st.atr_val or 0.0, price * self.p.min_vol_frac)

    # ── 포지션 부기 (엔진이 실체결가로 보정 호출) ──
    def set_entry(self, symbol: str, price: float) -> None:
        st = self._state(symbol)
        st.entry_price = price
        st.max_since_entry = price
        st.hold_bars = 0

    def clear(self, symbol: str) -> None:
        st = self._st.get(symbol)
        if st:
            st.entry_price = None
            st.max_since_entry = 0.0
            st.hold_bars = 0


class ReversionStrategy(BarStrategy):
    """평균회귀: 종가가 평균 대비 entry_z 표준편차 이상 하락 + RSI 과매도 → 매수."""

    def _entry(self, st: _SymState, close: float) -> bool:
        z = st.roll.zscore(close)
        return z is not None and st.last_rsi is not None and \
            z <= -self.p.entry_z and st.last_rsi <= self.p.rsi_oversold

    def _entry_reason(self, st: _SymState, close: float) -> str:
        return f"평균회귀 z={st.roll.zscore(close):.2f} RSI={st.last_rsi:.0f}"


class MomentumStrategy(BarStrategy):
    """모멘텀 돌파: 단기EMA>장기EMA + 윈도우 신고가 돌파 + RSI 과열 아님 → 매수."""

    def _entry(self, st: _SymState, close: float) -> bool:
        if st.last_rsi is None or st.ema_fast.value is None or st.ema_slow.value is None:
            return False
        hi = st.roll.high()
        uptrend = st.ema_fast.value > st.ema_slow.value
        breakout = hi is not None and close >= hi
        return uptrend and breakout and st.last_rsi < self.p.rsi_overbought

    def _entry_reason(self, st: _SymState, close: float) -> str:
        return f"모멘텀돌파 EMA{self.p.ema_fast}>{self.p.ema_slow} RSI={st.last_rsi:.0f}"


def _envf(name: str, d: float) -> float:
    v = os.getenv(name)
    return float(v) if v not in (None, "") else d


def _envi(name: str, d: int) -> int:
    v = os.getenv(name)
    return int(v) if v not in (None, "") else d


def build_strategy_params() -> StrategyParams:
    return StrategyParams(
        name=os.getenv("STRATEGY", "reversion").lower(),
        lot=_envi("STRATEGY_LOT", 1),
        ema_fast=_envi("EMA_FAST", 9),
        ema_slow=_envi("EMA_SLOW", 26),
        rsi_period=_envi("RSI_PERIOD", 14),
        rsi_overbought=_envf("RSI_OVERBOUGHT", 70.0),
        rsi_oversold=_envf("RSI_OVERSOLD", 30.0),
        window=_envi("STRATEGY_WINDOW", 20),
        atr_period=_envi("ATR_PERIOD", 14),
        entry_z=_envf("ENTRY_Z", 1.5),
        tp_k=_envf("TP_K", 1.5),
        sl_k=_envf("SL_K", 1.0),
        trail_k=_envf("TRAIL_K", 1.2),
        max_hold_bars=_envi("MAX_HOLD_BARS", 30),
    )


def build_strategy(params: StrategyParams | None = None) -> BarStrategy:
    p = params or build_strategy_params()
    return MomentumStrategy(p) if p.name == "momentum" else ReversionStrategy(p)
