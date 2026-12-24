"""yt-dlp 래퍼: 설정, URL 검증, 작업 큐, 진행 상태."""
from __future__ import annotations

import gc
import itertools
import json
import queue
import re
import shutil
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yt_dlp
from yt_dlp.utils import DownloadCancelled, DownloadError

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
QUALITIES = ("128", "192", "320")
FORMATS = ("mp3", "mp4")
VIDEO_QUALITIES = ("720", "1080", "best")

DEFAULT_CONFIG = {
    "format": "mp3",
    "video_quality": "1080",
    "quality": "192",
    "out_dir": str(Path.home() / "Downloads" / "yt_mp3"),
    "playlist": False,
    "ffmpeg_path": "",
    # true면 시작할 때 묻지 않고 앱을 최신 버전으로 업데이트
    "auto_update": False,
    # 회사망 SSL 검사로 인증서 오류가 계속될 때만 true (보안상 최후의 수단)
    "no_check_certificate": False,
}


# ---------------------------------------------------------------- 설정
_config_lock = threading.Lock()


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            cfg.update({k: v for k, v in data.items() if k in DEFAULT_CONFIG})
    except FileNotFoundError:
        save_config(cfg)
    except (OSError, ValueError):
        print("[경고] config.json을 읽지 못해 기본 설정을 사용합니다.", flush=True)
    if str(cfg.get("quality")) not in QUALITIES:
        cfg["quality"] = DEFAULT_CONFIG["quality"]
    cfg["quality"] = str(cfg["quality"])
    if cfg["format"] not in FORMATS:
        cfg["format"] = DEFAULT_CONFIG["format"]
    cfg["video_quality"] = str(cfg["video_quality"])
    if cfg["video_quality"] not in VIDEO_QUALITIES:
        cfg["video_quality"] = DEFAULT_CONFIG["video_quality"]
    return cfg


def save_config(cfg: dict) -> None:
    with _config_lock:
        clean = {k: cfg.get(k, v) for k, v in DEFAULT_CONFIG.items()}
        CONFIG_PATH.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- URL 검증
_YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def classify_url(url: str) -> str | None:
    """'video' / 'playlist' / None(유효하지 않음)."""
    try:
        u = urlparse(url if "://" in url else "https://" + url)
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or (u.hostname or "").lower() not in _YT_HOSTS:
        return None
    host = u.hostname.lower()
    qs = parse_qs(u.query)
    if host == "youtu.be":
        return "video" if _ID_RE.match(u.path.strip("/")) else None
    if u.path == "/watch":
        return "video" if _ID_RE.match(qs.get("v", [""])[0]) else None
    if u.path == "/playlist":
        return "playlist" if qs.get("list", [""])[0] else None
    m = re.match(r"^/(shorts|live)/([A-Za-z0-9_-]{11})/?$", u.path)
    if m:
        return "video"
    return None


def normalize_urls(text_or_list) -> tuple[list[str], list[str]]:
    """줄바꿈 구분 입력 → (유효 URL, 잘못된 URL). 빈 줄·중복 제거."""
    lines = text_or_list.splitlines() if isinstance(text_or_list, str) else list(text_or_list)
    valid, invalid, seen = [], [], set()
    for raw in lines:
        url = str(raw).strip()
        if not url or url in seen:
            continue
        seen.add(url)
        if "://" not in url:
            url = "https://" + url
        (valid if classify_url(url) else invalid).append(url)
    return valid, invalid


