# =============================================================================
# Verbot Java 后端镜像（Spring Boot 4.0.8 / JDK 21，REST :8082）
#
# 构建（在仓库根目录执行）：
#   docker build -t verbot/backend-java:local backend-java
#
# 说明：
#   1) 多阶段：maven:3.9-eclipse-temurin-21 编译 → eclipse-temurin:21-jre-jammy 运行。
#   2) 运行镜像安装 curl 仅用于 HEALTHCHECK（/actuator/health 已在 application.yml 默认暴露）。
#   3) 非 root 运行：uid/gid 10001。
#   4) 镜像内不包含 .env（.dockerignore 已排除）；密钥（JWT_SECRET / VERBOT_INTERNAL_KEY /
#      MYSQL_PASSWORD / REDIS_PASSWORD / API_KEY_SECRET）全部由 compose/环境变量注入。
#   5) Spring profile 仍为默认 dev（数据源 URL 只定义在 application-dev.yml），
#      容器内通过环境变量覆盖 host/port；dev profile 的 SQL stdout 日志属于已知债务（A4-09），
#      生产如需关闭，需先补 application-prod.yml（超出 W7 允许改动范围）。
# =============================================================================
FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /build

# 先复制 pom 拉依赖，利用层缓存；src 变更不重复下载依赖。
COPY pom.xml ./
RUN mvn -B -q -DskipTests dependency:resolve

COPY src ./src
RUN mvn -B -DskipTests package

# ---------------------------------------------------------------------------
FROM eclipse-temurin:21-jre-jammy

ARG APP_UID=10001

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g ${APP_UID} verbot \
    && useradd -u ${APP_UID} -g ${APP_UID} -M -s /usr/sbin/nologin verbot \
    && mkdir -p /app/uploads \
    && chown -R ${APP_UID}:${APP_UID} /app

WORKDIR /app

# 目标目录下只有一个可执行 jar（repackage 后的主 jar；*.jar.original 不匹配 *.jar）。
COPY --from=build /build/target/*.jar /app/app.jar

ENV TZ=Asia/Shanghai

USER 10001:10001

EXPOSE 8082

HEALTHCHECK --interval=15s --timeout=5s --start-period=90s --retries=5 \
    CMD ["curl", "-fsS", "http://127.0.0.1:8082/actuator/health"]

ENTRYPOINT ["java", "-XX:MaxRAMPercentage=75", "-Djava.security.egd=file:/dev/./urandom", "-jar", "/app/app.jar"]