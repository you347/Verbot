# =============================================================================
# Verbot Python AI 服务镜像（FastAPI + LangGraph，:8000）
#
# 构建（在仓库根目录执行）：
#   docker build -t verbot/ai-python:local ai-python
#
# 说明：
#   1) 基础镜像与 ai-python/sandbox/Dockerfile.* 保持一致，固定 Debian 12 (bookworm)，
#      避免 `python:3.13-slim` 随发行版漂移（slim 现已指向 Debian 13）。
#   2) requirements.txt 未 pin 版本（见其文件头说明），镜像可复现性依赖构建时的 PyPI 快照；
#      正式发布前建议改用 `pip freeze` 导出的锁文件（W7 遗留项，见部署报告）。
#   3) 非 root 运行：uid/gid 10001。宿主机若用 bind mount 挂 data/output，
#      Linux 上需 `chown -R 10001:10001` 对应目录（Windows Docker Desktop 无需处理）。
#   4) 镜像内不包含 .env（.dockerignore 已排除），所有密钥由 compose/环境变量注入。
#   5) 健康检查：GET /health（app/main.py 注册，无需鉴权）。
# =============================================================================
FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai

# pip 源可在构建时覆盖（仅影响构建期下载）：
#   docker build --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple ...
ARG PIP_INDEX_URL=https://pypi.org/simple

# chromadb 的 hnsw 扩展在无 cp313 wheel 时需要本地编译，故构建阶段临时装 build-essential，
# 安装依赖后同一层内清除（libgomp1 是 onnxruntime 的运行时依赖，必须保留；
# ripgrep 是 grep 可选后端，镜像内预装后 VERBOT_GREP_BACKEND=auto 才会真正启用）。
WORKDIR /app

COPY requirements.txt ./
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential libgomp1 ripgrep docker.io \
    && pip install --upgrade pip --index-url "${PIP_INDEX_URL}" \
    && pip install --index-url "${PIP_INDEX_URL}" -r requirements.txt \
    && apt-get purge -y --auto-remove build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY main.py ./
COPY app ./app
# exec 工具（code_exec/shell_exec）在运行时延迟导入 sandbox.runner，必须进镜像。
COPY sandbox ./sandbox

# 运行时目录（compose 会用 bind mount 覆盖 data / workspace，这里保证镜像单独可跑）
RUN groupadd -g 10001 verbot \
    && useradd -u 10001 -g 10001 -M -s /usr/sbin/nologin verbot \
    && mkdir -p /app/data /app/output \
    && chown -R 10001:10001 /app

USER 10001:10001

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=120s --retries=5 \
    CMD ["python", "-c", "import sys, urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3); sys.exit(0)"]

# --host 0.0.0.0 为容器内监听必需；SERVICE_HOST 默认 127.0.0.1 仅适用于裸机开发。
CMD ["python", "main.py", "--host", "0.0.0.0", "--port", "8000"]