package com.verbot.autonomy.outbox.controller;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.verbot.autonomy.outbox.dto.AutonomyOutboxItem;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxItem;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxListData;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMarkFailedRequest;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMarkSentRequest;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMessageData;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMessageRequest;
import com.verbot.autonomy.outbox.service.AutonomyOutboxException;
import com.verbot.autonomy.outbox.service.AutonomyOutboxStatus;
import com.verbot.common.api.ApiResponse;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.json.JsonMapper;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 投递箱 API 契约形状测试（K-J2 · AA-10）：snake_case、公共/内部视图字段边界、
 * 请求体、错误映射、枚举。
 *
 * <p>不启动 Spring 容器：只验证全局 Jackson 口径（SNAKE_CASE + non_null）与异常处理器的
 * HTTP/body 形状，避免依赖 Sa-Token 上下文。</p>
 */
class AutonomyOutboxApiContractTest {

    private static final JsonMapper MAPPER = JsonMapper.builder()
            .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
            .changeDefaultPropertyInclusion(incl -> JsonInclude.Value.ALL_NON_NULL)
            .build();

    @Test
    @DisplayName("AutonomyOutboxItem：snake_case；不暴露 user_id/dedupe_key；保留 body/attempts/last_error")
    void publicItemShape() {
        AutonomyOutboxItem item = new AutonomyOutboxItem(9L, "daymind", "high", "早报", "正文",
                "failed", LocalDateTime.of(2026, 11, 29, 9, 5), 3L,
                LocalDateTime.of(2026, 11, 30, 9, 0), 2, "超时",
                LocalDateTime.of(2026, 11, 29, 9, 1),
                LocalDateTime.of(2026, 11, 29, 9, 0),
                LocalDateTime.of(2026, 11, 29, 9, 1));

        JsonNode json = MAPPER.readTree(MAPPER.writeValueAsString(item));

        assertEquals(List.of("id", "channel", "priority", "title", "body", "status",
                        "next_attempt_at", "related_task_id", "expires_at", "attempts",
                        "last_error", "sent_at", "created_at", "updated_at"),
                List.copyOf(json.propertyNames()));
        assertFalse(json.has("user_id"));
        assertFalse(json.has("dedupe_key"));
        assertEquals("daymind", json.get("channel").asText());
        assertEquals("正文", json.get("body").asText());
        assertEquals(2, json.get("attempts").asInt());
        assertEquals("超时", json.get("last_error").asText());
    }

    @Test
    @DisplayName("InternalAutonomyOutboxItem：内部视图含 user_id/dedupe_key；InternalListData 只有 messages")
    void internalItemAndListShape() {
        InternalAutonomyOutboxItem item = new InternalAutonomyOutboxItem(9L, 1L, "ws", "normal",
                "标题", "正文", "a".repeat(64), "pending",
                LocalDateTime.of(2026, 11, 29, 9, 5), null, 3L, 1, null, null,
                LocalDateTime.of(2026, 11, 29, 9, 0),
                LocalDateTime.of(2026, 11, 29, 9, 1));

        JsonNode json = MAPPER.readTree(MAPPER.writeValueAsString(item));
        assertEquals(1L, json.get("user_id").asLong());
        assertEquals(64, json.get("dedupe_key").asText().length());
        assertFalse(json.has("userId"));

        JsonNode list = MAPPER.readTree(MAPPER.writeValueAsString(
                new InternalAutonomyOutboxListData(List.of(item))));
        assertEquals(List.of("messages"), List.copyOf(list.propertyNames()));
        assertEquals(1, list.get("messages").size());
    }

