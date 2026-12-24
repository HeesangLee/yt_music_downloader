# 유튜브 음원 다운로더 구현 지시서

## 0. 개요
- 유튜브 링크를 입력하면 MP3로 저장하는 개인용 도구
- GUI는 크롬에서 여는 로컬 웹 페이지 (Flask 서버 + HTML/JS)
- 개발 환경: macOS (Apple Silicon), Python 3
- **Windows에서도 동일하게 동작해야 함** (회사 PC, 회사망 SSL 검사 환경 가능성 있음)
- 사용 범위: 본인 콘텐츠 또는 다운로드가 허용된 콘텐츠

## 1. 기술 스택
- Python 3.10+
- Flask (localhost 서버)
- yt-dlp (다운로드), ffmpeg (MP3 변환)
- 프론트엔드: 순수 HTML/CSS/JS 한 페이지 (빌드 도구 없이)
- 진행률 전달: 폴링(`/api/status`) 방식 — 단순하고 크로스플랫폼 안정적

## 2. 폴더 구조
```
yt_music_downloader/
├── SPEC.md
├── README.md            # 설치·실행 방법 (Mac / Windows)
├── requirements.txt     # 버전 고정
├── app.py               # 진입점: 의존성 확인 → 서버 시작 → 크롬 열기
├── downloader.py        # yt-dlp 래퍼, 작업 큐, 진행 상태 관리
├── platform_utils.py    # OS별 코드 전부 여기 (폴더 열기, 크롬 경로, ffmpeg 설치)
├── setup_check.py       # 의존성 자동 설치/점검
├── config.json          # 사용자 설정 (첫 실행 시 생성, git 제외)
├── templates/index.html
├── static/app.js
├── static/style.css
├── run.command          # Mac 더블클릭 실행
└── run.bat              # Windows 더블클릭 실행
```

## 3. 기능 요구사항 (1단계)

### 3.1 입력
- 링크 여러 개 입력 (줄바꿈 구분), 빈 줄·중복 자동 제거
- 유튜브 URL 형식 검증 (youtube.com/watch, youtu.be, music.youtube.com, playlist)
- "재생목록 전체 받기" 체크박스 (기본 해제 → `noplaylist=True`)

### 3.2 옵션
- 음질: 128 / 192 / 320 kbps (기본 192)
- 저장 폴더: 기본 `Path.home() / "Downloads" / "yt_mp3"`, 텍스트 입력 또는 "폴더 선택…" 버튼(OS 대화상자)으로 변경
- 설정은 `config.json`에 저장, 다음 실행 시 복원

### 3.3 다운로드 처리
- 백그라운드 스레드에서 순차 처리 (동시 1개, 서버 응답 막지 않기)
- yt-dlp 옵션:
  - `format: bestaudio/best`
  - postprocessors: FFmpegExtractAudio(mp3, 선택 음질), FFmpegMetadata, EmbedThumbnail
  - `writethumbnail: True`
  - `windowsfilenames: True` (OS 무관하게 항상)
  - `outtmpl: "%(title)s.%(ext)s"`
  - `ffmpeg_location`: 설정에 경로가 있으면 사용
- 이미 같은 이름의 mp3가 있으면 건너뛰고 "이미 있음" 표시
- 한 곡 실패해도 나머지 계속 진행

### 3.4 진행 표시 (GUI)
- 곡별 행: 제목(가져오기 전엔 URL), 상태, 진행률 바, 속도
- 상태값: 대기 / 다운로드 중 / 변환 중 / 합치는 중 / 완료 / 실패 / 건너뜀 / 취소됨
- 취소(추가): 항목별 "취소"와 "전체 취소". 대기 중이면 즉시, 받는 중이면 멈춘 뒤 다음 항목으로 진행. 변환 중이면 현재 단계가 끝난 뒤 멈춤
- 받는 중인 파일은 저장 폴더 안 임시 폴더(`.ytmd-…`)에 두고 완성본만 옮김. 취소·실패 시 임시 폴더만 삭제
- 실패 시 사유를 사람이 읽을 수 있는 한국어로 표시 (예: 비공개 영상, 연령 제한, 네트워크 오류, ffmpeg 없음)
- 전체 완료 후 "폴더 열기" 버튼

