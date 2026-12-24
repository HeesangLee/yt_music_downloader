#!/bin/bash
# Mac 더블클릭 실행: venv 생성 → requirements 설치 → app.py
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
  echo "[오류] python3가 없습니다. https://www.python.org 에서 Python 3.10 이상을 설치하세요."
  read -n 1 -s -r -p "아무 키나 누르면 닫힙니다..."; exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "[준비] 가상환경(.venv) 생성 중..."
  python3 -m venv .venv || { echo "[오류] venv 생성 실패"; read -n 1 -s -r; exit 1; }
fi

echo "[준비] 패키지 설치/확인 중..."
.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt \
  || echo "[경고] 패키지 설치 중 오류. 계속 진행합니다."

.venv/bin/python app.py "$@"
status=$?
if [ $status -ne 0 ]; then
  read -n 1 -s -r -p "오류로 종료됐습니다. 아무 키나 누르면 닫힙니다..."
fi
exit $status
