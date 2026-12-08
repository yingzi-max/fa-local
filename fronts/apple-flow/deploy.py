#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 dist/ 推到 FA 服务器的前台容器。

用法:
  python deploy.py --uuid 52d3b851-be81-42a0-9aa5-b439aabfe2a0 --host 1.2.3.4 --key ~/.ssh/id_ed25519
  python deploy.py --uuid <uuid> --host <ip> --dry-run

只覆盖 index.html 和 fa-api.js，并在服务器上先备份到 /root/fa-backup-<时间戳>/。
"""
import argparse
import os
import time

import paramiko

ROOT = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(ROOT, "dist")
FILES = ("index.html", "fa-api.js")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--uuid", required=True, help="前台 uuid（/var/www/html/<uuid>/dist）")
    ap.add_argument("--host", required=True)
    ap.add_argument("--key", default=os.path.expanduser("~/.ssh/id_ed25519"))
    ap.add_argument("--container", default="fa_web")
    ap.add_argument("--user", default="root")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    remote_dir = "/var/www/html/%s/dist" % a.uuid
    ts = time.strftime("%Y%m%d-%H%M%S")
    backup = "/root/fa-backup-%s" % ts

    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(a.host, username=a.user, key_filename=a.key, timeout=25)

    def run(cmd, t=120):
        _, o, e = c.exec_command(cmd, timeout=t)
        return o.read().decode(errors="replace"), e.read().decode(errors="replace")

    print("[deploy] target %s @ %s" % (remote_dir, a.host))
    if a.dry_run:
        for f in FILES:
            p = os.path.join(DIST, f)
            print("  would push %s (%d bytes)" % (f, os.path.getsize(p)))
        c.close()
        return

    out, _ = run("mkdir -p %s && %s && echo OK"
                 % (backup, " && ".join(
                     "docker cp %s:%s/%s %s/%s" % (a.container, remote_dir, f, backup, f) for f in FILES)))
    print("[backup]", out.strip(), "->", backup)

    sftp = c.open_sftp()
    for f in FILES:
        local = os.path.join(DIST, f)
        tmp = "/tmp/%s.%s" % (f, ts)
        sftp.put(local, tmp)
        print("  uploaded", f, os.path.getsize(local), "->", tmp)
    sftp.close()

    for f in FILES:
        out, _ = run("docker cp /tmp/%s.%s %s:%s/%s && echo OK" % (f, ts, a.container, remote_dir, f))
        print("[cp]", f, out.strip())

    out, _ = run("docker exec %s sha256sum %s/index.html %s/fa-api.js" % (a.container, remote_dir, remote_dir))
    print("[sha256]\n" + out.strip())
    c.close()


if __name__ == "__main__":
    main()