# ---------------------------------------------------------------- 오류 메시지
_ERROR_RULES = [
    (("private video", "video is private"), "비공개 영상입니다."),
    (("confirm your age", "age-restricted", "inappropriate for some users"), "연령 제한 영상이라 로그인 없이 받을 수 없습니다."),
    (("members-only", "join this channel", "members only"), "채널 멤버십 전용 영상입니다."),
    (("not a bot",), "유튜브가 봇 확인을 요구합니다. 잠시 후 다시 시도하거나 yt-dlp를 업데이트하세요."),
    (("ffmpeg", "ffprobe"), "ffmpeg가 없거나 실행할 수 없습니다. 상단 경고를 확인하세요."),
    (("certificate_verify_failed", "certificate verify failed", "ssl:"), "SSL 인증서 오류입니다. 회사망 보안 검사 환경일 수 있습니다 (README 참고)."),
    (("premieres in", "live event", "is live", "this live"), "라이브/예정된 방송은 받을 수 없습니다."),
    (("not available in your country", "available in your country", "geo restrict", "geo-restrict"), "지역 제한으로 받을 수 없는 영상입니다."),
    (("copyright",), "저작권 문제로 삭제된 영상입니다."),
    (("video unavailable", "video is unavailable", "is not available", "has been removed", "does not exist", "account associated"), "영상을 찾을 수 없습니다 (삭제됐거나 비공개)."),
    (("http error 403", "forbidden"),
     "유튜브가 다운로드를 거부했습니다(403). 자동으로 여러 번 다시 시도했지만 실패했습니다. "
     "잠시 후 '다시 시도'를 누르고, 계속되면 yt-dlp를 업데이트하세요."),
    (("http error 429", "too many requests"), "요청이 너무 많습니다(429). 잠시 후 다시 시도하세요."),
    (("requested format is not available", "no video formats", "only images are available"),
     "받을 수 있는 음원 형식이 없습니다. yt-dlp를 업데이트해 보세요."),
    (("permission denied", "access is denied", "errno 13"), "저장 폴더에 쓸 권한이 없습니다."),
    (("no space left", "errno 28"), "디스크 공간이 부족합니다."),
    (("timed out", "getaddrinfo", "name or service not known", "nodename nor servname",
      "connection", "network is unreachable", "urlopen error", "remote end closed"),
     "네트워크 오류입니다. 인터넷 연결을 확인하세요."),
]


def humanize_error(msg: str) -> str:
    low = (msg or "").lower()
    for keys, text in _ERROR_RULES:
        if any(k in low for k in keys):
            return text
    short = re.sub(r"^\s*ERROR:\s*", "", msg or "").strip().splitlines()
    return "알 수 없는 오류: " + (short[0][:150] if short else "원인 불명")


# ---------------------------------------------------------------- 작업
STATUS_WAITING = "대기"
STATUS_DOWNLOADING = "다운로드 중"
STATUS_CONVERTING = "변환 중"
STATUS_MERGING = "합치는 중"
STATUS_DONE = "완료"
STATUS_FAILED = "실패"
STATUS_SKIPPED = "건너뜀"
STATUS_CANCELLED = "취소됨"
_ACTIVE = {STATUS_WAITING, STATUS_DOWNLOADING, STATUS_CONVERTING, STATUS_MERGING}

_ids = itertools.count(1)
MAX_ATTEMPTS = 3
RETRY_DELAY = 3  # 초 (시도할 때마다 늘어남)
TEMP_PREFIX = ".ytmd-"  # 받는 중인 파일을 두는 작업별 임시 폴더 (저장 폴더 안)
STALE_TEMP_SECONDS = 24 * 3600


def _is_retryable(msg: str) -> bool:
    low = msg.lower()
    return "http error 403" in low or "forbidden" in low


@dataclass
class Job:
    url: str
    quality: str
    out_dir: str
    playlist: bool
    fmt: str = "mp3"
    video_quality: str = "1080"
    label: str = ""  # 화면 표시용 (예: MP3 192k, MP4 1080p)
    id: int = field(default_factory=lambda: next(_ids))
    title: str = ""
    status: str = STATUS_WAITING
    progress: float = 0.0
    speed: str = ""
    message: str = ""
    filename: str = ""
    cancelling: bool = False  # 취소를 눌렀지만 아직 멈추지 않음

    def __post_init__(self):
        if not self.label:
            if self.fmt == "mp4":
                self.label = "MP4 최고 화질" if self.video_quality == "best" else f"MP4 {self.video_quality}p"
            else:
                self.label = f"MP3 {self.quality}k"

    def public(self) -> dict:
        d = asdict(self)
        d["title"] = self.title or self.url
        return d


class _Logger:
    """yt-dlp 출력을 콘솔에 최소한으로 (디버그 출력 숨김)."""

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        print(f"[yt-dlp 경고] {msg}", flush=True)

    def error(self, msg):
        print(f"[yt-dlp 오류] {msg}", flush=True)


def _fmt_speed(bps) -> str:
    if not bps:
        return ""
    for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
        if bps < 1024:
            return f"{bps:.0f} {unit}" if unit == "B/s" else f"{bps:.1f} {unit}"
        bps /= 1024
    return f"{bps:.1f} TB/s"


