package com.verbot.common.crash;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import tools.jackson.databind.json.JsonMapper;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 崩溃上报服务测试：本地脱敏 JSON 崩溃包、数量上限、上下文白名单、无远端配置不上报。
 */
class CrashReportServiceTest {

    private static CrashReportService service(Path dir, int maxFiles) {
        return new CrashReportService(JsonMapper.builder().build(), dir.toString(), "", "", maxFiles, 3, null);
    }

    @Test
    @DisplayName("写入脱敏 JSON 崩溃包：不记录 token/密码与非白名单上下文")
    void writesSanitizedLocalReport(@TempDir Path dir) throws Exception {
        CrashReportService svc = service(dir, 10);
        String id = svc.record(
                "java-http",
                "unhandled_exception",
                "boom token=secret-123 password=hunter2",
                "stack Authorization: Bearer abc.def.ghi sk-1234567890abcdef",
                Map.of("method", "POST", "path", "/api/v1/echo", "body", "not-allowed", "authorization", "Bearer x"));

        List<Path> files;
        try (Stream<Path> stream = Files.list(dir)) {
            files = stream.toList();
        }
        assertEquals(1, files.size());
        String json = Files.readString(files.get(0), StandardCharsets.UTF_8);
        assertTrue(json.contains(id));
        assertFalse(json.contains("secret-123"));
        assertFalse(json.contains("hunter2"));
        assertFalse(json.contains("abc.def.ghi"));
        assertFalse(json.contains("sk-1234567890abcdef"));
        assertFalse(json.contains("not-allowed"));
        assertTrue(json.contains("/api/v1/echo"));
    }

    @Test
    @DisplayName("公开渲染路径中的 capability token 与 ticket 查询参数被脱敏")
    void redactsPathTokensAndTicketParam(@TempDir Path dir) throws Exception {
        CrashReportService svc = service(dir, 10);
        svc.record(
                "java-http",
                "unhandled_exception",
                "preview failed",
                "at /api/v1/public-workspace/MToxMjM6MTc5.abcDEF123 and /api/v1/public-sites/deadbeef0123456789abcdef01234567",
                Map.of(
                        "path", "/api/v1/public-workspace/MToxMjM6MTc5.abcDEF123/index.html",
                        "info", "ws://localhost:8000/ws/agent_status?ticket=tkt-123456"));

        String json;
        try (Stream<Path> stream = Files.list(dir)) {
            json = Files.readString(stream.findFirst().orElseThrow(), StandardCharsets.UTF_8);
        }
        assertFalse(json.contains("MToxMjM6MTc5.abcDEF123"));
        assertFalse(json.contains("deadbeef0123456789abcdef01234567"));
        assertFalse(json.contains("tkt-123456"));
        assertTrue(json.contains("/api/v1/public-workspace/<redacted-token>/index.html"));
        assertTrue(json.contains("/api/v1/public-sites/<redacted-token>"));
    }

    @Test
    @DisplayName("超过 max-files 时清理最旧崩溃包")
    void prunesOldReports(@TempDir Path dir) throws Exception {
        CrashReportService svc = service(dir, 2);
        for (int i = 0; i < 4; i++) {
            svc.record("java-http", "unhandled_exception", "boom " + i, "", null);
        }
        try (Stream<Path> stream = Files.list(dir)) {
            assertEquals(2, stream.count());
        }
    }

    @Test
    @DisplayName("Throwable 重载提取堆栈；未配置远端时 postRemote=false")
    void recordsThrowableAndSkipsRemote(@TempDir Path dir) {
        CrashReportService svc = service(dir, 10);
        String id = svc.record("java-thread", "uncaught_exception",
                new IllegalStateException("thread boom"), Map.of("thread", "worker-1"));
        assertTrue(id.length() == 16);
        assertFalse(svc.postRemote(Map.of("report_id", id)));
    }
}
