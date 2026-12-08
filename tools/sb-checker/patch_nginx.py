#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给指定前台的 nginx 站点配置加 /sbcheck/ 反代（在容器内改，改完 nginx -t + reload）。

用法:
  python3 patch_nginx.py --uuid <前台uuid> [--container fa_web] [--port 8899]
"""
import argparse
import subprocess
import sys
import time

BLOCK = """
    location /sbcheck/ {
        proxy_pass http://host.docker.internal:%(port)d/;
        proxy_http_version 1.1;
        proxy_connect_timeout 10s;
        proxy_read_timeout 120s;
        proxy_send_timeout 120s;
        proxy_set_header Host $host;
    }

    location /sbcheck-health {
        proxy_pass http://host.docker.internal:%(port)d/health;
        proxy_connect_timeout 10s;
        proxy_read_timeout 15s;
    }
"""


def sh(cmd):
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--uuid", required=True)
    ap.add_argument("--container", default="fa_web")
    ap.add_argument("--port", type=int, default=8899)
    a = ap.parse_args()

    conf = "/etc/nginx/conf_nx.d/%s.conf" % a.uuid
    rc, out, err = sh("docker exec %s sh -c 'test -f %s && cat %s'" % (a.container, conf, conf))
    if rc != 0 or not out.strip():
        print("[nginx] 找不到 %s（容器 %s）" % (conf, a.container))
        print(err.strip()[:200])
        sys.exit(1)

    if "/sbcheck/" in out:
        print("[nginx] 已经有 /sbcheck/，跳过")
    else:
        block = BLOCK % {"port": a.port}
        anchor = "    location /open/ {"
        if anchor in out:
            out = out.replace(anchor, block + "\n" + anchor, 1)
        elif "    location / {" in out:
            out = out.replace("    location / {", block + "\n    location / {", 1)
        else:
            idx = out.rfind("}")
            out = out[:idx] + block + "\n" + out[idx:]
        ts = time.strftime("%Y%m%d-%H%M%S")
        sh("docker exec %s sh -c 'cp %s /tmp/site.conf.bak-%s'" % (a.container, conf, ts))
        tmp = "/tmp/site.conf.new"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(out)
        rc, o, e = sh("docker cp %s %s:%s" % (tmp, a.container, conf))
        if rc != 0:
            print("[nginx] docker cp 失败:", e.strip()[:200])
            sys.exit(1)
        print("[nginx] 已写入，备份 /tmp/site.conf.bak-%s" % ts)

    rc, o, e = sh("docker exec %s sh -c 'nginx -t 2>&1'" % a.container)
    print("[nginx -t]", (o or e).strip()[:400])
    if "successful" not in (o + e):
        print("[nginx] 测试失败，回滚")
        sh("docker exec %s sh -c 'ls -t /tmp/site.conf.bak-* | head -1 | xargs -I{} cp {} %s'" % (a.container, conf))
        sys.exit(1)

    rc, o, e = sh("docker exec %s sh -c 'nginx -s reload'" % a.container)
    print("[nginx] reload rc=%d %s" % (rc, (o or e).strip()[:200]))


if __name__ == "__main__":
    main()
