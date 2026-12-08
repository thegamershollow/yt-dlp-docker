import os
import requests
from flask import Flask, jsonify, render_template_string, request

app = Flask(__name__)
API = os.getenv("YT_DLP_API", "http://yt-dlp-api:8000")

PAGE = """
<!doctype html>
<html>
<head>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>yt-dlp</title>
  <style>
    body { font: 16px system-ui; max-width: 680px; margin: 3rem auto; padding: 0 1rem; }
    input { box-sizing: border-box; width: 100%; padding: .7rem; margin: .5rem 0; }
    button { padding: .65rem 1rem; margin-right: .5rem; }
    pre { white-space: pre-wrap; background: #f2f2f2; padding: 1rem; }
  </style>
</head>
<body>
  <h1>yt-dlp</h1>
  <form id="form">
    <label for="url">Video URL</label>
    <input id="url" type="url" required placeholder="https://…">
    <button type="button" onclick="send('/metadata')">Get metadata</button>
    <button type="button" onclick="send('/download')">Download</button>
  </form>
  <pre id="result">Results will appear here.</pre>
  <script>
    async function send(path) {
      const result = document.getElementById('result');
      result.textContent = 'Working…';
      try {
        const response = await fetch(path, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({url: document.getElementById('url').value})
        });
        const data = await response.json();
        result.textContent = JSON.stringify(data, null, 2);
      } catch (e) {
        result.textContent = 'Request failed: ' + e;
      }
    }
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
        return (response.content, response.status_code, {
            "Content-Type": response.headers.get(
                "Content-Type", "application/json"
            )
        })
    except requests.RequestException as exc:
        return jsonify({"error": f"Could not reach yt-dlp API: {exc}"}), 502

app.run(host="0.0.0.0", port=8080)
