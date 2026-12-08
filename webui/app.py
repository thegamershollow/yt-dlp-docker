import os

import requests
from flask import Flask, jsonify, render_template_string, request


app = Flask(__name__)
API = os.getenv("YT_DLP_API", "http://yt-dlp-api:8000")

PAGE = """
<!doctype html>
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
    .muted { color: #9aa5bc; }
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
    button.secondary {
      color: #e8ecf5;
      background: #28334b;
    }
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
    .queue-item.selected { border-color: #69d6b2; }
    .queue-status {
      float: right;
      color: #69d6b2;
      text-transform: capitalize;
    }
    .queue-error { color: #ff9c9c; margin-top: 6px; }

    .terminal-card { padding: 0; overflow: hidden; }
    .terminal-card details summary {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      padding: 16px 22px;
      color: #b9c4d8;
      cursor: pointer;
      list-style: none;
    }
    .terminal-card details summary::-webkit-details-marker { display: none; }
    .terminal-card details summary::before {
      content: "▶";
      color: #69d6b2;
      font-size: 12px;
    }
    .terminal-card details[open] summary::before { content: "▼"; }
    .terminal-status {
      color: #69d6b2;
      font: 13px ui-monospace, SFMono-Regular, Consolas, monospace;
      text-align: right;
    }
    .terminal-card pre {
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
    @media (max-width: 560px) {
      .row { grid-template-columns: 1fr; }
      .card { padding: 16px; }
      .terminal-card { padding: 0; }
      .terminal-card details summary { padding: 14px 16px; }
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
    </div>

    <div class="check-row">
      <input id="embed-thumbnail" type="checkbox">
      <label for="embed-thumbnail">Embed thumbnail</label>
    </div>

    <div class="check-row">
      <input id="embed-chapters" type="checkbox">
      <label for="embed-chapters">Embed chapters and metadata</label>
    </div>

    <label for="sponsorblock-categories">SponsorBlock categories</label>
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
    <div class="muted">
      Use Ctrl-click (Windows/Linux) or Command-click (Mac) to select multiple.
    </div>

    <div class="check-row">
      <input id="sponsorblock-remove" type="checkbox">
      <label for="sponsorblock-remove">
        Remove selected sections when possible
      </label>
    </div>

    <label for="command">Command preview</label>
    <pre id="command"></pre>
    <button type="button" class="secondary" onclick="copyCommand()">
      Copy command
    </button>
    <button type="button" onclick="downloadMedia()">Add to queue</button>
    <button type="button" class="secondary" onclick="getMetadata()">
      Get metadata
    </button>
    <pre id="result">Results will appear here.</pre>
  </section>

  <section class="card">
    <h2>Shared download queue</h2>
    <div class="muted">
      Click a job to view its console output below. Updates are shared across clients.
    </div>
    <div id="queue">Loading queue…</div>
  </section>

  <section class="card terminal-card">
    <details id="console-details">
      <summary>
        <span>Download console</span>
        <span id="console-status" class="terminal-status">Waiting…</span>
      </summary>
      <pre id="console-output" role="log" aria-live="polite">No output yet.</pre>
    </details>
  </section>
</main>

<script>
  const urlInput = document.getElementById("url");
  const modeInput = document.getElementById("mode");
  const qualityInput = document.getElementById("quality");
  const qualityBox = document.getElementById("quality-box");
  const commandBox = document.getElementById("command");
  const resultBox = document.getElementById("result");
  const queueBox = document.getElementById("queue");
  const consoleStatus = document.getElementById("console-status");
  const consoleOutput = document.getElementById("console-output");
  const embedThumbnailInput = document.getElementById("embed-thumbnail");
  const embedChaptersInput = document.getElementById("embed-chapters");
  const sponsorblockCategoriesInput =
    document.getElementById("sponsorblock-categories");
  const sponsorblockRemoveInput =
    document.getElementById("sponsorblock-remove");

  let selectedJobId = null;
  let latestJobs = [];

  function shellQuote(value) {
    return "'" + String(value).replaceAll("'", "'\\\\''") + "'";
  }

  function selectedSponsorblockCategories() {
    return Array.from(
      sponsorblockCategoriesInput.selectedOptions,
      option => option.value
    );
  }

  function currentOptions() {
    return {
      embed_thumbnail: embedThumbnailInput.checked,
      embed_chapters: embedChaptersInput.checked,
      sponsorblock_categories: selectedSponsorblockCategories(),
      sponsorblock_remove: sponsorblockRemoveInput.checked
    };
  }

  function updateCommand() {
    const url = urlInput.value.trim() || "URL";
    const options = currentOptions();
    const args = ["yt-dlp"];

    if (modeInput.value === "audio") {
      args.push("-x", "--audio-format", "mp3", "--audio-quality", "192K");
    } else {
      const quality = qualityInput.value;
      const format = quality === "best"
        ? "bv*+ba/b"
        : "bv*[height<=" + quality + "]+ba/b[height<=" + quality + "]/b";

      args.push("-f", format);
    }

    if (options.embed_thumbnail) args.push("--embed-thumbnail");
    if (options.embed_chapters) args.push("--embed-metadata");

    if (options.sponsorblock_categories.length) {
      args.push(
        options.sponsorblock_remove
          ? "--sponsorblock-remove"
          : "--sponsorblock-mark",
        options.sponsorblock_categories.join(",")
      );
    }

    args.push(url);
    commandBox.textContent = args.map(shellQuote).join(" ");
    qualityBox.style.display = modeInput.value === "audio" ? "none" : "";
  }

  function saveSettings() {
    localStorage.setItem("yt-dlp-settings", JSON.stringify({
      url: urlInput.value,
      mode: modeInput.value,
      quality: qualityInput.value,
      ...currentOptions()
    }));
  }

  function loadSettings() {
    try {
      const settings = JSON.parse(
        localStorage.getItem("yt-dlp-settings") || "{}"
      );

      if (settings.url) urlInput.value = settings.url;
      if (settings.mode) modeInput.value = settings.mode;
      if (settings.quality) qualityInput.value = settings.quality;

      embedThumbnailInput.checked = Boolean(settings.embed_thumbnail);
      embedChaptersInput.checked = Boolean(settings.embed_chapters);
      sponsorblockRemoveInput.checked = Boolean(settings.sponsorblock_remove);

      if (Array.isArray(settings.sponsorblock_categories)) {
        for (const option of sponsorblockCategoriesInput.options) {
          option.selected =
            settings.sponsorblock_categories.includes(option.value);
        }
      }
    } catch (_) {
      // Ignore malformed local settings.
    }
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, char => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;"
    })[char]);
  }

  function jobTitle(job) {
    const jobRequest = job.request || {};
    return job.result?.title || jobRequest.url || job.job_id || "Download";
  }

  function renderConsole(job) {
    if (!job) {
      consoleStatus.textContent = "Waiting…";
      consoleOutput.textContent = "No output yet.";
      return;
    }

    consoleStatus.textContent =
      `${job.status || "unknown"} — ${jobTitle(job)}`;

    const log = job.log;
    if (Array.isArray(log) && log.length) {
      consoleOutput.textContent = log.join("\\n");
    } else if (typeof log === "string" && log.length) {
      consoleOutput.textContent = log;
    } else if (job.error) {
      consoleOutput.textContent = String(job.error);
    } else {
      consoleOutput.textContent =
        "Waiting for console output from the API…";
    }

    consoleOutput.scrollTop = consoleOutput.scrollHeight;
  }

  function renderQueue(jobs) {
    if (!jobs.length) {
      queueBox.textContent = "No queued or recent jobs.";
      return;
    }

    queueBox.innerHTML = jobs.map(job => {
      const jobRequest = job.request || {};
      const details = [
        jobRequest.mode,
        jobRequest.mode === "video" ? jobRequest.quality : null
      ].filter(Boolean).join(" · ");

      return `<div class="queue-item ${
        job.job_id === selectedJobId ? "selected" : ""
      }" data-job-id="${escapeHtml(job.job_id || "")}">
        <span class="queue-status">${escapeHtml(job.status || "unknown")}</span>
        <strong>${escapeHtml(jobTitle(job))}</strong>
        <div class="muted">${escapeHtml(details)}</div>
        ${job.error
          ? `<div class="queue-error">${escapeHtml(job.error)}</div>`
          : ""}
      </div>`;
    }).join("");

    queueBox.querySelectorAll(".queue-item").forEach(item => {
      item.addEventListener("click", () => {
        selectedJobId = item.dataset.jobId;
        const job = latestJobs.find(entry => entry.job_id === selectedJobId);
        renderQueue(latestJobs);
        renderConsole(job);
        document.getElementById("console-details").open = true;
      });
    });
  }

  async function submit(path) {
    const url = urlInput.value.trim();

    if (!url) {
      resultBox.textContent = "Enter a URL first.";
      return;
    }

    resultBox.textContent = "Working…";

    try {
      const response = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url,
          mode: modeInput.value,
          quality: qualityInput.value,
          ...currentOptions()
        })
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || data.error || "Request failed");
      }

      resultBox.textContent = JSON.stringify(data, null, 2);
    } catch (error) {
      resultBox.textContent = "Request failed: " + error.message;
    }
  }

  async function downloadMedia() {
    const url = urlInput.value.trim();

    if (!url) {
      resultBox.textContent = "Enter a URL first.";
      return;
    }

    saveSettings();
    resultBox.textContent = "Adding to shared queue…";

    try {
      const response = await fetch("/queue", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url,
          mode: modeInput.value,
          quality: qualityInput.value,
          ...currentOptions()
        })
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || data.error || "Could not enqueue job");
      }

      selectedJobId = data.job_id;
      resultBox.textContent = `Queued job ${data.job_id}`;
      document.getElementById("console-details").open = true;
      refreshQueue();
    } catch (error) {
      resultBox.textContent = "Request failed: " + error.message;
    }
  }

  function getMetadata() {
    saveSettings();
    submit("/metadata");
  }

  async function copyCommand() {
    try {
      await navigator.clipboard.writeText(commandBox.textContent);
      resultBox.textContent = "Command copied.";
    } catch (_) {
      resultBox.textContent = "Could not copy command.";
    }
  }

  async function refreshQueue() {
    try {
      const response = await fetch("/queue");
      const jobs = await response.json();

      if (!response.ok) throw new Error("Could not load queue");
      if (!Array.isArray(jobs)) throw new Error("Unexpected queue response");

      latestJobs = jobs;

      if (!selectedJobId || !jobs.some(job => job.job_id === selectedJobId)) {
        const activeJob = [...jobs].reverse().find(job =>
          ["processing", "downloading"].includes(
            String(job.status || "").toLowerCase()
          )
        );
        selectedJobId = activeJob?.job_id || jobs.at(-1)?.job_id || null;
      }

      renderQueue(jobs);
      renderConsole(jobs.find(job => job.job_id === selectedJobId));
    } catch (error) {
      queueBox.textContent = "Queue unavailable: " + error.message;
      consoleStatus.textContent = "Console unavailable.";
    }
  }

  loadSettings();

  [
    urlInput,
    modeInput,
    qualityInput,
    embedThumbnailInput,
    embedChaptersInput,
    sponsorblockCategoriesInput,
    sponsorblockRemoveInput
  ].forEach(input => {
    input.addEventListener("input", () => {
      updateCommand();
      saveSettings();
    });
    input.addEventListener("change", () => {
      updateCommand();
      saveSettings();
    });
  });

  updateCommand();
  refreshQueue();
  setInterval(refreshQueue, 1500);
</script>
</body>
</html>
"""


@app.get("/")
def home():
    return render_template_string(PAGE)


def proxy_response(response):
    return (
        response.content,
        response.status_code,
        {
            "Content-Type": response.headers.get(
                "Content-Type",
                "application/json",
            )
        },
    )


@app.post("/<action>")
def call_api(action):
    if action not in ("metadata", "download"):
        return jsonify({"error": "Unknown action"}), 404

    try:
        response = requests.post(
            f"{API}/{action}",
            json=request.get_json(silent=True) or {},
            timeout=(5, 3600),
        )
        return proxy_response(response)
    except requests.RequestException as exc:
        return jsonify({"error": f"Could not reach yt-dlp API: {exc}"}), 502


@app.get("/queue")
def get_queue():
    try:
        return proxy_response(requests.get(f"{API}/queue", timeout=10))
    except requests.RequestException as exc:
        return jsonify({"error": f"Could not reach yt-dlp API: {exc}"}), 502


@app.post("/queue")
def enqueue():
    try:
        response = requests.post(
            f"{API}/queue",
            json=request.get_json(silent=True) or {},
            timeout=10,
        )
        return proxy_response(response)
    except requests.RequestException as exc:
        return jsonify({"error": f"Could not reach yt-dlp API: {exc}"}), 502


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
