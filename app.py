"""진입점: 의존성 확인 → 서버 시작 → 크롬 열기."""
from __future__ import annotations

import argparse
import logging
import socket
import subprocess
import sys
import threading
from pathlib import Path

import platform_utils as pu
import setup_check

BASE_DIR = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORTS = range(5000, 5011)


def parse_args():
    p = argparse.ArgumentParser(description="유튜브 음원 다운로더")
    p.add_argument("--no-install", action="store_true", help="ffmpeg 자동 설치를 시도하지 않음")
    p.add_argument("--no-browser", action="store_true", help="브라우저를 자동으로 열지 않음")
    p.add_argument("--port", type=int, help="포트 지정 (기본: 5000~5010 중 빈 포트)")
    return p.parse_args()


def port_is_free(port: int) -> bool:
    # 1) 이미 누가 듣고 있으면 사용 중 (macOS AirPlay가 *:5000을 점유하는 경우 포함)
    for family, addr in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as s:
                s.settimeout(0.3)
                if s.connect_ex((addr, port)) == 0:
                    return False
        except OSError:
            pass
    # 2) 실제로 바인드 가능한지 (SO_REUSEADDR 없이)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind((HOST, port))
        return True
    except OSError:
        return False


def pick_port(preferred: int | None) -> int | None:
    candidates = [preferred] if preferred else list(PORTS)
    return next((p for p in candidates if port_is_free(p)), None)


