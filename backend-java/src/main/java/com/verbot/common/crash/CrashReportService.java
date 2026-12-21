package com.verbot.common.crash;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import tools.jackson.databind.ObjectMapper;

import java.io.PrintWriter;
import java.io.StringWriter;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;
import java.util.stream.Stream;

/**
 * 崩溃上报 / 远程可观测性（2026-12-21）。
 *
 * <p>与 Python 侧 {@code app/core/crash_report.py} 对齐：</p>
 * <ul>
 *   <li>本地脱敏 JSON 崩溃包写到 {@code verbot.crash.report-dir}（默认 {@code .run/crash}）；</li>
 *   <li>只允许白名单上下文键（method/path/status/request_id/task_id/run_id/route/info/thread），
 *       不记录请求体、记忆正文、Token/密钥/密码；</li>
 *   <li>Micrometer 计数 {@code verbot_crash{source=...,kind=...}}（标签值归一为固定短枚举）；</li>
 *   <li>仅在配置 {@code verbot.crash.remote-url}（环境变量 {@code VERBOT_CRASH_REPORT_URL}）时
 *       异步 POST 到远端收集端，失败静默；默认关闭。</li>
 * </ul>
 */
@Service
public class CrashReportService {

    private static final Logger log = LoggerFactory.getLogger(CrashReportService.class);

    /** 白名单上下文键（与 Python 侧一致） */
    private static final Set<String> SAFE_CONTEXT_KEYS = Set.of(
            "method", "path", "status", "request_id", "task_id", "run_id",
            "route", "info", "thread", "app_version", "user_agent");

    private static final Pattern JWT_PATTERN =
            Pattern.compile("eyJ[A-Za-z0-9_-]{6,}\\.[A-Za-z0-9_-]{6,}\\.[A-Za-z0-9_-]{6,}");
    private static final Pattern BEARER_PATTERN =
            Pattern.compile("(?i)bearer\\s+[A-Za-z0-9._~+/-]+=*");
    private static final Pattern SECRET_KV_PATTERN = Pattern.compile(
            "(?i)\\b(password|passwd|pwd|token|secret|api[_-]?key|authorization|x-internal-key|verification[_ -]?code|ticket)\\b"
                    + "(\\s*[:=]\\s*)(\"[^\"]*\"|'[^']*'|[^\\s,;&]+)");
    private static final Pattern SK_KEY_PATTERN = Pattern.compile("\\bsk-[A-Za-z0-9_-]{8,}");

    /** 公开渲染入口路径里的 capability token（预览票据 / 站点 token）不进崩溃包。 */
    private static final Pattern PATH_TOKEN_PATTERN = Pattern.compile(
            "(/api/v1/(?:public-workspace|public-sites)/)[A-Za-z0-9._~%-]+");

    private static final DateTimeFormatter FILE_TIME =
            DateTimeFormatter.ofPattern("yyyyMMdd'T'HHmmss").withZone(ZoneOffset.UTC);

    private final ObjectMapper objectMapper;
    private final Path reportDir;
    private final String remoteUrl;
    private final String remoteToken;
    private final int maxFiles;
    private final long timeoutSeconds;
    private final ObjectProvider<MeterRegistry> registryProvider;

    public CrashReportService(
            ObjectMapper objectMapper,
            @Value("${verbot.crash.report-dir:}") String reportDir,
            @Value("${verbot.crash.remote-url:${VERBOT_CRASH_REPORT_URL:}}") String remoteUrl,
            @Value("${verbot.crash.remote-token:${VERBOT_CRASH_REPORT_TOKEN:}}") String remoteToken,
            @Value("${verbot.crash.max-files:100}") int maxFiles,
            @Value("${verbot.crash.timeout-seconds:3}") long timeoutSeconds,
            ObjectProvider<MeterRegistry> registryProvider) {
        this.objectMapper = objectMapper;
        String dir = reportDir == null ? "" : reportDir.trim();
        this.reportDir = dir.isEmpty() ? Path.of(".run", "crash").toAbsolutePath() : Path.of(dir);
        this.remoteUrl = remoteUrl == null ? "" : remoteUrl.trim();
        this.remoteToken = remoteToken == null ? "" : remoteToken.trim();
        this.maxFiles = Math.max(1, maxFiles);
        this.timeoutSeconds = Math.max(1, timeoutSeconds);
        this.registryProvider = registryProvider;
    }

    /** 记录 Throwable（自动提取堆栈）。 */
    public String record(String source, String kind, Throwable error, Map<String, Object> context) {
        String message = error == null ? "" : error.getClass().getName()
                + (error.getMessage() == null ? "" : ": " + error.getMessage());
        StringWriter writer = new StringWriter();
        if (error != null) {
            error.printStackTrace(new PrintWriter(writer));
        }
        return record(source, kind, message, writer.toString(), context);
    }

