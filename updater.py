"""앱 자체 업데이트: GitHub main 브랜치의 VERSION과 비교하고, 새 버전이면 파일을 교체한다.

- git으로 받은 폴더: fast-forward만 허용. 직접 수정한 파일이 있으면 건드리지 않는다.
- ZIP으로 받은 폴더: ZIP을 받아 검증한 뒤 교체. 기존 파일은 .update_backup에 남긴다.
"""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

import platform_utils as pu

BASE_DIR = Path(__file__).resolve().parent
REPO_URL = "https://github.com/HeesangLee/yt_music_downloader"
VERSION_URL = "https://raw.githubusercontent.com/HeesangLee/yt_music_downloader/main/VERSION"
ZIP_URL = "https://codeload.github.com/HeesangLee/yt_music_downloader/zip/refs/heads/main"
BRANCH = "main"
CHECK_INTERVAL = 60 * 60  # 실행 중 새 버전을 다시 확인하는 간격(초)

MAX_ZIP = 20 * 1024 * 1024
REQUIRED_FILES = {"VERSION", "app.py", "updater.py", "requirements.txt"}
# 업데이트가 절대 건드리지 않는 것 (최상위 이름)
PROTECTED = {"config.json", ".venv", ".git", ".update_tmp", ".update_backup"}


class UpdateError(Exception):
    """사용자에게 그대로 보여줄 수 있는 오류."""


def parse_version(text: str) -> tuple[int, ...] | None:
    text = (text or "").strip()
    if not re.fullmatch(r"\d{1,6}(\.\d{1,6}){1,3}", text):
        return None
    parts = [int(p) for p in text.split(".")]
    return tuple(parts + [0] * (4 - len(parts)))


def is_newer(new: str, old: str) -> bool:
    n, o = parse_version(new), parse_version(old)
    return n is not None and (o is None or n > o)


def current_version() -> str:
    try:
        return (BASE_DIR / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0"


def _download(url: str, limit: int, timeout: float) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "yt-music-downloader-updater",
                                               "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(limit + 1)
    except (urllib.error.URLError, OSError) as e:
        raise UpdateError(f"GitHub에 연결하지 못했습니다: {getattr(e, 'reason', None) or e}") from e
    if len(data) > limit:
        raise UpdateError("받은 파일이 예상보다 큽니다.")
    return data


def fetch_latest_version(timeout: float = 5) -> str:
    text = _download(VERSION_URL, 100, timeout).decode("utf-8", "replace").strip()
    if parse_version(text) is None:
        raise UpdateError("GitHub의 버전 정보를 읽지 못했습니다.")
    return text


def _validate(files: dict[str, bytes], current: str) -> str:
    """교체 전에 검사: 필수 파일, 더 높은 버전, 파이썬 문법."""
    missing = REQUIRED_FILES - files.keys()
    if missing:
        raise UpdateError(f"새 버전에 필요한 파일이 없습니다: {', '.join(sorted(missing))}")
    new = files["VERSION"].decode("utf-8", "replace").strip()
    if not is_newer(new, current):
        raise UpdateError("이미 최신 버전입니다.")
    for name, data in files.items():
        if name.endswith(".py"):
            try:
                compile(data, name, "exec")
            except (SyntaxError, ValueError) as e:
                raise UpdateError(f"새 버전의 {name}에 문제가 있어 업데이트하지 않았습니다.") from e
    return new


# ---------------------------------------------------------------- git으로 받은 폴더
def _git(*args: str, timeout: float = 60) -> bytes:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    try:
        r = subprocess.run(["git", *args], cwd=BASE_DIR, env=env, capture_output=True,
                           timeout=timeout, **pu.subprocess_kwargs())
    except FileNotFoundError as e:
        raise UpdateError("git으로 받은 폴더인데 git을 찾을 수 없습니다.") from e
    except (OSError, subprocess.TimeoutExpired) as e:
        raise UpdateError(f"git 실행에 실패했습니다: {e}") from e
    if r.returncode != 0:
        detail = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise UpdateError("git 오류: " + (detail[-1][:200] if detail else "원인 불명"))
    return r.stdout


def _apply_git(current: str) -> str:
    branch = _git("rev-parse", "--abbrev-ref", "HEAD").decode("utf-8", "replace").strip()
    if branch != BRANCH:
        raise UpdateError(f"{BRANCH} 브랜치가 아니어서({branch}) 업데이트하지 않았습니다.")
    if _git("status", "--porcelain", "--untracked-files=no").strip():
        raise UpdateError("직접 수정한 파일이 있어 업데이트하지 않았습니다. 변경 내용을 커밋하거나 되돌린 뒤 다시 시도하세요.")
    _git("fetch", "--quiet", REPO_URL, BRANCH, timeout=120)
    target = _git("rev-parse", "FETCH_HEAD").decode("ascii").strip()
    names = _git("ls-tree", "-r", "-z", "--name-only", target).decode("utf-8").split("\0")
    files = {n: _git("show", f"{target}:{n}") for n in names
             if n and (n.endswith(".py") or n in REQUIRED_FILES)}
    new = _validate(files, current)
    try:
        _git("merge", "--ff-only", "--quiet", target)
    except UpdateError as e:
        raise UpdateError("GitHub와 다른 커밋이 있거나 파일이 겹쳐 자동으로 합칠 수 없습니다. 직접 git pull 하세요.") from e
    return new


# ---------------------------------------------------------------- ZIP으로 받은 폴더
def _read_zip(data: bytes) -> dict[str, tuple[bytes, int]]:
    """{상대경로: (내용, 유닉스 권한)}. 폴더 밖을 가리키는 경로와 보호 대상은 거부/제외."""
    out: dict[str, tuple[bytes, int]] = {}
    total = 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                parts = PurePosixPath(info.filename).parts[1:]  # 최상위 폴더(repo-main) 제거
                mode = info.external_attr >> 16
                if (not parts or info.filename.startswith("/") or (mode & 0o170000) == 0o120000
                        or any(p == ".." or "\\" in p or ":" in p for p in parts)):
                    raise UpdateError("받은 ZIP에 올바르지 않은 경로가 있습니다.")
                if parts[0].lower() in PROTECTED:
                    continue
                total += info.file_size
                if total > MAX_ZIP:
                    raise UpdateError("받은 파일이 예상보다 큽니다.")
                out["/".join(parts)] = (z.read(info), mode & 0o777)
    except (zipfile.BadZipFile, RuntimeError, EOFError) as e:
        raise UpdateError("받은 ZIP 파일이 손상됐습니다.") from e
    return out


def _apply_zip(current: str) -> str:
    entries = _read_zip(_download(ZIP_URL, MAX_ZIP, 60))
    new = _validate({n: d for n, (d, _) in entries.items()}, current)

    tmp, backup = BASE_DIR / ".update_tmp", BASE_DIR / ".update_backup"
    done: list[tuple[Path, Path | None]] = []  # (교체한 파일, 백업 또는 None)
    try:
        for d in (tmp, backup):
            if d.exists():
                shutil.rmtree(d)
            d.mkdir()
        for name, (data, mode) in entries.items():
            staged = tmp / name
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(data)
            if mode & 0o100:
                staged.chmod(0o755)
        # VERSION을 마지막에 교체해야 중간에 꺼져도 다음 실행 때 다시 업데이트한다
        for name in sorted(entries, key=lambda n: n == "VERSION"):
            dest, saved = BASE_DIR / name, None
            if dest.exists():
                saved = backup / name
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, saved)
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(tmp / name, dest)
            done.append((dest, saved))
    except OSError as e:
        for dest, saved in reversed(done):
            try:
                if saved:
                    shutil.copy2(saved, dest)
                else:
                    dest.unlink()
            except OSError:
                pass
        raise UpdateError(f"파일을 교체하지 못해 이전 버전으로 되돌렸습니다: {e}") from e
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return new


