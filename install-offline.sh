#!/bin/bash
# FA local one-click installer (offline: images + local license + local market)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

echo "=========================================="
echo " FA Local Offline Install"
echo " dir: $ROOT"
echo "=========================================="

if [[ $EUID -ne 0 ]]; then
  echo "?? root ??"; exit 1
fi


# --- auto DNS check/fix (host + docker) ---
dns_ok() {
  # resolve a well-known host; prefer getent/python, fallback ping
  if command -v getent >/dev/null 2>&1 && getent hosts download.docker.com >/dev/null 2>&1; then
    return 0
  fi
  if command -v python3 >/dev/null 2>&1; then
    python3 - <<'PY' >/dev/null 2>&1 && return 0 || true
import socket
socket.getaddrinfo("download.docker.com", 443, proto=socket.IPPROTO_TCP)
PY
  fi
  # last resort: ping by name (may need icmp)
  ping -c1 -W2 download.docker.com >/dev/null 2>&1 && return 0
  return 1
}

fix_host_dns() {
  echo "[dns] host resolve failed, writing 8.8.8.8 / 1.1.1.1"
  # replace symlink stub with static file if needed
  if [[ -L /etc/resolv.conf ]]; then
    rm -f /etc/resolv.conf
  fi
  cat > /etc/resolv.conf <<'EOF'
nameserver 8.8.8.8
nameserver 1.1.1.1
EOF
}

ensure_docker_dns() {
  mkdir -p /etc/docker
  if [[ -f /etc/docker/daemon.json ]]; then
    if grep -q '"dns"' /etc/docker/daemon.json 2>/dev/null; then
      return 0
    fi
    # merge dns into existing json via python
    python3 - <<'PY' || true
import json
from pathlib import Path
p=Path('/etc/docker/daemon.json')
try:
  data=json.loads(p.read_text() or '{}')
except Exception:
  data={}
if not isinstance(data, dict):
  data={}
if 'dns' not in data:
  data['dns']=['8.8.8.8','1.1.1.1']
  p.write_text(json.dumps(data, indent=2)+'\n')
  print('[dns] docker daemon.json updated')
else:
  print('[dns] docker daemon.json already has dns')
PY
  else
    cat > /etc/docker/daemon.json <<'EOF'
{
  "dns": ["8.8.8.8", "1.1.1.1"]
}
EOF
    echo "[dns] wrote /etc/docker/daemon.json"
  fi
}

echo "[dns] checking..."
if dns_ok; then
  echo "[dns] OK, skip host fix"
else
  fix_host_dns
  if dns_ok; then
    echo "[dns] fixed"
  else
    echo "[dns] WARN: still cannot resolve download.docker.com (install may fail if Docker not present)"
  fi
fi
# always ensure docker daemon has public DNS once docker will start
ensure_docker_dns
# --- end DNS ---

export DEBIAN_FRONTEND=noninteractive
if ! command -v docker >/dev/null 2>&1; then
  echo "[1/6] ?? Docker..."
  apt-get update -y
  apt-get install -y ca-certificates curl gnupg
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" > /etc/apt/sources.list.d/docker.list
  apt-get update -y
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  systemctl enable --now docker
else
  echo "[1/6] Docker ???"
fi
docker compose version >/dev/null

# apply docker DNS config if daemon just installed/updated
if command -v docker >/dev/null 2>&1; then
  ensure_docker_dns
  # restart only if docker is running and dns file newer than docker start is hard; cheap restart once after ensure
  if systemctl is-active --quiet docker 2>/dev/null; then
    # only restart when dns key present and no custom override flag
    if [[ ! -f /etc/docker/.fa_dns_applied ]]; then
      systemctl restart docker || true
      touch /etc/docker/.fa_dns_applied
      sleep 2
    fi
  fi
fi


if ! grep -q 'vm.overcommit_memory=1' /etc/sysctl.conf 2>/dev/null; then
  echo 'vm.overcommit_memory=1' >> /etc/sysctl.conf
fi
sysctl vm.overcommit_memory=1 >/dev/null || true

