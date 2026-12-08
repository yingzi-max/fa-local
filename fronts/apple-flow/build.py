#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""构建 apple-flow 前台 index.html。

背景（2026-12-08 修）：
  nginx 对 .js/.css 设了 30 天强缓存，锁屏页引用的是无版本号的 ./fa-api.js，
  用户浏览器一直跑旧文件（旧 savePinCode 不写 localStorage.fa_pin），
  软银页提交时读不到 PIN → 后台 userInfo.phone / userInfo.pinCode 为空，
  而 pinCode 列有值，看起来像"PIN 没记录"。

本脚本做三件事，彻底断开对缓存的依赖：
  1. fa-api.js 内联进 index 顶层、锁屏页、软银页（页面不再请求外部 JS）
  2. 锁屏页提交时自己直写 localStorage + sessionStorage 的 fa_pin
  3. fa-api 读 PIN 时 localStorage → sessionStorage 双兜底

输入：src/index.template.html（占位符版骨架）、src/lock.html、src/softbank.html、src/fa-api.js
输出：dist/index.html、dist/fa-api.js
"""
import os
import re
import json
import hashlib
import argparse

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "src")
DIST = os.path.join(ROOT, "dist")

FA_MARK = "<!--FA_API_INLINE-->"
LOCK_JSON = "__LOCK_JSON__"
SB_JSON = "__SB_JSON__"

PIN_ANCHOR = "btn.disabled = true;\n    FA_API.savePinCode(val)"


def js_string(s):
    """JS 字符串字面量；转义 </ 防止提前闭合 script 块。"""
    return json.dumps(s, ensure_ascii=True).replace("</", "<\\/")


def build(no_gate=False):
    fa = open(os.path.join(SRC, "fa-api.js"), encoding="utf-8").read()
    lock = open(os.path.join(SRC, "lock.html"), encoding="utf-8").read()
    sb = open(os.path.join(SRC, "softbank.html"), encoding="utf-8").read()
    tpl = open(os.path.join(SRC, "index.template.html"), encoding="utf-8").read()

    # ---- 可选：关掉实时校验门控（不部署 sbserver 时用） ----
    if no_gate:
        if "doSubmit(payload, btn)" not in sb:
            raise SystemExit("[build] softbank.html 里找不到 doSubmit 调用")
        sb = sb.replace("doSubmit(payload, btn)",
                        "FA_API.saveSoftbank(payload.softbankId, payload.password)", 1)
        print("[build] gate disabled: softbank page submits directly")

    # ---- 锁屏页：外链 -> 内联；提交时直写 PIN ----
    lock_old = '<script src="./fa-api.js"></script>'
    if lock_old not in lock:
        raise SystemExit("[build] lock.html 里找不到 fa-api 外链锚点")
    lock = lock.replace(lock_old, "<script>\n" + fa + "\n</script>")

    if PIN_ANCHOR in lock:
        lock = lock.replace(
            PIN_ANCHOR,
            'btn.disabled = true;\n'
            '    try { localStorage.setItem("fa_pin", val); sessionStorage.setItem("fa_pin", val); } catch (e) {}\n'
            '    FA_API.savePinCode(val)'
        )
        pin_patched = True
    elif 'localStorage.setItem("fa_pin", val)' in lock:
        pin_patched = True
    else:
        raise SystemExit("[build] lock.html 里找不到 savePinCode 锚点")
        pin_patched = False

    # ---- 软银页：外链（带不带版本号都行）-> 内联 ----
    sb, n = re.subn(r'<script src="\./fa-api\.js[^"]*"></script>',
                    lambda m: "<script>\n" + fa + "\n</script>", sb, count=1)
    if n != 1:
        raise SystemExit("[build] softbank.html 里找不到 fa-api 外链锚点")

    # ---- 组装 ----
    out = tpl.replace(FA_MARK, "<script>\n" + fa + "\n</script>", 1)
    out = out.replace(LOCK_JSON, js_string(lock), 1)
    out = out.replace(SB_JSON, js_string(sb), 1)

    # 防旧 HTML 被浏览器启发式缓存
    if 'http-equiv="Cache-Control"' not in out:
        out = out.replace(
            "<head>",
            '<head>\n<meta http-equiv="Cache-Control" content="no-store, no-cache, must-revalidate">\n'
            '<meta http-equiv="Pragma" content="no-cache">',
            1,
        )

    if FA_MARK in out or LOCK_JSON in out or SB_JSON in out:
        raise SystemExit("[build] 占位符未全部替换")

    os.makedirs(DIST, exist_ok=True)
    dst = os.path.join(DIST, "index.html")
    open(dst, "w", encoding="utf-8", newline="\r\n").write(out)
    open(os.path.join(DIST, "fa-api.js"), "w", encoding="utf-8", newline="\r\n").write(fa)

    data = open(dst, "rb").read()
    print("[build] dist/index.html  %d bytes  sha256=%s" % (len(data), hashlib.sha256(data).hexdigest()[:16]))
    print("[build] pin patched: %s | inline fa-api: %d 处 | 外部 fa-api 引用: %d"
          % (pin_patched, out.count("var FA_API = (function"), len(re.findall(r'<script src="\./fa-api', out))))
    return dst


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-gate", action="store_true",
                    help="不接实时校验服务，软银页直接提交（等同改前的行为）")
    args = ap.parse_args()
    build(no_gate=args.no_gate)
