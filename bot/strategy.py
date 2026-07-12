"""전략 — 봉(bar) 기반 진입 + 틱(price) 기반 청산. 라이브와 백테스트가 동일 로직.

핵심 설계(REST 폴링·WebSocket 없음 환경의 현실적 최적점):
  - **진입**은 1분봉이 '마감'될 때만 평가 (on_bar) → 백테스트(캔들 종가)와 동일.
  - **청산**(익절/손절/브레이크이븐/트레일링/타임스톱)은 매 현재가 틱마다 평가 (on_price).
  - 손절·익절 거리는 **ATR(평균 진폭)** 기반 → 종목/변동성에 자동 적응.

전략(롱온리): reversion(z-score) · momentum(EMA돌파) · bollinger(%b) · macd(히스토그램 돌파).
진입 필터(선택, 모든 전략 공통): ADX 레짐 + 변동성 밴드. 전부 .env 조정, 기본 비활성이라
기본 동작은 이전과 동일하다.

⚠️ 면책: 검증된 '위험관리 골격'이지 수익 보장 로직이 아닙니다. 백테스트로 파라미터를 맞추고
본인 엣지로 교체하세요. 투자 판단·손실 책임은 이용자에게 있습니다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

from .bars import Bar
from .indicators import ADX, ATR, EMA, MACD, RSI, BollingerBands, Rolling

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
    name: str = "reversion"          # reversion | momentum | bollinger | macd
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
    breakeven_k: float = 0.0         # +breakeven_k×ATR 이익 후 손절선을 진입가로 상향 (0=off)
    # 추가 지표 파라미터 (bollinger/macd 전략 + ADX 레짐 필터)
    bb_period: int = 20
    bb_k: float = 2.0
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    adx_period: int = 14
    # 진입 필터 (모든 전략 공통, 0=비활성): ADX 레짐 + 변동성 밴드
    min_adx: float = 0.0             # ADX ≥ min_adx 여야 진입(추세장 요구)
    max_adx: float = 0.0             # ADX ≤ max_adx 여야 진입(횡보장 요구)
    min_atr_pct: float = 0.0         # ATR/가격 ≥ min_atr_pct
    max_atr_pct: float = 0.0         # ATR/가격 ≤ max_atr_pct


@dataclass
class _SymState:
    ema_fast: EMA
    ema_slow: EMA
    rsi: RSI
    roll: Rolling
    atr: ATR
    macd: MACD
    bb: BollingerBands
    adx: ADX
    atr_val: float | None = None
    last_close: float = 0.0
    last_rsi: float | None = None
    adx_val: float | None = None
    macd_hist: float | None = None
    macd_hist_prev: float | None = None
    bb_pct: float | None = None
    entry_price: float | None = None
    max_since_entry: float = 0.0
    hold_bars: int = 0
    breakeven_armed: bool = False


class BarStrategy:
    """봉 기반 진입 + 틱 기반 청산 베이스. 진입조건만 서브클래스가 구현."""

    needs_bb: bool = False
    needs_macd: bool = False

    def __init__(self, params: StrategyParams):
        self.p = params
        self._st: dict[str, _SymState] = {}
        # 성능: 필요한 지표만 갱신(미사용 MACD/Bollinger/ADX 계산 생략). ADX 는 레짐 필터가 켜질 때만.
        self._needs_adx = params.min_adx > 0 or params.max_adx > 0

    def _state(self, symbol: str) -> _SymState:
        if symbol not in self._st:
            p = self.p
            self._st[symbol] = _SymState(
                ema_fast=EMA(p.ema_fast), ema_slow=EMA(p.ema_slow),
                rsi=RSI(p.rsi_period), roll=Rolling(p.window), atr=ATR(p.atr_period),
                macd=MACD(p.macd_fast, p.macd_slow, p.macd_signal),
                bb=BollingerBands(p.bb_period, p.bb_k), adx=ADX(p.adx_period),
            )
        return self._st[symbol]

    # 서브클래스 구현: 무포지션일 때 진입(BUY) 조건
    def _entry(self, st: _SymState, close: float) -> bool:
        raise NotImplementedError

    def _entry_reason(self, st: _SymState, close: float) -> str:
        return "진입"

    def _update_indicators(self, st: _SymState, bar: Bar) -> None:
        st.ema_fast.update(bar.close)
        st.ema_slow.update(bar.close)
        st.last_rsi = st.rsi.update(bar.close)
        st.roll.update(bar.close)
        st.atr_val = st.atr.update(bar.high, bar.low, bar.close)
        if self.needs_macd:
            st.macd_hist_prev = st.macd_hist
            st.macd_hist = st.macd.update(bar.close)
        if self.needs_bb:
            st.bb.update(bar.close)
            st.bb_pct = st.bb.pct_b(bar.close)
        if self._needs_adx:
            st.adx_val = st.adx.update(bar.high, bar.low, bar.close)
        st.last_close = bar.close

    # ── 워밍업: 과거 봉으로 지표만 채움(신호 없음) ──
    def warmup(self, symbol: str, bars: list[Bar]) -> None:
        st = self._state(symbol)
        for b in bars:
            self._update_indicators(st, b)

    # ── 봉 마감: 진입 평가 ──
    def on_bar(self, symbol: str, bar: Bar, held: int) -> list[Signal]:
        st = self._state(symbol)
        self._update_indicators(st, bar)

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
        if self._entry(st, bar.close) and self._filters_ok(st, bar.close):
            return [Signal(symbol, "BUY", "MARKET", quantity=self.p.lot,
                           reason=self._entry_reason(st, bar.close))]
        return []

    def _filters_ok(self, st: _SymState, close: float) -> bool:
        """진입 필터 — ADX 레짐 + 변동성 밴드(모두 0=비활성). 하나라도 걸리면 진입 보류."""
        p = self.p
        if p.min_adx > 0 and (st.adx_val is None or st.adx_val < p.min_adx):
            return False
        if p.max_adx > 0 and (st.adx_val is None or st.adx_val > p.max_adx):
            return False
        if p.min_atr_pct > 0 or p.max_atr_pct > 0:
            atr_pct = (st.atr_val / close) if (st.atr_val and close > 0) else None
            if atr_pct is None:
                return False
            if p.min_atr_pct > 0 and atr_pct < p.min_atr_pct:
                return False
            if p.max_atr_pct > 0 and atr_pct > p.max_atr_pct:
                return False
        return True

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
        # 브레이크이븐: +breakeven_k×ATR 이익을 찍었으면 손절선을 진입가로 상향(무장)
        if self.p.breakeven_k > 0 and not st.breakeven_armed \
                and st.max_since_entry >= entry + self.p.breakeven_k * vol:
            st.breakeven_armed = True
        reason = None
        if price >= entry + self.p.tp_k * vol:
            reason = f"익절 +{(price - entry) / entry * 100:.2f}%"
        elif price <= entry - self.p.sl_k * vol:
            reason = f"손절 {(price - entry) / entry * 100:.2f}%"
        elif st.breakeven_armed and price <= entry:
            reason = "브레이크이븐"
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
        st.breakeven_armed = False

    def clear(self, symbol: str) -> None:
        st = self._st.get(symbol)
        if st:
            st.entry_price = None
            st.max_since_entry = 0.0
            st.hold_bars = 0
            st.breakeven_armed = False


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


class BollingerStrategy(BarStrategy):
    """볼린저 평균회귀: 종가가 하단밴드 이탈(%b<0) + RSI 과매도 → 매수."""

    needs_bb = True

    def _entry(self, st: _SymState, close: float) -> bool:
        return st.bb_pct is not None and st.last_rsi is not None \
            and st.bb_pct < 0.0 and st.last_rsi <= self.p.rsi_oversold

    def _entry_reason(self, st: _SymState, close: float) -> str:
        return f"볼린저이탈 %b={st.bb_pct:.2f} RSI={st.last_rsi:.0f}"


class MacdStrategy(BarStrategy):
    """MACD 모멘텀: 히스토그램 상향돌파(음→양) + 단기EMA>장기EMA + RSI 과열 아님 → 매수."""

    needs_macd = True

    def _entry(self, st: _SymState, close: float) -> bool:
        if st.macd_hist is None or st.macd_hist_prev is None \
                or st.last_rsi is None or st.ema_fast.value is None or st.ema_slow.value is None:
            return False
        cross_up = st.macd_hist_prev <= 0 < st.macd_hist
        return cross_up and st.ema_fast.value > st.ema_slow.value and st.last_rsi < self.p.rsi_overbought

    def _entry_reason(self, st: _SymState, close: float) -> str:
        return f"MACD돌파 hist={st.macd_hist:.4g} RSI={st.last_rsi:.0f}"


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
        breakeven_k=_envf("BREAKEVEN_K", 0.0),
        bb_period=_envi("BB_PERIOD", 20),
        bb_k=_envf("BB_K", 2.0),
        macd_fast=_envi("MACD_FAST", 12),
        macd_slow=_envi("MACD_SLOW", 26),
        macd_signal=_envi("MACD_SIGNAL", 9),
        adx_period=_envi("ADX_PERIOD", 14),
        min_adx=_envf("MIN_ADX", 0.0),
        max_adx=_envf("MAX_ADX", 0.0),
        min_atr_pct=_envf("MIN_ATR_PCT", 0.0),
        max_atr_pct=_envf("MAX_ATR_PCT", 0.0),
    )


_STRATEGIES: dict[str, type[BarStrategy]] = {
    "reversion": ReversionStrategy,
    "momentum": MomentumStrategy,
    "bollinger": BollingerStrategy,
    "macd": MacdStrategy,
}


def build_strategy(params: StrategyParams | None = None) -> BarStrategy:
    p = params or build_strategy_params()
    return _STRATEGIES.get(p.name, ReversionStrategy)(p)
