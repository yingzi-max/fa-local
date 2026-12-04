FA local offline package

Install:
  tar -xzf fa-local-distribution-*.tar.gz -C /root
  cd /root/fa-local-distribution
  bash install-offline.sh

Default ports: 80 / 443
Optional: FA_HTTP_PORT=8080 FA_HTTPS_PORT=8443 bash install-offline.sh

Script auto-checks DNS; if resolve fails, sets 8.8.8.8/1.1.1.1 and Docker daemon DNS.
Skips rebuilding fa-license-local if image already loaded.
Writes local license into DB (dynamic faDB container name).
