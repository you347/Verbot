# =============================================================================
# Verbot 前端镜像（Vue 3 + Vite 构建产物 → nginx，容器内 :80）
#
# 构建（在仓库根目录执行）：
#   docker build -t verbot/frontend:local frontend
#
# 构建期变量（可用 --build-arg 覆盖；与 frontend/.env.example 对齐）：
#   VITE_API_BASE_URL   Java REST 基址（默认 http://localhost:8082）
#   VITE_WS_URL         Python WS 地址（默认 ws://localhost:8000/ws/agent_status）
#   VITE_PY_BASE_URL    Python 语音直连基址（默认 http://localhost:8000）
#
# 说明：
#   1) 镜像内不含 .env / .env.*（.dockerignore 已排除），环境差异只通过上面的 build-arg 注入。
#   2) 生产构建走 `npm run build`（vue-tsc 类型检查 + vite build），与本地门禁一致。
#   3) nginx 提供 SPA history 回退与 /healthz 探活；不回源代理 /api、/ws——
#      前端按 VITE_* 绝对地址直连 Java(:8082)/Python(:8000)，与当前生产默认行为一致。
#      若改为单端口反代，需同步调整 VITE_WS_URL（WS 无法用相对路径）。
# =============================================================================
FROM node:20-alpine AS build
WORKDIR /web

COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY . .

ARG VITE_API_BASE_URL=http://localhost:8082
ARG VITE_WS_URL=ws://localhost:8000/ws/agent_status
ARG VITE_PY_BASE_URL=http://localhost:8000
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL} \
    VITE_WS_URL=${VITE_WS_URL} \
    VITE_PY_BASE_URL=${VITE_PY_BASE_URL}

RUN npm run build

# ---------------------------------------------------------------------------
FROM nginx:1.27-alpine

# 默认站点替换为 Verbot 配置：/healthz 探活 + SPA history 回退。
# 安全响应头抽成 snippet：nginx 的 add_header 只继承最近的 http/server/location 块，
# 各 location 一旦自带 add_header 就会丢掉 server 级响应头，因此需要在每个带 add_header
# 的 location 内重复 include。CSP 兼容后端地址可配置（connect/frame 允许 http(s)/ws(s)）。
RUN rm -f /etc/nginx/conf.d/default.conf \
    && mkdir -p /etc/nginx/snippets \
    && printf '%s\n' \
        'add_header X-Content-Type-Options "nosniff" always;' \
        'add_header X-Frame-Options "SAMEORIGIN" always;' \
        'add_header Referrer-Policy "strict-origin-when-cross-origin" always;' \
        'add_header Permissions-Policy "camera=(), microphone=(), geolocation=()" always;' \
        'add_header Content-Security-Policy "default-src '"'"'self'"'"'; script-src '"'"'self'"'"' '"'"'wasm-unsafe-eval'"'"'; style-src '"'"'self'"'"' '"'"'unsafe-inline'"'"'; img-src '"'"'self'"'"' data: blob: http: https:; font-src '"'"'self'"'"' data:; connect-src '"'"'self'"'"' http: https: ws: wss:; frame-src '"'"'self'"'"' blob: data: http: https:; object-src '"'"'none'"'"'; base-uri '"'"'self'"'"'; form-action '"'"'self'"'"'" always;' \
        > /etc/nginx/snippets/verbot-security-headers.conf \
    && printf '%s\n' \
        'server {' \
        '    listen 80;' \
        '    listen [::]:80;' \
        '    server_name _;' \
        '    root /usr/share/nginx/html;' \
        '    index index.html;' \
        '    gzip on;' \
        '    gzip_vary on;' \
        '    gzip_comp_level 5;' \
        '    gzip_min_length 1024;' \
        '    gzip_proxied any;' \
        '    gzip_types text/plain text/css application/javascript application/json application/xml image/svg+xml;' \
        '    include /etc/nginx/snippets/verbot-security-headers.conf;' \
        '    location = /healthz {' \
        '        access_log off;' \
        '        include /etc/nginx/snippets/verbot-security-headers.conf;' \
        '        add_header Content-Type text/plain;' \
        '        return 200 "ok\n";' \
        '    }' \
        '    location = /index.html {' \
        '        include /etc/nginx/snippets/verbot-security-headers.conf;' \
        '        add_header Cache-Control "no-cache, must-revalidate";' \
        '    }' \
        '    location /assets/ {' \
        '        include /etc/nginx/snippets/verbot-security-headers.conf;' \
        '        add_header Cache-Control "public, max-age=31536000, immutable";' \
        '    }' \
        '    location / {' \
        '        try_files $uri $uri/ /index.html;' \
        '    }' \
        '}' > /etc/nginx/conf.d/verbot.conf

COPY --from=build /web/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD ["wget", "-qO-", "http://127.0.0.1/healthz"]

CMD ["nginx", "-g", "daemon off;"]