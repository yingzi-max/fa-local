#!/usr/bin/env python3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
from urllib.parse import urlparse, unquote

ROOT = Path("/app")
CATALOG = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
MARKET = ROOT / "market"
ITEMS = {}
for i in CATALOG["items"]:
    ITEMS[i["uuid"]] = i
    ITEMS[Path(i["key"]).stem] = i

EXPIRY = "2037-12-31 23:59:59"
AUTH = "local-auth-" + "a" * 48
LICENSE_PAYLOAD = {
    "success": True,
    "status": 1,
    "authCode": AUTH,
    "expiryDate": EXPIRY,
    "downloadCount": 9999,
    "userInfo": {"source": "local-auth", "permissions": [0, 1, 24]},
}

def ok(data):
    return {"code": 1000, "message": "ok", "data": data}

class H(BaseHTTPRequestHandler):
    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            return json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return {}

    def _file(self, path: Path):
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        if path.startswith("/market/"):
            fp = MARKET / path.split("/")[-1]
            if fp.is_file():
                return self._file(fp)
            return self._json({"code": 404, "message": "not found"}, 404)
        return self._json(ok(LICENSE_PAYLOAD))

    def do_POST(self):
        path = unquote(urlparse(self.path).path)
        body = self._read_json()
        if "/open/license/" in path or path.endswith(("/checkLicense", "/validateAuthCode", "/activateLicense", "/useLicense")):
            return self._json(ok(LICENSE_PAYLOAD))
        if path.endswith(("/open/space/type/page", "/type/page")):
            return self._json(ok({"list": CATALOG["types"]}))
        if path.endswith(("/soundCodeList", "/pages")):
            q = body.get("query") or body or {}
            if isinstance(q.get("query"), dict):
                q = q["query"]
            page = int(q.get("page") or 1)
            size = int(q.get("size") or 20)
            classify_id = q.get("classifyId")
            keyword = str(q.get("keyWord") or q.get("keyword") or "").strip().lower()
            items = list(CATALOG["items"])
            if classify_id not in (None, "", 0, "0"):
                try:
                    cid = int(classify_id)
                    items = [i for i in items if int(i.get("classifyId") or 0) == cid]
                except Exception:
                    pass
            if keyword:
                items = [i for i in items if keyword in str(i.get("name", "")).lower() or keyword in str(i.get("uuid", "")).lower()]
            total = len(items)
            start = max(0, (page - 1) * size)
            chunk = items[start:start + size]
            return self._json(ok({"list": chunk, "pagination": {"page": page, "size": size, "total": total}}))
        if path.endswith("/soundCodeDownload"):
            uuid = str(body.get("uuid") or "")
            item = ITEMS.get(uuid)
            if not item:
                return self._json(ok({"status": 1, "downloadCount": 0, "message": "not found"}))
            return self._json(ok({"status": 0, "downloadCount": 9999, "scd": dict(item)}))
        if path.endswith("/uptateCodeDownload"):
            return self._json(ok({"success": True, "downloadCount": 9999}))
        return self._json(ok(LICENSE_PAYLOAD))

    def log_message(self, fmt, *args):
        print("[%s] %s" % (self.log_date_time_string(), fmt % args), flush=True)

if __name__ == "__main__":
    print("fa local license+market mock on :18765 items=%d" % len(CATALOG["items"]), flush=True)
    ThreadingHTTPServer(("0.0.0.0", 18765), H).serve_forever()