    @Test
    @DisplayName("请求体：内部入队 snake_case、mark-sent sent_at、mark-failed retryable/retry_after_seconds")
    void requestShapes() {
        InternalAutonomyOutboxMessageRequest message = MAPPER.readValue("""
                {"user_id":1,"channel":"daymind","priority":"high","title":"早报","body":"正文",
                 "dedupe_key":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                 "next_attempt_at":"2026-11-30T08:00:00","expires_at":"2026-12-01T08:00:00",
                 "related_task_id":7}
                """, InternalAutonomyOutboxMessageRequest.class);
        assertEquals(1L, message.getUserId());
        assertEquals("daymind", message.getChannel());
        assertEquals("high", message.getPriority());
        assertEquals("正文", message.getBody());
        assertEquals(64, message.getDedupeKey().length());
        assertEquals(LocalDateTime.of(2026, 11, 30, 8, 0), message.getNextAttemptAt());
        assertEquals(LocalDateTime.of(2026, 12, 1, 8, 0), message.getExpiresAt());
        assertEquals(7L, message.getRelatedTaskId());

        InternalAutonomyOutboxMarkSentRequest sent = MAPPER.readValue(
                "{\"sent_at\":\"2026-11-30T10:00:00\"}",
                InternalAutonomyOutboxMarkSentRequest.class);
        assertEquals(LocalDateTime.of(2026, 11, 30, 10, 0), sent.getSentAt());
        assertNull(MAPPER.readValue("{}", InternalAutonomyOutboxMarkSentRequest.class)
                .getSentAt(), "sent_at 可选，缺省由服务层取当前时间");

        InternalAutonomyOutboxMarkFailedRequest failed = MAPPER.readValue(
                "{\"error_message\":\"连接超时\",\"retryable\":false,\"retry_after_seconds\":120}",
                InternalAutonomyOutboxMarkFailedRequest.class);
        assertEquals("连接超时", failed.getErrorMessage());
        assertEquals(Boolean.FALSE, failed.getRetryable());
        assertEquals(120, failed.getRetryAfterSeconds());
        assertNull(MAPPER.readValue("{\"error_message\":\"e\"}",
                InternalAutonomyOutboxMarkFailedRequest.class).getRetryable(),
                "retryable 缺省=true 由服务层处理");

        InternalAutonomyOutboxMessageData data = new InternalAutonomyOutboxMessageData(true,
                new InternalAutonomyOutboxItem(1L, 1L, "ws", "normal", "t", null,
                        "a".repeat(64), "pending", LocalDateTime.now(), null, null, 0, null,
                        null, LocalDateTime.now(), LocalDateTime.now()));
        JsonNode json = MAPPER.readTree(MAPPER.writeValueAsString(data));
        assertTrue(json.get("deduplicated").asBoolean());
        assertEquals(1L, json.get("message").get("id").asLong());
    }

    @Test
    @DisplayName("异常映射：404/400/409/503 的 HTTP 状态、body code 与 reason_code")
    void exceptionMapping() {
        AutonomyOutboxExceptionHandler handler = new AutonomyOutboxExceptionHandler();

        ResponseEntity<ApiResponse<Map<String, String>>> notFound =
                handler.handle(AutonomyOutboxException.notFound());
        assertEquals(HttpStatus.NOT_FOUND, notFound.getStatusCode());
        assertEquals(40401, notFound.getBody().getCode());
        assertNull(notFound.getBody().getData());

        ResponseEntity<ApiResponse<Map<String, String>>> bad =
                handler.handle(AutonomyOutboxException.badRequest("dedupe_key 非法"));
        assertEquals(HttpStatus.BAD_REQUEST, bad.getStatusCode());
        assertEquals(40001, bad.getBody().getCode());

        ResponseEntity<ApiResponse<Map<String, String>>> conflict = handler.handle(
                AutonomyOutboxException.conflict("AUTONOMY_OUTBOX_STATE_CONFLICT", "状态冲突"));
        assertEquals(HttpStatus.CONFLICT, conflict.getStatusCode());
        assertEquals(40001, conflict.getBody().getCode());
        assertEquals(Map.of("reason_code", "AUTONOMY_OUTBOX_STATE_CONFLICT"),
                conflict.getBody().getData());

        ResponseEntity<ApiResponse<Map<String, String>>> disabled =
                handler.handle(AutonomyOutboxException.disabled());
        assertEquals(HttpStatus.SERVICE_UNAVAILABLE, disabled.getStatusCode());
        assertEquals(50001, disabled.getBody().getCode());
        assertEquals(Map.of("reason_code", "AUTONOMY_DISABLED"),
                disabled.getBody().getData());
    }

    @Test
    @DisplayName("枚举：状态解析大小写不敏感；sent/dead 为终态")
    void statusEnum() {
        assertEquals(AutonomyOutboxStatus.PENDING, AutonomyOutboxStatus.parse("Pending"));
        assertEquals(AutonomyOutboxStatus.FAILED, AutonomyOutboxStatus.parse("FAILED"));
        assertNull(AutonomyOutboxStatus.parse("bogus"));
        assertTrue(AutonomyOutboxStatus.SENT.isTerminal());
        assertTrue(AutonomyOutboxStatus.DEAD.isTerminal());
        assertFalse(AutonomyOutboxStatus.PENDING.isTerminal());
        assertFalse(AutonomyOutboxStatus.FAILED.isTerminal());
    }
}