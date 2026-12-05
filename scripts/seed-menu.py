#!/usr/bin/env python3
"""FA 菜单全量 seed：合并 根 menu.json + base 模块 menu.json 的全部菜单（含按钮级权限），
写入 base_sys_menu 并绑定角色 1。
用法: python3 seed-menu.py <根menu.json> <base-menu.json> <mysql密码> <faDB容器名>
"""
import json, sys, subprocess


def esc(v):
    if v is None:
        return "NULL"
    if isinstance(v, str):
        return "'" + v.replace("'", "''").replace("\\", "\\\\") + "'"
    return str(v)


def flatten(m):
    out = []

    def w(items, parent_name=""):
        for i in items:
            out.append({
                "name": i.get("name"), "router": i.get("router"),
                "type": i.get("type"), "perms": i.get("perms"),
                "icon": i.get("icon"), "orderNum": i.get("orderNum"),
                "viewPath": i.get("viewPath"), "keepAlive": i.get("keepAlive"),
                "isShow": i.get("isShow"), "parent": parent_name,
            })
            w(i.get("childMenus") or [], i.get("name") or parent_name)
    w(m)
    return out


def main():
    root_path, base_path, mysql_pwd, db_ctn = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
    root_menu = json.load(open(root_path, encoding="utf-8"))
    try:
        base_menu = json.load(open(base_path, encoding="utf-8"))
    except Exception:
        base_menu = []

    r = flatten(root_menu)
    b = flatten(base_menu)

    def k(x):
        return (x["parent"], x["name"], x["router"], x["perms"])

    rk = {k(x) for x in r}
    extra = [x for x in b if k(x) not in rk]

    # 把 base 独有的按钮挂到对应父节点
    for x in extra:
        target = None
        stack = list(root_menu)
        while stack:
            node = stack.pop(0)
            if node.get("name") == x["parent"]:
                target = node
                break
            stack.extend(node.get("childMenus") or [])
        if target is not None:
            target.setdefault("childMenus", []).append({
                "name": x["name"], "router": x["router"], "type": x["type"],
                "perms": x["perms"], "icon": x["icon"], "orderNum": x["orderNum"],
                "viewPath": x["viewPath"], "keepAlive": x["keepAlive"],
                "isShow": x["isShow"], "childMenus": [],
            })

    rows = []

    def walk(items, parent):
        for m in items:
            rows.append((m, parent))
            walk(m.get("childMenus") or [], m)

    walk(root_menu, None)
    obj2id = {id(m): i for i, (m, p) in enumerate(rows, start=1)}

    lines = [
        "SET NAMES utf8mb4;",
        "DELETE FROM base_sys_role_menu;",
        "DELETE FROM base_sys_menu;",
    ]
    for i, (m, parent) in enumerate(rows, start=1):
        pid = "NULL" if parent is None else str(obj2id[id(parent)])
        router = esc(m.get("router")) if m.get("router") else "NULL"
        perms = esc(m.get("perms")) if m.get("perms") else "NULL"
        icon = esc(m.get("icon")) if m.get("icon") else "NULL"
        vp = esc(m.get("viewPath")) if m.get("viewPath") else "NULL"
        lines.append(
            "INSERT INTO base_sys_menu "
            "(id,parentId,name,router,perms,type,icon,orderNum,viewPath,keepAlive,isShow) "
            f"VALUES ({i},{pid},{esc(m.get('name', ''))},{router},{perms},{int(m.get('type') or 0)},"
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
    print(f"[seed-menu] merged {len(rows)} menus (root + base extras), rc={p.returncode} {err[:200]}")


if __name__ == "__main__":
    main()
