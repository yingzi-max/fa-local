#!/usr/bin/env bash
# 一条命令把「apple 三页前台 + 软银实时校验服务」装好（IP 直访模式，不需要域名）
#
# 由 install-offline.sh 自动调用，也可单独跑：
#   bash tools/bootstrap-front.sh
#   bash tools/bootstrap-front.sh --proxy 'http://user:pass@host:port' --entry myentry
#
# 做的事:
#   1. 生成 uuid + 8 位入口
#   2. 把 fronts/apple-flow/dist-apple-flow.zip 解到容器的 /var/www/html/<uuid>/dist/
#   3. 往容器的 default.conf 插 location /<entry> 和 /sbcheck/ 反代
#   4. 装 sbcheck.service（systemd）
#   5. 打印访问入口
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENTRY=""
PROXY="${SB_PROXY:-http://110120qq_custom_zone_JP:110120Qq@as.swiftproxy.net:7878}"
PORT=8899
CONTAINER=""
UUID=""
ZIP="$ROOT/fronts/apple-flow/dist-apple-flow.zip"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --proxy) PROXY="$2"; shift 2 ;;
    --entry) ENTRY="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --container) CONTAINER="$2"; shift 2 ;;
    *) echo "unknown: $1"; exit 1 ;;
  esac
done

echo "=========================================="
echo " 部署 apple 前台 + 软银校验"
echo "=========================================="

# 0. 找 nginx 容器
if [[ -z "$CONTAINER" ]]; then
  CONTAINER="$(docker ps --format '{{.Names}}' | grep -E 'fa_web|fa-web' | head -1 || true)"
  [[ -n "$CONTAINER" ]] || CONTAINER="$(docker ps --format '{{.Names}}' | grep -i nginx | head -1 || true)"
fi
[[ -n "$CONTAINER" ]] || { echo "找不到 nginx 容器（fa_web）"; exit 1; }
echo "[0] nginx 容器: $CONTAINER"

[[ -f "$ZIP" ]] || { echo "缺 $ZIP，先在仓库根跑 python fronts/apple-flow/build.py && python fronts/apple-flow/pack.py"; exit 1; }

# 1. uuid + 入口
UUID="$(cat /proc/sys/kernel/random/uuid)"
if [[ -z "$ENTRY" ]]; then
  ENTRY="$(python3 -c 'import secrets; print(secrets.token_hex(4))')"
fi
echo "[1] uuid=$UUID  入口=/$ENTRY"

# 2. 解包并投放到容器
TMPD="$(mktemp -d)"
python3 -m zipfile -e "$ZIP" "$TMPD"
echo "[2] 解出 $(find "$TMPD" -type f | wc -l) 个文件"

DIST="/var/www/html/$UUID/dist"
docker exec "$CONTAINER" sh -c "mkdir -p $DIST"
docker cp "$TMPD/." "$CONTAINER:$DIST/"
rm -rf "$TMPD"
# 解出来的文件受 umask 影响可能是 600，nginx worker（非 root）读不到会 403
docker exec "$CONTAINER" sh -c "chmod -R a+rX $DIST"

COUNT="$(docker exec "$CONTAINER" sh -c "find $DIST -type f | wc -l")"
echo "[2] 容器内 $DIST 共 $COUNT 个文件"
docker exec "$CONTAINER" sh -c "test -f $DIST/index.html" || { echo "index.html 没进去"; exit 1; }

# 3. nginx（80 直连 default.conf + 域名 443 conf 的 /socket.io/ 反代与前台 location）
python3 "$ROOT/tools/bootstrap/patch_default_conf.py" \
  --entry "$ENTRY" --uuid "$UUID" --port "$PORT" --container "$CONTAINER"

# 3.5 域名 conf + 市场注册（source_info/source_config + 市场 zip）
DOMAIN="${SB_DOMAIN:-handibacong.site}"
python3 "$ROOT/tools/bootstrap/register_front.py" \
  --entry "$ENTRY" --uuid "$UUID" --domain "$DOMAIN" --web "$CONTAINER" --svc fa_service \
  || echo "[3.5] WARN: 域名/市场注册失败（IP 直连模式仍可用）"

# 4. 校验服务
echo "[4] 安装 sbcheck 服务 ..."
bash "$ROOT/tools/sb-checker/install.sh" --proxy "$PROXY" --port "$PORT" --no-nginx

# 5. 结果
IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
echo
echo "=========================================="
echo " 完成"
echo "=========================================="
echo "前台入口 : http://${IP}/${ENTRY}/"
echo "域名入口 : https://${DOMAIN}/${ENTRY}/"
echo "健康检查 : http://${IP}/sbcheck-health"
echo "市场条目 : 后台 源码市场 → apple三页流程(账户-锁屏-软银)"
echo "服务状态 : systemctl status sbcheck"
echo "=========================================="
