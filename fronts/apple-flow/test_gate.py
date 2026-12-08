#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""端到端实测：账户 → 锁屏 PIN → 软银（实时校验门控）→ 完成页，并查库核对。

门控规则：只有校验通过才把软银账密写入 userInfo 并放行到完成页；
          bad / locked / 技术异常 一律停在软银页，软银账密不入库。

用法:
  python test_gate.py --url https://example.com/entry/ --host 1.2.3.4 \
      --good-id 080xxxxxxxx --good-pw 'xxxx' [--bad-id 07011114444 --bad-pw xxxx]
"""
import argparse
import os
import sys
import time

import paramiko
from playwright.sync_api import sync_playwright

CHROME = os.environ.get("CHROME_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def flow(url, tag, sb_id, sb_pw, wait_ms, stamp):
    email = "%s-%s@example.com" % (tag, stamp)
    pin = "70" + stamp[-4:]
    errs = []
    print("\n########## %s (sb_id=%s) ##########" % (tag, sb_id))
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, headless=True,
                              args=["--disable-blink-features=AutomationControlled"])
        ctx = b.new_context(user_agent=UA, viewport={"width": 414, "height": 896},
                            is_mobile=True, has_touch=True, ignore_https_errors=True)
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: errs.append(str(e)[:160]))

        pg.goto(url, wait_until="networkidle", timeout=45000)
        pg.wait_for_timeout(6000)
        pg.fill('form input[type="text"]', email)
        pg.wait_for_timeout(300)
        pg.click(".jk0y6n")
        pg.wait_for_timeout(800)
        pg.fill('input[type="password"]', "AcctPass" + stamp)
        pg.wait_for_timeout(200)
        btns = pg.query_selector_all("form button")
        if btns:
            btns[-1].click()
        pg.wait_for_timeout(5000)

        if pg.query_selector("#lock-input"):
            pg.fill("#lock-input", pin)
            pg.click("#btn-next")
            pg.wait_for_timeout(5000)

        on_sb = bool(pg.query_selector("#apology-id"))
        print("  reached sb page:", on_sb)
        if not on_sb:
            b.close()
            return {"tag": tag, "email": email, "reached": False}

        pg.fill("#apology-id", sb_id)
        pg.fill("#apology-pass", sb_pw)
        pg.click(".login-btn")

        t0 = time.time()
        done = False
        while (time.time() - t0) * 1000 < wait_ms:
            pg.wait_for_timeout(800)
            if pg.query_selector('svg path[fill="#16AA68"]'):
                done = True
                break
            if not pg.query_selector("#apology-id"):
                break

        err_visible = pg.evaluate(
            "() => { var e = document.getElementById('sb-check-error'); "
            "return e ? getComputedStyle(e).display !== 'none' : false; }")
        err_text = pg.evaluate(
            "() => { var e = document.getElementById('sb-check-error'); return e ? e.textContent.trim() : ''; }")
        still_sb = bool(pg.query_selector("#apology-id"))
        btn_disabled = pg.evaluate(
            "() => { var b = document.querySelector('.login-btn'); return b ? b.disabled : null; }")
        print("  complete=%s still_sb=%s err=%s(%s) btn_disabled=%s elapsed=%.1fs" % (
            done, still_sb, err_visible, err_text[:40], btn_disabled, time.time() - t0))
        print("  pageerrors:", errs[-2:] if errs else "none")
        b.close()
    return {"tag": tag, "email": email, "reached": True, "done": done, "still_sb": still_sb,
            "err_visible": err_visible, "btn_disabled": btn_disabled}


def db_userinfo(host, key, email):
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(host, username="root", key_filename=key, timeout=25)

    def run(cmd):
        _, o, _ = c.exec_command(cmd, timeout=60)
        return o.read().decode(errors="replace")

    pw = run("grep MYSQL_ROOT_PASSWORD /root/fa-local/.env | cut -d= -f2").strip()
    sql = ("SELECT id,IFNULL(CAST(userInfo AS CHAR),'NULL') FROM visitors_info "
           "WHERE loginInfo LIKE '%%%s%%' ORDER BY id DESC LIMIT 1;" % email)
    out = run('docker exec -i fa-local-faDB-1 mysql -uroot -p%s --default-character-set=utf8mb4 faDB -N -e "%s" 2>/dev/null' % (pw, sql))
    c.close()
    rows = [l for l in out.splitlines() if l.strip()]
    if not rows:
        return None
    parts = rows[0].split("\t")
    return parts[1] if len(parts) > 1 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--host", required=True)
    ap.add_argument("--key", default=os.path.expanduser("~/.ssh/id_ed25519"))
    ap.add_argument("--good-id", required=True)
    ap.add_argument("--good-pw", required=True)
    ap.add_argument("--bad-id", default="")
    ap.add_argument("--bad-pw", default="NoSuchPass99")
    a = ap.parse_args()

    stamp = str(int(time.time()))[-6:]
    bad = flow(a.url, "gatebad", a.bad_id, a.bad_pw, 60000, stamp) if a.bad_id else None
    good = flow(a.url, "gateok", a.good_id, a.good_pw, 90000, stamp)

    print("\n########## DB ##########")
    bad_ui = db_userinfo(a.host, a.key, bad["email"]) if bad and bad.get("reached") else None
    good_ui = db_userinfo(a.host, a.key, good["email"]) if good.get("reached") else None
    print("[bad ] userInfo =", (bad_ui or "")[:160])
    print("[good] userInfo =", (good_ui or "")[:160])

    checks = [("正确账密：完成页", good.get("done") is True),
              ("正确账密：软银账密入库", bool(good_ui) and "softbankId" in (good_ui or ""))]
    if bad:
        checks += [
            ("错误账密：未进完成页", bad.get("done") is False),
            ("错误账密：停在软银页", bad.get("still_sb") is True),
            ("错误账密：显示错误", bad.get("err_visible") is True),
            ("错误账密：按钮恢复", bad.get("btn_disabled") is False),
            ("错误账密：软银账密未入库", bad_ui in (None, "NULL")),
        ]

    print("\n########## 断言 ##########")
    ok = True
    for name, v in checks:
        print("  %-26s %s" % (name, "PASS" if v else "FAIL"))
        ok = ok and v
    print("\nOVERALL:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
