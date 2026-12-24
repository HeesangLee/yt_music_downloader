"""OS별 분기 코드는 전부 이 파일에만 둔다."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

SYSTEM = platform.system()  # "Darwin" / "Windows" / "Linux"
IS_MAC = SYSTEM == "Darwin"
IS_WINDOWS = SYSTEM == "Windows"


def setup_console_encoding() -> None:
    """Windows 콘솔 한글 깨짐 방지."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def subprocess_kwargs() -> dict:
    """Windows에서 하위 프로세스가 콘솔 창을 새로 띄우지 않게."""
    if IS_WINDOWS:
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def ffmpeg_exe_name() -> str:
    return "ffmpeg.exe" if IS_WINDOWS else "ffmpeg"


def ffprobe_exe_name() -> str:
    return "ffprobe.exe" if IS_WINDOWS else "ffprobe"


def ffmpeg_extra_candidates() -> list[Path]:
    """PATH에 없을 때 추가로 탐색할 일반 설치 위치 (winget 직후 PATH 미반영 대응)."""
    exe = ffmpeg_exe_name()
    cands: list[Path] = []
    if IS_WINDOWS:
        local = os.environ.get("LOCALAPPDATA")
        if local:
            winget = Path(local) / "Microsoft" / "WinGet"
            cands.append(winget / "Links" / exe)
            pkgs = winget / "Packages"
            if pkgs.is_dir():
                for pkg in sorted(pkgs.glob("Gyan.FFmpeg*")):
                    cands.extend(sorted(pkg.glob(f"*/bin/{exe}"), reverse=True))
        for env in ("ProgramFiles", "ProgramFiles(x86)"):
            base = os.environ.get(env)
            if base:
                cands.append(Path(base) / "ffmpeg" / "bin" / exe)
        cands.append(Path("C:/ffmpeg/bin") / exe)
    elif IS_MAC:
        cands += [Path("/opt/homebrew/bin") / exe, Path("/usr/local/bin") / exe]
    else:
        cands += [Path("/usr/bin") / exe, Path("/usr/local/bin") / exe]
    return cands


def _find_brew() -> str | None:
    return shutil.which("brew") or next(
        (str(p) for p in (Path("/opt/homebrew/bin/brew"), Path("/usr/local/bin/brew")) if p.exists()),
        None,
    )


def _install_package(name: str, brew_formula: str, winget_id: str, manual: str) -> tuple[bool, str]:
    """brew(Mac) / winget(Windows)으로 설치 시도. (성공 여부, 메시지)"""
    if IS_MAC:
        brew = _find_brew()
        if not brew:
            return False, (
                f"Homebrew가 없어 {name}를 자동 설치하지 않았습니다.\n"
                f"  1) https://brew.sh 에서 Homebrew 설치 후  2) 터미널에서 'brew install {brew_formula}' 실행"
            )
        print(f"[설치] brew install {brew_formula} 실행 중... (수 분 걸릴 수 있음)", flush=True)
        # 자동 업데이트/정리(사용자 캐시 삭제)를 끄고 해당 패키지만 설치
        env = {**os.environ, "HOMEBREW_NO_INSTALL_CLEANUP": "1", "HOMEBREW_NO_AUTO_UPDATE": "1"}
        r = subprocess.run([brew, "install", brew_formula], env=env)
        if r.returncode == 0:
            return True, f"brew로 {name} 설치 완료"
        return False, f"brew install {brew_formula} 실패. 터미널에서 직접 실행해 보세요."

    if IS_WINDOWS:
        winget = shutil.which("winget")
        if not winget:
            return False, f"winget이 없어 {name}를 자동 설치하지 못했습니다.\n  {manual}"
        print(f"[설치] winget으로 {name} 설치 중... (수 분 걸릴 수 있음)", flush=True)
        r = subprocess.run([
            winget, "install", winget_id, "--source", "winget",
            "--accept-package-agreements", "--accept-source-agreements",
        ])
        if r.returncode == 0:
            return True, f"winget으로 {name} 설치 완료 (PATH 반영이 안 되면 프로그램을 재시작하세요)"
        return False, f"winget 설치 실패. {manual}"

    return False, f"이 OS에서는 자동 설치를 지원하지 않습니다. 패키지 관리자로 {name}를 설치하세요."


