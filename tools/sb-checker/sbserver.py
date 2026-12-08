#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""软银账密实时校验 HTTP 服务（零第三方依赖，只用标准库）。

接口:
  GET  /health         -> {"ok": true}
  POST /check          body {"id": "...", "password": "..."}
                       -> {"ok": bool, "verdict": "...", "detail": "..."}

verdict: ok / bad / expired / blocked / maintenance / unknown / error
只有 ok 才返回 ok=true；调用方据此决定是否放行并入库。

串行处理（一把锁），避免同一个代理出口并发被 SoftBank 风控。
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sb_check import check, load_config  # noqa: E402

CFG = load_config(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), {})
LOCK = threading.Lock()
PORT = int(os.environ.get("SBCHECK_PORT", "8899"))


class Handler(BaseHTTPRequestHandler):
    server_version = "sbcheck/1.0"

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def do_GET(self):
        if self.path.rstrip("/") in ("", "/health"):
            self._send(200, {"ok": True, "service": "sbcheck"})
        else:
            self._send(404, {"ok": False, "detail": "not found"})

    def do_POST(self):
        if self.path.rstrip("/") != "/check":
            self._send(404, {"ok": False, "detail": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            self._send(400, {"ok": False, "verdict": "bad", "detail": "bad json"})
            return

        sid = (payload.get("id") or "").strip()
        pwd = payload.get("password") or ""
        if not sid or not pwd:
            self._send(400, {"ok": False, "verdict": "bad", "detail": "missing id/password"})
            return

        with LOCK:
            try:
                res = check(sid, pwd, CFG)
            except Exception as e:
                self._send(200, {"ok": False, "verdict": "error",
                                 "detail": "%s: %s" % (type(e).__name__, str(e)[:120])})
                return

        verdict = res.get("verdict", "unknown")
        self._send(200, {
            "ok": verdict == "ok",
            "verdict": verdict,
            "detail": res.get("detail", ""),
        })


def main():
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("[sbserver] listening on %d" % PORT, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