# ---------------------------------------------------------------- 영상 형식 선택
_STANDARD_HEIGHTS = (144, 240, 360, 480, 720, 1080, 1440, 2160, 4320)


def video_height(f: dict) -> int:
    """유튜브 화질 등급(1080 등). 가로로 긴 영상(1920x804)이나 세로 영상(1080x1920)도 1080으로 본다."""
    w, h = f.get("width") or 0, f.get("height") or 0
    if not w or not h:
        return int(h)
    value = max(min(w, h), max(w, h) * 9 / 16)
    nearest = min(_STANDARD_HEIGHTS, key=lambda s: abs(s - value))
    return nearest if abs(nearest - value) <= nearest * 0.05 else round(value)


def _has(f: dict, kind: str) -> bool:
    return (f.get(kind) or "none") != "none"


def pick_video_formats(formats: list[dict], quality: str) -> list[dict]:
    """[영상, 소리] 또는 소리가 포함된 [영상]. 받을 수 있는 영상이 없으면 [].

    formats는 yt-dlp가 나쁜 것 → 좋은 것 순으로 정렬한 목록.
    """
    indexed = list(enumerate(formats))
    audios = [(i, f) for i, f in indexed if _has(f, "acodec") and not _has(f, "vcodec")]
    videos = [(i, f, video_height(f)) for i, f in indexed
              if _has(f, "vcodec") and video_height(f) and (audios or _has(f, "acodec"))]
    if not videos:
        return []
    heights = {h for _, _, h in videos}
    if quality != "best":  # 고른 화질 이하 중 최고. 전부 더 높으면 그중 가장 낮은 것
        heights = {h for h in heights if h <= int(quality)} or {min(heights)}
    top = max(heights)
    # 같은 화질이면 호환성 좋은 H.264, 스트리밍(m3u8)보다 일반 파일, 그다음 yt-dlp 순서
    _, video = max(((i, f) for i, f, h in videos if h == top), key=lambda x: (
        x[1]["vcodec"].startswith("avc1"), str(x[1].get("protocol", "")).startswith("http"), x[0]))
    if _has(video, "acodec"):
        return [video]
    _, audio = max(audios, key=lambda x: (  # 원래 언어 → AAC → 음질 순
        x[1].get("language_preference") or -1, x[1]["acodec"].startswith("mp4a"), x[0]))
    return [video, audio]


def _remove_temp(path: Path) -> None:
    """임시 폴더를 지운다. Windows에서 백신 등이 잠깐 붙잡고 있을 수 있어 몇 번 시도."""
    gc.collect()
    for _ in range(5):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return
        time.sleep(0.3)
    print(f"[경고] 임시 폴더를 지우지 못했습니다: {path}", flush=True)


def _sweep_stale_temp(out_dir: Path) -> None:
    """앱이 강제로 꺼져 남은 임시 폴더 정리. 다른 창에서 쓰는 중일 수 있어 하루 지난 것만."""
    try:
        for d in out_dir.glob(TEMP_PREFIX + "*"):
            if d.is_dir() and not d.is_symlink() and time.time() - d.stat().st_mtime > STALE_TEMP_SECONDS:
                shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass


