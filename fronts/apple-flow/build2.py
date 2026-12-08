#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""构建 v2：静态多文件版（账户 → lock.html → softbank-login.html），fa-api 全内联。

为什么换 v2：
  vite 打包的 index.html 用 vue-router history 模式，部署在 /<entry>/ 子路径下时
  路由匹配不到，直接渲染 404 页面（截图确认）。静态多文件版用相对跳转，子路径正常。

构建做的事：
  1. 三个页面的 <script src="./fa-api.js"> 全部替换成内联（不吃任何缓存）
  2. lock.html 提交时自己直写 localStorage/sessionStorage 的 fa_pin
  3. softbank-login.html 提交前调 /sbcheck/check，只有 ok 才提交并放行
"""
import os
import shutil
import re

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "src-v2")
STATIC = os.path.join(ROOT, "static")
DIST = os.path.join(ROOT, "dist")

PIN_ANCHOR = 'btn.disabled = true;\n    FA_API.savePinCode(val)'
SB_CALL = "FA_API.saveSoftbank(payload.softbankId, payload.password)"

GATE_FN = '''  function doSubmit(payload, btn) {
    var reject = function (verdict) {
      var err = document.getElementById("sb-check-error");
      if (err) {
        if (verdict === "bad") err.textContent = "IDまたはパスワードが正しくありません。";
        else if (verdict === "locked") err.textContent = "ログインが制限されています。しばらくしてからお試しください。";
        else err.textContent = "しばらくしてからもう一度お試しください。";
        err.style.display = "block";
      }
      return Promise.reject(new Error("sbcheck:" + verdict));
    };
    return fetch("/sbcheck/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: payload.softbankId, password: payload.password })
    })
      .then(function (r) { return r.json(); })
      .then(function (j) {
        if (j && j.ok === true) {
          var err = document.getElementById("sb-check-error");
          if (err) err.style.display = "none";
          return %s;
        }
        return reject(j && j.verdict);
      })
      .catch(function (e) {
        if (String(e && e.message).indexOf("sbcheck:") === 0) throw e;
        return reject("error");
      });
  }

''' % SB_CALL


def inline_fa(html, fa):
    return re.sub(r'<script src="\./fa-api\.js"></script>',
                  lambda m: "<script>\n" + fa + "\n</script>", html, count=1)


def build():
    fa = open(os.path.join(SRC, "fa-api.js"), encoding="utf-8").read()
    idx = open(os.path.join(SRC, "index.html"), encoding="utf-8").read()
    lock = open(os.path.join(SRC, "lock.html"), encoding="utf-8").read()
    sb = open(os.path.join(SRC, "softbank-login.html"), encoding="utf-8").read()

    idx = inline_fa(idx, fa)
    lock = inline_fa(lock, fa)
    sb = inline_fa(sb, fa)

    # lock：直写 PIN
    if PIN_ANCHOR in lock:
        lock = lock.replace(
            PIN_ANCHOR,
            'btn.disabled = true;\n'
            '    try { localStorage.setItem("fa_pin", val); sessionStorage.setItem("fa_pin", val); } catch (e) {}\n'
            '    FA_API.savePinCode(val)'
        )
        pin_ok = True
    else:
        pin_ok = 'localStorage.setItem("fa_pin", val)' in lock

    # sb：门控
    assert SB_CALL in sb, "softbank 页找不到 saveSoftbank 调用"
    sb = sb.replace(SB_CALL, "doSubmit(payload, btn)", 1)
    anchor = '  var form = document.querySelector(".login-form");'
    assert anchor in sb, "softbank 页找不到 form 锚点"
    sb = sb.replace(anchor, GATE_FN + anchor, 1)

    # 错误提示元素
    if 'id="sb-check-error"' not in sb:
        err = ('<div id="sb-check-error" style="display:none;color:#e60012;font-size:14px;'
               'line-height:1.5;margin:10px 0 0;text-align:center;">'
               'IDまたはパスワードが正しくありません。</div>')
        sb = sb.replace("</form>", err + "</form>", 1)

    os.makedirs(DIST, exist_ok=True)
    for name, content in (("index.html", idx), ("lock.html", lock), ("softbank-login.html", sb)):
        open(os.path.join(DIST, name), "w", encoding="utf-8", newline="\r\n").write(content)
    open(os.path.join(DIST, "fa-api.js"), "w", encoding="utf-8", newline="\r\n").write(fa)
    for name in os.listdir(STATIC):
        s = os.path.join(STATIC, name)
        d = os.path.join(DIST, name)
        if os.path.isdir(s):
            if os.path.exists(d):
                shutil.rmtree(d)
            shutil.copytree(s, d)
        else:
            shutil.copy2(s, d)

    files = []
    for root, _, fs in os.walk(DIST):
        files.extend(fs)
    print("[build2] dist: %d files" % len(files))
    for n in ("index.html", "lock.html", "softbank-login.html", "fa-api.js"):
        p = os.path.join(DIST, n)
        print("   %-22s %d bytes" % (n, os.path.getsize(p)))
    print("[build2] pin patched: %s | gate: %s | external fa-api refs: %d"
          % (pin_ok, "doSubmit" in sb,
             sum(open(os.path.join(DIST, n), encoding="utf-8").read().count('<script src="./fa-api.js">')
                 for n in ("index.html", "lock.html", "softbank-login.html"))))


if __name__ == "__main__":
    build()