    /** 记录崩溃报告；无论本地落盘/远端上报是否失败都不抛异常。 */
    public String record(String source, String kind, String message, String stack,
                         Map<String, Object> context) {
        String reportId = UUID.randomUUID().toString().replace("-", "").substring(0, 16);
        String sourceNorm = normalizeTag(source);
        String kindNorm = normalizeTag(kind);
        Map<String, Object> report = new LinkedHashMap<>();
        report.put("report_id", reportId);
        report.put("timestamp", Instant.now().toString());
        report.put("source", sourceNorm);
        report.put("kind", kindNorm);
        report.put("app_version", "");
        report.put("message", sanitize(message, 500));
        report.put("stack", sanitize(stack, 4000));
        report.put("context", sanitizeContext(context));

        try {
            Files.createDirectories(reportDir);
            String fileName = "java-" + FILE_TIME.format(Instant.now()) + "-" + reportId + ".json";
            Files.writeString(reportDir.resolve(fileName),
                    objectMapper.writeValueAsString(report), StandardCharsets.UTF_8);
            pruneOldReports();
        } catch (Exception e) {
            log.debug("本地崩溃包写入失败：{}", e.getClass().getSimpleName());
        }

        try {
            MeterRegistry registry = registryProvider == null ? null : registryProvider.getIfAvailable();
            if (registry != null) {
                Counter.builder("verbot_crash")
                        .description("Java 进程记录的崩溃/未处理异常数量")
                        .tag("source", sourceNorm)
                        .tag("kind", kindNorm)
                        .register(registry)
                        .increment();
            }
        } catch (Exception ignored) {
            // 指标是旁路，失败不影响报告
        }

        if (!remoteUrl.isEmpty()) {
            try {
                Thread uploader = new Thread(() -> postRemote(report), "verbot-crash-upload");
                uploader.setDaemon(true);
                uploader.start();
            } catch (Exception e) {
                log.debug("崩溃包远程上报线程启动失败：{}", e.getClass().getSimpleName());
            }
        }
        return reportId;
    }

    private void pruneOldReports() {
        try (Stream<Path> stream = Files.list(reportDir)) {
            List<Path> files = new ArrayList<>(stream
                    .filter(p -> p.getFileName().toString().startsWith("java-")
                            && p.getFileName().toString().endsWith(".json"))
                    .sorted(Comparator.comparingLong(CrashReportService::lastModified))
                    .toList());
            int overflow = files.size() - maxFiles;
            for (int i = 0; i < overflow; i++) {
                try {
                    Files.deleteIfExists(files.get(i));
                } catch (Exception ignored) {
                    // 单文件清理失败忽略
                }
            }
        } catch (Exception ignored) {
            // 清理失败不影响报告
        }
    }

    private static long lastModified(Path path) {
        try {
            return Files.getLastModifiedTime(path).toMillis();
        } catch (Exception e) {
            return 0L;
        }
    }

    /** 同步上报远端（供测试直接调用；正常路径由后台线程调用）。 */
    boolean postRemote(Map<String, Object> report) {
        if (remoteUrl.isEmpty()) {
            return false;
        }
        try {
            HttpClient client = HttpClient.newBuilder()
                    .connectTimeout(Duration.ofSeconds(timeoutSeconds))
                    .build();
            HttpRequest.Builder builder = HttpRequest.newBuilder()
                    .uri(URI.create(remoteUrl))
                    .timeout(Duration.ofSeconds(timeoutSeconds))
                    .header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString(
                            objectMapper.writeValueAsString(report), StandardCharsets.UTF_8));
            if (!remoteToken.isEmpty()) {
                builder.header("Authorization", "Bearer " + remoteToken);
            }
            HttpResponse<Void> response = client.send(builder.build(), HttpResponse.BodyHandlers.discarding());
            return response.statusCode() >= 200 && response.statusCode() < 300;
        } catch (Exception e) {
            log.debug("崩溃包远程上报失败：{}", e.getClass().getSimpleName());
            return false;
        }
    }

    private static Map<String, String> sanitizeContext(Map<String, Object> context) {
        Map<String, String> safe = new LinkedHashMap<>();
        if (context == null) {
            return safe;
        }
        for (Map.Entry<String, Object> entry : context.entrySet()) {
            String key = String.valueOf(entry.getKey());
            if (!SAFE_CONTEXT_KEYS.contains(key) || entry.getValue() == null) {
                continue;
            }
            safe.put(key, sanitize(entry.getValue(), 300));
        }
        return safe;
    }

    static String sanitize(Object raw, int maxLength) {
        String text;
        try {
            text = raw == null ? "" : String.valueOf(raw);
        } catch (Exception e) {
            text = "<unprintable>";
        }
        try {
            text = JWT_PATTERN.matcher(text).replaceAll("<redacted-jwt>");
            text = BEARER_PATTERN.matcher(text).replaceAll("Bearer <redacted>");
            text = SECRET_KV_PATTERN.matcher(text)
                    .replaceAll(m -> m.group(1) + m.group(2) + "<redacted>");
            text = SK_KEY_PATTERN.matcher(text).replaceAll("<redacted-key>");
            text = PATH_TOKEN_PATTERN.matcher(text).replaceAll("$1<redacted-token>");
        } catch (Exception e) {
            text = "<sanitize-failed>";
        }
        if (text.length() > maxLength) {
            text = text.substring(0, maxLength) + "…<truncated>";
        }
        return text;
    }

    private static String normalizeTag(String value) {
        String raw = value == null ? "" : value.trim().toLowerCase();
        raw = raw.replaceAll("[^a-z0-9_-]", "_");
        if (raw.isEmpty()) {
            raw = "other";
        }
        return raw.length() > 32 ? raw.substring(0, 32) : raw;
    }
}
