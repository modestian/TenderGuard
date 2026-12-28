#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/tender-integrity-workbench}"
SERVICE_NAME="tender-workbench"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
NGINX_SITE="/etc/nginx/sites-available/${SERVICE_NAME}"
NGINX_ENABLED="/etc/nginx/sites-enabled/${SERVICE_NAME}"

cd "$APP_DIR"

if [ ! -d .venv ]; then python3 -m venv .venv; fi
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r backend/requirements.txt

if [ ! -f frontend/dist/index.html ]; then
  if ! command -v npm >/dev/null 2>&1; then
    echo "缺少 frontend/dist 且未安装 npm：请先在本地执行 cd frontend && npm run build 后上传 dist，或在服务器安装 Node.js 20。" >&2
    exit 1
  fi
  (cd frontend && npm ci && npm run build)
fi

sed "s#/opt/tender-integrity-workbench#${APP_DIR}#g" deploy/tender-workbench.service | sudo tee "$SERVICE_FILE" >/dev/null
sudo sed "s#/opt/tender-integrity-workbench#${APP_DIR}#g" deploy/nginx.conf | sudo tee "$NGINX_SITE" >/dev/null
sudo ln -sf "$NGINX_SITE" "$NGINX_ENABLED"
sudo nginx -t
sudo systemctl daemon-reload
sudo systemctl enable --now "$SERVICE_NAME"
sudo systemctl reload nginx

echo "已部署：后端由 ${SERVICE_NAME}.service 管理，nginx 提供前端静态页面并反向代理 /api/。"
