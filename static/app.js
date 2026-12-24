"use strict";

const $ = (id) => document.getElementById(id);
const STATUS_CLASS = { "대기": "s-wait", "다운로드 중": "s-active", "변환 중": "s-active", "합치는 중": "s-active",
  "완료": "s-done", "실패": "s-fail", "건너뜀": "s-skip", "취소됨": "s-skip" };
const ACTIVE = new Set(["대기", "다운로드 중", "변환 중", "합치는 중"]);

async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const res = await fetch(path, opts);
  let data = {};
  try { data = await res.json(); } catch (_) { /* ignore */ }
  if (!res.ok && data.ok === undefined) data.ok = false;
  return data;
}

// ---------- URL 검증 (서버와 같은 규칙)
const YT_HOSTS = new Set(["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"]);
const ID_RE = /^[A-Za-z0-9_-]{11}$/;

function isValidYoutube(raw) {
  let u;
  try { u = new URL(raw.includes("://") ? raw : "https://" + raw); } catch (_) { return false; }
  if (!["http:", "https:"].includes(u.protocol) || !YT_HOSTS.has(u.hostname.toLowerCase())) return false;
  if (u.hostname.toLowerCase() === "youtu.be") return ID_RE.test(u.pathname.replace(/^\/|\/$/g, ""));
  if (u.pathname === "/watch") return ID_RE.test(u.searchParams.get("v") || "");
  if (u.pathname === "/playlist") return !!u.searchParams.get("list");
  return /^\/(shorts|live)\/[A-Za-z0-9_-]{11}\/?$/.test(u.pathname);
}

function parseUrls(text) {
  const seen = new Set(), valid = [], invalid = [];
  for (const line of text.split(/\r?\n/)) {
    const url = line.trim();
    if (!url || seen.has(url)) continue;
    seen.add(url);
    (isValidYoutube(url) ? valid : invalid).push(url);
  }
  return { valid, invalid };
}

function showUrlMsg(text, isErr) {
  const el = $("url-msg");
  el.textContent = text;
  el.className = "hint" + (isErr ? " err" : "");
}

// ---------- 환경 / 설정
async function loadEnv() {
  const env = await api("/api/env");
  $("env-ytdlp").textContent = `yt-dlp ${env.ytdlp_version}` +
    (env.ytdlp_installed && env.ytdlp_installed !== env.ytdlp_version ? ` (설치됨 ${env.ytdlp_installed}, 재시작 필요)` : "");
  renderFfmpeg(env);
  const deno = $("env-deno");
  deno.textContent = env.deno_found ? "deno 감지됨" : "deno 없음";
  deno.className = "pill " + (env.deno_found ? "ok" : "warn");
  deno.title = env.deno_found ? env.deno_path
    : "yt-dlp가 유튜브 처리에 쓰는 JS 런타임입니다. 없어도 대부분 동작하지만 일부 영상이 실패할 수 있습니다.\n" + env.deno_hint;
}

function renderFfmpeg(env) {
  const pill = $("env-ffmpeg");
  pill.textContent = env.ffmpeg_found ? "ffmpeg 감지됨" : "ffmpeg 없음";
  pill.className = "pill " + (env.ffmpeg_found ? "ok" : "bad");
  pill.title = env.ffmpeg_path || "";
  $("ffmpeg-banner").hidden = env.ffmpeg_found;
  $("ffmpeg-hint").textContent = env.ffmpeg_hint || "";
}

// 형식에 따라 음질/화질 칸을 바꿔 보여준다
function renderFormat() {
  const video = $("format").value === "mp4";
  $("quality-box").hidden = video;
  $("video-quality-box").hidden = !video;
  $("best-hint").hidden = !(video && $("video-quality").value === "best");
}

function downloadOptions() {
  return { format: $("format").value, quality: $("quality").value,
    video_quality: $("video-quality").value, out_dir: $("out-dir").value };
}

async function loadConfig() {
  const cfg = await api("/api/config");
  $("format").value = cfg.format || "mp3";
  $("video-quality").value = cfg.video_quality || "1080";
  renderFormat();
  $("quality").value = cfg.quality || "192";
  $("out-dir").value = cfg.out_dir || "";
  $("playlist").checked = !!cfg.playlist;
  $("auto-update").checked = !!cfg.auto_update;
  $("ffmpeg-path").value = cfg.ffmpeg_path || "";
}

