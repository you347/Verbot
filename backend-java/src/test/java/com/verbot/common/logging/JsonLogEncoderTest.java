package com.verbot.common.logging;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.classic.spi.LoggingEvent;
import ch.qos.logback.classic.spi.ThrowableProxy;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * {@link JsonLogEncoder} 单元测试（W6：JSON 日志正文脱敏）。
 *
 * <p>约束：</p>
 * <ul>
 *   <li>固定 9 字段结构不因脱敏改变；</li>
 *   <li>{@code message} / {@code exception} 中的敏感值替换为 {@code <redacted>}；</li>
 *   <li>测试密钥全部为本地随机/示例值，不读取环境变量，也不打印任何原始敏感值。</li>
 * </ul>
 */
class JsonLogEncoderTest {

    private static final Set<String> FIELDS = Set.of(
            "time", "level", "logger", "message",
            "run_id", "task_id", "tool", "event", "exception");

    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    private static final JsonLogEncoder ENCODER = new JsonLogEncoder();

    private static ILoggingEvent event(String message) {
        LoggingEvent event = new LoggingEvent();
        event.setLoggerName("com.verbot.test.RedactionProbe");
        event.setLevel(Level.INFO);
        event.setTimeStamp(1_700_000_000_000L);
        event.setMessage(message);
        event.setMDCPropertyMap(Map.of(
                "run_id", "run-1", "task_id", "task-1", "tool", "shell", "event", "tool.start"));
        return event;
    }

    private static JsonNode encode(ILoggingEvent event) {
        byte[] bytes = ENCODER.encode(event);
        return MAPPER.readTree(new String(bytes, StandardCharsets.UTF_8).trim());
    }

    @Test
    @DisplayName("固定 9 字段，普通正文原样保留")
    void keepsNineFieldsAndBenignMessage() {
        JsonNode node = encode(event("agent run finished in 123 ms"));

        assertEquals(9, node.size(), "字段数量必须固定为 9");
        List<String> names = node.propertyNames().stream().toList();
        assertTrue(names.containsAll(FIELDS), "必须包含固定 9 字段");
        assertEquals("agent run finished in 123 ms", node.get("message").asString());
        assertEquals("run-1", node.get("run_id").asString());
        assertEquals("task-1", node.get("task_id").asString());
        assertEquals("shell", node.get("tool").asString());
        assertEquals("tool.start", node.get("event").asString());
        assertEquals("INFO", node.get("level").asString());
        assertEquals("", node.get("exception").asString());
        assertFalse(node.get("message").asString().contains("<redacted>"));
    }

    @Test
    @DisplayName("key=value / Authorization 敏感值脱敏且保留键名")
    void redactsKeyValueAndAuthorization() {
        String raw = "login token=abc123 ticket=T-99 password=\"p@ss w0rd\" api_key=key123 "
                + "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl "
                + "refresh_token=rt-456&x=1";
        JsonNode node = encode(event(raw));
        String message = node.get("message").asString();

        assertEquals(9, node.size());
        assertFalse(message.contains("abc123"));
        assertFalse(message.contains("T-99"));
        assertFalse(message.contains("p@ss w0rd"));
        assertFalse(message.contains("key123"));
        assertFalse(message.contains("eyJhbGciOiJIUzI1NiJ9"));
        assertFalse(message.contains("rt-456"));
        assertTrue(message.contains("token=<redacted>"));
        assertTrue(message.contains("ticket=<redacted>"));
        assertTrue(message.contains("password=<redacted>"));
        assertTrue(message.contains("api_key=<redacted>"));
        assertTrue(message.contains("Authorization: Bearer <redacted>"));
        assertTrue(message.contains("refresh_token=<redacted>&x=1"));
    }

    @Test
    @DisplayName("dmak_/sk-/JWT/长 hex/长密钥样式脱敏")
    void redactsStandaloneKeyShapes() {
        String raw = "k1=dmak_ABCDEF123456 k2=sk-proj-abcdefgh12345678 "
                + "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJlMTIz "
                + "digest=0123456789abcdef0123456789abcdef "
                + "opaque AbCdEf0123456789AbCdEf0123456789AbCdEf01 end";
        JsonNode node = encode(event(raw));
        String message = node.get("message").asString();

        assertFalse(message.contains("dmak_ABCDEF123456"));
        assertFalse(message.contains("sk-proj-abcdefgh12345678"));
        assertFalse(message.contains("eyJhbGciOiJIUzI1NiJ9"));
        assertFalse(message.contains("0123456789abcdef0123456789abcdef"));
        assertFalse(message.contains("AbCdEf0123456789AbCdEf0123456789AbCdEf01"));
        assertTrue(message.contains("k1=<redacted>"));
        assertTrue(message.contains("k2=<redacted>"));
        assertTrue(message.contains("jwt <redacted>"));
        assertTrue(message.contains("digest=<redacted>"));
        assertTrue(message.contains("opaque <redacted> end"));
    }

    @Test
    @DisplayName("exception 堆栈正文同样脱敏")
    void redactsExceptionText() {
        RuntimeException cause = new RuntimeException("api_key=key-xyz token=abc123");
        LoggingEvent event = (LoggingEvent) event("job failed");
        event.setThrowableProxy(new ThrowableProxy(new IllegalStateException(
                "login password=hunter2 ticket=T-99", cause)));

        JsonNode node = encode(event);
        String exception = node.get("exception").asString();

        assertEquals(9, node.size());
        assertTrue(exception.contains("IllegalStateException"));
        assertFalse(exception.contains("hunter2"));
        assertFalse(exception.contains("T-99"));
        assertFalse(exception.contains("key-xyz"));
        assertFalse(exception.contains("abc123"));
        assertTrue(exception.contains("password=<redacted>"));
        assertTrue(exception.contains("ticket=<redacted>"));
        assertTrue(exception.contains("api_key=<redacted>"));
        assertTrue(exception.contains("token=<redacted>"));
    }

    @Test
    @DisplayName("null 事件不产出字段结构之外的输出")
    void nullEventReturnsEmpty() {
        assertEquals(0, ENCODER.encode(null).length);
    }
}