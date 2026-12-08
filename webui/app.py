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
    @media (max-width: 560px) {
      .row { grid-template-columns: 1fr; }
      .card { padding: 16px; }
    }
  </style>
</head>
<body>
<main>
  <h1>yt-dlp downloader</h1>
  <div class="muted">
    Choose options, preview the command, and send the job to your server.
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

    <label for="command">Command preview</label>
    <pre id="command"></pre>

    <button type="button" onclick="downloadMedia()">Download</button>
    <button type="button" class="secondary" onclick="getMetadata()">
      Get metadata
    </button>

    <pre id="result">Results will appear here.</pre>
  </section>
</main>

<script>
  const urlInput = document.getElementById("url");
  const modeInput = document.getElementById("mode");
  const qualityInput = document.getElementById("quality");
  const qualityBox = document.getElementById("quality-box");
  const commandBox = document.getElementById("command");
  const resultBox = document.getElementById("result");

  function shellQuote(value) {
    return "'" + value.replaceAll("'", "'\\\\''") + "'";
  }

  function updateCommand() {
    const url = urlInput.value.trim() || "URL";

    if (modeInput.value === "audio") {
      qualityBox.style.display = "none";
      commandBox.textContent =
        "yt-dlp -x --audio-format mp3 --audio-quality 192K " +
        shellQuote(url);
      return;
    }

    qualityBox.style.display = "";

    const quality = qualityInput.value;
    const format = quality === "best"
      ? "bv*+ba/b"
      : "bv*[height<=" + quality + "]+ba/b[height<=" + quality + "]/b";

    commandBox.textContent =
      "yt-dlp -f " + shellQuote(format) + " " + shellQuote(url);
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
          url: url,
          mode: modeInput.value,
          quality: qualityInput.value
        })
      });

      const data = await response.json();
      resultBox.textContent = JSON.stringify(data, null, 2);
    } catch (error) {
      resultBox.textContent = "Request failed: " + error;
    }
  }

  function downloadMedia() {
    submit("/download");
  }

  function getMetadata() {
    submit("/metadata");
  }

  urlInput.addEventListener("input", updateCommand);
  modeInput.addEventListener("change", updateCommand);
  qualityInput.addEventListener("change", updateCommand);

  updateCommand();
</script>
</body>
</html>
"""

@app.get("/")
def home():
    return render_template_string(PAGE)

@app.post("/<action>")
def call_api(action):
    if action not in ("metadata", "download"):
        return jsonify({"error": "Unknown action"}), 404

    try:
        response = requests.post(
            f"{API}/{action}",
            json=request.get_json(),
            timeout=(5, 3600),
        )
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
    except requests.RequestException as exc:
        return jsonify({
            "error": f"Could not reach yt-dlp API: {exc}"
        }), 502

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
