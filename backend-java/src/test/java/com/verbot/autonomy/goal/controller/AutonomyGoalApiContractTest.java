package com.verbot.autonomy.goal.controller;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.verbot.autonomy.goal.dto.AutonomyGoalCreateRequest;
import com.verbot.autonomy.goal.dto.AutonomyGoalPatchRequest;
import com.verbot.autonomy.goal.dto.AutonomyGoalView;
import com.verbot.autonomy.goal.service.AutonomyGoalException;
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
 * 目标 API 契约形状测试（K-J1）：snake_case、可选字段三态、错误映射。
 *
 * <p>不启动 Spring 容器：只验证全局 Jackson 口径（application.yml SNAKE_CASE + non_null）
 * 与异常处理器的 HTTP/body 形状，避免依赖 Sa-Token 上下文。</p>
 */
class AutonomyGoalApiContractTest {

    private static final JsonMapper MAPPER = JsonMapper.builder()
            .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
            .changeDefaultPropertyInclusion(incl -> JsonInclude.Value.ALL_NON_NULL)
            .build();

    @Test
    @DisplayName("AutonomyGoal 视图：snake_case、无 user_id、budget_json 为对象")
    void goalViewShape() {
        AutonomyGoalView view = new AutonomyGoalView(7L, 3L, "持续跟踪发布风险", "objective",
                "全部阻塞项关闭", "paused", 60, "L2", Map.of("tokens", 1000),
                LocalDateTime.of(2026, 11, 29, 10, 0),
                LocalDateTime.of(2026, 12, 31, 23, 59), 88L, 4,
                LocalDateTime.of(2026, 11, 28, 9, 0),
                LocalDateTime.of(2026, 11, 29, 9, 0));

        JsonNode json = MAPPER.readTree(MAPPER.writeValueAsString(view));

        assertEquals(List.of("id", "agent_id", "title", "objective", "success_criteria", "status",
                        "priority", "autonomy_level", "budget_json", "next_action_at",
                        "expires_at", "current_task_id", "version", "created_at", "updated_at"),
                List.copyOf(json.propertyNames()));
        assertFalse(json.has("user_id"), "公共视图不得输出 user_id");
        assertEquals(7L, json.get("id").asLong());
        assertEquals("paused", json.get("status").asText());
        assertEquals("L2", json.get("autonomy_level").asText());
        assertEquals(1000, json.get("budget_json").get("tokens").asInt());
        assertEquals(4, json.get("version").asInt());
    }

    @Test
    @DisplayName("CreateRequest：接受 snake_case；budget_json/next_action_at/expires_at 可空")
    void createRequestSnakeCase() {
        String body = """
                {"title":"每周竞品简报","objective":"汇总","success_criteria":"按时产出",
                 "agent_id":9,"priority":70,"autonomy_level":"L3",
                 "budget_json":{"tokens":2000,"minutes":30},
                 "next_action_at":"2026-11-30T08:00:00","expires_at":"2026-12-31T23:59:59"}
                """;
        AutonomyGoalCreateRequest request = MAPPER.readValue(body, AutonomyGoalCreateRequest.class);

        assertEquals("每周竞品简报", request.getTitle());
        assertEquals(9L, request.getAgentId());
        assertEquals(70, request.getPriority());
        assertEquals("L3", request.getAutonomyLevel());
        assertEquals(2000, request.getBudgetJson().get("tokens"));
        assertEquals(LocalDateTime.of(2026, 11, 30, 8, 0), request.getNextActionAt());
        assertEquals(LocalDateTime.of(2026, 12, 31, 23, 59, 59), request.getExpiresAt());
    }

    @Test
    @DisplayName("PatchRequest：显式 null 可清空、缺省不改（三态）")
    void patchRequestTriState() {
        AutonomyGoalPatchRequest clear = MAPPER.readValue(
                "{\"success_criteria\":null,\"budget_json\":null}", AutonomyGoalPatchRequest.class);
        assertTrue(clear.hasField("successCriteria"));
        assertNull(clear.getSuccessCriteria());
        assertTrue(clear.hasField("budgetJson"));
        assertNull(clear.getBudgetJson());
        assertFalse(clear.hasField("title"));
        assertFalse(clear.hasField("status"));

        AutonomyGoalPatchRequest empty = MAPPER.readValue("{}", AutonomyGoalPatchRequest.class);
        assertTrue(empty.providedFields().isEmpty());

        AutonomyGoalPatchRequest pause = MAPPER.readValue(
                "{\"status\":\"paused\",\"version\":3}", AutonomyGoalPatchRequest.class);
        assertTrue(pause.hasField("status"));
        assertEquals("paused", pause.getStatus());
        assertEquals(3, pause.getVersion());
    }

    @Test
    @DisplayName("异常映射：404/400/409 的 HTTP 状态、body code 与 reason_code")
    void exceptionMapping() {
        AutonomyExceptionHandler handler = new AutonomyExceptionHandler();

        ResponseEntity<ApiResponse<Map<String, String>>> notFound =
                handler.handle(AutonomyGoalException.notFound());
        assertEquals(HttpStatus.NOT_FOUND, notFound.getStatusCode());
        assertEquals(40401, notFound.getBody().getCode());
        assertNull(notFound.getBody().getData());

        ResponseEntity<ApiResponse<Map<String, String>>> bad =
                handler.handle(AutonomyGoalException.badRequest("status 非法"));
        assertEquals(HttpStatus.BAD_REQUEST, bad.getStatusCode());
        assertEquals(40001, bad.getBody().getCode());

        ResponseEntity<ApiResponse<Map<String, String>>> limit = handler.handle(
                AutonomyGoalException.conflict("AUTONOMY_GOAL_LIMIT_EXCEEDED", "超限"));
        assertEquals(HttpStatus.CONFLICT, limit.getStatusCode());
        assertEquals(40001, limit.getBody().getCode());
        assertEquals(Map.of("reason_code", "AUTONOMY_GOAL_LIMIT_EXCEEDED"),
                limit.getBody().getData());

        ResponseEntity<ApiResponse<Map<String, String>>> version = handler.handle(
                AutonomyGoalException.conflict("AUTONOMY_VERSION_CONFLICT", "版本冲突"));
        assertEquals("AUTONOMY_VERSION_CONFLICT",
                version.getBody().getData().get("reason_code"));

        ResponseEntity<ApiResponse<Map<String, String>>> state = handler.handle(
                AutonomyGoalException.conflict("AUTONOMY_GOAL_STATE_CONFLICT", "状态冲突"));
        assertEquals("AUTONOMY_GOAL_STATE_CONFLICT",
                state.getBody().getData().get("reason_code"));
    }
}