let saveTimer = null;
function saveOptionsSoon() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => api("/api/config", {
    ...downloadOptions(), playlist: $("playlist").checked,
  }), 400);
}

// ---------- 작업 목록
function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

let lastJobsKey = "";
let jobsPressed = false; // 버튼을 누르고 있는 동안 다시 그리면 클릭이 사라진다
$("jobs").addEventListener("pointerdown", () => { jobsPressed = true; });
for (const ev of ["pointerup", "pointercancel"]) {
  window.addEventListener(ev, () => setTimeout(() => { jobsPressed = false; }, 0));
}

function jobButton(j) {
  const name = escapeHtml(j.title);
  if (j.cancelling) return '<button class="ghost small job-btn" disabled>취소 중…</button>';
  if (ACTIVE.has(j.status)) {
    return `<button class="ghost small job-btn" data-act="cancel" data-id="${j.id}" aria-label="취소: ${name}">취소</button>`;
  }
  if (j.status === "실패" || j.status === "취소됨") {
    return `<button class="ghost small job-btn" data-act="retry" data-id="${j.id}" aria-label="다시 시도: ${name}">다시 시도</button>`;
  }
  return "";
}

function renderJobs(state) {
  if (jobsPressed) return;
  const key = JSON.stringify(state);
  if (key === lastJobsKey) return; // 바뀐 게 없으면 다시 그리지 않음 (버튼 클릭이 끊기지 않게)
  lastJobsKey = key;
  const tbody = $("jobs");
  const focusedId = tbody.contains(document.activeElement) ? document.activeElement.dataset.id : null;
  if (!state.jobs.length) {
    tbody.innerHTML = '<tr class="empty"><td colspan="4">아직 작업이 없습니다.</td></tr>';
  } else {
    tbody.innerHTML = state.jobs.map((j) => {
      const sub = j.message ? `<small>${escapeHtml(j.message)}</small>` : "";
      return `<tr class="${STATUS_CLASS[j.status] || ""}">
        <td class="title" title="${escapeHtml(j.filename || j.url)}">${escapeHtml(j.title)}<small>${escapeHtml(j.label)}</small>${sub}</td>
        <td><span class="st">${escapeHtml(j.status)}</span>${jobButton(j)}</td>
        <td><div class="bar"><i style="width:${Math.max(0, Math.min(100, j.progress)).toFixed(1)}%"></i></div></td>
        <td class="speed">${escapeHtml(j.speed)}</td></tr>`;
    }).join("");
    if (focusedId) tbody.querySelector(`button[data-id="${focusedId}"]`)?.focus({ preventScroll: true });
  }
  $("btn-cancel-all").hidden = !state.jobs.some((j) => ACTIVE.has(j.status) && !j.cancelling);
  const anyDone = state.jobs.some((j) => j.status === "완료" || j.status === "건너뜀");
  $("btn-open").hidden = state.busy || !anyDone;
}

// 버튼을 누른 결과를 다음 폴링까지 기다리지 않고 바로 보여 준다
async function refreshJobs() {
  pollDelay = 200;
  lastJobsKey = "";
  try {
    const state = await api("/api/status");
    if (state.jobs) renderJobs(state);
  } catch (_) { /* 다음 폴링에서 처리 */ }
}

let pollDelay = 1000;
async function poll() {
  try {
    const state = await api("/api/status");
    if (state.jobs) {
      renderJobs(state);
      pollDelay = state.busy ? 700 : 2000;
    }
  } catch (_) {
    pollDelay = 3000; // 서버가 꺼졌을 수 있음
  }
  setTimeout(poll, pollDelay);
}

// ---------- 이벤트
// 받을 수 있는 링크가 있을 때만 다운로드 버튼을 켠다
let submitting = false;
function updateDownloadButton() {
  $("btn-download").disabled = submitting || !parseUrls($("urls").value).valid.length;
}

function showOptionsMsg(text, isErr) {
  $("options-msg").textContent = text;
  $("options-msg").className = "hint" + (isErr ? " err" : "");
}

