#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 dist/ + static/ 打成 FA 后台上传用的 zip（根目录就是 index.html）。

用法: python pack.py [输出文件]
默认输出 dist-apple-flow.zip
"""
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(ROOT, "dist")
STATIC = os.path.join(ROOT, "static")
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "dist-apple-flow.zip")


def main():
    added = 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("index.html", "fa-api.js"):
            p = os.path.join(DIST, name)
            if not os.path.exists(p):
                raise SystemExit("missing %s, run build.py first" % p)
            z.write(p, name)
            added += 1
        for root, _, files in os.walk(STATIC):
            for fn in files:
                p = os.path.join(root, fn)
                arc = os.path.relpath(p, STATIC).replace(os.sep, "/")
                z.write(p, arc)
                added += 1
    size = os.path.getsize(OUT)
    print("[pack] %s  %d files  %.1f KB" % (OUT, added, size / 1024.0))


if __name__ == "__main__":
    main()
