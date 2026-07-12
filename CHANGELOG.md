# Changelog

모든 주목할 만한 변경을 이 파일에 기록합니다.
형식은 [Keep a Changelog](https://keepachangelog.com/ko/1.1.0/), 버전은 [SemVer](https://semver.org/lang/ko/)를 따릅니다.

## [0.5.0] - 2026-07-12

통계적 엄밀함 — 선택편향·과최적화를 정직하게 잡아내는 도구.

### Added
- **bot/stats.py**: PSR(확률적 샤프) · **Deflated Sharpe**(시행횟수 보정) · MinTRL · **PBO(CSCV, 과최적화 확률)** — Bailey & López de Prado.
- `optimize` 출력에 **DSR · OOS PSR · PBO · MinTRL + 판정**(OOS 트레이드 <30 이면 보류) 추가.
- `walkforward`: **블록 부트스트랩**(자기상관 보존) + **임바고**(train↔test 경계 누수 차단).
- 노이즈 검증: 순수 랜덤워크에 돌리면 지표들이 '가짜 엣지'로 판정(프레임워크가 사용자를 속이지 않게).
- 테스트 136개(+9).

## [0.4.0] - 2026-07-12

성능 최적화 + 라이브 체결 정교화 + git 배포.

### Performance
- **전략별 '필요한 지표만' 계산** → 백테스트 1.8× (173→96ms/20k봉). 수치 결과 불변.
- **대형 그리드/워크포워드 프로세스 병렬화**(`workers`) → 2.3× on 16코어(36조합×20k봉 3.55→1.57s); 리눅스/맥 fork 에서 더 큼. 작은 워크로드는 자동으로 순차(오버헤드 회피).

### Added
- **부분체결 정밀 회계**: 폴링마다 체결 증분만 원장 기록(부분→취소도 정확), 부분체결 알림, 실체결 평단 재보정.
- **EOD 자동청산**(옵션, 기본 off): 세션 종료 N분 전 보유분 정리(`EOD_FLATTEN`/`EOD_FLATTEN_MINUTES`).
- **git 배포**: `deploy/update.sh`(git pull + 의존성 + 서비스 재시작), git clone 권장.
- 테스트 127개(+10).

## [0.3.0] - 2026-07-12

퀀트 알고리즘 확장 — 지표·전략·필터·강건성 검증.

### Added
- **지표**: MACD, Bollinger Bands(%b), Wilder ADX/DMI(+DI/−DI) — 스트리밍.
- **전략**: `bollinger`(%b 하단이탈), `macd`(히스토그램 상향돌파) — 총 4종.
- **진입 필터**(모든 전략 공통, 기본 비활성): ADX 레짐(`MIN_ADX`/`MAX_ADX`), 변동성 밴드(`MIN_ATR_PCT`/`MAX_ATR_PCT`).
- **브레이크이븐 청산**(`BREAKEVEN_K`): 이익 확보 후 손절선을 진입가로 상향.
- **강건성 검증** `bot/validate.py`: 워크포워드(rolling OOS) + 몬테카를로 트레이드 부트스트랩. `run.py walkforward`.
- 테스트 +21 (지표·전략·필터·브레이크이븐·검증), 총 117개.

## [0.2.0] - 2026-07-12

프로덕션 정비 — 퀀트 워크플로우로 끌어올리기.

### Added
- **패키징/툴체인**: `pyproject.toml`(deps 고정, `toss-bot` 콘솔 스크립트), Ruff(lint)·mypy(types)·pytest 설정.
- **테스트 스위트**: 지표·봉집계·주문추적·리스크·전략·세션시계·호가·엔진 단위/통합 테스트.
- **CI**: GitHub Actions — Python 3.11~3.13에서 lint·type·test.
- **성과지표** `bot/metrics.py`: Sharpe·Sortino·Calmar·MDD(+지속기간)·Profit Factor·Expectancy·CAGR·노출도.
- **현실적 백테스터**: OHLC 경로 기반 봉내 손절/익절 체결, 슬리피지·수수료, 자본곡선. `run.py optimize`(학습/검증 분할).
- **트레이드 원장** `bot/ledger.py`: 체결 기록 + 라운드트립 실현손익 영속(`state/trades.jsonl`).
- **일일 손실限 정지** + (옵션)변동성 기반 포지션 사이징 — 기본 비활성, 청산은 절대 막지 않음.
- **구조적 로깅** 옵션(`LOG_FORMAT=text|json`) + run-id.

## [0.1.0] - 2026-07-12

### Added
- 최초 공개: 토스 Open API 자동매매 봇 — 1분봉 진입 + 틱 청산, ATR TP/SL/트레일링, 장 세션 게이팅,
  주문 체결추적·중복방지, 그룹별 레이트리밋, 알림/하트비트, DRY_RUN 기본, Mac mini/systemd 배포.
