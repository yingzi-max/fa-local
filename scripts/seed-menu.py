#!/usr/bin/env python3
"""FA 菜单补全 seed：读取容器内 menu.json，展开全部菜单写入 base_sys_menu 并绑定角色 1。
用法: python3 seed-menu.py <menu.json路径> <mysql密码> <faDB容器名>
"""
import json, sys, subprocess


def e(v):
    if v is None:
        return "NULL"
    if isinstance(v, str):
        return "'" + v.replace("'", "''").replace("\\", "\\\\") + "'"
    return str(v)


def main():
    menu_path, mysql_pwd, db_ctn = sys.argv[1], sys.argv[2], sys.argv[3]
    menu = json.load(open(menu_path, encoding="utf-8"))

    rows = []

    def walk(items, parent):
        for m in items:
            rows.append((m, parent))
            walk(m.get("childMenus") or [], m)

    walk(menu, None)
    obj2id = {id(m): i for i, (m, p) in enumerate(rows, start=1)}

    lines = [
        "SET NAMES utf8mb4;",
        "DELETE FROM base_sys_role_menu;",
        "DELETE FROM base_sys_menu;",
    ]
    for i, (m, parent) in enumerate(rows, start=1):
        pid = "NULL" if parent is None else str(obj2id[id(parent)])
        router = e(m.get("router")) if m.get("router") else "NULL"
        perms = e(m.get("perms")) if m.get("perms") else "NULL"
        icon = e(m.get("icon")) if m.get("icon") else "NULL"
        vp = e(m.get("viewPath")) if m.get("viewPath") else "NULL"
        lines.append(
            "INSERT INTO base_sys_menu "
            "(id,parentId,name,router,perms,type,icon,orderNum,viewPath,keepAlive,isShow) "
            f"VALUES ({i},{pid},{e(m.get('name', ''))},{router},{perms},{int(m.get('type') or 0)},"
            f"{icon},{int(m.get('orderNum') or 0)},{vp},"
            f"{1 if m.get('keepAlive') else 0},{1 if m.get('isShow', True) else 0});"
        )
    for i in range(1, len(rows) + 1):
        lines.append(f"INSERT INTO base_sys_role_menu (roleId, menuId) VALUES (1, {i});")
    ids = json.dumps(list(range(1, len(rows) + 1)))
    lines.append(f"UPDATE base_sys_role SET menuIdList = '{ids}' WHERE id = 1;")

    sql = "\n".join(lines) + "\n"
    p = subprocess.run(
        ["docker", "exec", "-i", db_ctn, "mysql", "-uroot", f"-p{mysql_pwd}",
         "--default-character-set=utf8mb4", "faDB"],
        input=sql.encode("utf-8"), capture_output=True,
    )
    err = p.stderr.decode(errors="replace")
    err = " ".join(l for l in err.splitlines() if "insecure" not in l)
    print(f"[seed-menu] inserted {len(rows)} menus, rc={p.returncode} {err[:200]}")


if __name__ == "__main__":
    main()
