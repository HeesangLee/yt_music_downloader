# 유튜브 음원 다운로더

유튜브 링크를 넣으면 MP3(제목·아티스트 태그, 앨범아트 포함)로 저장하는 개인용 도구입니다.
크롬에서 열리는 로컬 웹 페이지(127.0.0.1)로 동작하며, 외부에서는 접속할 수 없습니다.

> 본인 콘텐츠 또는 다운로드가 허용된 콘텐츠(예: 크리에이티브 커먼즈)에만 사용하세요.

## 필요한 것
- Python 3.10 이상
- ffmpeg (없으면 첫 실행 때 자동 설치를 시도합니다)
- deno — yt-dlp가 유튜브 처리에 쓰는 JS 런타임. ffmpeg처럼 첫 실행 때 자동 설치를 시도합니다.
  없어도 대부분 동작하지만 일부 영상에서 형식이 빠지거나 실패할 수 있습니다. 상단 상태 표시줄에 감지 여부가 나옵니다.
  (수동 설치: Mac `brew install deno`, Windows `winget install DenoLand.Deno`)

## Mac에서 실행
1. 처음 한 번만 터미널에서 실행 권한을 줍니다.
   ```bash
   chmod +x run.command
   ```
2. Finder에서 `run.command`를 더블클릭합니다.
   - 처음에는 `.venv` 생성과 패키지 설치로 1~2분 걸립니다.
   - ffmpeg·deno가 없으면 Homebrew로 설치합니다. Homebrew가 없으면 설치하지 않고 안내만 합니다.
   - "확인되지 않은 개발자" 경고가 나오면: 우클릭 → 열기.
3. 크롬이 자동으로 열립니다. 닫으려면 터미널 창에서 `Ctrl+C`.

## Windows에서 실행
1. Python 설치 시 **"Add python.exe to PATH"** 를 체크합니다.
2. `run.bat`을 더블클릭합니다.
   - ffmpeg·deno가 없으면 `winget install Gyan.FFmpeg` / `winget install DenoLand.Deno`로 설치합니다.
   - 설치 직후에는 PATH가 반영되지 않을 수 있는데, 일반 설치 위치를 추가로 찾습니다. 그래도 못 찾으면 한 번 재시작하세요.

## 사용법
### 제목으로 검색해서 받기
- 맨 위 검색창에 제목(예: 가수 이름 + 곡 제목)을 넣고 Enter.
- 결과에서 원하는 곡을 체크(행 아무 곳이나 클릭)하고 **선택 항목 다운로드**. 아래 음질·저장 폴더 설정이 그대로 적용됩니다.
- 라이브·커버·긴 모음 영상이 섞여 나오니 채널명과 길이를 보고 고르세요. **10분 넘는 영상 숨기기**로 긴 영상을 뺄 수 있습니다.
- **더 보기**로 10개씩 더 불러옵니다.

### 링크로 받기
- 링크를 한 줄에 하나씩 붙여넣고 **다운로드**. 빈 줄·중복은 자동 제거되고, 유튜브 링크가 아닌 줄은 제외됩니다.
  - 지원: `youtube.com/watch`, `youtu.be`, `music.youtube.com`, `youtube.com/playlist`, `youtube.com/shorts`
- **재생목록 전체 받기**: 해제(기본)면 `watch?v=...&list=...` 링크도 그 한 곡만 받습니다.
- 같은 이름의 MP3가 이미 있으면 받지 않고 "건너뜀(이미 있음)"으로 표시합니다.
- 파일명의 `: ? / " |` 같은 문자는 비슷한 전각 문자(`：？⧸＂｜`)로 바뀌어 Mac/Windows 모두에서 저장됩니다.
- 저장 폴더는 **폴더 선택…** 버튼으로 고르거나(Mac: Finder 선택 창, Windows: 폴더 찾아보기 창) 경로를 직접 입력합니다.
  선택 창이 브라우저 뒤에 뜨면 Dock/작업 표시줄을 확인하세요.
- 음질·저장 폴더는 `config.json`에 저장되어 다음 실행 때 복원됩니다.
- 실패가 늘면 상단의 **yt-dlp 업데이트**를 누르고 프로그램을 재시작하세요. 유튜브가 자주 바뀌어서 대부분 이걸로 해결됩니다.

## 실행 옵션
```bash
python app.py --no-install   # ffmpeg·deno 자동 설치 시도 안 함
python app.py --no-browser   # 브라우저 자동으로 안 열기
python app.py --port 5005    # 포트 지정 (기본: 5000~5010 중 빈 포트)
```
macOS는 AirPlay 수신기가 5000번 포트를 쓰기 때문에 보통 5001번으로 열립니다.

## 회사망(SSL 검사) 환경
- pip(24.2 이상)와 이 프로그램은 `truststore`로 **OS 인증서 저장소**를 사용합니다. 회사가 배포한 루트 인증서가
  OS에 설치돼 있으면 별도 설정 없이 동작합니다.
- 그래도 "SSL 인증서 오류"가 계속되면 최후의 수단으로 `config.json`의 `"no_check_certificate": true`
  (인증서 검증 끔, 보안상 권장하지 않음)로 바꾸고 재시작하세요.
- 패키지 설치 자체가 막히면 `pip install --trusted-host pypi.org --trusted-host files.pythonhosted.org -r requirements.txt`.

## 파일 구성
| 파일 | 역할 |
|---|---|
| `app.py` | 진입점: 의존성 확인 → 서버 시작 → 크롬 열기, API |
| `downloader.py` | yt-dlp 래퍼, 작업 큐(백그라운드 스레드, 순차 처리), 진행 상태, 설정, 오류 메시지 한국어화 |
| `platform_utils.py` | OS별 분기 코드 전부 (폴더 열기, 크롬 경로, ffmpeg·deno 탐색/설치) |
| `setup_check.py` | 파이썬 패키지·ffmpeg·deno 점검/자동 설치 |
| `templates/`, `static/` | GUI (순수 HTML/CSS/JS) |
| `run.command` / `run.bat` | 더블클릭 실행 (venv 생성 → 패키지 설치 → 실행) |
