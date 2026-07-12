# 토스증권 Open API 자동매매 봇

[![CI](https://github.com/chanjoongx/toss-invest-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/chanjoongx/toss-invest-bot/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

국내(KRX) + 미국 주식을 하나의 REST API로 다루는 **1분봉 능동매매** 봇입니다(롱온리).
**기본값은 `DRY_RUN=true`** — 실제 주문 대신 "보낼 주문"만 로그에 찍습니다. 충분히 검증한 뒤에만 실거래로 전환하세요.

**주요 기능**: 1분봉 진입 + 틱 청산(ATR TP/SL/트레일링) · 장 세션 게이팅 · 주문 체결추적 ·
현실적 백테스터(봉내 체결·슬리피지·수수료) + 성과지표(Sharpe/Sortino/MDD/PF) + 파라미터 탐색(train/test) ·
트레이드 원장·일일 손실限·위험기반 사이징 · Slack/Discord/Telegram 알림 + 하트비트 · **테스트 136개 + CI**.

> ⚠️ 면책: 이 코드는 골격(템플릿)이며 수익을 보장하지 않고 투자 권유가 아닙니다. 시세 데이터는
> 참고용이며, 프로그램 설계·오작동·투자 판단으로 인한 모든 손실 책임은 이용자에게 있습니다(토스 약관·면책고지 기준).
> 토스 Open API 는 **현재 REST 만 제공**(WebSocket 미제공)이라 시세·체결은 폴링합니다.

## 문서 안내
- **`README.md`** (이 파일) — 설계·구조·API 매핑·전략·배포·안전장치 전부
- **`docs/`** — 토스 **공식** API 문서로의 링크 모음 (스펙 원문은 재배포하지 않고 공식 문서를 참조)

## 구조
```
run.py              # 엔트리포인트 (run / accounts / discover / notify / backtest / optimize)
bot/
  config.py         # .env 설정 + KST 유틸
  ratelimit.py      # 그룹별 초당 한도 리미터 (ORDER 개장피크 3/s 반영)
  auth.py           # OAuth2 토큰 자동 갱신
  client.py         # REST 클라이언트 (401 재발급 · 429 백오프)
  indicators.py     # 스트리밍 지표 (EMA/RSI/ATR/Rolling std·z-score)
  bars.py           # 틱(현재가 폴링) → 1분 OHLC 봉 집계
  strategy.py       # 봉 진입 + 틱 청산 전략(평균회귀/모멘텀) + ATR 위험관리
  marketclock.py    # 장 운영시간(세션) 게이팅 (자정 넘김 처리)
  orders.py         # 주문 체결 추적 + 중복방지 + 평단 보정
  metrics.py        # 성과지표 (Sharpe/Sortino/Calmar/MDD/PF/expectancy/노출도)
  backtest.py       # 현실적 백테스터 (봉내 체결·슬리피지·수수료·사이징·자본곡선)
  optimize.py       # 파라미터 그리드서치(병렬) + train/test + 통계적 엄밀함(DSR/PBO)
  validate.py       # 워크포워드(임바고) + 몬테카를로(블록 부트스트랩)
  stats.py          # PSR·Deflated Sharpe·MinTRL·PBO(CSCV) — 선택편향·과최적화 정량화
  ledger.py         # 트레이드 원장 (평균원가 실현손익 + 통화별 일일 집계, 영속)
  risk.py           # 리스크 가드(진입 전용·일일손실限) + KILL 스위치 + 영속 카운터
  notify.py         # 슬랙/디스코드/텔레그램 알림 + 하트비트
  logging_setup.py  # 로깅 (text | json, run-id)
  engine.py         # 폴링→봉→진입/청산→세션·리스크·사이징·검사→주문→추적→원장→알림
deploy/             # setup_macmini.sh · systemd(클라우드) · launchd(Mac mini)
tests/              # pytest 136개 (지표·전략·리스크·원장·엔진 …, 전부 오프라인)
docs/               # 토스 공식 API 문서 링크 (docs/README.md)
pyproject.toml      # 패키징 + ruff/mypy/pytest 설정    ·    .github/workflows/ci.yml
```

## 시작하기
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   |   macOS/Linux: source .venv/bin/activate
pip install -e .              # 런타임만. 개발(테스트·린트)까지: pip install -e ".[dev]"

cp .env.example .env          # Windows: copy .env.example .env
#  → .env 에 client_id / client_secret 입력

python run.py accounts                # 계좌 목록 확인 → accountSeq 를 .env(TOSS_ACCOUNT_SEQ)에 입력
python run.py discover                # 시세/잔고 응답 원형 출력 → 필드명 확인 (아래 주의 참고)
python run.py notify                  # 알림(슬랙 등) 채널로 테스트 메시지 전송 (자격증명 불필요)
python run.py backtest 005930 1m 500  # 백테스트 (성과지표 리포트)
python run.py optimize 005930 1m 2000 # 파라미터 탐색 (train→test)
python run.py                         # 봇 실행 (DRY_RUN=true 권장)
```

## API 스펙 (토스 공식 문서 v1.0.3 기준 검증 완료)
토스 [공식 OpenAPI 문서](https://openapi.tossinvest.com/openapi-docs) (OpenAPI 3.1.0) 로 실제 요청/응답 스키마를 확인해 코드에 반영했습니다. 스펙 원문은 이 저장소에 재배포하지 않습니다 — `docs/README.md` 의 링크를 참고하세요.

**모든 응답은 `result` 래퍼로 감쌉니다.**
- 현재가 `GET /prices?symbols=` → `result[] = [{symbol, lastPrice, currency, timestamp}]`
- 잔고 `GET /holdings` → `result.items[] = [{symbol, name, quantity, lastPrice, averagePurchasePrice, ...}]` + 합산 평가
- 매수가능 `GET /buying-power?currency=KRW|USD`(필수) → `result.{currency, cashBuyingPower}`
- 매도가능 `GET /sellable-quantity?symbol=` → `result.sellableQuantity`
- 계좌 `GET /accounts` → `result[] = [{accountNo, accountSeq(int), accountType}]` → **accountSeq 를 `X-Tossinvest-Account` 로 사용**
- 캔들 `GET /candles?interval=1m|1d` → `result.candles[]`, `result.nextBefore`

**주문 생성 `POST /orders` 본문은 oneOf 2종:**
- (A) 수량주문(KR/US·LIMIT/MARKET): `symbol, side(BUY/SELL), orderType, quantity` 필수 / `price`(LIMIT) / `timeInForce`(DAY/CLS)
- (B) 금액주문(US·MARKET 전용): `symbol, side, orderType=MARKET, orderAmount` 필수 — **정규장에만 가능**
- 공통: `clientOrderId`(멱등), `confirmHighValueOrder`(주문금액 ≥ 1억원 시 필수)
- 응답: `result.{orderId, clientOrderId}`

**주문 상태(lifecycle)**: `PENDING → PARTIAL_FILLED → FILLED` / `PENDING_CANCEL→CANCELED` / `REJECTED` / `REPLACED` 등.
체결정보는 `execution.{filledQuantity, averageFilledPrice, filledAmount, commission, tax, filledAt, settlementDate}`.

**주문 목록 `GET /orders` 는 `status`(OPEN|CLOSED) 필수** — 단 **CLOSED 는 현재 미지원**(`closed-not-supported`).
종료된 주문은 `GET /orders/{orderId}` 로 개별 조회. 페이지네이션은 `cursor`+`limit`(기본 20), 응답에 `nextCursor`/`hasNext`.

**에러 envelope(중첩):** `{"error": {requestId, code, message, data}}` — `requestId` = 응답헤더 `X-Request-Id`.
자주 보는 코드: `invalid-token`/`expired-token`(401), `account-header-required`(400),
`insufficient-buying-power`·`order-hours-closed`·`price-out-of-range`·`opposite-pending-order-exists`(422),
`amount-order-outside-regular-hours`(US 금액주문 시간 위반), `investor-exchange-not-integrated`(KR, SOR 통합 설정 필요),
`request-in-progress`/`already-filled`/`already-canceled`(409), `rate-limit-exceeded`(429).

> `python run.py discover` 로 본인 계좌의 실제 응답을 한 번 더 눈으로 확인하는 것을 권장합니다.

## 전략 & 백테스트
**핵심 설계**: REST 폴링·WebSocket 없음 환경에선 초단위 스캘핑이 비현실적이라, **1분봉 기반 능동매매**가 현실적 최적점입니다.
- **진입은 봉 마감(1분)** 에 평가 → 캔들 백테스트와 **완전히 동일한 로직**(검증 가능)
- **청산은 매 틱(현재가)** 평가 → 손절·트레일링이 빠르게 반응
- 변동성은 **ATR**(평균 진폭)로 측정 → 종목/장 상황에 자동 적응

`bot/strategy.py` 의 **롱온리** 전략 4종 (`STRATEGY=`):
- **reversion(평균회귀)** — 종가가 평균 대비 `ENTRY_Z` 표준편차 이상 하락 + RSI 과매도 → 매수
- **momentum(돌파)** — 단기EMA>장기EMA + 윈도우 신고가 돌파 + RSI 과열 아님 → 매수
- **bollinger** — 종가가 볼린저 하단밴드 이탈(%b<0) + RSI 과매도 → 매수
- **macd** — MACD 히스토그램 상향돌파(음→양) + 상승추세 + RSI 과열 아님 → 매수
- **공통 청산** — ATR 기반 **익절(TP_K)·손절(SL_K)** + **트레일링(TRAIL_K)** + **타임스톱(MAX_HOLD_BARS)** + (선택) **브레이크이븐(BREAKEVEN_K)**
- **진입 필터(선택)** — ADX 레짐(`MIN_ADX`/`MAX_ADX`) + 변동성 밴드(`MIN_ATR_PCT`/`MAX_ATR_PCT`)로 불리한 국면 회피. 기본 비활성.
- 모든 파라미터 `.env` 조정. 기동 시 과거 1분봉으로 지표를 **워밍업**해 바로 동작.

> ⚠️ 검증된 **위험관리 골격**이지 수익 보장 로직이 아닙니다. 백테스트로 파라미터를 맞추고 본인 엣지로 교체하세요.

**백테스트 & 파라미터 탐색(실거래 전 필수):**
```bash
python run.py backtest 005930 1m 500      # 성과지표 리포트(아래 '지표 용어' 참고)
python run.py optimize 005930 1m 2000     # train(70%) 그리드서치 → test(30%) 검증
python run.py walkforward 005930 1m 3000  # 워크포워드 OOS + 몬테카를로 강건성
```
- **현실적 체결 모델** — 진입은 봉 마감(종가+슬리피지), 청산은 **봉내 경로(시가→저가→고가→종가)** 를
  `on_price` 에 먹여 손절/익절이 봉 안에서 터지는 지점에 체결(보수적으로 저가 먼저). 왕복 수수료·슬리피지(`BACKTEST_SLIPPAGE_BPS`) 반영.
- **성과지표**(`bot/metrics.py`) — Sharpe·Sortino·Calmar·최대낙폭(+지속)·Profit Factor·Expectancy·노출도.
- **과최적화 점검** — `optimize` 는 시간순 train/test 로 나눠 in-sample 최적값이 out-of-sample 에서도
  버티는지 보여줍니다. **train 만 좋고 test 가 무너지면 과최적화 신호**.
- **강건성 검증**(`bot/validate.py`) — `walkforward` 는 여러 창의 **out-of-sample** 성과를 이어붙여 시간
  안정성을, **몬테카를로**(트레이드 부트스트랩)는 최종수익·낙폭 분포와 수익확률을 보여줍니다(엣지가 운인지 판별).
- 라이브도 폴링 현재가를 1분봉으로 집계해 **동일한 `on_bar`/`on_price`** 로 평가 → 진입 캐던스 일치.
  (백테스트는 단일종목·단일포지션·부분체결 미반영 — 라이브 성과 보장 아님.)

### 퀀트 지표 용어 (리포트 읽는 법)
- **Sharpe / Sortino** — 위험(변동성 / 하방변동성) 대비 수익. 높을수록 좋음. *(연율화 — 분봉은 참고용)*
- **Calmar** — CAGR ÷ |최대낙폭|. *(분봉 연율화는 발산 → 리포트엔 n/a 로 표기)*
- **MDD(최대낙폭)** — 직전 고점 대비 최대 하락률(+지속 봉 수). 실패 시 얼마나 아픈지.
- **Profit Factor** — 총이익 ÷ 총손실(>1 이면 이익). **Expectancy** — 트레이드당 평균 수익률.
- **노출도(exposure)** — 전체 봉 중 포지션 보유 비중(자본 효율의 척도).

### 통계적 엄밀함 — "이 백테스트가 정직한가" (`optimize` 가 함께 출력)
그리드서치는 *많이 시도해 고른 최고값*이라 부풀려집니다(선택편향). 그래서 다음을 함께 냅니다:
- **Deflated Sharpe (DSR)** — 시행횟수로 벤치마크를 부풀려 선택편향을 제거한 '진짜 엣지>0' 확률. **≥95% 여야** 신뢰.
- **OOS PSR** — 검증구간 샤프가 진짜 양(+)일 확률 (표본·왜도·첨도 반영).
- **PBO(과최적화 확률, CSCV)** — in-sample 최고 설정이 out-of-sample 에서 중앙값 미만일 확률. **>50% 면 사실상 노이즈 선택**.
- **MinTRL · OOS 트레이드 수** — 표본이 유의성에 충분한지. **트레이드 <30 이면 판정 자체를 보류**.
- `walkforward` 는 **블록 부트스트랩**(자기상관 보존) + **임바고**(train↔test 경계 누수 차단).

> 순수 랜덤 노이즈에 돌리면 in-sample Sharpe 는 높아도 이 지표들이 "가짜"라고 잡아냅니다 — **프레임워크가 당신을 속이지 않게 하는 장치**입니다. (참고: Bailey & López de Prado)

## 실거래 정교화 (robustness)
실제 운영에서 사고를 막기 위한 장치들:
- **장 운영시간 게이팅** — `market-calendar` 로 현재 세션을 판단해 **허용 세션에서만 진입**(`KR_SESSIONS`/`US_SESSIONS`). 미국 정규장의 자정 넘김(밤22:30~새벽05:00)도 정확히 처리.
- **주문 체결 추적** — 전송한 주문을 `get_order` 로 폴링해 `FILLED/CANCELED/REJECTED` 까지 따라가고, **체결 시 슬랙 통지** + **실체결 평단으로 진입가 보정**.
- **중복/반대 주문 방지** — 같은 종목에 추적 중 주문이 있으면 신규 주문 보류(`opposite-pending-order-exists` 예방).
- **유효 포지션 = 실보유 + 미체결 잔량** — 체결 지연 중 중복 진입 방지.
- **실거래 사전검사** — 매수 전 `buying-power`(통화별), 매도 전 `sellable-quantity` 확인(`PRETRADE_CHECKS`).
- **통화 인식 리스크** — 1회 주문금액 한도를 KR(KRW)/US(USD) 분리(`MAX_NOTIONAL_PER_ORDER`/`MAX_NOTIONAL_USD`).
- **청산 우선 원칙** — 쿨다운·일일한도·금액·수량·일일손실 캡은 **진입(BUY)에만** 적용. **손절/익절(SELL)은 막지 않음**(KILL 스위치만 전체 정지).
- **트레이드 원장 & 실현손익** — 체결을 `state/trades.jsonl`(모의는 `paper_trades.jsonl`)에 기록하고 평균원가로 라운드트립 실현손익을 계산. 체결 알림에 실현손익 표기, 재시작해도 오늘 손익 복구.
- **일일 손실限 정지** — 오늘 실현손실이 `MAX_DAILY_LOSS_KRW`/`_USD` 이상이면 **신규 진입만** 중단(청산은 계속). `0`=비활성.
- **위험기반 포지션 사이징(옵션)** — `POSITION_SIZING=risk` 면 ATR 손절폭과 1회 위험예산(`RISK_PER_TRADE_KRW`/`_USD`)으로 수량 산정. 기본은 `fixed`(STRATEGY_LOT 고정).
- **영속 카운터** — 일일 주문 수를 `state/risk.json` 에 저장해 재시작해도 유지.

## 알림 & 하트비트 (Slack / Discord / Telegram)
무인·새벽 운영의 핵심. 봇 시작·종료, **주문 전송/실패**, 루프 예외, KILL 스위치 활성화를 채널로 통지합니다.

- **슬랙(가장 간단)** — 슬랙 앱에서 **Incoming Webhook URL** 하나 발급 → `.env` 의 `SLACK_WEBHOOK_URL` 에 붙이면 끝. 봇 토큰·chat_id 불필요.
- **Discord** — 채널 설정 ▸ 연동 ▸ 웹후크 URL → `DISCORD_WEBHOOK_URL`. (슬랙과 동일 방식)
- **Telegram** — `@BotFather` 토큰 + `chat_id` → `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID`.
- 우선순위 `slack > discord > telegram > console`. 아무것도 없으면 로그로만 출력.
- `python run.py notify` 로 실제 전송 테스트(자격증명 불필요). 같은 에러 폭주는 dedup 으로 디바운스.

### ★ dead-man's-switch (프로세스가 죽으면 알림조차 못 보냄)
봇이 보내는 알림은 **살아있을 때만** 나갑니다. 하드 크래시·OS 멈춤이면 침묵하죠. 그래서 외부 감시를 둡니다:
- [healthchecks.io](https://healthchecks.io) 등에서 ping URL 발급 → `.env` `HEARTBEAT_URL` 에 입력.
- 봇이 `HEARTBEAT_INTERVAL_SEC`(기본 300초)마다 핑 → **핑이 끊기면 그 외부 서비스가 슬랙/이메일로 대신 알림**.
- 즉, "전략 알림"은 봇이, "봇이 죽었다는 알림"은 외부 감시가 담당 — 이 둘을 합쳐야 무인 운영이 완성됩니다.

## 안전장치
- **DRY_RUN** — 실주문 차단(기본 on). 모의 모드도 원장에 실현손익을 기록해 페이퍼 성과를 볼 수 있음.
- **KILL 스위치** — 작업 폴더에 `KILL` 파일 생성 시 즉시 매매 중단 (`type NUL > KILL` / `touch KILL`)
- **리스크 한도** — 일일 주문수·1회 금액·종목당 수량·쿨다운·**일일 실현손실** (.env 에서 조정, 모두 진입 전용)
- **레이트리밋** — 그룹별 초당 한도 + 429 백오프. 약관상 '비정상 부하' 반복은 이용중지/해지 사유이니 한도를 임의로 올리지 마세요.

## 개발 · 테스트 · CI
```bash
pip install -e ".[dev]"
ruff check .          # 린트 + import 정렬
mypy                  # 타입 체크 (bot/)
pytest                # 단위/통합 테스트 136개 (실 API 불필요 — 전부 오프라인)
```
[GitHub Actions](.github/workflows/ci.yml) 가 push/PR 마다 **Python 3.11~3.13** 에서 위 3가지를 돌립니다.
테스트는 지표 수치·전략 신호·리스크 불변식(청산 캡 우회)·원장 실현손익·엔진 세션 전환을 검증합니다.

## 배포 (둘 다 시장 → 사실상 24h)
**`git clone` 으로 배포하면 업데이트가 쉽습니다** — `bash deploy/update.sh` 한 줄로 `git pull` + 의존성 갱신 + 서비스 재시작(launchd/systemd 자동 감지). ZIP 다운로드본은 매번 재다운로드해야 하니 **git 배포를 권장**합니다.
- **서울 리전 클라우드 VM** — `deploy/toss-bot.service` (systemd, 자동재시작). 토스 서버와 레이턴시 최저, 정전·인터넷과 무관.
- **Mac mini 상시구동** — `deploy/com.toss.bot.plist` (launchd + caffeinate). 무료지만 아래 체크리스트 필수.
- Cloudflare Workers·GitHub Actions 는 Cron 최소 간격(1분/5분)·상시루프 불가로 **단타에 부적합**.

### Mac mini 에서 24시간 돌릴 때 — 결론과 체크리스트
**결론: 하드웨어는 전혀 문제없음.** 애플실리콘 Mac mini 는 유휴 ~5–10W로 수년간 상시구동에 적합한 기기입니다.
문제는 하드웨어가 아니라 **macOS 운영 설정**이며, 아래만 잡으면 안정적으로 돌아갑니다. (특히 ★ 항목은 새벽 미국장에서 봇이 조용히 죽는 주범)

> 🚀 **한 줄 자동 셋업**: 맥미니에서 `git clone`(권장) 후 `bash deploy/setup_macmini.sh` 실행 →
> venv·의존성·logs·pmset(1·3번)·launchd(4번)를 자동 처리하고, **사람만 할 수 있는 나머지(2·5번, .env, FileVault)** 를 안내합니다.
> 아래 8개는 그 스크립트가 무엇을 자동/수동으로 처리하는지에 대한 상세 설명입니다.

1. **잠자기 방지** — `sudo pmset -a sleep 0` + (plist 의 `caffeinate -i`). 시스템 설정 ▸ 에너지에서 "디스플레이 꺼져도 잠자기 방지" 체크.
2. ★ **자동 업데이트 재부팅 끄기** — 시스템 설정 ▸ 일반 ▸ 소프트웨어 업데이트 ▸ 자동 업데이트에서 **"macOS 업데이트 자동 설치" 해제**. 안 그러면 새벽에 OS가 재부팅해 미국장 도중 봇이 죽습니다.
3. **정전 후 자동 부팅** — `sudo pmset -a autorestart 1` (전원 복구 시 자동 켜짐).
4. **재부팅 후 자동 실행** — LaunchAgent 는 *로그인 후* 실행됨. 무인 복구하려면 **자동 로그인 ON** 하거나, plist 를 `/Library/LaunchDaemons` 에 두고 `<key>UserName</key>` 추가(LaunchDaemon = 로그인 불필요).
5. ★ **FileVault 주의** — FileVault 켜면 재부팅 시 디스크 잠금 해제 비밀번호를 물어서 **무인 자동 부팅이 막힙니다**(autorestart 와 충돌). 무인 운영하려면 FileVault 끄거나(=`.env` 시크릿이 평문) 트레이드오프를 인지하세요.
6. **시계 정확도** — 시스템 설정에서 날짜·시간 자동 ON (개장 09:00–09:10 피크 레이트·타임스탬프 정확도용). 코드의 KST 판정은 zoneinfo 로 독립적이지만 시스템 클럭이 틀어지면 의미 없음.
7. **네트워크/전원 복원력** — 가정용 인터넷·전기는 끊길 수 있음. (a) **유선 이더넷** 권장, (b) 공유기+미니를 **UPS**에 연결 권장, (c) 봇은 네트워크 끊겨도 재시도하고 복구 시 startup_sync 로 상태 재동기화함.
8. ★ **헬스체크 알림** — 무인·새벽 운영의 핵심. **구현됨**: 슬랙/디스코드/텔레그램 알림 + 외부 dead-man's-switch(위 "알림 & 하트비트" 절). `.env` 에 `SLACK_WEBHOOK_URL` + `HEARTBEAT_URL` 만 채우면 됨.

**언제 클라우드 VM 이 나은가:** 집 전기·인터넷이 불안정하거나, 한국 밖에 있어 레이턴시가 크거나, "절대 안 죽어야" 하는 운영이면 서울 리전 VM. 그 외 한국 가정 + 위 8개 설정이면 Mac mini 로 충분합니다.

## 실거래 전환 체크리스트
1. `discover` 로 응답 필드 확정 → 클라이언트 매핑 수정
2. DRY_RUN 으로 며칠 로그 관찰(신호·거부 사유 확인)
3. 리스크 한도를 보수적으로 (수량 1주, 소액)
4. `DRY_RUN=false` 전환 후 **소액 1주**로 실주문 1건 검증
5. 점진적으로 확대

## 라이선스 · 고지
- **라이선스**: [MIT](LICENSE). 자유롭게 쓰되 **무보증(AS IS)** — 투자 손실을 포함한 모든 책임은 이용자에게 있습니다.
- 본 저장소는 **토스증권과 무관한 개인 프로젝트**이며, 토스의 후원·인증을 받지 않았습니다.
- **시세·시장 데이터를 재배포하지 않습니다.** 각자 발급한 키로 **본인 계좌 매매**에만 사용하세요.
- 토스 Open API 이용약관을 준수하세요 — 비정상 부하 반복은 이용중지·해지 사유이며, 시세의 재배포·상업적 이용은 금지됩니다. 레이트리밋(`bot/ratelimit.py`)을 임의로 상향하지 마세요.
- API 스펙 원문은 [토스 공식 문서](https://openapi.tossinvest.com/openapi-docs)를 참조하세요(이 저장소에 미포함).
