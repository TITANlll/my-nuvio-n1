"""Personal TV add-on. No broadcaster credentials or media URLs in source."""
import hmac
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, unquote

ADDON_ID = "com.n1.private.live"
ITEM = "n1private:tv"
CATALOG = "private-live"
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{32,128}")
def config(env):
    token = env.get("N1_ACCESS_KEY", "")
    if not TOKEN_RE.fullmatch(token):
        return "", []
    data = json.loads(env.get("N1_CHANNELS_JSON", "[]"))
    if not isinstance(data, list) or len(data) > 200:
        raise ValueError("Invalid channel configuration")
    channels = []
    for entry in data:
        if not isinstance(entry, dict):
            raise ValueError("Invalid channel configuration")
        name, url = entry.get("name"), entry.get("url")
        if not isinstance(name, str) or not 1 <= len(name) <= 100 or not isinstance(url, str) or len(url) > 4096:
            raise ValueError("Invalid channel configuration")
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
            raise ValueError("Invalid channel configuration")
        channels.append({"name": name, "title": name, "url": url, "behaviorHints": {"notWebReady": True}})
    return token, channels

def route(path, token, channels):
    if path == "/health":
        return 200, {"ok": True}
    parts = path.split("/", 2)
    if len(parts) != 3 or not token or not hmac.compare_digest(parts[1].encode(), token.encode()):
        return 404, {"error": "Not found"}
    endpoint = unquote(parts[2])
    meta = {"id": ITEM, "type": "tv", "name": "Private TV", "posterShape": "landscape"}
    if endpoint == "manifest.json":
        return 200, {"id": ADDON_ID, "version": "2.0.1", "name": "N1 Private TV", "description": "Personal authorized TV feeds", "types": ["tv"], "resources": ["catalog", {"name": "meta", "types": ["tv"], "idPrefixes": [ITEM]}, {"name": "stream", "types": ["tv"], "idPrefixes": [ITEM]}], "catalogs": [{"type": "tv", "id": CATALOG, "name": "Private TV", "showInHome": False}]}
    if endpoint == "catalog/tv/" + CATALOG + ".json":
        return 200, {"metas": [meta]}
    if endpoint == "meta/tv/" + ITEM + ".json":
        return 200, {"meta": meta}
    if endpoint == "stream/tv/" + ITEM + ".json":
        return 200, {"streams": channels}
    return 404, {"error": "Not found"}

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass
    def do_GET(self):
        status, payload = route(urlsplit(self.path).path, self.server.access_key, self.server.channels)
        raw = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "private, no-store, max-age=0")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

if __name__ == "__main__":
    try:
        key, channels = config(os.environ)
    except (ValueError, TypeError):
        raise SystemExit("Invalid private TV configuration; refusing startup") from None
    http = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "10000"))), Handler)
    http.access_key, http.channels = key, channels
    print("Private TV service listening; no credentials or URLs logged", flush=True)
    http.serve_forever()
