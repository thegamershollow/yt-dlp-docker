"""Web UI for the yt-dlp API.

Serves one page and a thin proxy to the API, so the browser never talks to
the API container directly.
"""

import os
from urllib.parse import quote

import requests
from flask import Flask, Response, jsonify, request, stream_with_context

API = os.getenv("YT_DLP_API", "http://yt-dlp-api:8000").rstrip("/")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024  # requests are tiny JSON bodies
http = requests.Session()  # reuse connections to the API

PAGE = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>yt-dlp downloader</title>
  <style>
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      padding: 36px 18px;
      background: #0b1020;
      color: #e8ecf5;
      font: 15px system-ui, sans-serif;
    }
    main { max-width: 760px; margin: auto; }
    h1 { margin: 0 0 8px; font-size: 30px; }
    h2 { margin: 0 0 8px; font-size: 21px; }
    a { color: #69d6b2; }
    .muted { color: #9aa5bc; }
    .small { font-size: 13px; }
    .card {
      margin-top: 22px;
      padding: 22px;
      border: 1px solid #28334b;
      border-radius: 16px;
      background: #121a2b;
    }
    label {
      display: block;
      margin: 14px 0 7px;
      color: #b9c4d8;
    }
    input, select {
      width: 100%;
      padding: 12px;
      color: #e8ecf5;
      background: #0b1020;
      border: 1px solid #34415c;
      border-radius: 9px;
      font: inherit;
    }
    input[type="checkbox"] {
      width: auto;
      padding: 0;
      accent-color: #69d6b2;
    }
    select[multiple] { min-height: 150px; }
    .check-row {
      display: flex;
      align-items: center;
      gap: 9px;
      margin: 12px 0;
    }
    .check-row label { display: inline; margin: 0; }
    .row {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 14px;
    }
    button {
      border: 0;
      border-radius: 9px;
      padding: 11px 16px;
      margin: 16px 8px 0 0;
      color: #07111c;
      background: #69d6b2;
      font: inherit;
      font-weight: 700;
      cursor: pointer;
    }
    button.secondary { color: #e8ecf5; background: #28334b; }
    button:disabled { opacity: .5; cursor: progress; }
    pre {
      white-space: pre-wrap;
      overflow-wrap: anywhere;
      padding: 14px;
      border-radius: 9px;
      background: #080c16;
      color: #b9e8d7;
    }
    .queue-item {
      margin-top: 12px;
      padding: 13px;
      border: 1px solid #28334b;
      border-radius: 9px;
      overflow-wrap: anywhere;
      cursor: pointer;
    }
    .queue-item:focus-visible { outline: 2px solid #69d6b2; }
    .queue-item.selected { border-color: #69d6b2; }
    .queue-status {
      float: right;
      margin-left: 10px;
      color: #69d6b2;
      text-transform: capitalize;
    }
    .queue-status.failed { color: #ff9c9c; }
    .queue-status.queued { color: #9aa5bc; }
    .queue-error { color: #ff9c9c; margin-top: 6px; }
    .queue-progress { margin-top: 6px; color: #b9e8d7; }

    details.card { padding: 0; overflow: hidden; }
    details.card summary {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      padding: 16px 22px;
      color: #b9c4d8;
      cursor: pointer;
      list-style: none;
    }
    details.card summary::-webkit-details-marker { display: none; }
    details.card summary::before { content: "▶"; color: #69d6b2; font-size: 12px; }
    details.card[open] summary::before { content: "▼"; }
    details.card .body { padding: 0 22px 18px; }
    .terminal-status {
      color: #69d6b2;
      font: 13px ui-monospace, SFMono-Regular, Consolas, monospace;
      text-align: right;
    }
    #console-output {
      min-height: 150px;
      max-height: 360px;
      margin: 0;
      overflow: auto;
      border-radius: 0;
      border-top: 1px solid #28334b;
      background: #050805;
      color: #39ff70;
      font: 13px/1.5 ui-monospace, SFMono-Regular, Consolas, monospace;
      text-shadow: 0 0 5px rgb(57 255 112 / 25%);
    }
    .file-list { max-height: 140px; overflow: auto; margin-top: 6px; }
    .file-list div { padding: 2px 0; }
    .history-item { padding: 10px 0; border-top: 1px solid #28334b; overflow-wrap: anywhere; }
    @media (max-width: 560px) {
      .row { grid-template-columns: 1fr; }
      .card { padding: 16px; }
      details.card { padding: 0; }
      details.card summary { padding: 14px 16px; }
      details.card .body { padding: 0 16px 14px; }
    }
  </style>
</head>
<body>
<main>
  <h1>yt-dlp downloader</h1>
  <div class="muted">
    Choose options, preview the command, and send a job to the shared queue.
  </div>

  <section class="card">
    <label for="url">Video or media URL</label>
    <input id="url" type="url" placeholder="https://…" required>

    <div class="check-row">
      <input id="playlist" type="checkbox">
      <label for="playlist">Download the entire playlist</label>
    </div>
    <div class="muted small">
      Videos are saved in their own folder, numbered in playlist order. When
      unchecked, only a single video is downloaded, even from a playlist link.
    </div>

    <div class="row">
      <div>
        <label for="mode">Download type</label>
        <select id="mode">
          <option value="video">Video</option>
          <option value="audio">Audio (MP3)</option>
        </select>
      </div>

      <div id="quality-box">
        <label for="quality">Maximum video quality</label>
        <select id="quality">
          <option value="best">Best available</option>
          <option value="1080">Up to 1080p</option>
          <option value="720" selected>Up to 720p</option>
          <option value="480">Up to 480p</option>
        </select>
      </div>

      <div>
        <label for="audio-bitrate" id="audio-bitrate-label">Audio bitrate</label>
        <select id="audio-bitrate">
          <option value="best">Keep source audio</option>
          <option value="320">320 kbps</option>
          <option value="256">256 kbps</option>
          <option value="192">192 kbps</option>
          <option value="128">128 kbps</option>
        </select>
      </div>
    </div>
    <div class="muted small" id="audio-bitrate-hint"></div>

    <div class="check-row">
      <input id="embed-thumbnail" type="checkbox">
      <label for="embed-thumbnail">Embed thumbnail</label>
    </div>

    <div class="check-row">
      <input id="embed-metadata" type="checkbox">
      <label for="embed-metadata">Embed chapters and metadata</label>
    </div>

    <label for="sponsorblock-categories">SponsorBlock categories (YouTube only)</label>
    <select id="sponsorblock-categories" multiple>
      <option value="sponsor">Sponsor</option>
      <option value="selfpromo">Self-promotion</option>
      <option value="interaction">Interaction reminder</option>
      <option value="intro">Intro</option>
      <option value="outro">Outro</option>
      <option value="preview">Preview</option>
      <option value="music_offtopic">Off-topic music</option>
      <option value="filler">Filler</option>
    </select>
    <div class="muted small">
      Ctrl-click (Windows/Linux) or Command-click (Mac) to select several.
      Selected sections are marked as chapters unless removal is checked.
    </div>

    <div class="check-row">
      <input id="remove-sponsorblock" type="checkbox">
      <label for="remove-sponsorblock">Remove selected sections</label>
    </div>

    <label>Equivalent command (illustrative)</label>
    <pre id="command"></pre>
    <button type="button" class="secondary" id="copy-btn">Copy command</button>
    <button type="button" id="queue-btn">Add to queue</button>
    <button type="button" class="secondary" id="metadata-btn">Get metadata</button>
    <pre id="result" role="status">Results will appear here.</pre>
    <div class="muted small" id="settings-note">Your selected options are saved automatically.</div>
  </section>

  <section class="card">
    <h2>Shared download queue</h2>
    <div class="muted">
      Click a job to view its console output. Updates are shared across clients.
    </div>
    <div id="queue">Loading queue…</div>
  </section>

  <details class="card" id="console-details">
    <summary>
      <span>Download console</span>
      <span id="console-status" class="terminal-status">Waiting…</span>
    </summary>
    <pre id="console-output" role="log" aria-live="polite">No output yet.</pre>
  </details>

  <details class="card" id="history-details">
    <summary><span>Recent downloads</span><span id="history-status" class="terminal-status"></span></summary>
    <div class="body" id="history">Loading…</div>
  </details>
</main>

<script>
  const $ = id => document.getElementById(id);
  const els = {
    url: $("url"), playlist: $("playlist"), mode: $("mode"), quality: $("quality"),
    qualityBox: $("quality-box"), bitrate: $("audio-bitrate"),
    bitrateLabel: $("audio-bitrate-label"), bitrateHint: $("audio-bitrate-hint"),
    thumbnail: $("embed-thumbnail"), metadata: $("embed-metadata"),
    categories: $("sponsorblock-categories"), remove: $("remove-sponsorblock"),
    command: $("command"), result: $("result"), queue: $("queue"),
    queueBtn: $("queue-btn"), metadataBtn: $("metadata-btn"),
    consoleDetails: $("console-details"), consoleStatus: $("console-status"),
    consoleOutput: $("console-output"),
    historyDetails: $("history-details"), history: $("history"),
    historyStatus: $("history-status")
  };
  const formInputs = [
    els.url, els.playlist, els.mode, els.quality, els.bitrate, els.thumbnail,
    els.metadata, els.categories, els.remove
  ];

  const state = {
    jobs: [], selectedJobId: null, queueJson: "", completed: -1,
    failures: 0, timer: null, touched: false, saveTimer: null
  };

  /* ---------- helpers ---------- */

  function shellQuote(value) {
    value = String(value);
    return /^[A-Za-z0-9_@%+=:,./-]+$/.test(value)
      ? value
      : "'" + value.replaceAll("'", "'\\''") + "'";
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, ch => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[ch]);
  }

  function formatDuration(seconds) {
    if (!Number.isFinite(seconds)) return "";
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = Math.floor(seconds % 60);
    const pad = n => String(n).padStart(2, "0");
    return h ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
  }

  function errorText(data) {
    const detail = data && (data.detail ?? data.error);
    if (Array.isArray(detail)) {
      return detail.map(e => `${(e.loc || []).slice(1).join(".")}: ${e.msg}`).join("; ");
    }
    return typeof detail === "string" ? detail : "";
  }

  async function api(path, options = {}) {
    const response = await fetch(path, options);
    let data = null;
    try { data = await response.json(); } catch (_) { /* not JSON */ }
    if (!response.ok) {
      throw new Error(errorText(data) || `HTTP ${response.status}`);
    }
    return data;
  }

  function fileLink(path, label) {
    const href = "/files/" + path.split("/").map(encodeURIComponent).join("/");
    return `<a href="${href}" download>${escapeHtml(label || path.split("/").pop())}</a>`;
  }

  function resultFiles(job) {
    const r = job.result;
    if (!r) return [];
    return r.files?.length ? r.files : (r.file ? [r.file] : []);
  }

  /* ---------- form state ---------- */

  function selectedCategories() {
    return Array.from(els.categories.selectedOptions, o => o.value);
  }

  function currentRequest() {
    return {
      url: els.url.value.trim(),
      playlist: els.playlist.checked,
      mode: els.mode.value,
      quality: els.quality.value,
      audio_bitrate: els.bitrate.value,
      embed_thumbnail: els.thumbnail.checked,
      embed_metadata: els.metadata.checked,
      sponsorblock_categories: selectedCategories(),
      remove_sponsorblock_sections: els.remove.checked
    };
  }

  function updateModeUI() {
    const audio = els.mode.value === "audio";
    els.qualityBox.style.display = audio ? "none" : "";
    els.bitrateLabel.textContent = audio ? "MP3 bitrate" : "Audio bitrate";
    els.bitrate.options[0].textContent =
      audio ? "Default (192 kbps)" : "Keep source audio";
    els.bitrateHint.textContent = audio
      ? ""
      : "Re-encoding audio to AAC saves the video as MP4. It only applies " +
        "when the site serves video and audio separately.";
  }

  function updateCommand() {
    const r = currentRequest();
    const args = ["yt-dlp"];
    if (r.playlist) {
      args.push("--yes-playlist", "--ignore-errors", "-o",
        "%(playlist_title)s/%(playlist_index)s %(title)s [%(id)s].%(ext)s");
    } else {
      args.push("--no-playlist", "-o", "%(title)s [%(id)s].%(ext)s");
    }

    if (r.mode === "audio") {
      const kbps = r.audio_bitrate === "best" ? "192" : r.audio_bitrate;
      args.push("-x", "--audio-format", "mp3", "--audio-quality", kbps + "K");
    } else {
      const q = r.quality;
      args.push("-f", q === "best"
        ? "bv*+ba/b"
        : `bv*[height<=${q}]+ba/b[height<=${q}]/b`);
      if (r.audio_bitrate !== "best") {
        args.push("--merge-output-format", "mp4",
          "--postprocessor-args", `Merger:-c:a aac -b:a ${r.audio_bitrate}k`);
      }
    }

    if (r.embed_thumbnail) args.push("--embed-thumbnail");
    if (r.embed_metadata) args.push("--embed-metadata", "--embed-chapters");
    if (r.sponsorblock_categories.length) {
      args.push(
        r.remove_sponsorblock_sections ? "--sponsorblock-remove" : "--sponsorblock-mark",
        r.sponsorblock_categories.join(",")
      );
    }

    args.push(r.url || "URL");
    els.command.textContent = args.map(shellQuote).join(" ");
  }

  function optionsOnly(request) {
    const { url, ...options } = request;  // the URL is per-job, never saved
    return options;
  }

  function applySettings(s) {
    if (s.mode) els.mode.value = s.mode;
    if (s.quality) els.quality.value = s.quality;
    if (s.audio_bitrate) els.bitrate.value = s.audio_bitrate;
    els.playlist.checked = Boolean(s.playlist);
    els.thumbnail.checked = Boolean(s.embed_thumbnail);
    // Older versions stored these under different names.
    els.metadata.checked = Boolean(s.embed_metadata ?? s.embed_chapters);
    els.remove.checked = Boolean(
      s.remove_sponsorblock_sections ?? s.sponsorblock_remove
    );
    if (Array.isArray(s.sponsorblock_categories)) {
      for (const o of els.categories.options) {
        o.selected = s.sponsorblock_categories.includes(o.value);
      }
    }
  }

  function saveLocal() {
    try {
      localStorage.setItem("yt-dlp-settings", JSON.stringify(currentRequest()));
    } catch (_) { /* storage unavailable */ }
  }

  function pushSettings() {
    // Debounced so dragging through options doesn't send a request per click.
    clearTimeout(state.saveTimer);
    state.saveTimer = setTimeout(() => {
      api("/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(optionsOnly(currentRequest()))
      }).catch(() => { /* offline: the browser copy still has it */ });
    }, 400);
  }

  function saveSettings() {
    state.touched = true;
    saveLocal();
    pushSettings();
  }

  function loadSettings() {
    // Instant: this browser's last choices (also remembers the URL).
    try {
      const s = JSON.parse(localStorage.getItem("yt-dlp-settings") || "{}");
      if (s.url) els.url.value = s.url;
      applySettings(s);
    } catch (_) { /* ignore malformed settings */ }
  }

  async function syncSettings() {
    // Then: the server's copy, shared by every browser and device.
    try {
      const data = await api("/settings");
      if (!data.saved) {
        pushSettings();  // nothing on the server yet: seed it from this browser
      } else if (!state.touched) {
        applySettings(data.options);
        updateModeUI();
        updateCommand();
        saveLocal();
      }
    } catch (_) { /* server copy unavailable; keep the browser copy */ }
  }

  /* ---------- actions ---------- */

  function setBusy(busy) {
    els.queueBtn.disabled = els.metadataBtn.disabled = busy;
  }

  function requireUrl() {
    if (els.url.checkValidity() && els.url.value.trim()) return true;
    els.url.reportValidity();
    els.result.textContent = "Enter a valid http(s) URL first.";
    return false;
  }

  async function post(path, body) {
    return api(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    });
  }

  async function addToQueue() {
    if (!requireUrl()) return;
    saveSettings();
    setBusy(true);
    els.result.textContent = "Adding to shared queue…";
    try {
      const data = await post("/queue", currentRequest());
      state.selectedJobId = data.job_id;
      els.result.textContent = `Queued job ${data.job_id}`;
      els.consoleDetails.open = true;
      refresh();
    } catch (error) {
      els.result.textContent = "Could not queue: " + error.message;
    } finally {
      setBusy(false);
    }
  }

  async function getMetadata() {
    if (!requireUrl()) return;
    saveSettings();
    setBusy(true);
    els.result.textContent = "Looking up…";
    try {
      const d = await post("/metadata", currentRequest());
      if (d.playlist) {
        const shown = (d.entries || []).map((t, i) => `  ${i + 1}. ${t}`);
        if (d.count > shown.length) shown.push(`  … and ${d.count - shown.length} more`);
        els.result.textContent = [
          `Playlist: ${d.title || d.id}`,
          `${d.count} video${d.count === 1 ? "" : "s"}`,
          ...shown
        ].join("\n");
      } else {
        els.result.textContent = [
          d.title || d.id,
          [d.uploader, formatDuration(d.duration)].filter(Boolean).join(" · "),
          d.webpage_url,
          els.playlist.checked ? "(not a playlist: will download as a single video)" : ""
        ].filter(Boolean).join("\n");
      }
    } catch (error) {
      els.result.textContent = "Lookup failed: " + error.message;
    } finally {
      setBusy(false);
    }
  }

  async function copyCommand() {
    try {
      await navigator.clipboard.writeText(els.command.textContent);
      els.result.textContent = "Command copied.";
    } catch (_) {
      els.result.textContent = "Could not copy (clipboard needs HTTPS or localhost).";
    }
  }

  /* ---------- queue, console, history ---------- */

  function jobTitle(job) {
    return job.result?.title || job.request?.url || job.job_id;
  }

  function renderQueue() {
    if (!state.jobs.length) {
      els.queue.textContent = "No queued or recent jobs.";
      return;
    }
    els.queue.innerHTML = state.jobs.map(job => {
      const r = job.request || {};
      const res = job.result || {};
      const details = [
        r.playlist ? "playlist" : null,
        r.mode,
        r.mode === "video" ? r.quality : null,
        res.playlist
          ? `${res.downloaded} of ${res.count} downloaded` +
            (res.failed ? ` (${res.failed} failed)` : "")
          : null
      ].filter(Boolean).join(" · ");
      const files = resultFiles(job);
      const links = files.length === 1
        ? `<div>${fileLink(files[0], "Download " + files[0].split("/").pop())}</div>`
        : files.length
          ? `<div class="file-list">${files.map(f => `<div>${fileLink(f)}</div>`).join("")}</div>`
          : "";
      return `<div class="queue-item ${job.job_id === state.selectedJobId ? "selected" : ""}"
          tabindex="0" data-job-id="${escapeHtml(job.job_id)}">
        <span class="queue-status ${escapeHtml(job.status)}">${escapeHtml(job.status)}</span>
        <strong>${escapeHtml(jobTitle(job))}</strong>
        <div class="muted">${escapeHtml(details)}</div>
        ${job.progress ? `<div class="queue-progress">${escapeHtml(job.progress)}</div>` : ""}
        ${links}
        ${job.error ? `<div class="queue-error">${escapeHtml(job.error)}</div>` : ""}
      </div>`;
    }).join("");
  }

  function selectedJob() {
    return state.jobs.find(j => j.job_id === state.selectedJobId);
  }

  async function refreshConsole() {
    const job = selectedJob();
    if (!job) {
      els.consoleStatus.textContent = "Waiting…";
      els.consoleOutput.textContent = "No output yet.";
      return;
    }
    els.consoleStatus.textContent = `${job.status} — ${jobTitle(job)}`;
    if (!els.consoleDetails.open) return;  // only fetch logs when visible

    const full = await api("/queue/" + encodeURIComponent(job.job_id));
    const pre = els.consoleOutput;
    const atBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 40;
    pre.textContent = (full.log || []).join("\n") +
      (full.progress ? "\n" + full.progress : "");
    if (atBottom) pre.scrollTop = pre.scrollHeight;
  }

  async function refreshHistory() {
    try {
      const rows = await api("/history?limit=50");
      els.historyStatus.textContent = rows.length ? `${rows.length} shown` : "";
      els.history.innerHTML = rows.length ? rows.map(row => `
        <div class="history-item">
          <strong>${escapeHtml(row.title || row.id || row.url)}</strong>
          <div class="muted small">
            ${escapeHtml(new Date(row.downloaded_at).toLocaleString())}
            · ${escapeHtml([row.mode, row.quality].filter(Boolean).join(" "))}
            ${row.playlist_title ? "· from " + escapeHtml(row.playlist_title) : ""}
          </div>
          ${row.file ? `<div>${fileLink(row.file)}</div>` : ""}
        </div>`).join("") : "No downloads yet.";
    } catch (error) {
      els.history.textContent = "History unavailable: " + error.message;
    }
  }

  function schedule() {
    clearTimeout(state.timer);
    const active = state.jobs.some(j => ["queued", "processing"].includes(j.status));
    const base = document.hidden ? 15000 : active ? 1500 : 5000;
    state.timer = setTimeout(refresh, Math.min(base * (1 + state.failures), 30000));
  }

  async function refresh() {
    try {
      const jobs = (await api("/queue")).reverse();  // newest first
      state.failures = 0;
      state.jobs = jobs;

      if (!jobs.some(j => j.job_id === state.selectedJobId)) {
        state.selectedJobId =
          (jobs.find(j => j.status === "processing") || jobs[0])?.job_id || null;
      }

      const json = JSON.stringify(jobs) + state.selectedJobId;
      if (json !== state.queueJson) {
        state.queueJson = json;
        renderQueue();
      }

      const completed = jobs.filter(j => j.status === "completed").length;
      if (state.completed !== completed) {
        state.completed = completed;
        if (els.historyDetails.open) refreshHistory();
      }

      await refreshConsole();
    } catch (error) {
      state.failures += 1;
      els.queue.textContent = "Queue unavailable: " + error.message;
      els.consoleStatus.textContent = "Console unavailable";
    }
    schedule();
  }

  function selectJob(item) {
    state.selectedJobId = item.dataset.jobId;
    state.queueJson = "";
    els.consoleDetails.open = true;
    refresh();
  }

  /* ---------- wiring ---------- */

  loadSettings();
  updateModeUI();
  updateCommand();
  syncSettings();

  for (const input of formInputs) {
    input.addEventListener("input", () => { updateModeUI(); updateCommand(); saveSettings(); });
    input.addEventListener("change", () => { updateModeUI(); updateCommand(); saveSettings(); });
  }
  els.queueBtn.addEventListener("click", addToQueue);
  els.metadataBtn.addEventListener("click", getMetadata);
  $("copy-btn").addEventListener("click", copyCommand);

  els.queue.addEventListener("click", event => {
    if (event.target.closest("a")) return;  // let download links work
    const item = event.target.closest(".queue-item");
    if (item) selectJob(item);
  });
  els.queue.addEventListener("keydown", event => {
    if (event.key !== "Enter") return;
    const item = event.target.closest(".queue-item");
    if (item) selectJob(item);
  });
  els.consoleDetails.addEventListener("toggle", () => {
    if (els.consoleDetails.open) refreshConsole().catch(() => {});
  });
  els.historyDetails.addEventListener("toggle", () => {
    if (els.historyDetails.open) refreshHistory();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refresh();
  });

  refresh();
</script>
</body>
</html>
"""


def json_error(exc: requests.RequestException):
    app.logger.warning("yt-dlp API unreachable: %s", exc)
    return jsonify({"error": "Could not reach the yt-dlp API"}), 502


def forward(method: str, path: str, *, timeout, **kwargs):
    """Relay a small JSON request to the API and return its response."""
    try:
        upstream = http.request(method, f"{API}{path}", timeout=timeout, **kwargs)
    except requests.RequestException as exc:
        return json_error(exc)
    return Response(
        upstream.content,
        status=upstream.status_code,
        content_type=upstream.headers.get("Content-Type", "application/json"),
    )


@app.get("/")
def home():
    # Served as a plain string: no per-request template rendering, and the
    # page's own braces can never be mistaken for template syntax.
    return Response(
        PAGE,
        mimetype="text/html",
        headers={
            "Cache-Control": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": (
                "default-src 'none'; script-src 'unsafe-inline'; "
                "style-src 'unsafe-inline'; connect-src 'self'; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
            ),
        },
    )


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/metadata")
def metadata():
    return forward(
        "POST", "/metadata",
        json=request.get_json(silent=True) or {}, timeout=(5, 120),
    )


@app.get("/queue")
def get_queue():
    return forward("GET", "/queue", timeout=10)


@app.post("/queue")
def enqueue():
    return forward(
        "POST", "/queue",
        json=request.get_json(silent=True) or {}, timeout=10,
    )


@app.get("/queue/<job_id>")
def get_job(job_id):
    return forward("GET", f"/queue/{quote(job_id, safe='')}", timeout=10)


@app.get("/settings")
def get_settings():
    return forward("GET", "/settings", timeout=10)


@app.put("/settings")
def put_settings():
    return forward(
        "PUT", "/settings",
        json=request.get_json(silent=True) or {}, timeout=10,
    )


@app.get("/history")
def get_history():
    return forward("GET", "/history", params=request.args, timeout=10)


PASS_HEADERS = (
    "Content-Type", "Content-Length", "Content-Range",
    "Accept-Ranges", "Content-Disposition", "Last-Modified", "ETag",
)


@app.get("/files/<path:filename>")
def get_file(filename):
    """Stream a finished file through, without buffering it in memory."""
    headers = {"Accept-Encoding": "identity"}
    if "Range" in request.headers:
        headers["Range"] = request.headers["Range"]

    try:
        upstream = http.get(
            f"{API}/files/{quote(filename, safe='/')}",
            headers=headers, stream=True, timeout=(5, 60),
        )
    except requests.RequestException as exc:
        return json_error(exc)

    if upstream.status_code not in (200, 206):
        try:
            return Response(
                upstream.content,
                status=upstream.status_code,
                content_type=upstream.headers.get("Content-Type", "application/json"),
            )
        finally:
            upstream.close()

    def generate():
        try:
            yield from upstream.iter_content(chunk_size=1 << 20)
        finally:
            upstream.close()

    return Response(
        stream_with_context(generate()),
        status=upstream.status_code,
        headers={h: upstream.headers[h] for h in PASS_HEADERS if h in upstream.headers},
    )


if __name__ == "__main__":  # local development only; containers use waitress
    app.run(host="0.0.0.0", port=8080)