$("btn-download").addEventListener("click", async () => {
  const { valid, invalid } = parseUrls($("urls").value);
  if (!valid.length) {
    showUrlMsg(invalid.length ? `유튜브 링크가 아닙니다:\n${invalid.join("\n")}` : "링크를 입력하세요.", true);
    return;
  }
  submitting = true;
  updateDownloadButton();
  let res;
  try {
    res = await api("/api/download", {
      urls: valid, ...downloadOptions(), playlist: $("playlist").checked,
    });
  } catch (_) {
    res = { ok: false, error: "서버에 연결하지 못했습니다." };
  }
  submitting = false;
  updateDownloadButton();
  if (!res.ok) { showUrlMsg(res.error || "요청 실패", true); return; }
  const skipped = invalid.concat(res.invalid || []);
  showUrlMsg(`${res.added}개 추가됨` + (skipped.length ? `\n제외된 잘못된 링크:\n${skipped.join("\n")}` : ""), skipped.length > 0);
  $("urls").value = skipped.join("\n");
  updateDownloadButton();
  pollDelay = 300;
});

$("urls").addEventListener("input", () => {
  updateDownloadButton();
  const { valid, invalid } = parseUrls($("urls").value);
  if (!valid.length && !invalid.length) return showUrlMsg("", false);
  showUrlMsg(`유효 ${valid.length}개` + (invalid.length ? ` · 잘못된 링크 ${invalid.length}개 (제외됨)` : ""), invalid.length > 0);
});

["format", "video-quality"].forEach((id) => $(id).addEventListener("change", renderFormat));
["format", "video-quality", "quality", "playlist"].forEach((id) => $(id).addEventListener("change", saveOptionsSoon));
$("out-dir").addEventListener("change", saveOptionsSoon);

$("btn-choose").addEventListener("click", async () => {
  const btn = $("btn-choose");
  btn.disabled = true;
  btn.textContent = "선택 창 열림…";
  const res = await api("/api/choose-folder", { initial: $("out-dir").value });
  btn.disabled = false;
  btn.textContent = "폴더 선택…";
  if (res.ok) {
    $("out-dir").value = res.path;
    showOptionsMsg("저장 폴더를 바꿨습니다.", false);
  } else if (!res.cancelled) {
    showOptionsMsg(res.error || "폴더를 선택하지 못했습니다.", true);
  }
});

$("btn-open").addEventListener("click", async () => {
  const res = await api("/api/open-folder", {});
  if (!res.ok) alert(res.error || "폴더를 열 수 없습니다.");
});

$("jobs").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-act]");
  if (!btn || e.detail > 1) return; // 더블클릭이 취소 직후 같은 자리에 나타난 "다시 시도"를 누르지 않게
  btn.disabled = true;
  await api(btn.dataset.act === "cancel" ? "/api/cancel" : "/api/retry", { id: Number(btn.dataset.id) });
  refreshJobs();
});

$("btn-cancel-all").addEventListener("click", async () => {
  await api("/api/cancel", { all: true });
  refreshJobs();
});

$("btn-clear").addEventListener("click", async () => { await api("/api/clear", {}); pollDelay = 100; });

$("btn-ffmpeg").addEventListener("click", async () => {
  const res = await api("/api/config", { ffmpeg_path: $("ffmpeg-path").value });
  const msg = $("ffmpeg-msg");
  msg.textContent = res.ok ? (res.env.ffmpeg_found ? "적용되었습니다." : "경로를 비웠습니다.") : (res.error || "실패");
  msg.className = "hint" + (res.ok ? "" : " err");
  if (res.env) renderFfmpeg(res.env);
});

$("btn-update").addEventListener("click", async () => {
  const btn = $("btn-update");
  btn.disabled = true;
  btn.textContent = "업데이트 중…";
  const res = await api("/api/update-ytdlp", {});
  btn.disabled = false;
  btn.textContent = "yt-dlp 업데이트";
  $("update-result").hidden = false;
  $("update-msg").textContent = res.message || (res.ok ? "완료" : "업데이트 실패");
  $("update-output").textContent = res.output || "";
  loadEnv();
});
$("btn-update-close").addEventListener("click", () => { $("update-result").hidden = true; });

// ---------- 검색
const search = { q: "", page: 0, items: [], added: new Set(), loading: false };

function fmtDuration(sec) {
  if (sec == null) return "";
  sec = Math.round(sec);
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  const mm = h ? String(m).padStart(2, "0") : String(m);
  return (h ? h + ":" : "") + mm + ":" + String(s).padStart(2, "0");
}

function fmtViews(n) {
  if (n == null) return "";
  if (n >= 1e8) return (n / 1e8).toFixed(1).replace(/\.0$/, "") + "억회";
  if (n >= 1e4) return (n / 1e4).toFixed(1).replace(/\.0$/, "") + "만회";
  return n.toLocaleString("ko-KR") + "회";
}

