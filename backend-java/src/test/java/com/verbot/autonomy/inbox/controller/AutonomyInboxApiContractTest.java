package com.verbot.autonomy.inbox.controller;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.verbot.autonomy.inbox.dto.AutonomyInboxDecisionRequest;
import com.verbot.autonomy.inbox.dto.AutonomyInboxItem;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxClaimRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventData;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxItem;
import com.verbot.autonomy.inbox.service.AutonomyDecision;
import com.verbot.autonomy.inbox.service.AutonomyInboxException;
import com.verbot.autonomy.inbox.service.AutonomyInboxService;
import com.verbot.autonomy.inbox.service.AutonomyInboxStatus;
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
 * 收件箱 API 契约形状测试（K-J2）：snake_case、公共/内部视图字段边界、错误映射、去重键。
 *
 * <p>不启动 Spring 容器：只验证全局 Jackson 口径（SNAKE_CASE + non_null）与异常处理器的
 * HTTP/body 形状，避免依赖 Sa-Token 上下文。</p>
 */
class AutonomyInboxApiContractTest {

    private static final JsonMapper MAPPER = JsonMapper.builder()
            .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
            .changeDefaultPropertyInclusion(incl -> JsonInclude.Value.ALL_NON_NULL)
            .build();

    @Test
    @DisplayName("AutonomyInboxItem：snake_case，不暴露 user_id/claimed_by/lease_until/dedupe_key")
    void publicItemShape() {
        AutonomyInboxItem item = new AutonomyInboxItem(9L, 3L, "proposal", "scheduler", "p-1",
                Map.of("goal_id", 3, "risk", "low"), "pending", 2, "超时",
                LocalDateTime.of(2026, 11, 29, 9, 0),
                LocalDateTime.of(2026, 11, 29, 9, 1),
                null);

        JsonNode json = MAPPER.readTree(MAPPER.writeValueAsString(item));

        assertEquals(List.of("id", "goal_id", "event_type", "source", "source_id",
                        "payload_json", "status", "attempts", "last_error", "created_at",
                        "updated_at"),
                List.copyOf(json.propertyNames()));
        assertFalse(json.has("user_id"));
        assertFalse(json.has("claimed_by"));
        assertFalse(json.has("lease_until"));
        assertFalse(json.has("dedupe_key"));
        assertEquals("proposal", json.get("event_type").asText());
        assertEquals(2, json.get("attempts").asInt());
        assertEquals("超时", json.get("last_error").asText());
        assertEquals(3, json.get("payload_json").get("goal_id").asInt());
    }

    @Test
    @DisplayName("InternalAutonomyInboxItem：内部视图含 user_id/dedupe_key/claimed_by/lease_until")
    void internalItemShape() {
        InternalAutonomyInboxItem item = new InternalAutonomyInboxItem(9L, 1L, 3L, "proposal",
                "scheduler", "p-1", Map.of("goal_id", 3), "a".repeat(64), "processing",
                LocalDateTime.of(2026, 11, 29, 9, 0), "worker-a",
                LocalDateTime.of(2026, 11, 29, 9, 1), 1, null,
                LocalDateTime.of(2026, 11, 29, 8, 0),
                LocalDateTime.of(2026, 11, 29, 8, 30), null);

        JsonNode json = MAPPER.readTree(MAPPER.writeValueAsString(item));

        assertEquals(1L, json.get("user_id").asLong());
        assertEquals(64, json.get("dedupe_key").asText().length());
        assertEquals("worker-a", json.get("claimed_by").asText());
        assertTrue(json.has("lease_until"));
        assertFalse(json.has("leaseUntil"));
    }

