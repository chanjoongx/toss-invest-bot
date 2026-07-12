#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# 맥미니 24시간 봇 자동 셋업 (한 번만 실행).
#   1) git clone https://github.com/chanjoongx/toss-invest-bot.git   (권장 — 이후 업데이트가 쉬움)
#      또는 이 폴더를 맥미니로 복사
#   2) cd 프로젝트루트 → bash deploy/setup_macmini.sh   실행
#   ▶ 이후 업데이트:  bash deploy/update.sh   (git pull + 의존성 + 재시작)
#
# 이 스크립트가 자동으로 하는 일:
#   - 파이썬 venv 생성 + 의존성 설치
#   - logs 폴더 생성
#   - pmset: 잠자기 끄기 + 정전 후 자동부팅 (sudo 필요 → 암호 물어봄)
#   - launchd LaunchAgent(.plist) 생성·등록 (caffeinate + 자동재시작)
#
# 자동화할 수 없어 '사람이 직접' 해야 하는 것(스크립트 끝에 다시 안내):
#   - .env 채우기(API 키/슬랙 웹후크)  · 자동 업데이트 재부팅 끄기
#   - (무인 재부팅 원하면) 자동 로그인 켜기 · FileVault 결정
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
PY_BIN="$PROJECT_DIR/.venv/bin/python"
USER_NAME="$(whoami)"
PLIST_LABEL="com.toss.bot"
PLIST_PATH="$HOME/Library/LaunchAgents/$PLIST_LABEL.plist"

echo "▶ 프로젝트: $PROJECT_DIR  (사용자: $USER_NAME)"

# 0) macOS 확인
if [[ "$(uname)" != "Darwin" ]]; then
  echo "✖ 이 스크립트는 macOS(맥미니) 전용입니다."; exit 1
fi

# 1) venv + 의존성
echo "▶ [1/4] 파이썬 가상환경 + 의존성 설치"
if [[ ! -d "$PROJECT_DIR/.venv" ]]; then
  python3 -m venv "$PROJECT_DIR/.venv"
fi
"$PY_BIN" -m pip install --quiet --upgrade pip
"$PY_BIN" -m pip install --quiet -r "$PROJECT_DIR/requirements.txt"
echo "  ✓ 설치 완료"

# 2) logs 폴더
mkdir -p "$PROJECT_DIR/logs"

# 3) pmset (sudo)
echo "▶ [2/4] 전원 설정(pmset) — 잠자기 끄기 + 정전 후 자동부팅 (sudo 암호가 필요할 수 있음)"
if sudo -v 2>/dev/null; then
  sudo pmset -a sleep 0 || true          # 시스템 잠자기 끔
  sudo pmset -a autorestart 1 || true    # 정전 복구 시 자동 켜짐
  sudo pmset -a powernap 0 || true       # 파워냅 끔
  echo "  ✓ pmset 적용됨"
else
  echo "  ⚠ sudo 권한이 없어 pmset 건너뜀 — 나중에 수동 실행:"
  echo "      sudo pmset -a sleep 0 autorestart 1 powernap 0"
fi

# 4) launchd LaunchAgent 생성·등록
echo "▶ [3/4] launchd 등록 (caffeinate + 자동재시작)"
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST_PATH" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0">
<dict>
  <key>Label</key>            <string>$PLIST_LABEL</string>
  <key>WorkingDirectory</key> <string>$PROJECT_DIR</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/caffeinate</string>
    <string>-i</string>
    <string>$PY_BIN</string>
    <string>run.py</string>
  </array>
  <key>RunAtLoad</key>          <true/>
  <key>KeepAlive</key>          <true/>
  <key>ThrottleInterval</key>   <integer>10</integer>
  <key>ProcessType</key>        <string>Interactive</string>
  <key>StandardOutPath</key>    <string>$PROJECT_DIR/logs/bot.out</string>
  <key>StandardErrorPath</key>  <string>$PROJECT_DIR/logs/bot.err</string>
</dict>
</plist>
PLIST
launchctl unload "$PLIST_PATH" 2>/dev/null || true
echo "  ✓ plist 생성: $PLIST_PATH"

echo "▶ [4/4] 셋업 완료"
cat <<TODO

──────────────────────────────────────────────────────────────
✅ 자동 부분 완료. 이제 '사람만 할 수 있는' 마무리만 남았습니다:

1) .env 채우기 (필수)
     cp .env.example .env  &&  nano .env
     - TOSS_CLIENT_ID / TOSS_CLIENT_SECRET (발급한 값)
     - TOSS_ACCOUNT_SEQ   → 먼저:  $PY_BIN run.py accounts  로 확인
     - SLACK_WEBHOOK_URL  (슬랙 알림)
     - HEARTBEAT_URL      (healthchecks.io, 선택이지만 권장)
     - DRY_RUN=true 로 먼저 검증!

2) 알림/계좌/전략 점검
     $PY_BIN run.py notify              # 슬랙에 테스트 메시지
     $PY_BIN run.py backtest 005930 1m 500   # 전략 백테스트

3) ★ 자동 업데이트 재부팅 끄기 (새벽에 봇이 죽는 주범)
     시스템 설정 ▸ 일반 ▸ 소프트웨어 업데이트 ▸ 자동 업데이트
       → "macOS 업데이트 자동 설치" 끄기

4) (무인 재부팅까지 원하면)
     - 시스템 설정 ▸ 사용자 및 그룹 ▸ 자동 로그인 켜기
     - FileVault 는 켜면 부팅 시 암호를 물어 무인 자동부팅을 막음(README 참고)

준비되면 봇 시작:
     launchctl load -w "$PLIST_PATH"
     tail -f "$PROJECT_DIR/logs/bot.out"     # 로그 보기
중지:
     launchctl unload "$PLIST_PATH"  (그리고 KILL 스위치: touch "$PROJECT_DIR/KILL")
──────────────────────────────────────────────────────────────
TODO