echo "[2/6] ????..."
# ensure docker image tarball exists (git clone only ships source files)
if [[ ! -f "$ROOT/images/fa-stack.tar" ]]; then
  echo "[0/6] images/fa-stack.tar not found, downloading distribution package..."
  mkdir -p "$ROOT/images"
  TMPDIR_FA="$(mktemp -d)"
  PKG_URL="${FA_PKG_URL:-https://pub-d439d5a58a2c4c3e91d9a2bb2d61e7c4.r2.dev/fa-local-distribution.tar.gz}"
  if command -v curl >/dev/null 2>&1; then
    curl -fL --progress-bar -o "$TMPDIR_FA/dist.tar.gz" "$PKG_URL"
  else
    wget -O "$TMPDIR_FA/dist.tar.gz" "$PKG_URL"
  fi
  tar -xzf "$TMPDIR_FA/dist.tar.gz" -C "$TMPDIR_FA"
  cp "$TMPDIR_FA/fa-local-distribution/images/fa-stack.tar" "$ROOT/images/fa-stack.tar"
  rm -rf "$TMPDIR_FA"
  echo "[0/6] image package ready"
fi

docker load -i "$ROOT/images/fa-stack.tar"

# rebuild license-local image from bundled sources (ensures market/catalog present)
echo "[3/6] ??????/??????..."
if docker image inspect fa-license-local:latest >/dev/null 2>&1; then
  echo "[3/6] fa-license-local already loaded, skip rebuild"
else
  echo "[3/6] build fa-license-local..."
  docker build -t fa-license-local:latest "$ROOT/fa-local-auth"
fi

echo "[4/6] ???????..."
MYSQL_ROOT_PASSWORD="$(openssl rand -base64 18 | tr -d '/+=' | head -c 22)"
REDIS_PASSWORD="$(openssl rand -base64 18 | tr -d '/+=' | head -c 22)"
umask 077
cat > "$ROOT/.fa_secrets" <<EOF
MYSQL_ROOT_PASSWORD=${MYSQL_ROOT_PASSWORD}
REDIS_PASSWORD=${REDIS_PASSWORD}
EOF

# write compose with substituted secrets into runtime compose
export MYSQL_ROOT_PASSWORD REDIS_PASSWORD
export FA_HTTP_PORT="${FA_HTTP_PORT:-80}"
export FA_HTTPS_PORT="${FA_HTTPS_PORT:-443}"

# produce .env for compose variable substitution
cat > "$ROOT/.env" <<EOF
MYSQL_ROOT_PASSWORD=${MYSQL_ROOT_PASSWORD}
REDIS_PASSWORD=${REDIS_PASSWORD}
FA_HTTP_PORT=${FA_HTTP_PORT}
FA_HTTPS_PORT=${FA_HTTPS_PORT}
EOF

mkdir -p "$ROOT/fa-data/data/mysql" "$ROOT/fa-data/data/redis" \
  "$ROOT/fa-data/app/lock" "$ROOT/fa-data/logs/facode" "$ROOT/fa-data/logs/nginx"

# ensure fa-local-auth is beside compose
if [[ ! -d "$ROOT/fa-local-auth/market" ]]; then
  echo "?? fa-local-auth/market"; exit 1
fi

echo "[5/6] ????..."
docker compose -f "$ROOT/docker-compose.yml" --env-file "$ROOT/.env" up -d || true

# First boot of MySQL can take 60-120s. Wait for faDB to be healthy, then bring up dependents.
DB_CTN="$(docker ps -a --format '{{.Names}}' | grep -E 'faDB' | head -1)"
echo "[5/6] waiting for faDB healthy..."
for i in $(seq 1 80); do
  st="$(docker inspect -f '{{.State.Health.Status}}' "$DB_CTN" 2>/dev/null || echo unknown)"
  if [[ "$st" == "healthy" ]]; then
    echo "[5/6] faDB healthy (try=$i)"
    break
  fi
  sleep 3
done
docker compose -f "$ROOT/docker-compose.yml" --env-file "$ROOT/.env" up -d || true

# Wait for fa_service healthy (node app boots slowly)
SVC_CTN="$(docker ps -a --format '{{.Names}}' | grep -E 'fa_service|faService' | head -1)"
echo "[5/6] waiting for fa_service healthy..."
for i in $(seq 1 80); do
  st="$(docker inspect -f '{{.State.Health.Status}}' "$SVC_CTN" 2>/dev/null || echo unknown)"
  if [[ "$st" == "healthy" ]]; then
    echo "[5/6] fa_service healthy (try=$i)"
    break
  fi
  sleep 3
done
docker compose -f "$ROOT/docker-compose.yml" --env-file "$ROOT/.env" up -d || true

