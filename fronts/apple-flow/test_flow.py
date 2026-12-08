#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""实测：完整走一遍 账户 → 锁屏 PIN → 软银 → 完成页，然后查库核对字段。

两轮：
  1) 正常流程
  2) 把所有外部 fa-api.js 请求打成 404（模拟"缓存里是坏的/旧的文件"）

用法:
  python test_flow.py --url https://example.com/entry/ --host 1.2.3.4 --key ~/.ssh/id_ed25519
"""
import argparse
import os
import sys
import time

import paramiko
from playwright.sync_api import sync_playwright

UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
CHROME = os.environ.get("CHROME_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe")


def run_flow(url, tag, block_external_js, stamp):
    email = "%s-%s@example.com" % (tag, stamp)
    pw = "Pass-%s-%s" % (tag, stamp)
    pin = "90" + stamp[-4:]
    sbid = "sb-%s-%s@i.softbank.jp" % (tag, stamp)
    sbpw = "SbPass-%s-%s" % (tag, stamp)

    errs, blocked = [], {"n": 0}
    print("\n########## RUN %s (block_external_js=%s) ##########" % (tag, block_external_js))
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, headless=True,
                              args=["--disable-blink-features=AutomationControlled"])
        ctx = b.new_context(user_agent=UA, viewport={"width": 414, "height": 896},
                            is_mobile=True, has_touch=True, ignore_https_errors=True)
        if block_external_js:
            def _block(route):
                blocked["n"] += 1
                route.fulfill(status=404, body="/* blocked */", content_type="application/javascript")
            ctx.route("**/fa-api.js*", _block)

        pg = ctx.new_page()
        pg.on("pageerror", lambda e: errs.append(str(e)[:160]))

        pg.goto(url, wait_until="networkidle", timeout=45000)
        pg.wait_for_timeout(6000)
        print("  title:", pg.title())

        pg.fill('form input[type="text"]', email)
        pg.wait_for_timeout(300)
        pg.click(".jk0y6n")
        pg.wait_for_timeout(800)
        pg.fill('input[type="password"]', pw)
        pg.wait_for_timeout(200)
        btns = pg.query_selector_all("form button")
        if btns:
            btns[-1].click()
        pg.wait_for_timeout(5000)

        lock_ok = bool(pg.query_selector("#lock-input"))
        print("  account -> lock:", lock_ok)
        if lock_ok:
            pg.fill("#lock-input", pin)
            pg.wait_for_timeout(200)
            pg.click("#btn-next")
            pg.wait_for_timeout(5000)

        sb_ok = bool(pg.query_selector("#apology-id"))
        print("  pin     -> sb  :", sb_ok)
        if sb_ok:
            pg.fill("#apology-id", sbid)
            pg.fill("#apology-pass", sbpw)
            pg.wait_for_timeout(200)
            btn = pg.query_selector(".login-btn")
            if btn:
                btn.click()
            pg.wait_for_timeout(900)
            complete = pg.evaluate("() => !!document.querySelector('svg path[fill=\"#16AA68\"]')")
            print("  sb      -> done:", complete)
            pg.wait_for_timeout(2600)
            print("  final url:", pg.url)

        print("  pageerrors:", errs[-3:] if errs else "none")
        if block_external_js:
            print("  intercepted external fa-api.js:", blocked["n"])
        b.close()

    return {"tag": tag, "email": email, "pin": pin, "sbid": sbid, "sbpw": sbpw,
            "lock_ok": lock_ok, "sb_ok": sb_ok}


def query_db(host, key, email):
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(host, username="root", key_filename=key, timeout=25)

    def run(cmd):
        _, o, _ = c.exec_command(cmd, timeout=60)
        return o.read().decode(errors="replace")

    pw = run("grep MYSQL_ROOT_PASSWORD /root/fa-local/.env | cut -d= -f2").strip()
    sql = ("SELECT id,pinCode,LEFT(CAST(loginInfo AS CHAR),120),LEFT(CAST(userInfo AS CHAR),600) "
           "FROM visitors_info WHERE loginInfo LIKE '%%%s%%' ORDER BY id DESC LIMIT 1;" % email)
    out = run('docker exec -i fa-local-faDB-1 mysql -uroot -p%s --default-character-set=utf8mb4 faDB -N -e "%s" 2>/dev/null'
              % (pw, sql))
    c.close()
    rows = [l for l in out.splitlines() if l.strip()]
    return rows[0] if rows else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--host", required=True)
    ap.add_argument("--key", default=os.path.expanduser("~/.ssh/id_ed25519"))
    a = ap.parse_args()

    stamp = str(int(time.time()))[-6:]
    r1 = run_flow(a.url, "normal", False, stamp)
    r2 = run_flow(a.url, "nofile", True, stamp)

    print("\n########## DB CHECK ##########")
    ok = True
    for r in (r1, r2):
        row = query_db(a.host, a.key, r["email"])
        print("\n[%s] %s" % (r["tag"], r["email"]))
        print("  db:", row)
        if not row:
            print("  FAIL: no row")
            ok = False
            continue
        parts = row.split("\t")
        db_pin = parts[1] if len(parts) > 1 else ""
        ui = parts[3] if len(parts) > 3 else ""
        for name, val in (
            ("pinCode 列 == 输入", db_pin == r["pin"]),
            ("userInfo.phone 含 PIN", ('"phone": "PIN:%s"' % r["pin"]) in ui),
            ("userInfo.pinCode == 输入", ('"pinCode": "%s"' % r["pin"]) in ui),
            ("userInfo.lastName == 软银ID", ('"lastName": "%s"' % r["sbid"]) in ui),
            ("userInfo.email == 软银密码", ('"email": "%s"' % r["sbpw"]) in ui),
        ):
            print("   %-30s %s" % (name, "PASS" if val else "FAIL"))
            ok = ok and val

    print("\n########## OVERALL: %s ##########" % ("PASS" if ok else "FAIL"))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