### 3.5 기타 GUI
- 상단 상태 표시줄: yt-dlp 버전, ffmpeg 감지 여부
- "yt-dlp 업데이트" 버튼 (`pip install -U yt-dlp` 실행 후 결과 표시)
- ffmpeg 미감지 시 경고 배너 + 경로 직접 지정 입력칸

### 3.6 제목 검색 (추가, 2026-11-15)
- 검색창에 제목 입력 → yt-dlp `ytsearch`로 목록만 가져옴 (API 키 불필요, 영상은 받지 않음)
- 결과 10개씩, "더 보기"로 추가 (최대 10페이지): 썸네일, 제목, 채널, 조회수, 길이 표시
- 체크한 항목을 "선택 항목 다운로드"로 기존 대기열에 추가 (현재 음질·저장 폴더 사용, 재생목록 아님)
- 라이브/예정 방송은 선택 불가, "10분 넘는 영상 숨기기" 필터, 추가한 항목엔 "대기열에 추가됨" 표시

### 3.7 앱 자동 업데이트 (추가, 2026-12-24)
- 실행 시 GitHub `main`의 `VERSION`과 비교. 기본은 GUI에서 사용자 확인 후 설치, `auto_update` 옵션을 켜면 시작할 때 바로 설치
- 실행 중에도 1시간마다 확인해 알림 표시. "업데이트 확인" 버튼은 확인 → 사용자 동의 → 설치 → 재시작까지 진행
- 폴더의 파일이 실행 중인 버전보다 이미 새 버전이면 설치 없이 재시작만 함
- git 폴더는 fast-forward만(수정된 파일이 있으면 중단), ZIP 폴더는 검증 후 파일 교체(실패 시 되돌림)
- 설치 후 requirements 재설치 → 같은 포트로 재시작 → 페이지 새로고침

### 3.8 영상(MP4) 다운로드 (추가, 2026-12-24)
- 형식 선택: 음원 MP3(기본) / 영상 MP4. 화질 720p / 1080p(기본) / 최고 화질
- 고른 화질 이하 최고 화질, 같은 화질이면 H.264 + AAC 우선. 재인코딩 없이 ffmpeg로 합침
- 화질 등급은 가로·세로를 함께 보고 계산 (1920x804, 1080x1920도 1080p)
- 파일명 `제목 [실제 화질].mp4`, 진행률은 영상+소리 합산, 상태값 "합치는 중" 추가

### 3.9 검색 결과 미리보기 재생 (추가, 2026-12-24)
- 검색 결과의 ▶ → 화면 오른쪽 아래에 유튜브 공식 플레이어(IFrame API)로 재생. 파일은 저장하지 않음
- 유튜브 약관에 따라 플레이어 화면을 숨기지 않음. 외부 재생이 막힌 영상은 안내와 "유튜브에서 열기" 제공
- 유튜브 스크립트는 처음 재생할 때만 불러옴

## 4. 의존성 자동 설치 (setup_check.py)
실행 순서 (app.py 시작 시):
1. Python 패키지(flask, yt-dlp) 확인 → 없으면 `sys.executable -m pip install` 로 설치
2. ffmpeg 확인 (`shutil.which` → 설정의 경로 순)
3. 없으면 설치 시도:
   - Mac: `brew` 있으면 `brew install ffmpeg`, brew 없으면 설치하지 말고 안내만
   - Windows: `winget install Gyan.FFmpeg --source winget --accept-package-agreements --accept-source-agreements`
