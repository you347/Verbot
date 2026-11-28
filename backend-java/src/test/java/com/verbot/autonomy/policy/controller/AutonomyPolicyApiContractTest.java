package com.verbot.autonomy.policy.controller;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.verbot.autonomy.policy.dto.AutonomyPolicyPutRequest;
import com.verbot.autonomy.policy.dto.AutonomyPolicyView;
import com.verbot.autonomy.policy.service.AutonomyPolicyException;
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
 * 策略 API 契约形状测试（K-J2）：snake_case、默认策略视图、请求体、错误映射。
 *
 * <p>不启动 Spring 容器：只验证全局 Jackson 口径（SNAKE_CASE + non_null）与异常处理器的
 * HTTP/body 形状，避免依赖 Sa-Token 上下文。</p>
 */
class AutonomyPolicyApiContractTest {

    private static final JsonMapper MAPPER = JsonMapper.builder()
            .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
            .changeDefaultPropertyInclusion(incl -> JsonInclude.Value.ALL_NON_NULL)
            .build();

    @Test
    @DisplayName("AutonomyPolicy：snake_case、无 user_id；默认策略 id/created_at/updated_at 省略")
    void policyViewShape() {
        AutonomyPolicyView view = new AutonomyPolicyView(null, "user", null, "L2", null, null,
                Map.of("start", "22:00", "end", "08:00"), true, 0, null, null);

        JsonNode json = MAPPER.readTree(MAPPER.writeValueAsString(view));

        assertEquals(List.of("scope_type", "autonomy_level", "dnd_json", "enabled", "version"),
                List.copyOf(json.propertyNames()));
        assertFalse(json.has("user_id"));
        assertFalse(json.has("id"), "未配置时 id=null 不输出（全局 non_null）");
        assertEquals("user", json.get("scope_type").asText());
        assertEquals("L2", json.get("autonomy_level").asText());
        assertEquals("22:00", json.get("dnd_json").get("start").asText());
        assertTrue(json.get("enabled").asBoolean());
        assertEquals(0, json.get("version").asInt());
    }

    @Test
    @DisplayName("AutonomyPolicy：已配置时输出 id/scope_id/三个 JSON 对象/时间戳")
    void configuredPolicyViewShape() {
        AutonomyPolicyView view = new AutonomyPolicyView(5L, "user", null, "L3",
                Map.of("allow", List.of("file_read")), Map.of("tokens", 1000),
                Map.of("start", "21:00", "end", "07:00"), false, 3,
                LocalDateTime.of(2026, 11, 29, 9, 0),
                LocalDateTime.of(2026, 11, 29, 10, 0));

        JsonNode json = MAPPER.readTree(MAPPER.writeValueAsString(view));
        assertEquals(5L, json.get("id").asLong());
        assertEquals("L3", json.get("autonomy_level").asText());
        assertEquals("file_read", json.get("allowed_tools_json").get("allow").get(0).asText());
        assertEquals(1000, json.get("budget_json").get("tokens").asInt());
        assertEquals(3, json.get("version").asInt());
        assertFalse(json.get("enabled").asBoolean());
        assertTrue(json.has("created_at"));
        assertNull(json.get("scope_id"));
    }

    @Test
    @DisplayName("AutonomyPolicyPutRequest：snake_case、version 可缺省")
    void putRequestShape() {
        AutonomyPolicyPutRequest request = MAPPER.readValue("""
                {"autonomy_level":"l1","allowed_tools_json":{"allow":["file_read"]},
                 "budget_json":{"tokens":100},"dnd_json":{"start":"22:30"},
                 "enabled":false,"version":2}
                """, AutonomyPolicyPutRequest.class);
        assertEquals("l1", request.getAutonomyLevel());
        assertEquals(List.of("file_read"), request.getAllowedToolsJson().get("allow"));
        assertEquals(100, request.getBudgetJson().get("tokens"));
        assertEquals("22:30", request.getDndJson().get("start"));
        assertFalse(request.getEnabled());
        assertEquals(2, request.getVersion());

        AutonomyPolicyPutRequest empty = MAPPER.readValue("{}", AutonomyPolicyPutRequest.class);
        assertNull(empty.getAutonomyLevel());
        assertNull(empty.getEnabled());
        assertNull(empty.getVersion());
    }

    @Test
    @DisplayName("异常映射：400/409 的 HTTP 状态、body code 与 reason_code")
    void exceptionMapping() {
        AutonomyPolicyExceptionHandler handler = new AutonomyPolicyExceptionHandler();

        ResponseEntity<ApiResponse<Map<String, String>>> bad =
                handler.handle(AutonomyPolicyException.badRequest("dnd_json.start 必须为 HH:mm"));
        assertEquals(HttpStatus.BAD_REQUEST, bad.getStatusCode());
        assertEquals(40001, bad.getBody().getCode());
        assertNull(bad.getBody().getData());

        ResponseEntity<ApiResponse<Map<String, String>>> conflict =
                handler.handle(AutonomyPolicyException.versionConflict());
        assertEquals(HttpStatus.CONFLICT, conflict.getStatusCode());
        assertEquals(40001, conflict.getBody().getCode());
        assertEquals(Map.of("reason_code", "AUTONOMY_VERSION_CONFLICT"),
                conflict.getBody().getData());
    }
}