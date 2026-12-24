"""의존성 점검/자동 설치. flask, yt_dlp를 모듈 최상단에서 import 하지 않는다."""
from __future__ import annotations

import importlib
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import platform_utils as pu

BASE_DIR = Path(__file__).resolve().parent
REQUIREMENTS = BASE_DIR / "requirements.txt"

# import 이름 -> pip 패키지 이름
REQUIRED = {"flask": "flask", "yt_dlp": "yt-dlp[default]", "truststore": "truststore"}


def _requirement_spec(pip_name: str) -> str:
    """requirements.txt에 적힌 버전 지정을 그대로 사용."""
    base = pip_name.split("[")[0].lower()
    try:
        for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name = line.split("[")[0].split("=")[0].split(">")[0].split("<")[0].strip().lower()
            if name == base:
                return line
    except OSError:
        pass
    return pip_name


def ensure_packages(auto_install: bool = True) -> list[str]:
    """누락된 파이썬 패키지를 설치. 여전히 없는 패키지 목록을 반환."""
    missing = [mod for mod in REQUIRED if importlib.util.find_spec(mod) is None]
    if not missing:
        print("[점검] 파이썬 패키지: 모두 설치됨", flush=True)
        return []
    specs = [_requirement_spec(REQUIRED[m]) for m in missing]
    print(f"[점검] 없는 패키지: {', '.join(missing)}", flush=True)
    if auto_install:
        print(f"[설치] pip install {' '.join(specs)}", flush=True)
        r = subprocess.run([sys.executable, "-m", "pip", "install", *specs])
        if r.returncode != 0:
            print("[오류] 패키지 설치 실패. 네트워크/회사망 프록시를 확인하세요.", flush=True)
        importlib.invalidate_caches()
    still = [mod for mod in REQUIRED if importlib.util.find_spec(mod) is None]
    return still


def _resolve_user_path(user_path: str | None) -> Path | None:
    """설정에 적힌 ffmpeg 경로(실행파일 또는 폴더)를 실행파일 경로로."""
    if not user_path:
        return None
    p = Path(user_path.strip().strip('"')).expanduser()
    if p.is_dir():
        p = p / pu.ffmpeg_exe_name()
    return p if p.is_file() else None


def find_ffmpeg(user_path: str | None = None) -> Path | None:
    """탐색 순서: 사용자가 지정한 경로 → PATH → 일반 설치 위치."""
    p = _resolve_user_path(user_path)
    if p:
        return p
    found = shutil.which("ffmpeg")
    if found:
        return Path(found)
    return next((c for c in pu.ffmpeg_extra_candidates() if c.is_file()), None)


def has_ffprobe(ffmpeg: Path) -> bool:
    return (ffmpeg.parent / pu.ffprobe_exe_name()).is_file() or shutil.which("ffprobe") is not None


def ensure_ffmpeg(user_path: str | None, auto_install: bool = True) -> tuple[Path | None, str]:
    """ffmpeg 확인 후 없으면 설치 시도. (경로 또는 None, 안내 메시지)"""
    ff = find_ffmpeg(user_path)
    if ff:
        print(f"[점검] ffmpeg: {ff}", flush=True)
        return ff, ""
    print("[점검] ffmpeg를 찾지 못했습니다.", flush=True)
    if not auto_install:
        return None, pu.ffmpeg_manual_hint()
    ok, msg = pu.install_ffmpeg()
    print(f"[설치] {msg}", flush=True)
    ff = find_ffmpeg(user_path)
    if ff:
        print(f"[점검] ffmpeg: {ff}", flush=True)
        return ff, ""
    if ok:
        msg = "ffmpeg는 설치됐지만 아직 경로가 반영되지 않았습니다. 프로그램을 재시작하세요."
    print("[안내] ffmpeg 없이 실행합니다. GUI의 경고 배너를 확인하세요.", flush=True)
    return None, msg + "\n" + pu.ffmpeg_manual_hint()


def find_deno() -> Path | None:
    found = shutil.which("deno")
    if found:
        return Path(found)
    return next((c for c in pu.deno_extra_candidates() if c.is_file()), None)


def ensure_deno(auto_install: bool = True) -> Path | None:
    """deno 확인 후 없으면 설치 시도. 실패해도 프로그램은 계속 (선택 의존성)."""
    deno = find_deno()
    if deno:
        print(f"[점검] deno: {deno}", flush=True)
        return deno
    print("[점검] deno(JS 런타임)를 찾지 못했습니다. 없어도 동작하지만 일부 영상이 실패할 수 있습니다.", flush=True)
    if not auto_install:
        return None
    ok, msg = pu.install_deno()
    print(f"[설치] {msg}", flush=True)
    deno = find_deno()
    if deno:
        print(f"[점검] deno: {deno}", flush=True)
    else:
        print(f"[안내] deno 없이 실행합니다. {pu.deno_manual_hint()}", flush=True)
    return deno


def installed_ytdlp_version() -> str:
    """디스크에 설치된 yt-dlp 버전 (업데이트 직후에도 정확)."""
    try:
        from importlib import metadata
        return metadata.version("yt-dlp")
    except Exception:
        return "알 수 없음"


if __name__ == "__main__":
    pu.setup_console_encoding()
    ensure_packages()
    ensure_ffmpeg(None)
    ensure_deno()