    @Test
    @DisplayName("请求体：decision/reason、内部事件 snake_case、claim lease_seconds 缺省")
    void requestShapes() {
        AutonomyInboxDecisionRequest decision = MAPPER.readValue(
                "{\"decision\":\"defer\",\"reason\":\"稍后处理\"}",
                AutonomyInboxDecisionRequest.class);
        assertEquals("defer", decision.getDecision());
        assertEquals("稍后处理", decision.getReason());

        InternalAutonomyInboxEventRequest event = MAPPER.readValue("""
                {"user_id":1,"goal_id":7,"event_type":"proposal","source":"scheduler",
                 "source_id":"p-1","payload_json":{"plan_hash":"h"},"available_at":"2026-11-30T08:00:00"}
                """, InternalAutonomyInboxEventRequest.class);
        assertEquals(1L, event.getUserId());
        assertEquals(7L, event.getGoalId());
        assertEquals("proposal", event.getEventType());
        assertEquals("p-1", event.getSourceId());
        assertEquals("h", event.getPayloadJson().get("plan_hash"));
        assertEquals(LocalDateTime.of(2026, 11, 30, 8, 0), event.getAvailableAt());

        InternalAutonomyInboxClaimRequest claim = MAPPER.readValue(
                "{\"claimed_by\":\"worker-a\"}", InternalAutonomyInboxClaimRequest.class);
        assertEquals("worker-a", claim.getClaimedBy());
        assertNull(claim.getLeaseSeconds(), "缺省时由服务层取配置 lease-seconds");

        InternalAutonomyInboxEventData data = new InternalAutonomyInboxEventData(true,
                new InternalAutonomyInboxItem(1L, 1L, null, "proposal", "scheduler", "p-1", null,
                        "a".repeat(64), "pending", LocalDateTime.now(), null, null, 0, null,
                        LocalDateTime.now(), LocalDateTime.now(), null));
        JsonNode json = MAPPER.readTree(MAPPER.writeValueAsString(data));
        assertTrue(json.get("deduplicated").asBoolean());
        assertEquals(1L, json.get("event").get("id").asLong());
    }

    @Test
    @DisplayName("异常映射：404/400/409/503 的 HTTP 状态、body code 与 reason_code")
    void exceptionMapping() {
        AutonomyInboxExceptionHandler handler = new AutonomyInboxExceptionHandler();

        ResponseEntity<ApiResponse<Map<String, String>>> notFound =
                handler.handle(AutonomyInboxException.notFound());
        assertEquals(HttpStatus.NOT_FOUND, notFound.getStatusCode());
        assertEquals(40401, notFound.getBody().getCode());
        assertNull(notFound.getBody().getData());

        ResponseEntity<ApiResponse<Map<String, String>>> bad =
                handler.handle(AutonomyInboxException.badRequest("decision 非法"));
        assertEquals(HttpStatus.BAD_REQUEST, bad.getStatusCode());
        assertEquals(40001, bad.getBody().getCode());

        ResponseEntity<ApiResponse<Map<String, String>>> conflict = handler.handle(
                AutonomyInboxException.conflict("AUTONOMY_INBOX_LEASE_HELD", "租约占用"));
        assertEquals(HttpStatus.CONFLICT, conflict.getStatusCode());
        assertEquals(40001, conflict.getBody().getCode());
        assertEquals(Map.of("reason_code", "AUTONOMY_INBOX_LEASE_HELD"),
                conflict.getBody().getData());

        ResponseEntity<ApiResponse<Map<String, String>>> disabled =
                handler.handle(AutonomyInboxException.disabled());
        assertEquals(HttpStatus.SERVICE_UNAVAILABLE, disabled.getStatusCode());
        assertEquals(50001, disabled.getBody().getCode());
        assertEquals(Map.of("reason_code", "AUTONOMY_DISABLED"),
                disabled.getBody().getData());
    }

    @Test
    @DisplayName("去重键/枚举：sha256 64 位小写十六进制；输入任一不同即不同；状态/决策解析")
    void dedupeKeyAndEnums() {
        String key = AutonomyInboxService.dedupeKey("proposal", "scheduler", "p-1", 1L);
        assertEquals(64, key.length());
        assertTrue(key.matches("^[0-9a-f]{64}$"));
        assertEquals(key, AutonomyInboxService.dedupeKey("proposal", "scheduler", "p-1", 1L));
        assertFalse(key.equals(
                AutonomyInboxService.dedupeKey("proposal", "scheduler", "p-1", 2L)));
        assertFalse(key.equals(
                AutonomyInboxService.dedupeKey("proposal", "scheduler", "p-2", 1L)));

        assertEquals(AutonomyInboxStatus.PROCESSING, AutonomyInboxStatus.parse("processing"));
        assertNull(AutonomyInboxStatus.parse("bogus"));
        assertTrue(AutonomyInboxStatus.DONE.isTerminal());
        assertFalse(AutonomyInboxStatus.PENDING.isTerminal());
        assertEquals(AutonomyDecision.DEFER, AutonomyDecision.parse("Defer"));
        assertNull(AutonomyDecision.parse("maybe"));
    }
}