def apply_update(running: str = "", latest: str = "") -> str:
    """새 버전을 설치하고 버전을 반환. 실패하면 UpdateError.

    폴더의 파일이 이미 새 버전이면(직접 git pull 한 경우 등) 설치 없이 그 버전을 반환 → 재시작만 하면 된다.
    """
    current = current_version()
    if running and is_newer(current, running) and not is_newer(latest, current):
        return current
    return _apply_git(current) if (BASE_DIR / ".git").exists() else _apply_zip(current)


class UpdateChecker:
    """확인 결과를 보관하고 백그라운드로 확인한다."""

    def __init__(self):
        self.current = current_version()  # 실행 중인 버전
        self._lock = threading.Lock()
        self._latest = ""
        self._error = ""
        self._checking = False

    def check(self) -> bool:
        with self._lock:
            self._checking = True
        latest, error = "", ""
        try:
            latest = fetch_latest_version()
        except UpdateError as e:
            error = str(e)
        with self._lock:
            self._error, self._checking = error, False
            if latest:  # 잠깐 연결이 안 돼도 전에 찾은 새 버전 알림은 유지
                self._latest = latest
        return bool(latest) and is_newer(latest, self.current)

    def start_periodic(self, check_now: bool = True) -> None:
        """백그라운드에서 (바로 한 번 +) CHECK_INTERVAL마다 확인한다. 설치는 하지 않는다."""
        if check_now:
            with self._lock:
                self._checking = True

        def loop():
            announced = ""
            if not check_now:
                time.sleep(CHECK_INTERVAL)
            while True:
                try:
                    if self.check() and self.info()["latest"] != announced:
                        announced = self.info()["latest"]
                        print(f"[업데이트] 새 버전 {announced}이(가) 있습니다. 화면에서 업데이트할 수 있습니다.", flush=True)
                except Exception as e:  # 예상 못 한 오류로 주기적 확인이 멈추지 않게
                    print(f"[경고] 업데이트 확인 실패: {e!r}", flush=True)
                    with self._lock:
                        self._checking = False
                time.sleep(CHECK_INTERVAL)

        threading.Thread(target=loop, name="update-check", daemon=True).start()

    def info(self) -> dict:
        with self._lock:
            return {"current": self.current, "latest": self._latest, "error": self._error,
                    "checking": self._checking,
                    "available": bool(self._latest) and is_newer(self._latest, self.current),
                    "changelog_url": f"{REPO_URL}/blob/{BRANCH}/CHANGELOG.md"}
