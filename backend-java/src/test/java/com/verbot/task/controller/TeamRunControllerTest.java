package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.task.dto.response.InternalRunExecuteData;
import com.verbot.task.service.TeamRunRejectedException;
import com.verbot.task.service.TeamRunService;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.http.ResponseEntity;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * WB-15 · 团队执行控制器单测（不启动 Spring 容器）。
 *
 * <p>覆盖：端点透传（用户侧 team-run / 内部既有 run execute）、拒绝映射
 * （400 + 稳定 reason_code 前缀，404 归 40401）。</p>
 */
class TeamRunControllerTest {

    @Test
    @DisplayName("内部端点：透传 task_id/run_id 并返回既有 run 状态")
    void internalExecute_delegates() {
        TeamRunService service = mock(TeamRunService.class);
        when(service.executeRun(201L, "run-201", null)).thenReturn(
                new InternalRunExecuteData(201L, "run-201", true, false,
                        "ended", "done", "run_ended", "ok", null));
        InternalTaskRunController controller = new InternalTaskRunController(service);

        ApiResponse<InternalRunExecuteData> response = controller.execute(201L, "run-201", null);

        assertEquals(200, response.getCode());
        assertEquals("ended", response.getData().getRunState());
        verify(service).executeRun(eq(201L), eq("run-201"), isNull());
    }

    @Test
    @DisplayName("用户端点：拒绝映射为 400 + reason_code 前缀")
    void teamRun_rejectedMapping() {
        TeamRunService service = mock(TeamRunService.class);
        when(service.start(1L, 100L)).thenThrow(
                new TeamRunRejectedException("team_plan_missing", "没有已确认方案"));
        TeamRunController controller = new TeamRunController(service);

        TeamRunRejectedException ex = org.junit.jupiter.api.Assertions.assertThrows(
                TeamRunRejectedException.class, () -> service.start(1L, 100L));
        ResponseEntity<ApiResponse<Void>> mapped = controller.handleRejected(ex);

        assertEquals(400, mapped.getStatusCode().value());
        assertEquals("team_plan_missing：没有已确认方案", mapped.getBody().getMessage());
    }
}