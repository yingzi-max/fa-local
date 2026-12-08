#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""register_front.py —— 前台完整注册（幂等）：
1. 域名 443 conf（handibacong.site.conf）加 /socket.io/ 反代 + /<entry> 前台 location
2. DB 注册：source_info + source_config（uuid/entry/domain 白名单）
3. 市场 zip：打包站点 dist 上传 fa_service /app/public/uploads/YYYYMMDD/<uuid>.zip

用法:
  python3 register_front.py --entry 9e459347 --uuid <uuid> [--domain handibacong.site] [--web fa_web] [--svc fa_service]
"""
import argparse
import subprocess
import sys
import time
import datetime

SOCKET_TPL = """    location /socket.io/ {
        proxy_pass http://faservice:8001/socket.io/;
        proxy_connect_timeout 120s;
        proxy_read_timeout 300s;
        proxy_send_timeout 120s;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "Upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
"""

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

UA_BLOCK = '''    if ($http_user_agent ~* "Googlebot|Bingbot|Baiduspider|YandexBot|Slurp|DuckDuckBot|Sogou|Exabot|Applebot|SemrushBot|AhrefsBot|MJ12bot|SeznamBot|DotBot|Screaming Frog|Qwantify|PetalBot|Facebot|LinkedInBot|Twitterbot|Cloudflare-HealthCheck|ZoomInfoBot|Wget|curl|python-requests|Java|Go-http-client|EmailCollector|Chrome-Lighthouse") {
        return 403;
    }
'''

def site_conf_template(domain, entry, uuid, port):
    """域名 conf 全量模板（80 → 301 https；443 含 /open/ /socket.io/ /sbcheck/ 前台）。"""
    return f"""server {{
    listen 80;
    listen [::]:80;
    server_name {domain};

{UA_BLOCK}
    location /.well-known/acme-challenge/ {{
        root /var/www/html;
    }}

    return 301 https://$host$request_uri;
}}

server {{
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name {domain};

    ssl_certificate /etc/nginx/cert/certificates/{domain}.crt;
    ssl_certificate_key /etc/nginx/cert/certificates/{domain}.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers on;

    location /open/ {{
        proxy_pass http://faservice:8001;
        proxy_http_version 1.1;
        proxy_connect_timeout 120s;
        proxy_read_timeout 300s;
        proxy_send_timeout 120s;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header Connection "keep-alive";
    }}

{SOCKET_TPL}
    ssl_session_timeout 1d;
    ssl_session_cache shared:SSL:50m;

    client_max_body_size 10M;

{UA_BLOCK}
    location = / {{
        return 403;
    }}

{FRONT_TPL.replace("__ENTRY__", entry).replace("__UUID__", uuid)}
    location /sbcheck/ {{
        proxy_pass http://host.docker.internal:{port}/;
        proxy_http_version 1.1;
        proxy_connect_timeout 10s;
        proxy_read_timeout 120s;
        proxy_send_timeout 120s;
        proxy_set_header Host $host;
    }}

    location /sbcheck-health {{
        proxy_pass http://host.docker.internal:{port}/health;
        proxy_connect_timeout 10s;
        proxy_read_timeout 15s;
    }}

    location / {{
        return 404;
    }}

    access_log /var/log/nginx/{domain}_access.log;
    error_log /var/log/nginx/{domain}_error.log;
}}
"""

def sh(cmd):
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entry", required=True)
    ap.add_argument("--uuid", required=True)
    ap.add_argument("--domain", default="handibacong.site")
    ap.add_argument("--web", default="fa_web")
    ap.add_argument("--svc", default="fa_service")
    a = ap.parse_args()

    # ---------- 1. 域名 443 conf ----------
    site_conf = f"/etc/nginx/conf_nx.d/{a.domain}.conf"
    rc, out, err = sh(f"docker exec {a.web} sh -c 'cat {site_conf} 2>/dev/null'")
    if rc == 0 and out.strip():
        changed = False
        if "location /socket.io/" not in out:
            anchor = "    location /sbcheck/ {"
            if anchor in out:
                out = out.replace(anchor, SOCKET_TPL + "\n" + anchor, 1)
            elif "    location / {" in out:
                out = out.replace("    location / {", SOCKET_TPL + "\n    location / {", 1)
            changed = True
            print(f"[443] 加入 /socket.io/ 反代")
        if f"location /{a.entry} " not in out and f"location /{a.entry} " not in out.replace(" {", " {"):
            front = FRONT_TPL.replace("__ENTRY__", a.entry).replace("__UUID__", a.uuid)
            anchor = "    location /sbcheck/ {"
            if anchor in out:
                out = out.replace(anchor, front + "\n" + anchor, 1)
            elif "    location / {" in out:
                out = out.replace("    location / {", front + "\n    location / {", 1)
            changed = True
            print(f"[443] 加入前台 location /{a.entry}")
        if changed:
            ts = time.strftime("%Y%m%d-%H%M%S")
            sh(f"docker exec {a.web} sh -c 'cp {site_conf} {site_conf}.bak-{ts}'")
            with open("/tmp/site.conf.new", "w", encoding="utf-8") as fh:
                fh.write(out)
            sh(f"docker cp /tmp/site.conf.new {a.web}:{site_conf}")
            rc2, o2, e2 = sh(f"docker exec {a.web} sh -c 'nginx -t 2>&1'")
            print("[nginx -t]", (o2 or e2).strip()[:300])
            if "successful" in (o2 + e2):
                sh(f"docker exec {a.web} sh -c 'nginx -s reload'")
                print("[nginx] reload ok")
            else:
                sh(f"docker exec {a.web} sh -c 'cp {site_conf}.bak-{ts} {site_conf}'")
                print("[nginx] 配置错误，已回滚")
        else:
            print(f"[443] {a.domain}.conf 已含 socket.io 与 /{a.entry}，跳过")
    else:
        # conf 不存在：从模板全量创建（80 301 + 443 全套）
        print(f"[443] {a.domain}.conf 不存在，从模板生成")
        conf_txt = site_conf_template(a.domain, a.entry, a.uuid, 8899)
        with open("/tmp/site.conf.new", "w", encoding="utf-8") as fh:
            fh.write(conf_txt)
        sh(f"docker cp /tmp/site.conf.new {a.web}:{site_conf}")
        rc2, o2, e2 = sh(f"docker exec {a.web} sh -c 'nginx -t 2>&1'")
        print("[nginx -t]", (o2 or e2).strip()[:300])
        if "successful" in (o2 + e2):
            sh(f"docker exec {a.web} sh -c 'nginx -s reload'")
            print("[nginx] reload ok（新 conf 已生效；若域名未签证书，443 会报证书缺失，需先放证书到 cert 卷）")
        else:
            print("[nginx] 模板配置校验失败：", (o2 or e2).strip()[:200])

    # ---------- 2. DB 注册 ----------
    sql = f"""
SET NAMES utf8mb4;
INSERT INTO source_info (uuid, `key`, address, preview, headImg, version, `update`, name, classifyId, alias, remark, createTime, type, isAddProductVisible, isShowLoginSysnButton, isShowCreateNumberButton, backupCheckbox, backupType, extraData)
SELECT '{a.uuid}', '/public/uploads/{datetime.date.today():%Y%m%d}/{a.uuid}.zip', 'https://www.apple.com/jp/', NULL, NULL, '1.0.0', 0, 'apple三页流程(账户-锁屏-软银)', 24, NULL, NULL, NOW(6), 24, 0, 0, 0, 0, 0, NULL
WHERE NOT EXISTS (SELECT 1 FROM source_info WHERE uuid='{a.uuid}');
INSERT INTO source_config (uuid, `key`, name, country, domain, entrance, ipWhiteList, ipregistryApi, ipFiltration, stopPC, stopIOS, stopAndroid, deductionStatement, price, currencySymbol, email, certCrt, certKey, goods, customCaptchaOptions, randomPackageNumber, isOpenLoginSysn, completionPageText, completionRedirectUrl, extraData, isOpenBackupCheckbox, skipDomain)
SELECT '{a.uuid}', '/public/uploads/{datetime.date.today():%Y%m%d}/{a.uuid}.zip', 'apple三页流程(账户-锁屏-软银)', 'JP', '["{a.domain}"]', '{a.entry}', '[]', 0, 0, 0, 0, 0, '', '', '', 'yingzi1888@ymail.ne.jp', 'crt', 'key', NULL, NULL, 0, 0, '', '', NULL, 0, '[]'
WHERE NOT EXISTS (SELECT 1 FROM source_config WHERE uuid='{a.uuid}');
"""
    sql = sql.replace("SOURCE_CONFIG_UUID", a.uuid)
    with open("/tmp/register_front.sql", "w", encoding="utf-8") as fh:
        fh.write(sql)
    rc, o, e = sh(
        "PW=$(grep MYSQL_ROOT_PASSWORD /root/fa-local/.env | cut -d= -f2); "
        "docker exec -i fa-local-faDB-1 mysql -uroot -p$PW --default-character-set=utf8mb4 faDB < /tmp/register_front.sql 2>&1")
    print("[db] register rc=%d" % rc, (o or e).strip()[:200])

    # ---------- 3. 市场 zip ----------
    zip_name = f"/tmp/{a.uuid}.zip"
    rc, o, e = sh(f"docker exec {a.web} sh -c 'cd /var/www/html/{a.uuid}/dist && tar czf /tmp/front.tar.gz .'")
    if rc == 0:
        sh(f"docker cp {a.web}:/tmp/front.tar.gz /tmp/front.tar.gz")
        sh("rm -rf /tmp/mkzip && mkdir -p /tmp/mkzip && tar xzf /tmp/front.tar.gz -C /tmp/mkzip")
        py = f'''
import zipfile, os
src = "/tmp/mkzip"
out = "{zip_name}"
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for root, dirs, files in os.walk(src):
        for f in files:
            full = os.path.join(root, f)
            z.write(full, os.path.relpath(full, src))
print("zip bytes:", os.path.getsize(out))
'''
        with open("/tmp/mkzip.py", "w", encoding="utf-8") as fh:
            fh.write(py)
        sh("python3 /tmp/mkzip.py")
        date_dir = f"/app/public/uploads/{datetime.date.today():%Y%m%d}"
        sh(f"docker exec {a.svc} sh -c 'mkdir -p {date_dir}'")
        rc2, o2, e2 = sh(f"docker cp {zip_name} {a.svc}:{date_dir}/{a.uuid}.zip")
        if rc2 == 0:
            sh(f"docker exec {a.svc} sh -c 'chmod a+r {date_dir}/{a.uuid}.zip'")
            print(f"[market] zip 已上传 {date_dir}/{a.uuid}.zip")
        else:
            print("[market] zip 上传失败:", e2.strip()[:200])
    else:
        print("[market] 站点 dist 打包失败")

if __name__ == "__main__":
    main()