def install_ffmpeg() -> tuple[bool, str]:
    return _install_package(
        "ffmpeg", "ffmpeg", "Gyan.FFmpeg",
        "https://www.gyan.dev/ffmpeg/builds/ 에서 받아 압축을 풀고, GUI에서 ffmpeg.exe 경로를 지정하세요.")


# ---- deno: yt-dlp가 유튜브 처리(JS 챌린지)에 쓰는 JavaScript 런타임 (선택이지만 권장)
def deno_exe_name() -> str:
    return "deno.exe" if IS_WINDOWS else "deno"


def deno_extra_candidates() -> list[Path]:
    exe = deno_exe_name()
    cands = [Path.home() / ".deno" / "bin" / exe]  # 공식 설치 스크립트 위치
    if IS_WINDOWS:
        local = os.environ.get("LOCALAPPDATA")
        if local:
            winget = Path(local) / "Microsoft" / "WinGet"
            cands.append(winget / "Links" / exe)
            pkgs = winget / "Packages"
            if pkgs.is_dir():
                for pkg in sorted(pkgs.glob("DenoLand.Deno*")):
                    cands.append(pkg / exe)
                    cands.extend(sorted(pkg.glob(f"*/{exe}")))
    elif IS_MAC:
        cands += [Path("/opt/homebrew/bin") / exe, Path("/usr/local/bin") / exe]
    else:
        cands += [Path("/usr/bin") / exe, Path("/usr/local/bin") / exe]
    return cands


def install_deno() -> tuple[bool, str]:
    return _install_package("deno", "deno", "DenoLand.Deno",
                            "https://deno.com 에서 설치 후 프로그램을 재시작하세요.")


def deno_manual_hint() -> str:
    if IS_MAC:
        return "터미널에서 'brew install deno' 실행 후 재시작하세요."
    if IS_WINDOWS:
        return "명령 프롬프트에서 'winget install DenoLand.Deno' 실행 후 재시작하세요."
    return "https://deno.com 에서 deno를 설치한 뒤 재시작하세요."


def ffmpeg_manual_hint() -> str:
    if IS_MAC:
        return "터미널에서 'brew install ffmpeg' 실행 후 프로그램을 재시작하거나, 아래에 ffmpeg 경로를 입력하세요."
    if IS_WINDOWS:
        return ("명령 프롬프트에서 'winget install Gyan.FFmpeg' 실행 후 재시작하거나, "
                "아래에 ffmpeg.exe 경로(또는 bin 폴더)를 입력하세요.")
    return "패키지 관리자로 ffmpeg를 설치하거나, 아래에 ffmpeg 경로를 입력하세요."


def open_folder(path: Path) -> None:
    path = Path(path)
    if IS_MAC:
        subprocess.run(["open", str(path)], check=False)
    elif IS_WINDOWS:
        os.startfile(str(path))  # type: ignore[attr-defined]
    else:
        subprocess.run(["xdg-open", str(path)], check=False)


def find_chrome() -> Path | None:
    cands: list[Path] = []
    if IS_MAC:
        cands.append(Path("/Applications/Google Chrome.app"))
        cands.append(Path.home() / "Applications" / "Google Chrome.app")
    elif IS_WINDOWS:
        for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(env)
            if base:
                cands.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
    else:
        for name in ("google-chrome", "google-chrome-stable", "chromium"):
            found = shutil.which(name)
            if found:
                cands.append(Path(found))
    return next((c for c in cands if c.exists()), None)