function visibleItems() {
  const hideLong = $("search-short").checked;
  return search.items.filter((r) => !(hideLong && r.duration != null && r.duration > 600));
}

function selectedUrls() {
  return [...$("search-results").querySelectorAll("input:checked")].map((el) => el.value);
}

function updateSearchButtons() {
  const n = selectedUrls().length;
  const btn = $("btn-search-dl");
  btn.disabled = n === 0;
  btn.textContent = n ? `선택 항목 다운로드 (${n})` : "선택 항목 다운로드";
  const boxes = [...$("search-results").querySelectorAll("input:not(:disabled)")];
  $("search-all").checked = boxes.length > 0 && boxes.every((b) => b.checked);
}

const player = { id: "", yt: null, ready: false }; // 재생 중인 영상

function renderSearch() {
  const checked = new Set(selectedUrls());
  const items = visibleItems();
  $("search-results").innerHTML = items.map((r) => {
    const added = search.added.has(r.url);
    const meta = [r.channel, fmtViews(r.view_count)].filter(Boolean).map(escapeHtml).join(" · ");
    return `<li class="${r.live ? "disabled" : ""} ${added ? "added" : ""} ${r.id === player.id ? "playing" : ""}" data-id="${escapeHtml(r.id)}" data-url="${escapeHtml(r.url)}">
      <input type="checkbox" value="${escapeHtml(r.url)}" ${r.live ? "disabled" : ""} ${checked.has(r.url) ? "checked" : ""}>
      <button type="button" class="play" title="미리보기 재생" aria-label="${escapeHtml(r.title)} 재생"><img src="${escapeHtml(r.thumbnail)}" alt="" loading="lazy"><i>▶</i></button>
      <div class="info"><div class="t" title="${escapeHtml(r.title)}">${escapeHtml(r.title)}</div>
        <div class="meta">${meta}${r.live ? " · 라이브(받을 수 없음)" : ""}<span class="tag">✓ 대기열에 추가됨</span></div></div>
      <span class="dur">${fmtDuration(r.duration)}</span></li>`;
  }).join("");
  $("search-box").hidden = search.items.length === 0;
  updateSearchButtons();
}

function showSearchMsg(text, isErr) {
  const el = $("search-msg");
  el.textContent = text;
  el.className = "hint" + (isErr ? " err" : "");
}

async function runSearch(q, page) {
  if (search.loading) return;
  search.loading = true;
  $("btn-search").disabled = true;
  $("btn-more").disabled = true;
  showSearchMsg(page === 1 ? "검색 중…" : "더 불러오는 중…", false);
  const res = await api("/api/search", { q, page });
  search.loading = false;
  $("btn-search").disabled = false;
  $("btn-more").disabled = false;
  if (!res.ok) { showSearchMsg(res.error || "검색 실패", true); return; }
  if (page === 1) { search.items = []; search.q = res.query; }
  const known = new Set(search.items.map((r) => r.url));
  search.items.push(...res.results.filter((r) => !known.has(r.url)));
  search.page = res.page;
  $("btn-more").hidden = !res.has_more || res.page >= 10;
  showSearchMsg(search.items.length ? "" : "검색 결과가 없습니다.", false);
  renderSearch();
}

$("search-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const q = $("search-q").value.trim();
  if (!q) { showSearchMsg("검색어를 입력하세요.", true); return; }
  runSearch(q, 1);
});

$("btn-more").addEventListener("click", () => runSearch(search.q, search.page + 1));

$("search-results").addEventListener("click", (e) => {
  const li = e.target.closest("li");
  if (li && e.target.closest(".play")) { // 재생은 선택(체크)을 바꾸지 않는다
    playItem(search.items.find((r) => r.id === li.dataset.id));
    return;
  }
  if (!li || li.classList.contains("disabled")) return;
  if (e.target.tagName !== "INPUT") {
    const box = li.querySelector("input");
    box.checked = !box.checked;
  }
  updateSearchButtons();
});

$("search-all").addEventListener("change", () => {
  const on = $("search-all").checked;
  $("search-results").querySelectorAll("input:not(:disabled)").forEach((b) => { b.checked = on; });
  updateSearchButtons();
});

$("search-short").addEventListener("change", renderSearch);