4. 설치 실패해도 프로그램은 실행 → GUI에서 경고 배너와 수동 설치 안내 표시
- 설치 과정은 콘솔에 한국어로 진행 상황 출력
- winget 설치 직후엔 PATH가 현재 프로세스에 반영 안 됨 → 일반 설치 경로를 추가로 탐색하거나 재시작 안내

## 5. 크로스플랫폼 규칙
| 항목 | 처리 |
|---|---|
| 경로 | `pathlib.Path`만 사용, 문자열 조합 금지 |
| 폴더 열기 | Mac `open`, Windows `os.startfile` |
| 크롬 실행 | Mac `/Applications/Google Chrome.app`, Windows `Program Files`·`Program Files (x86)`·`LOCALAPPDATA` 탐색 → 없으면 `webbrowser.open` |
| 파일 인코딩 | 모든 파일 읽기/쓰기 `encoding="utf-8"` 명시 |
| 콘솔 출력 | Windows 한글 깨짐 방지: `sys.stdout.reconfigure(encoding="utf-8")` |
| 하위 프로세스 | `subprocess.run([...])` 리스트 형식, `shell=True` 금지 |
| OS 분기 | `platform.system()` 사용, 분기 코드는 platform_utils.py에만 |

## 6. 실행 스크립트
- `run.command` (Mac): 스크립트 폴더로 이동 → `.venv` 없으면 `python3 -m venv .venv` 생성 → requirements 설치 → `python app.py`
- `run.bat` (Windows): 동일 흐름, `py -3` 우선 → 없으면 `python`; `chcp 65001`로 UTF-8 설정
- Mac은 `chmod +x run.command` 필요 (README에 명시)

## 7. 서버
- 포트 5000, 사용 중이면 5001~5010 순차 시도
- `host="127.0.0.1"` 고정 (외부 접속 차단)
- API:
  - `GET /` — GUI
  - `POST /api/download` — {urls, format, quality, video_quality, out_dir, playlist}
  - `GET /api/status` — 작업 목록과 진행 상태
  - `GET /api/env` — yt-dlp 버전, ffmpeg 경로/감지 여부
  - `POST /api/cancel` — {id} 또는 {all: true} 다운로드 취소 (추가)
  - `POST /api/open-folder`
  - `POST /api/update-ytdlp`
  - `POST /api/config` — 설정 저장
  - `POST /api/search` — {q, page} 제목 검색 (3.6, 추가)
  - `GET /api/app-update`, `POST /api/app-update/check`, `POST /api/app-update/apply` — 앱 업데이트 (3.7, 추가)
  - `POST /api/choose-folder` — OS 폴더 선택 창을 띄우고 고른 경로 반환 (추가)
- 서버 시작 1초 후 크롬으로 페이지 자동 열기

## 8. 완료 기준 (테스트)
- [ ] Mac: `run.command` 더블클릭으로 venv 생성부터 크롬 열림까지 동작
- [ ] 단일 링크 → MP3 생성, 제목 태그·앨범아트 포함
- [ ] 여러 링크 동시 입력 시 순차 처리, 하나 실패해도 나머지 완료
- [ ] 잘못된 URL은 입력 단계에서 걸러짐
- [ ] 음질 320 선택 시 실제 비트레이트 확인 (ffprobe)
- [ ] 설정이 재실행 후 유지됨
- [ ] ffmpeg 경로를 일부러 못 찾게 했을 때 경고 배너 표시, 크래시 없음
- [ ] 특수문자(`: ? / " |`) 포함 제목도 파일 저장 성공
- [ ] Windows 호환은 코드 리뷰로 5장 규칙 준수 확인 (실기 테스트는 회사 PC에서 별도)

## 9. 2단계 (이번 범위 아님)
- 크롬 확장: 유튜브 페이지 버튼 → 현재 탭 URL을 로컬 서버로 전송
- 다운로드 기록(SQLite), 중복 다운로드 방지
