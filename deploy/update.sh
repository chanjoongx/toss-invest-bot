#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# 봇 업데이트 (git clone 배포용): git pull → 의존성 갱신 → 서비스 재시작.
#   프로젝트 루트에서:  bash deploy/update.sh
# ZIP 다운로드본이 아니라 `git clone` 으로 받았을 때만 동작합니다(권장 배포 방식).
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DIR"

if [[ ! -d .git ]]; then
  echo "✖ git 저장소가 아닙니다. ZIP 다운로드본은 재다운로드가 필요합니다."
  echo "  권장: git clone https://github.com/chanjoongx/toss-invest-bot.git 로 다시 배포하세요."
  exit 1
fi

echo "▶ [1/3] git pull"
git pull --ff-only

echo "▶ [2/3] 의존성 갱신"
PY="$DIR/.venv/bin/python"
[[ -x "$PY" ]] || PY="python3"
"$PY" -m pip install --quiet --upgrade -r requirements.txt

echo "▶ [3/3] 서비스 재시작 (launchd/systemd 자동 감지)"
PLIST="$HOME/Library/LaunchAgents/com.toss.bot.plist"
if command -v launchctl >/dev/null 2>&1 && [[ -f "$PLIST" ]]; then
  launchctl unload "$PLIST" 2>/dev/null || true
  launchctl load -w "$PLIST"
  echo "  ✓ launchd 재시작"
elif command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files 2>/dev/null | grep -q '^toss-bot'; then
  sudo systemctl restart toss-bot
  echo "  ✓ systemd 재시작"
else
  echo "  ⚠ 실행 서비스 자동감지 실패 — 수동 재시작하세요."
fi
echo "✓ 업데이트 완료 ($(git rev-parse --short HEAD))"
