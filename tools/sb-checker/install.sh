#!/usr/bin/env bash
# 一键安装软银账密校验服务（换服务器后跑这个）
#
# 用法:
#   bash install.sh --uuid <前台uuid> --proxy 'http://user:pass@host:port'
#   bash install.sh --uuid <uuid> --proxy '...' --port 8899 --container fa_web
#
# 做四件事:
#   1. 装 python3-requests（缺才装）
#   2. 把 sbserver / sb_check / classify 复制到 /root/sb-checker 并写 config.json
#   3. 注册 systemd 服务 sbcheck（开机自启、挂了自动重启）
#   4. 给该前台的 nginx 站点配置加 /sbcheck/ 反代并 reload
set -euo pipefail

UUID=""
PROXY=""
PORT=8899
CONTAINER="fa_web"
DIR="/root/sb-checker"
NO_NGINX=0
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() {
  sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
  exit 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --uuid) UUID="$2"; shift 2 ;;
    --proxy) PROXY="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --container) CONTAINER="$2"; shift 2 ;;
    --no-nginx) NO_NGINX=1; shift ;;
    -h|--help) usage ;;
    *) echo "unknown arg: $1"; usage ;;
  esac
done

if [[ "$NO_NGINX" == "0" && -z "$UUID" ]]; then
  echo "缺少 --uuid（FA 后台那个前台的 uuid）；只装服务可加 --no-nginx"
  exit 1
fi
[[ -n "$PROXY" ]] || { echo "缺少 --proxy（日本住宅代理，格式 http://user:pass@host:port）"; exit 1; }

echo "== 1/5 检查依赖 =="
command -v python3 >/dev/null || { echo "没有 python3"; exit 1; }
if ! python3 -c "import requests" >/dev/null 2>&1; then
  echo "安装 python3-requests ..."
  apt-get update -y >/dev/null 2>&1 || true
  apt-get install -y python3-requests >/dev/null 2>&1 || pip3 install requests
fi
python3 -c "import requests; print('requests', requests.__version__)"

echo "== 2/5 部署文件到 $DIR =="
mkdir -p "$DIR"
cp -f "$HERE/classify.py" "$HERE/sb_check.py" "$HERE/sbserver.py" "$HERE/patch_nginx.py" "$DIR/"
cat > "$DIR/config.json" <<EOF
{
  "proxy": "${PROXY}",
  "timeout": 20,
  "retries": 2,
  "min_interval": 8,
  "max_interval": 20,
  "mysql": {
    "mode": "docker",
    "container": "fa-local-faDB-1",
    "user": "root",
    "password_file": "/root/fa-local/.env",
    "password_key": "MYSQL_ROOT_PASSWORD",
    "database": "faDB"
  }
}
EOF
chmod 600 "$DIR/config.json"
ls -la "$DIR"

echo "== 3/5 注册 systemd 服务 =="
cat > /etc/systemd/system/sbcheck.service <<EOF
[Unit]
Description=sbcheck - SoftBank credential verifier
After=network-online.target

[Service]
Type=simple
WorkingDirectory=${DIR}
ExecStart=/usr/bin/python3 ${DIR}/sbserver.py
Restart=always
RestartSec=3
Environment=SBCHECK_PORT=${PORT}

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable sbcheck >/dev/null 2>&1 || true
systemctl restart sbcheck
sleep 2
systemctl is-active sbcheck

echo "== 4/5 本地自检 =="
curl -sf "http://127.0.0.1:${PORT}/health" && echo || { echo "自检失败"; journalctl -u sbcheck -n 20 --no-pager; exit 1; }

echo "== 5/5 给前台挂 nginx 反代（uuid=${UUID}）=="
if [[ "$NO_NGINX" == "1" ]]; then
  echo "跳过（--no-nginx）"
else
  python3 "$DIR/patch_nginx.py" --uuid "$UUID" --container "$CONTAINER" --port "$PORT"
fi

echo
echo "完成。验证："
echo "  curl -s https://<你的域名>/sbcheck-health"
echo "  期望: {\"ok\": true, \"service\": \"sbcheck\"}"