def main() -> int:
    pu.setup_console_encoding()
    args = parse_args()
    print("=== 유튜브 음원 다운로더 ===", flush=True)

    missing = setup_check.ensure_packages(auto_install=True)
    if missing:
        print(f"[오류] 필수 패키지를 설치하지 못했습니다: {', '.join(missing)}", flush=True)
        print("       'python -m pip install -r requirements.txt' 를 직접 실행해 보세요.", flush=True)
        return 1

    try:  # 회사망 SSL 검사 대응: OS 인증서 저장소 사용
        import truststore
        truststore.inject_into_ssl()
    except Exception:
        pass

    from flask import Flask, abort, jsonify, render_template, request
    import yt_dlp.version
    import downloader as dl

    config = dl.load_config()
    state = {"ffmpeg": None, "ffmpeg_msg": "", "deno": None}
    state["ffmpeg"], state["ffmpeg_msg"] = setup_check.ensure_ffmpeg(
        config.get("ffmpeg_path"), auto_install=not args.no_install)

    state["deno"] = setup_check.ensure_deno(auto_install=not args.no_install)

    manager = dl.DownloadManager(get_ffmpeg=lambda: state["ffmpeg"], get_config=lambda: config,
                                 get_deno=lambda: state["deno"])

    port = pick_port(args.port)
    if port is None:
        print("[오류] 사용 가능한 포트가 없습니다 (5000~5010).", flush=True)
        return 1
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    app = Flask(__name__, template_folder=str(BASE_DIR / "templates"),
                static_folder=str(BASE_DIR / "static"))
    app.json.ensure_ascii = False
    logging.getLogger("werkzeug").setLevel(logging.WARNING)  # 폴링 로그 숨김

    @app.before_request
    def guard():
        # DNS 리바인딩 차단 + 다른 사이트에서의 요청 위조(CSRF) 차단
        if request.host not in allowed_hosts:
            abort(403)
        if request.method == "POST" and not request.is_json:
            abort(415)

    def env_info() -> dict:
        ff = state["ffmpeg"]
        return {
            "ytdlp_version": yt_dlp.version.__version__,
            "ytdlp_installed": setup_check.installed_ytdlp_version(),
            "ffmpeg_found": ff is not None,
            "ffmpeg_path": str(ff) if ff else "",
            "ffprobe_found": bool(ff) and setup_check.has_ffprobe(ff),
            "ffmpeg_hint": state["ffmpeg_msg"] or pu.ffmpeg_manual_hint(),
            "deno_found": state["deno"] is not None,
            "deno_path": str(state["deno"]) if state["deno"] else "",
            "deno_hint": pu.deno_manual_hint(),
            "os": pu.SYSTEM,
        }

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/env")
    def api_env():
        return jsonify(env_info())

    @app.get("/api/status")
    def api_status():
        return jsonify(manager.snapshot())

    @app.get("/api/config")
    def api_get_config():
        return jsonify(config)

    @app.post("/api/config")
    def api_config():
        data = request.get_json(silent=True) or {}
        if "quality" in data:
            if str(data["quality"]) not in dl.QUALITIES:
                return jsonify(ok=False, error="음질은 128/192/320 중 하나여야 합니다."), 400
            config["quality"] = str(data["quality"])
        if "out_dir" in data and str(data["out_dir"]).strip():
            config["out_dir"] = str(Path(str(data["out_dir"]).strip()).expanduser())
        if "playlist" in data:
            config["playlist"] = bool(data["playlist"])
        if "ffmpeg_path" in data:
            new_path = str(data["ffmpeg_path"] or "").strip()
            ff = setup_check.find_ffmpeg(new_path)
            if new_path and setup_check._resolve_user_path(new_path) is None:
                return jsonify(ok=False, error="해당 경로에서 ffmpeg 실행파일을 찾지 못했습니다.",
                               env=env_info()), 400
            config["ffmpeg_path"] = new_path
            state["ffmpeg"] = ff
            if ff:
                state["ffmpeg_msg"] = ""
        dl.save_config(config)
        return jsonify(ok=True, config=config, env=env_info())

    @app.post("/api/download")
    def api_download():
        data = request.get_json(silent=True) or {}
        urls = data.get("urls") or []
        valid, invalid = dl.normalize_urls(urls if isinstance(urls, list) else str(urls))
        quality = str(data.get("quality") or config["quality"])
        if quality not in dl.QUALITIES:
            return jsonify(ok=False, error="음질은 128/192/320 중 하나여야 합니다."), 400
        out_dir = str(data.get("out_dir") or config["out_dir"]).strip()
        playlist = bool(data.get("playlist", False))
        if not valid:
            return jsonify(ok=False, error="유효한 유튜브 링크가 없습니다.", invalid=invalid), 400
        # 마지막 사용 옵션을 설정으로 저장
        config.update(quality=quality, out_dir=str(Path(out_dir).expanduser()), playlist=playlist)
        dl.save_config(config)
        jobs = manager.submit(valid, quality, config["out_dir"], playlist)
        return jsonify(ok=True, added=len(jobs), invalid=invalid)

    @app.post("/api/search")
    def api_search():
        data = request.get_json(silent=True) or {}
        try:
            page = int(data.get("page") or 1)
        except (TypeError, ValueError):
            page = 1
        res = dl.search_youtube(str(data.get("q") or ""), page, deno=state["deno"],
                                no_check_certificate=bool(config.get("no_check_certificate")))
        return jsonify(res), (200 if res.get("ok") else 400)

    dialog_lock = threading.Lock()

    @app.post("/api/choose-folder")
    def api_choose_folder():
        data = request.get_json(silent=True) or {}
        if not dialog_lock.acquire(blocking=False):
            return jsonify(ok=False, error="폴더 선택 창이 이미 열려 있습니다."), 409
        try:
            path, err = pu.choose_folder(str(data.get("initial") or config["out_dir"]))
        finally:
            dialog_lock.release()
        if err:
            return jsonify(ok=False, error=err), 500
        if not path:
            return jsonify(ok=False, cancelled=True)
        config["out_dir"] = str(Path(path))
        dl.save_config(config)
        return jsonify(ok=True, path=config["out_dir"])

    @app.post("/api/retry")
    def api_retry():
        data = request.get_json(silent=True) or {}
        try:
            ok = manager.retry(int(data.get("id")))
        except (TypeError, ValueError):
            ok = False
        return jsonify(ok=ok), (200 if ok else 400)

    @app.post("/api/clear")
    def api_clear():
        manager.clear_finished()
        return jsonify(ok=True)

    @app.post("/api/open-folder")
    def api_open_folder():
        data = request.get_json(silent=True) or {}
        folder = Path(str(data.get("path") or manager.last_out_dir or config["out_dir"])).expanduser()
        if not folder.is_dir():
            return jsonify(ok=False, error=f"폴더가 없습니다: {folder}"), 404
        pu.open_folder(folder)
        return jsonify(ok=True, path=str(folder))

    @app.post("/api/update-ytdlp")
    def api_update_ytdlp():
        before = setup_check.installed_ytdlp_version()
        try:
            r = subprocess.run([sys.executable, "-m", "pip", "install", "-U", "yt-dlp[default]"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=300, **pu.subprocess_kwargs())
        except subprocess.TimeoutExpired:
            return jsonify(ok=False, output="시간 초과 (5분)"), 500
        after = setup_check.installed_ytdlp_version()
        output = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()[-15:]
        if r.returncode != 0:
            msg = "업데이트 실패"
        elif before == after:
            msg = f"이미 최신 버전입니다 ({after})"
        else:
            msg = f"{before} → {after} 업데이트 완료. 프로그램을 재시작하면 적용됩니다."
        return jsonify(ok=r.returncode == 0, message=msg, output="\n".join(output),
                       before=before, after=after)

    url = f"http://{HOST}:{port}/"
    print(f"[서버] {url} 에서 실행 중 (종료: Ctrl+C)", flush=True)
    if not args.no_browser:
        threading.Timer(1.0, pu.open_in_browser, args=(url,)).start()
    app.run(host=HOST, port=port, debug=False, threaded=True, use_reloader=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
