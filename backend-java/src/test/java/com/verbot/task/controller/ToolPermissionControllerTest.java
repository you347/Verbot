package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.task.dto.request.InternalToolPermissionRegisterRequest;
import com.verbot.task.dto.request.TaskPermissionRequest;
import com.verbot.task.dto.response.ToolPermissionPendingData;
import com.verbot.task.service.TaskService;
import com.verbot.task.service.ToolPermissionConflictException;
import com.verbot.task.service.ToolPermissionGoneException;
import com.verbot.task.service.ToolPermissionService;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.json.JsonMapper;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * V2-A1 审批端点控制器单测（不启动 Spring 容器）。
 *
 * <p>验证：pending 查询与既有 permission 回执路径注册正确、controller 透传 service；
 * 409/410 错误映射固定；internal 注册端点路径与透传。</p>
 */
class ToolPermissionControllerTest {

    @Test
    @DisplayName("端点：GET /{task_id}/permissions 与 POST /{task_id}/permission 并存")
    void permissionEndpointsRegistered() throws NoSuchMethodException {
        GetMapping pending = TaskController.class
                .getMethod("pendingPermissions", long.class, String.class)
                .getAnnotation(GetMapping.class);
        assertArrayEquals(new String[]{"/{task_id}/permissions"}, pending.value());

        PostMapping submit = TaskController.class
                .getMethod("submitPermission", long.class, TaskPermissionRequest.class)
                .getAnnotation(PostMapping.class);
        assertArrayEquals(new String[]{"/{task_id}/permission"}, submit.value());

        PostMapping register = InternalToolPermissionController.class
                .getMethod("register", InternalToolPermissionRegisterRequest.class)
                .getAnnotation(PostMapping.class);
        assertArrayEquals(new String[]{}, register.value());
    }

    @Test
    @DisplayName("契约：reason_code 以 snake_case 输出（R-03P additive，与 java-api.yaml 同步）")
    void pending_jsonReasonCodeSnakeCase() {
        JsonMapper mapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();
        ToolPermissionPendingData data = new ToolPermissionPendingData(
                "req-1", 7L, 7L, "run-1", "shell_exec", "exec",
                Map.of(), "a".repeat(64), "pv-1", "denied",
                "deny", "用户拒绝", "user", null, "C:/ws", 2, "call-1",
                "2026-11-26T10:00:00+08:00", "2026-11-26T10:00:05+08:00");

        JsonNode json = mapper.readTree(mapper.writeValueAsString(data));

        assertEquals("user", json.get("reason_code").asText());
    }

    @Test
    @DisplayName("pending：透传 service 并返回 owner-only 列表")
    void pending_delegates() {
        TaskService taskService = mock(TaskService.class);
        ToolPermissionPendingData item = new ToolPermissionPendingData(
                "req-1", 7L, 7L, "run-1", "shell_exec", "exec",
                Map.of("command", "echo hi"), "a".repeat(64), "pv-1", "requested",
                null, "需要确认", "policy", null, "C:/ws", 2, "call-1",
                "2026-11-26T10:00:00+08:00", null);
        when(taskService.listPendingPermissions(7L, "pending")).thenReturn(List.of(item));

        TaskController controller = new TaskController(taskService);
        ApiResponse<List<ToolPermissionPendingData>> response =
                controller.pendingPermissions(7L, "pending");

        assertEquals(200, response.getCode());
        assertEquals("req-1", response.getData().get(0).requestId());
        assertEquals("policy", response.getData().get(0).reasonCode());
        verify(taskService).listPendingPermissions(7L, "pending");
    }

    @Test
    @DisplayName("回执：409 冲突 → HTTP 409 + body 40001；410 过期 → HTTP 410 + body 40401（前端 expired 分支）")
    void errorMappings() {
        TaskController controller = new TaskController(mock(TaskService.class));

        ResponseEntity<ApiResponse<Void>> conflict = controller.handleToolPermissionConflict(
                new ToolPermissionConflictException("已用不同决定处理"));
        assertEquals(HttpStatus.CONFLICT, conflict.getStatusCode());
        assertEquals(40001, conflict.getBody().getCode());

        ResponseEntity<ApiResponse<Void>> gone = controller.handleToolPermissionGone(
                new ToolPermissionGoneException("审批已过期"));
        assertEquals(HttpStatus.GONE, gone.getStatusCode());
        assertEquals(40401, gone.getBody().getCode());
    }

    @Test
    @DisplayName("internal 注册：透传 service（X-Internal-Key 由既有拦截器负责）")
    void internalRegister_delegates() {
        ToolPermissionService service = mock(ToolPermissionService.class);
        InternalToolPermissionRegisterRequest request = new InternalToolPermissionRegisterRequest();
        ToolPermissionPendingData expected = new ToolPermissionPendingData(
                "req-1", 11L, 11L, "run-1", "shell_exec", "exec",
                Map.of(), "a".repeat(64), "pv-1", "requested",
                null, null, null, null, "C:/ws", null, null,
                "2026-11-26T10:00:00+08:00", null);
        when(service.register(any())).thenReturn(expected);

        ApiResponse<ToolPermissionPendingData> response =
                new InternalToolPermissionController(service).register(request);

        assertEquals(200, response.getCode());
        assertEquals("req-1", response.getData().requestId());
        verify(service).register(eq(request));
    }
}