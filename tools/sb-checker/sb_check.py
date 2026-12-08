# -*- coding: utf-8 -*-
"""单个 SoftBank / Y!mobile 账号密码校验。

关键点（2026-12-08 实测）：
  * iPhone UA 会命中 SoftBank 的设备检测（ipstart -> entitlement.l.softbank.ne.jp/ChkTmn），
    该域名是 SoftBank 内网域名，公网 NXDOMAIN，非 SoftBank 网络必死。
  * Android / PC UA 直接返回 login.php 表单，带 ticket，可正常提交。
  * login.php 只接受 POST（GET 返回 405）。
  * 成功 = 302 到 doReceiveSbid / 规约页；失败 = 200 + 「ログインできません」；
    ticket/cookie 断了 = 200 + 「セッションの有効期限が切れました」。

用法:
  python sb_check.py --id e.xxx@i.softbank.jp --password xxx
  python sb_check.py --id xxx --password xxx --no-submit          # 只验证能否拿到票
  python sb_check.py --id xxx --password xxx --site ym --json
"""
import argparse
import json
import os
import random
import re
import sys
import time

import requests

from classify import classify

ANDROID_UA = ("Mozilla/5.0 (Linux; Android 13; SO-52C) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/120.0.0.0 Mobile Safari/537.36")

SB_AUTH = ("https://id.my.softbank.jp/sbid_auth/type1/2.0/authorization.php"
           "?response_type=code&client_id=NiErUhdnG2QeBOcMx9SvZI3ApKDXW58A"
           "&redirect_uri=https%3A%2F%2Fmy.softbank.jp%2Fmsb%2Fd%2Fauth%2FdoReceiveSbid"
           "&display=touch&prompt=login&scope=openid&state={state}&nonce={nonce}"
           "&ui_locales=ja&acr_value=1&amr=me")
YM_AUTH = ("https://id.my.ymobile.jp/sbid_auth/type1/2.0/authorization.php"
           "?response_type=code&client_id=NiErUhdnG2QeBOcMx9SvZI3ApKDXW58A"
           "&redirect_uri=https%3A%2F%2Fmy.ymobile.jp%2Fmuc%2Fd%2Fauth%2FdoReceiveSbid"
           "&display=touch&prompt=login&scope=openid&state={state}&nonce={nonce}"
           "&ui_locales=ja&acr_value=1&amr=me")

DEFAULTS = {
    "auth_url_sb": SB_AUTH,
    "auth_url_ym": YM_AUTH,
    "login_path": "login.php",
    "user_agent": ANDROID_UA,
    "timeout": 35,
    "retries": 3,
    "proxy": "",
    "min_interval": 8,
    "max_interval": 20,
}

VERDICT_EXIT = {"ok": 0, "bad": 1, "expired": 2, "unknown": 2,
                "blocked": 3, "maintenance": 4, "error": 9}


def load_config(path, overrides):
    cfg = dict(DEFAULTS)
    if path and os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    for k, v in overrides.items():
        if v not in (None, ""):
            cfg[k] = v
    return cfg


def make_session(cfg, proxy=None):
    s = requests.Session()
    p = proxy or cfg.get("proxy") or ""
    if p:
        s.proxies = {"http": p, "https": p}
    s.headers.update({
        "User-Agent": cfg["user_agent"],
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ja-JP,ja;q=0.9",
        "Upgrade-Insecure-Requests": "1",
    })
    return s


def fetch(session, url, cfg, **kw):
    last = None
    for i in range(int(cfg["retries"])):
        try:
            return session.get(url, timeout=cfg["timeout"], **kw)
        except Exception as e:
            last = e
            time.sleep(3 + i * 4)
    raise last


def extract_ticket(html):
    m = re.search(r'name="ticket"[^>]*value="([^"]*)"', html)
    return m.group(1) if m else None


def check(sid, password, cfg, site="sb", proxy=None, submit=True):
    tpl = cfg["auth_url_ym"] if site == "ym" else cfg["auth_url_sb"]
    host = "id.my.ymobile.jp" if site == "ym" else "id.my.softbank.jp"
    state = "%012x" % random.getrandbits(48)
    url = tpl.replace("{state}", state).replace("{nonce}", state[::-1])
    login_url = "https://%s/sbid_auth/type1/2.0/%s" % (host, cfg["login_path"])
    steps = []

    session = make_session(cfg, proxy)
    try:
        r = fetch(session, url, cfg)
    except Exception as e:
        return {"verdict": "error", "detail": "请求授权页失败: %s" % type(e).__name__, "steps": steps}

    steps.append("GET auth -> %s len=%d" % (r.status_code, len(r.text)))

    if "redirectOkUrl" in r.text and "loginForm" not in r.text:
        return {"verdict": "blocked",
                "detail": "命中 SoftBank 设备检测（改用 Android/PC UA 可绕过）", "steps": steps}

    ticket = extract_ticket(r.text)
    steps.append("ticket=%s" % (ticket[:24] + "..." if ticket else None))
    if not ticket:
        v, d = classify(r.status_code, r.headers.get("Location"), r.text, r.url)
        return {"verdict": v, "detail": d + "（未拿到 ticket）", "steps": steps}

    if not submit:
        return {"verdict": "unknown", "detail": "已拿到 ticket（no-submit）", "ticket": ticket, "steps": steps}

    try:
        r2 = session.post(login_url, data={"ticket": ticket, "telnum": sid, "password": password},
                          allow_redirects=False, timeout=cfg["timeout"],
                          headers={"Referer": r.url, "Origin": "https://" + host,
                                   "Content-Type": "application/x-www-form-urlencoded"})
    except Exception as e:
        return {"verdict": "error", "detail": "提交失败: %s" % type(e).__name__, "steps": steps}

    steps.append("POST login -> %s loc=%s len=%d" % (
        r2.status_code, (r2.headers.get("Location") or "")[:120], len(r2.text)))
    v, d = classify(r2.status_code, r2.headers.get("Location"), r2.text, r2.url)
    return {"verdict": v, "detail": d, "steps": steps}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--site", default="sb", choices=["sb", "ym"])
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--proxy")
    ap.add_argument("--no-submit", action="store_true", help="只验证能否拿到 ticket，不提交账密")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()

    cfg = load_config(a.config, {"proxy": a.proxy})
    res = check(a.id, a.password, cfg, site=a.site, proxy=a.proxy, submit=not a.no_submit)

    if a.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print("verdict : %s" % res["verdict"])
        print("detail  : %s" % res["detail"])
        if a.verbose:
            for s in res["steps"]:
                print("  - " + s)
    sys.exit(VERDICT_EXIT.get(res["verdict"], 9))


if __name__ == "__main__":
    main()
