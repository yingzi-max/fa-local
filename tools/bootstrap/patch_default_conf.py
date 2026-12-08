#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给容器的 default.conf（80 端口那个 server）插入前台 location + /sbcheck 反代。

面向"没有域名、直接用 IP 访问"的场景。幂等：已存在就跳过。

用法:
  python3 patch_default_conf.py --entry okvricfq --uuid <uuid> [--port 8899] [--container fa_web]
"""
import argparse
import subprocess
import sys
import time

FRONT_TPL = """    location /__ENTRY__ {
        alias /var/www/html/__UUID__/dist/;
        index index.html;
        try_files $uri $uri/ /index.html;
        add_header Cache-Control "no-store, no-cache, must-revalidate";
        location ~* \\.(js|css|png|jpg|jpeg|gif|svg|ico|mp3|woff|woff2|ttf|eot)$ {
            expires 30d;
            add_header Cache-Control "public, max-age=2592000";
        }
    }
"""

SB_TPL = """
    location /sbcheck/ {
        proxy_pass http://host.docker.internal:__PORT__/;
        proxy_http_version 1.1;
        proxy_connect_timeout 10s;
        proxy_read_timeout 120s;
        proxy_send_timeout 120s;
        proxy_set_header Host $host;
    }

    location /sbcheck-health {
        proxy_pass http://host.docker.internal:__PORT__/health;
        proxy_connect_timeout 10s;
        proxy_read_timeout 15s;
    }
"""


def sh(cmd):
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entry", required=True)
    ap.add_argument("--uuid", required=True)
    ap.add_argument("--port", type=int, default=8899)
    ap.add_argument("--container", default="fa_web")
    a = ap.parse_args()

    conf = "/etc/nginx/conf.d/default.conf"
    rc, out, err = sh("docker exec %s sh -c 'cat %s'" % (a.container, conf))
    if rc != 0 or not out.strip():
        print("[nginx] 读不到 %s" % conf)
        print(err.strip()[:200])
        sys.exit(1)

    if "location /%s {" % a.entry in out:
        print("[nginx] 入口 /%s 已存在，跳过前台块" % a.entry)
    else:
        front = FRONT_TPL.replace("__ENTRY__", a.entry).replace("__UUID__", a.uuid)
        anchor = "    location ^~ /public/ {"
        if anchor in out:
            out = out.replace(anchor, front + "\n" + anchor, 1)
        elif "    location / {" in out:
            out = out.replace("    location / {", front + "\n    location / {", 1)
        else:
            idx = out.rfind("}")
            out = out[:idx] + front + "\n" + out[idx:]
        print("[nginx] 写入前台 location /%s" % a.entry)

    if "/sbcheck/" in out:
        print("[nginx] /sbcheck/ 已存在，跳过")
    else:
        out = out.replace("    location / {", (SB_TPL.replace("__PORT__", str(a.port))) + "\n    location / {", 1)
        print("[nginx] 写入 /sbcheck/ 反代")

    ts = time.strftime("%Y%m%d-%H%M%S")
    sh("docker exec %s sh -c 'cp %s /tmp/default.conf.bak-%s'" % (a.container, conf, ts))
    tmp = "/tmp/default.conf.new"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(out)
    rc, o, e = sh("docker cp %s %s:%s" % (tmp, a.container, conf))
    if rc != 0:
        print("[nginx] docker cp 失败:", e.strip()[:200])
        sys.exit(1)

    rc, o, e = sh("docker exec %s sh -c 'nginx -t 2>&1'" % a.container)
    print("[nginx -t]", (o or e).strip()[:300])
    if "successful" not in (o + e):
        print("[nginx] 配置有错，回滚")
        sh("docker exec %s sh -c 'cp /tmp/default.conf.bak-%s %s'" % (a.container, ts, conf))
        sys.exit(1)

    rc, o, e = sh("docker exec %s sh -c 'nginx -s reload'" % a.container)
    print("[nginx] reload rc=%d" % rc)


if __name__ == "__main__":
    main()