$("btn-search-dl").addEventListener("click", async () => {
  const urls = selectedUrls();
  if (!urls.length) return;
  const btn = $("btn-search-dl");
  btn.disabled = true;
  const res = await api("/api/download", {
    urls, ...downloadOptions(), playlist: false,
  });
  if (!res.ok) { showSearchMsg(res.error || "요청 실패", true); updateSearchButtons(); return; }
  urls.forEach((u) => search.added.add(u));
  $("search-results").querySelectorAll("input:checked").forEach((b) => { b.checked = false; });
  showSearchMsg(`${res.added}개를 대기열에 추가했습니다.`, false);
  renderSearch();
  pollDelay = 300;
});

// ---------- 미리보기 재생 (유튜브 공식 플레이어)
const PLAYER_ERRORS = {
  2: "재생할 수 없는 영상입니다.",
  5: "플레이어에서 재생하지 못했습니다.",
  100: "삭제됐거나 비공개인 영상입니다.",
  101: "앱 안에서 재생할 수 없는 영상입니다(외부 재생이 막혔거나 삭제된 영상).",
  150: "앱 안에서 재생할 수 없는 영상입니다(외부 재생이 막혔거나 삭제된 영상).",
};
let ytApi = null; // 처음 재생할 때만 유튜브 스크립트를 불러온다

function loadYtApi() {
  if (!ytApi) {
    ytApi = new Promise((resolve, reject) => {
      window.onYouTubeIframeAPIReady = resolve;
      const s = document.createElement("script");
      s.src = "https://www.youtube.com/iframe_api";
      s.onerror = () => { ytApi = null; s.remove(); reject(new Error("load")); };
      document.head.appendChild(s);
    });
  }
  return ytApi;
}

function showPlayerMsg(text) {
  $("player-msg").textContent = text;
  $("player-msg").hidden = !text;
}

function markPlaying() {
  $("search-results").querySelectorAll("li").forEach((li) => li.classList.toggle("playing", li.dataset.id === player.id));
}

async function playItem(item) {
  if (!item) return;
  player.id = item.id;
  $("player").hidden = false;
  document.body.classList.add("has-player");
  $("player-title").textContent = item.title;
  $("player-title").title = item.title;
  $("player-link").href = item.url;
  showPlayerMsg("");
  markPlaying();
  try {
    await loadYtApi();
  } catch (_) {
    showPlayerMsg("유튜브 플레이어를 불러오지 못했습니다. 인터넷 연결을 확인하세요.");
    return;
  }
  if (!player.id) return; // 불러오는 사이에 닫음
  if (player.ready) { player.yt.loadVideoById(player.id); return; }
  if (player.yt) return; // 준비되면 onReady에서 마지막에 고른 영상을 재생
  player.yt = new YT.Player("player-frame", {
    width: "100%", height: "100%",
    playerVars: { playsinline: 1, rel: 0, origin: location.origin },
    events: {
      onReady: () => { player.ready = true; if (player.id) player.yt.loadVideoById(player.id); },
      onError: (e) => {
        if (player.id) showPlayerMsg(`${PLAYER_ERRORS[e.data] || `재생하지 못했습니다(오류 ${e.data}).`} "유튜브에서 열기"를 눌러 보세요.`);
      },
    },
  });
}

$("btn-player-close").addEventListener("click", () => {
  player.id = "";
  if (player.ready) player.yt.stopVideo();
  $("player").hidden = true;
  document.body.classList.remove("has-player");
  markPlaying();
});
$("player-link").addEventListener("click", () => { if (player.ready) player.yt.pauseVideo(); });

// ---------- 공유하기 (GitHub 저장소 주소 복사)
const SHARE_URL = "https://github.com/HeesangLee/yt_music_downloader";
let shareTimer = null;

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (_) { // 클립보드 권한이 막힌 브라우저용
    const t = document.createElement("textarea");
    t.value = text;
    t.style.cssText = "position:fixed;opacity:0";
    document.body.appendChild(t);
    t.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { /* 아래에서 직접 복사하도록 안내 */ }
    t.remove();
    return ok;
  }
}

$("btn-share").addEventListener("click", async () => {
  if (!(await copyText(SHARE_URL))) {
    prompt("자동으로 복사하지 못했습니다. 아래 링크를 직접 복사하세요.", SHARE_URL);
    return;
  }
  $("btn-share").textContent = "링크 복사됨 ✓";
  clearTimeout(shareTimer);
  shareTimer = setTimeout(() => { $("btn-share").textContent = "공유하기"; }, 2000);
});

