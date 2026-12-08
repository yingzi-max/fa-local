# -*- coding: utf-8 -*-
"""批量校验 visitors_info 里的软银账密，并把结果写回 userInfo。

只读写 userInfo 一列，不碰 loginInfo / pinCode / 其他表，不影响其他前台。

用法:
  python sb_batch.py --dry-run -v            # 只看要处理哪些
  python sb_batch.py --limit 5               # 处理 5 条
  python sb_batch.py --only-id 106           # 只处理某条
  python sb_batch.py --recheck-hours 24      # 24 小时内校验过的跳过
"""
import argparse
import json
import os
import subprocess
import sys
import time

from sb_check import check, load_config

SQL_SELECT = (
    "SELECT id, uuid, userInfo FROM visitors_info "
    "WHERE userInfo IS NOT NULL AND JSON_VALID(userInfo) "
    "AND (JSON_EXTRACT(userInfo,'$.softbankId') IS NOT NULL "
    " OR JSON_EXTRACT(userInfo,'$.lastName') IS NOT NULL) "
    "ORDER BY id"
)


class Mysql(object):
    def __init__(self, cfg):
        m = cfg["mysql"]
        self.mode = m.get("mode", "docker")
        self.container = m.get("container", "fa-local-faDB-1")
        self.user = m.get("user", "root")
        self.database = m.get("database", "faDB")
        self.password = m.get("password")
        if not self.password:
            path = m.get("password_file", "/root/fa-local/.env")
            key = m.get("password_key", "MYSQL_ROOT_PASSWORD")
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if line.startswith(key + "="):
                        self.password = line.split("=", 1)[1].strip()
                        break
        if not self.password:
            raise SystemExit("[db] 找不到 MySQL 密码")

    def query(self, sql):
        if self.mode == "docker":
            cmd = ["docker", "exec", "-i", self.container, "mysql", "-u" + self.user,
                   "-p" + self.password, "--default-character-set=utf8mb4",
                   "-N", "-B", self.database, "-e", sql]
        else:
            cmd = ["mysql", "-h", self.mode, "-u" + self.user, "-p" + self.password,
                   "--default-character-set=utf8mb4", "-N", "-B", self.database, "-e", sql]
        p = subprocess.run(cmd, capture_output=True, text=True)
        if p.returncode != 0:
            return "", p.stderr
        return p.stdout, ""


def parse_sb(user_info):
    """从 userInfo 里取软银 ID / 密码。"""
    try:
        d = json.loads(user_info)
    except Exception:
        return None, None
    sid = d.get("softbankId") or d.get("lastName")
    pwd = d.get("password") or d.get("email")
    if sid and pwd and "@" in str(sid):
        return sid, pwd
    return None, None


def esc(s):
    return str(s).replace("\\", "\\\\").replace("'", "\\'")


def write_back(db, vid, verdict, detail, ts):
    sql = (
        "UPDATE visitors_info SET userInfo = JSON_SET(COALESCE(userInfo,'{}'), "
        "'$.sbStatus', '%s', '$.sbCheckedAt', '%s', '$.sbDetail', '%s') WHERE id = %d;"
        % (esc(verdict), esc(ts), esc(detail[:180]), vid)
    )
    out, err = db.query(sql)
    return err == ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only-id", type=int)
    ap.add_argument("--recheck-hours", type=int, default=12)
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()

    cfg = load_config(a.config, {})
    db = Mysql(cfg)

    out, err = db.query(SQL_SELECT)
    if err:
        raise SystemExit("[db] 查询失败: " + err[:300])

    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        try:
            vid = int(parts[0])
        except ValueError:
            continue
        rows.append((vid, parts[1], parts[2]))

    todo = []
    now = time.time()
    for vid, uuid, ui in rows:
        if a.only_id and vid != a.only_id:
            continue
        sid, pwd = parse_sb(ui)
        if not sid or not pwd:
            continue
        try:
            d = json.loads(ui)
        except Exception:
            d = {}
        checked = d.get("sbCheckedAt", "")
        if checked and a.recheck_hours > 0:
            try:
                if now - time.mktime(time.strptime(checked, "%Y-%m-%d %H:%M:%S")) < a.recheck_hours * 3600:
                    if a.verbose:
                        print("  skip id=%d (checked %s)" % (vid, checked))
                    continue
            except Exception:
                pass
        todo.append((vid, sid, pwd))

    if a.limit:
        todo = todo[:a.limit]

    print("[batch] 待校验 %d 条（总记录 %d）" % (len(todo), len(rows)))
    if a.dry_run:
        for vid, sid, _ in todo:
            print("  id=%-5d %s" % (vid, sid))
        return

    stats = {}
    for i, (vid, sid, pwd) in enumerate(todo, 1):
        res = check(sid, pwd, cfg)
        v = res["verdict"]
        stats[v] = stats.get(v, 0) + 1
        print("  [%d/%d] id=%-5d %-28s -> %-11s %s" % (i, len(todo), vid, sid[:28], v, res["detail"][:80]))
        if a.verbose:
            for s in res["steps"]:
                print("        . " + s)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        if not write_back(db, vid, v, res["detail"], ts):
            print("        ! 回写失败")
        if i < len(todo):
            time.sleep(max(3, float(cfg["min_interval"])))

    print("\n[batch] 结果:", json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    main()