def open_in_browser(url: str) -> None:
    """크롬으로 열고, 없으면 기본 브라우저."""
    chrome = find_chrome()
    try:
        if chrome and IS_MAC:
            subprocess.Popen(["open", "-a", str(chrome), url])
            return
        if chrome:
            subprocess.Popen([str(chrome), url], **subprocess_kwargs())
            return
    except OSError:
        pass
    webbrowser.open(url)


# ---- 폴더 선택 대화상자 (브라우저는 보안상 실제 경로를 알려주지 않으므로 OS 대화상자를 서버에서 띄운다)
_MAC_CHOOSE_FOLDER = [
    "on run argv",
    "activate",  # 대화상자를 브라우저 앞으로
    "set p to choose folder with prompt (item 1 of argv) default location (POSIX file (item 2 of argv))",
    "return POSIX path of p",
    "end run",
]

# STA 기본인 Windows PowerShell 5.1에서 실행. 초기 경로는 환경변수로 넘겨 따옴표 문제를 피한다.
_WIN_CHOOSE_FOLDER = r"""
Add-Type -AssemblyName System.Windows.Forms
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$owner = New-Object System.Windows.Forms.Form -Property @{TopMost = $true; ShowInTaskbar = $false}
$d = New-Object System.Windows.Forms.FolderBrowserDialog
$d.Description = $env:YTMD_PROMPT
$d.ShowNewFolderButton = $true
if ($env:YTMD_INIT -and (Test-Path -LiteralPath $env:YTMD_INIT)) { $d.SelectedPath = $env:YTMD_INIT }
if ($d.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $d.SelectedPath }
$owner.Dispose()
"""

FOLDER_PROMPT = "MP3를 저장할 폴더를 선택하세요"


def choose_folder(initial: str | None = None) -> tuple[str | None, str]:
    """OS 폴더 선택 대화상자. (선택한 경로 또는 None, 오류 메시지; 취소는 (None, ""))."""
    start = Path(initial).expanduser() if initial else Path.home()
    while not start.is_dir() and start != start.parent:  # 아직 없는 폴더면 존재하는 상위 폴더에서 시작
        start = start.parent
    if not start.is_dir() or start == start.parent:  # 루트까지 올라갔으면 홈 폴더에서 시작
        start = Path.home()

    try:
        if IS_MAC:
            args = ["osascript"]
            for line in _MAC_CHOOSE_FOLDER:
                args += ["-e", line]
            r = subprocess.run(args + [FOLDER_PROMPT, str(start)], capture_output=True,
                               text=True, encoding="utf-8", timeout=600)
            if r.returncode != 0:
                if "-128" in r.stderr:  # 사용자가 취소
                    return None, ""
                return None, "폴더 선택 창을 열지 못했습니다: " + r.stderr.strip()[:120]
            return r.stdout.strip().rstrip("/") or "/", ""

        if IS_WINDOWS:
            env = {**os.environ, "YTMD_INIT": str(start), "YTMD_PROMPT": FOLDER_PROMPT}
            r = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-STA", "-ExecutionPolicy", "Bypass",
                 "-Command", _WIN_CHOOSE_FOLDER],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                env=env, timeout=600, **subprocess_kwargs())
            path = (r.stdout or "").strip().lstrip("﻿")
            if r.returncode != 0 and not path:
                return None, "폴더 선택 창을 열지 못했습니다: " + (r.stderr or "").strip()[:120]
            return (path or None), ""

        zenity = shutil.which("zenity")
        if zenity:
            r = subprocess.run([zenity, "--file-selection", "--directory", f"--title={FOLDER_PROMPT}",
                                f"--filename={start}/"], capture_output=True, text=True, timeout=600)
            return (r.stdout.strip() or None), ""
        return None, "이 OS에서는 폴더 선택 창을 지원하지 않습니다. 경로를 직접 입력하세요."
    except subprocess.TimeoutExpired:
        return None, "폴더 선택 시간이 초과됐습니다."
    except OSError as e:
        return None, f"폴더 선택 창을 열지 못했습니다: {e}"
