package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.request.TeamReassignRequest;
import com.verbot.task.dto.response.TeamReassignData;
import com.verbot.task.service.TeamPlanRejectedException;
import com.verbot.task.service.TeamReassignService;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.http.ResponseEntity;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * WB-17 · 团队改派控制器单测（不启动 Spring 容器）。
 *
 * <p>覆盖：端点解析/透传、非法 parent_task_id → 40001、拒绝映射 409 + reason_code 前缀。</p>
 */
class TeamReassignControllerTest {

    private static TeamReassignRequest request() {
        TeamReassignRequest request = new TeamReassignRequest();
        request.setReplacedTaskId(11L);
        request.setReplacedRunId("run-original");
        return request;
    }

    @Test
    @DisplayName("POST team-reassign：控制器解析父任务 ID 并透传 service")
    void reassign_delegates() {
        TeamReassignService service = mock(TeamReassignService.class);
        TeamReassignData data = new TeamReassignData(10L, 7001L, "run-new", 11L,
                "run-original", 5L, 800, false, "workspace_write",
                List.of("file_read"), false);
        when(service.reassign(eq(10L), any())).thenReturn(data);
        TeamReassignController controller = new TeamReassignController(service);

        ApiResponse<TeamReassignData> response = controller.reassign("10", request());

        assertEquals(200, response.getCode());
        assertEquals(7001L, response.getData().getNewTaskId());
        verify(service).reassign(eq(10L), any());
    }

    @Test
    @DisplayName("parent_task_id 非法 → 40001；不调用 service")
    void invalidParentId() {
        TeamReassignService service = mock(TeamReassignService.class);
        TeamReassignController controller = new TeamReassignController(service);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> controller.reassign("abc", request()));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(service, org.mockito.Mockito.never()).reassign(anyLong(), any());
    }

    @Test
    @DisplayName("拒绝映射：409 + reason_code 前缀")
    void rejectedMapping() {
        TeamReassignService service = mock(TeamReassignService.class);
        TeamReassignController controller = new TeamReassignController(service);

        TeamPlanRejectedException ex = new TeamPlanRejectedException(
                "budget_exhausted", "超过父任务剩余预算", 409);
        ResponseEntity<ApiResponse<Void>> mapped = controller.handleRejected(ex);

        assertEquals(409, mapped.getStatusCode().value());
        assertEquals("budget_exhausted：超过父任务剩余预算", mapped.getBody().getMessage());
    }
}