// ---------- 앱 업데이트
let laterVersion = "";  // "나중에"를 누른 버전 (더 새로운 버전이 나오면 다시 알림)
let installing = false;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function renderAppUpdate(info) {
  $("app-version").textContent = `앱 버전 ${info.current}`;
  $("app-update").hidden = !info.available || info.latest === laterVersion;
  if (info.available) {
    $("app-update-title").textContent = `새 버전 ${info.latest}이(가) 있습니다 (현재 ${info.current}).`;
    $("app-update-notes").href = info.changelog_url;
  }
}

async function loadAppUpdate() {
  for (let i = 0; i < 15; i++) {
    try {
      const info = await api("/api/app-update");
      renderAppUpdate(info);
      if (!info.checking) return;
    } catch (_) { /* 다음 시도 */ }
    await sleep(1000);
  }
}

// 재시작이 끝나 새 버전이 응답할 때까지 기다렸다가 새로고침
async function waitForVersion(version) {
  for (let i = 0; i < 180; i++) {
    await sleep(1000);
    try {
      if ((await api("/api/app-update")).current === version) { location.reload(); return; }
    } catch (_) { /* 재시작 중 */ }
  }
  $("app-update-msg").textContent = "재시작이 확인되지 않습니다. 터미널 창을 확인하고 프로그램을 다시 실행하세요.";
  $("app-update-msg").className = "hint err";
}

// 설치 → 재시작 → 새로고침까지 한 번에
async function installUpdate() {
  if (installing) return;
  installing = true;
  $("btn-app-check").disabled = true;
  $("app-update").hidden = false;
  $("app-update").scrollIntoView({ block: "center" });
  const buttons = [$("btn-app-update"), $("btn-app-later")];
  const msg = $("app-update-msg");
  buttons.forEach((b) => { b.disabled = true; });
  msg.className = "hint";
  msg.textContent = "업데이트를 받는 중…";
  let res;
  try { res = await api("/api/app-update/apply", {}); } catch (_) { res = { ok: false, error: "서버에 연결하지 못했습니다." }; }
  if (!res.ok) {
    installing = false;
    buttons.forEach((b) => { b.disabled = false; });
    $("btn-app-check").disabled = false;
    msg.className = "hint err";
    msg.textContent = res.error || "업데이트 실패";
    return;
  }
  msg.textContent = `${res.version} 설치 완료. 다시 시작하는 중… (자동으로 새로고침됩니다)`;
  waitForVersion(res.version);
}

$("btn-app-update").addEventListener("click", installUpdate);
$("btn-app-later").addEventListener("click", async () => {
  $("app-update").hidden = true;
  try { laterVersion = (await api("/api/app-update")).latest; } catch (_) { /* 다음 확인 때 다시 표시 */ }
});

$("btn-app-check").addEventListener("click", async () => {
  const btn = $("btn-app-check"), msg = $("app-check-msg");
  btn.disabled = true;
  msg.className = "hint";
  msg.textContent = "확인 중…";
  try {
    const info = await api("/api/app-update/check", {});
    laterVersion = "";
    renderAppUpdate(info);
    msg.textContent = info.error || (info.available ? "새 버전이 있습니다." : "최신 버전입니다.");
    if (info.error) msg.className = "hint err";
    else if (info.available && confirm(
      `새 버전 ${info.latest}이(가) 있습니다 (현재 ${info.current}).\n지금 업데이트하고 다시 시작할까요?`)) {
      msg.textContent = "";
      installUpdate();
      return;
    }
  } catch (_) {
    msg.className = "hint err";
    msg.textContent = "서버에 연결하지 못했습니다.";
  }
  btn.disabled = false;
});

$("auto-update").addEventListener("change", () => api("/api/config", { auto_update: $("auto-update").checked }));

loadEnv();
loadConfig();
loadAppUpdate();
// 서버가 주기적으로 확인한 결과를 화면에 반영 (탭으로 돌아왔을 때도)
setInterval(() => { if (!installing) loadAppUpdate(); }, 5 * 60 * 1000);
document.addEventListener("visibilitychange", () => { if (!document.hidden && !installing) loadAppUpdate(); });
window.addEventListener("pageshow", updateDownloadButton); // 새로고침 뒤 브라우저가 복원한 링크도 반영
poll();