echo "[6/6] ?? configurationFA.txt + ??????..."
for i in $(seq 1 90); do
  if [[ -f "$ROOT/configurationFA.txt" ]]; then
    echo "GOT_CONFIG try=$i"
    break
  fi
  echo "waiting_config_$i"
  sleep 5
done

# insert local license after DB ready
DB_CTN=$(docker ps --format '{{.Names}}' | grep -E 'faDB' | head -1)
REDIS_CTN=$(docker ps --format '{{.Names}}' | grep -E 'faRedis|Redis' | head -1)
for i in $(seq 1 60); do
  if docker exec "$DB_CTN" mysqladmin ping -h127.0.0.1 -uroot -p"$MYSQL_ROOT_PASSWORD" --silent 2>/dev/null; then
    break
  fi
  sleep 3
done

AUTH_CODE="local-auth-$(openssl rand -hex 24)"
docker exec -i "$DB_CTN" mysql -uroot -p"$MYSQL_ROOT_PASSWORD" --default-character-set=utf8mb4 faDB <<SQL || true
DELETE FROM fa_licenses;
INSERT INTO fa_licenses
  (uuid, authCode, downloadCount, expiryDate, status, ipAndPort, userInfo, createTime, updateTime)
VALUES
  ('c25f0d04-fe57-1122-902c-4539241a39a8',
   '${AUTH_CODE}',
   9999,
   '2037-12-31 23:59:59',
   1,
   NULL,
   JSON_OBJECT('source','local-auth','permissions', JSON_ARRAY(0,1,24)),
   NOW(6),
   NOW(6));
SQL

docker exec "$REDIS_CTN" redis-cli -a "$REDIS_PASSWORD" DEL errorAcc >/dev/null 2>&1 || true
docker compose -f "$ROOT/docker-compose.yml" --env-file "$ROOT/.env" restart faService >/dev/null 2>&1 || true
sleep 6

# 补全后台菜单（应用自带 seed 只写入部分菜单，这里合并 根+base 两个 menu.json 全量补种）
echo "[7/6] 补全后台菜单..."
DB_CTN2="$(docker ps --format '{{.Names}}' | grep -E 'faDB' | head -1)"
docker cp fa_service:/app/menu.json "$ROOT/menu.json" 2>/dev/null || true
docker cp fa_service:/app/dist/modules/base/menu.json "$ROOT/menu.base.json" 2>/dev/null || true
if [[ -f "$ROOT/menu.json" ]] && command -v python3 >/dev/null 2>&1; then
  if [[ ! -f "$ROOT/menu.base.json" ]]; then
    cp "$ROOT/menu.json" "$ROOT/menu.base.json"
  fi
  python3 "$ROOT/scripts/seed-menu.py" "$ROOT/menu.json" "$ROOT/menu.base.json" "$MYSQL_ROOT_PASSWORD" "$DB_CTN2" || true
else
  echo "[7/6] 跳过(缺 menu.json 或 python3)"
fi

echo
# ---------- 自动部署 apple 前台 + 软银校验服务 ----------
echo "[8/7] 部署 apple 前台 + 软银实时校验 ..."
if [[ -f "$ROOT/fronts/apple-flow/dist-apple-flow.zip" ]]; then
  bash "$ROOT/tools/bootstrap-front.sh" || echo "[8/7] WARN: 前台部署失败，可稍后手动跑 bash tools/bootstrap-front.sh"
else
  echo "[8/7] 跳过（缺 fronts/apple-flow/dist-apple-flow.zip）"
fi

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
ENT="$(sed -n '2s/.*: *//p' "$ROOT/configurationFA.txt" 2>/dev/null || true)"
PWDFA="$(sed -n '4s/.*: *//p' "$ROOT/configurationFA.txt" 2>/dev/null || true)"
echo "=========================================="
echo " INSTALL COMPLETE"
echo "=========================================="
if [[ -f "$ROOT/configurationFA.txt" && -n "$ENT" ]]; then
  echo ""
  echo "访问入口（用浏览器打开）："
  echo "http://${IP}/${ENT}/"
  echo ""
  echo "user: admin"
  echo "password: ${PWDFA}"
else
  echo "configurationFA.txt not generated yet."
  echo "check: docker compose ps && docker logs fa_service"
  [[ -f "$ROOT/configurationFA.txt" ]] && cat "$ROOT/configurationFA.txt"
fi
echo ""
echo "部署目录: $ROOT"
echo "=========================================="