class DownloadManager:
    def __init__(self, get_ffmpeg, get_config, get_deno=lambda: None):
        self._get_ffmpeg = get_ffmpeg  # () -> Path | None
        self._get_deno = get_deno  # () -> Path | None
        self._get_config = get_config  # () -> dict
        self._jobs: list[Job] = []
        self._lock = threading.Lock()
        self._queue: "queue.Queue[Job]" = queue.Queue()
        self._last_out_dir: str = ""
        threading.Thread(target=self._worker, name="downloader", daemon=True).start()

    # ---- 외부 API
    def submit(self, urls: list[str], quality: str, out_dir: str, playlist: bool,
               fmt: str = "mp3", video_quality: str = "1080") -> list[Job]:
        jobs = [Job(url=u, quality=quality, out_dir=out_dir, playlist=playlist,
                    fmt=fmt, video_quality=video_quality) for u in urls]
        with self._lock:
            self._jobs.extend(jobs)
            self._last_out_dir = out_dir
        for j in jobs:
            self._queue.put(j)
        return jobs

    def snapshot(self) -> dict:
        with self._lock:
            jobs = [j.public() for j in self._jobs]
            busy = any(j.status in _ACTIVE for j in self._jobs)
            last = self._last_out_dir
        return {"jobs": jobs, "busy": busy, "last_out_dir": last}

    def retry(self, job_id: int) -> bool:
        """실패하거나 취소한 작업을 다시 대기열에 넣는다."""
        with self._lock:
            job = next((j for j in self._jobs if j.id == job_id), None)
            if not job or job.status not in (STATUS_FAILED, STATUS_CANCELLED):
                return False
            job.status, job.progress, job.speed, job.message = STATUS_WAITING, 0.0, "", ""
            job.cancelling = False
        self._queue.put(job)
        return True

    def cancel(self, job_id: int | None = None) -> int:
        """작업 하나(None이면 전부)를 취소하고 취소한 개수를 돌려준다.

        대기 중이면 바로 취소되고, 받는 중이면 표시만 해 두고 작업 스레드가 멈춘다.
        """
        count = 0
        with self._lock:
            for job in self._jobs:
                if job.status not in _ACTIVE or job.cancelling or job_id not in (None, job.id):
                    continue
                if job.status == STATUS_WAITING:
                    job.status, job.message = STATUS_CANCELLED, ""
                else:
                    job.cancelling = True
                count += 1
        return count

    def clear_finished(self) -> None:
        with self._lock:
            self._jobs = [j for j in self._jobs if j.status in _ACTIVE]

    @property
    def last_out_dir(self) -> str:
        return self._last_out_dir

    # ---- 내부
    def _update(self, job: Job, **kw) -> None:
        with self._lock:
            for k, v in kw.items():
                setattr(job, k, v)

    def _worker(self) -> None:
        while True:
            job = self._queue.get()
            with self._lock:  # 대기 중에 취소된 작업은 건너뛴다 (취소 후 재시도하면 큐에 두 번 있을 수도 있음)
                claimed = job.status == STATUS_WAITING
                if claimed:
                    job.status = STATUS_DOWNLOADING
            if not claimed:
                self._queue.task_done()
                continue
            temp_dirs: list[Path] = []
            cancelled = False
            try:
                self._process(job, temp_dirs)
            except DownloadCancelled:
                cancelled = True
            except Exception as e:  # 한 곡 실패가 전체를 멈추지 않게
                print(f"[오류] {job.url}: {e}", flush=True)
                self._update(job, status=STATUS_FAILED, message=humanize_error(str(e)), speed="")
            # 예외 처리가 끝난 뒤에 지운다: Windows는 아직 열려 있는 파일을 지울 수 없음
            for d in temp_dirs:
                _remove_temp(d)
            with self._lock:
                # 취소하는 사이에 오류로 끝났어도 사용자가 원한 결과는 취소
                if cancelled or (job.cancelling and job.status == STATUS_FAILED):
                    job.status, job.progress, job.speed, job.message = STATUS_CANCELLED, 0.0, "", ""
                job.cancelling = False
            self._queue.task_done()

    def _base_opts(self, job: Job) -> dict:
        cfg = self._get_config()
        opts = {
            "format": "bestaudio/best",
            "paths": {"home": str(Path(job.out_dir))},
            "outtmpl": "%(title)s.%(ext)s",
            "windowsfilenames": True,
            "writethumbnail": True,
            "noplaylist": not job.playlist,
            "postprocessors": [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": job.quality},
                {"key": "FFmpegMetadata", "add_metadata": True},
                {"key": "EmbedThumbnail"},
            ],
            "logger": _Logger(),
            "noprogress": True,
            "quiet": True,
            "retries": 5,
            "socket_timeout": 30,
        }
        if job.fmt == "mp4":
            opts["format"] = "bv*+ba/b"  # 정보 조회용. 실제 형식은 _download_one에서 고른다
            opts["merge_output_format"] = "mp4"
            opts["postprocessors"][0] = {"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}
        ff = self._get_ffmpeg()
        if ff:
            opts["ffmpeg_location"] = str(ff)
        deno = self._get_deno()
        if deno:  # PATH에 없어도(winget 직후 등) 찾은 경로를 직접 지정
            opts["js_runtimes"] = {"deno": {"path": str(deno)}}
        if cfg.get("no_check_certificate"):
            opts["nocheckcertificate"] = True
        return opts

    @staticmethod
    def _check_cancel(job: Job) -> None:
        if job.cancelling:
            raise DownloadCancelled("사용자가 취소함")

    def _process(self, job: Job, temp_dirs: list[Path]) -> None:
        ffmpeg = self._get_ffmpeg()
        if not ffmpeg:
            self._update(job, status=STATUS_FAILED, message="ffmpeg가 없어 받을 수 없습니다. 상단 경고를 확인하세요.")
            return
        out_dir = Path(job.out_dir).expanduser()
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            self._update(job, status=STATUS_FAILED, message=humanize_error(str(e)) + f" ({out_dir})")
            return
        job.out_dir = str(out_dir)
        _sweep_stale_temp(out_dir)

        self._update(job, status=STATUS_DOWNLOADING, message="정보 가져오는 중…")
        opts = self._base_opts(job)
        if job.playlist:
            opts["extract_flat"] = "in_playlist"

        # 유튜브가 가끔 거부(403)되는 주소를 주는 경우가 있음 → 정보를 새로 받아(새 주소) 다시 시도.
        # yt-dlp는 403을 자체 재시도하지 않는다.
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                self._check_cancel(job)
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(job.url, download=False)
                    self._check_cancel(job)
                    if info.get("_type") == "playlist":
                        self._expand_playlist(job, info)
                        return
                    self._download_one(job, info, opts, temp_dirs)
                return
            except DownloadError as e:
                msg = str(e)
                if _is_retryable(msg) and attempt < MAX_ATTEMPTS:
                    print(f"[재시도] {job.url}: 403 → {attempt + 1}/{MAX_ATTEMPTS}번째 시도", flush=True)
                    self._update(job, status=STATUS_DOWNLOADING, progress=0.0, speed="",
                                 message=f"유튜브가 거부(403) — 새 주소로 다시 시도 중 ({attempt + 1}/{MAX_ATTEMPTS})…")
                    until = time.monotonic() + RETRY_DELAY * attempt
                    while time.monotonic() < until:
                        self._check_cancel(job)
                        time.sleep(0.2)
                    continue
                self._update(job, status=STATUS_FAILED, message=humanize_error(msg), speed="")
                return

    def _expand_playlist(self, job: Job, info: dict) -> None:
        entries = [e for e in (info.get("entries") or []) if e]
        children = []
        for e in entries:
            url = e.get("url") or e.get("webpage_url")
            if not url and e.get("id"):
                url = f"https://www.youtube.com/watch?v={e['id']}"
            if not url:
                continue
            children.append(Job(url=url, quality=job.quality, out_dir=job.out_dir, playlist=False,
                                fmt=job.fmt, video_quality=job.video_quality,
                                title=e.get("title") or ""))
        with self._lock:
            self._check_cancel(job)
            idx = self._jobs.index(job) + 1
            self._jobs[idx:idx] = children
            job.title = f"[재생목록] {info.get('title') or job.url}"
            job.status = STATUS_DONE
            job.progress = 100.0
            job.message = f"{len(children)}개를 대기열에 추가했습니다."
        for c in children:
            self._queue.put(c)

    def _download_one(self, job: Job, info: dict, opts: dict, temp_dirs: list[Path]) -> None:
        title = info.get("title") or job.url
        opts = {**opts, "extract_flat": False}
        weights: dict[str, float] = {}  # 영상+소리를 따로 받을 때 진행률 막대에서 차지하는 비율
        if job.fmt == "mp4":
            picked = pick_video_formats(info.get("formats") or [], job.video_quality)
            if not picked:
                self._update(job, title=title, status=STATUS_FAILED, message="받을 수 있는 영상 형식이 없습니다.")
                return
            height = video_height(picked[0])
            opts["format"] = "+".join(f["format_id"] for f in picked)
            # 같은 영상을 다른 화질로도 받을 수 있게 실제 화질을 파일명에 넣는다
            opts["outtmpl"] = f"%(title)s [{height}p].%(ext)s"
            self._update(job, label=f"MP4 {height}p")
            sizes = [f.get("filesize") or f.get("filesize_approx") or 0 for f in picked]
            if len(picked) == 2:
                video_share = sizes[0] / sum(sizes) if all(sizes) else 0.9
                weights = {picked[0]["format_id"]: video_share, picked[1]["format_id"]: 1 - video_share}
        finished: set[str] = set()
        # 받는 중인 파일은 전부 작업별 임시 폴더에 두고 완성본만 저장 폴더로 옮긴다.
        # 취소·실패하면 임시 폴더만 지우면 되므로 사용자의 다른 파일을 건드릴 일이 없다.
        if not temp_dirs:
            temp_dirs.append(Path(tempfile.mkdtemp(prefix=TEMP_PREFIX, dir=job.out_dir)))
        opts["paths"] = {**opts["paths"], "temp": str(temp_dirs[0])}

        with yt_dlp.YoutubeDL(opts) as ydl:
            target = Path(ydl.prepare_filename(info)).with_suffix(f".{job.fmt}")
            self._update(job, title=title, filename=target.name, message="")
            if target.exists():
                self._update(job, status=STATUS_SKIPPED, progress=100.0, message="이미 있음")
                return

            def on_progress(d):
                self._check_cancel(job)
                part = (d.get("info_dict") or {}).get("format_id")
                before = sum(weights[p] for p in finished if p != part) * 100
                if d.get("status") == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate")
                    pct = (before + d.get("downloaded_bytes", 0) / total * 100 * weights.get(part, 1)
                           if total else job.progress)
                    self._update(job, status=STATUS_DOWNLOADING, progress=min(pct, 99.0),
                                 speed=_fmt_speed(d.get("speed")))
                elif d.get("status") == "finished":
                    if part in weights:
                        finished.add(part)
                    self._update(job, progress=min(before + 100 * weights.get(part, 1), 100.0), speed="")

            def on_pp(d):
                if d.get("status") == "started":  # 변환 단계 사이와, 완성본을 옮기기 직전에 확인
                    self._check_cancel(job)
                if d.get("status") == "started" and d.get("postprocessor") in (
                        "ExtractAudio", "Merger", "VideoRemuxer", "Metadata", "EmbedThumbnail"):
                    self._update(job, status=STATUS_MERGING if job.fmt == "mp4" else STATUS_CONVERTING,
                                 progress=100.0, speed="")

            ydl.add_progress_hook(on_progress)
            ydl.add_postprocessor_hook(on_pp)
            ydl.process_ie_result(info, download=True)

        if target.exists():
            self._update(job, status=STATUS_DONE, progress=100.0, speed="", message="")
        else:
            self._update(job, status=STATUS_FAILED, speed="", message=f"{job.fmt.upper()} 파일이 만들어지지 않았습니다.")


# ---------------------------------------------------------------- 검색
SEARCH_PAGE_SIZE = 10
SEARCH_MAX_QUERY = 200


def search_youtube(query: str, page: int = 1, deno=None, no_check_certificate: bool = False) -> dict:
    """유튜브에서 제목으로 검색 (영상은 받지 않고 목록만). page는 1부터."""
    query = " ".join((query or "").split())[:SEARCH_MAX_QUERY]
    if not query:
        return {"ok": False, "error": "검색어를 입력하세요."}
    page = max(1, min(int(page or 1), 10))
    start = (page - 1) * SEARCH_PAGE_SIZE + 1
    end = page * SEARCH_PAGE_SIZE
    opts = {
        "quiet": True, "logger": _Logger(), "skip_download": True,
        "extract_flat": True, "playlist_items": f"{start}:{end}", "socket_timeout": 20,
    }
    if deno:
        opts["js_runtimes"] = {"deno": {"path": str(deno)}}
    if no_check_certificate:
        opts["nocheckcertificate"] = True
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"ytsearch{end}:{query}", download=False)
    except DownloadError as e:
        return {"ok": False, "error": humanize_error(str(e))}

    results = []
    for e in info.get("entries") or []:
        vid = (e or {}).get("id")
        if not vid or not _ID_RE.match(vid):
            continue
        live = e.get("live_status") in ("is_live", "is_upcoming")
        results.append({
            "id": vid,
            "url": f"https://www.youtube.com/watch?v={vid}",
            "title": e.get("title") or vid,
            "channel": e.get("channel") or e.get("uploader") or "",
            "duration": e.get("duration"),
            "view_count": e.get("view_count"),
            "thumbnail": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
            "live": live,
        })
    return {"ok": True, "query": query, "page": page, "results": results,
            "has_more": len(results) >= SEARCH_PAGE_SIZE}
