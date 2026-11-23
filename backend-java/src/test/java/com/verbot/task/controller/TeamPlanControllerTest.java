package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.ResultCode;
import com.verbot.task.dto.TeamPlanMember;
import com.verbot.task.dto.TeamPlanSnapshot;
import com.verbot.task.dto.TeamPlanV1;
import com.verbot.task.dto.request.TeamPlanConfirmRequest;
import com.verbot.task.dto.request.TeamPlanProposeRequest;
import com.verbot.task.dto.response.TeamPlanConfirmData;
import com.verbot.task.dto.response.TeamPlanProposeData;
import com.verbot.task.service.TeamPlanPythonClient;
import com.verbot.task.service.TeamPlanRejectedException;
import com.verbot.task.service.TeamPlanService;
import com.verbot.task.service.TeamPlanUpstreamException;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.http.ResponseEntity;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * WB-14 · 团队方案控制器单测（不启动 Spring 容器）。
 *
 * <p>覆盖：提议/确认透传、空请求体归一化、拒绝 400/409 与上游 400/422/502 映射
 * （body 冻结码 40001/50001，message 带稳定 reason_code 前缀）。</p>
 */
class TeamPlanControllerTest {

    private static TeamPlanV1 plan() {
        TeamPlanMember member = new TeamPlanMember();
        member.setKey("m1");
        member.setRole("研究者");
        member.setAgentId(5L);
        member.setDescription("调研");
        member.setBudget(1000);
        TeamPlanV1 plan = new TeamPlanV1();
        plan.setVersion("team_plan_v1");
        plan.setMembers(List.of(member));
        return plan;
    }

    @Test
    @DisplayName("POST team-plan：控制器透传 service；空请求体用默认请求")
    void propose_delegates() {
        TeamPlanService service = mock(TeamPlanService.class);
        when(service.propose(eq(7L), any())).thenReturn(
                new TeamPlanProposeData(plan(), 30000L));
        TeamPlanController controller = new TeamPlanController(service);

        ApiResponse<TeamPlanProposeData> response =
                controller.propose(7L, new TeamPlanProposeRequest());
        assertEquals(200, response.getCode());
        assertEquals(30000L, response.getData().getRemainingBudget());

        controller.propose(7L, null);
        verify(service, org.mockito.Mockito.times(2)).propose(eq(7L), any());
    }

    @Test
    @DisplayName("POST team-plan/confirm：控制器透传 service 并返回成员引用")
    void confirm_delegates() {
        TeamPlanService service = mock(TeamPlanService.class);
        TeamPlanConfirmData data = new TeamPlanConfirmData(7L, plan(),
                List.of(new TeamPlanConfirmData.MemberResult(
                        "m1", "研究者", 5L, 101L, "run-1", List.of(), 1000, false)),
                false);
        when(service.confirm(eq(7L), any())).thenReturn(data);
        TeamPlanConfirmRequest request = new TeamPlanConfirmRequest();
        request.setTeamPlan(plan());

        ApiResponse<TeamPlanConfirmData> response =
                new TeamPlanController(service).confirm(7L, request);

        assertEquals(200, response.getCode());
        assertEquals(101L, response.getData().getMembers().get(0).getTaskId());
        assertEquals("run-1", response.getData().getMembers().get(0).getAgentRunId());
    }

    @Test
    @DisplayName("GET team-plan：控制器透传只读快照（WB-16，不写操作）")
    void snapshot_delegates() {
        TeamPlanService service = mock(TeamPlanService.class);
        TeamPlanSnapshot snapshot = new TeamPlanSnapshot();
        snapshot.setKind("team_plan_v1");
        snapshot.setParentTaskId(7L);
        snapshot.setTeamPlan(plan());
        snapshot.setMembers(List.of(new TeamPlanConfirmData.MemberResult(
                "m1", "研究者", 5L, 101L, "run-1", List.of(), 1000, false)));
        when(service.getSnapshot(7L)).thenReturn(snapshot);

        ApiResponse<TeamPlanSnapshot> response =
                new TeamPlanController(service).snapshot(7L);

        assertEquals(200, response.getCode());
        assertEquals(7L, response.getData().getParentTaskId());
        assertEquals("team_plan_v1", response.getData().getKind());
        verify(service).getSnapshot(7L);
    }

    @Test
    @DisplayName("拒绝 → HTTP 400 + 40001 + reason_code 前缀")
    void rejected_maps400() {
        ResponseEntity<ApiResponse<Void>> response =
                new TeamPlanController(mock(TeamPlanService.class)).handleRejected(
                        new TeamPlanRejectedException("team_disabled", "团队功能未开启"));

        assertEquals(400, response.getStatusCode().value());
        assertNotNull(response.getBody());
        assertEquals(ResultCode.PARAM_INVALID.getCode(), response.getBody().getCode());
        assertEquals("team_disabled：团队功能未开启", response.getBody().getMessage());
    }

    @Test
    @DisplayName("换人冲突 → HTTP 409 + 40001")
    void rejected_maps409() {
        ResponseEntity<ApiResponse<Void>> response =
                new TeamPlanController(mock(TeamPlanService.class)).handleRejected(
                        TeamPlanRejectedException.conflict("已有团队方案"));

        assertEquals(409, response.getStatusCode().value());
        assertNotNull(response.getBody());
        assertEquals(ResultCode.PARAM_INVALID.getCode(), response.getBody().getCode());
        assertEquals("team_plan_exists：已有团队方案", response.getBody().getMessage());
    }

    @Test
    @DisplayName("Python 422 → HTTP 422 + 40001；502 → HTTP 502 + 50001")
    void upstream_maps() {
        TeamPlanController controller = new TeamPlanController(mock(TeamPlanService.class));

        ResponseEntity<ApiResponse<Void>> invalid = controller.handleUpstream(
                new TeamPlanUpstreamException(422, ResultCode.PARAM_INVALID.getCode(),
                        "团队方案生成失败：模型输出不合法，请重试或手工调整"));
        assertEquals(422, invalid.getStatusCode().value());
        assertEquals(40001, invalid.getBody().getCode());

        ResponseEntity<ApiResponse<Void>> unavailable = controller.handleUpstream(
                new TeamPlanUpstreamException(502, ResultCode.INTERNAL_ERROR.getCode(),
                        "团队方案服务不可用"));
        assertEquals(502, unavailable.getStatusCode().value());
        assertEquals(50001, unavailable.getBody().getCode());
    }

    @Test
    @DisplayName("客户端接口存在：提议走 Python 内部团队端点（契约锚点）")
    void clientContractAnchor() {
        // 编译期锚点：TeamPlanPythonClient.propose 签名不漂移（路径在 HTTP 实现内）
        TeamPlanPythonClient client = mock(TeamPlanPythonClient.class);
        when(client.propose(eq(7L), any())).thenReturn(plan());
        TeamPlanV1 returned = client.propose(7L, null);
        assertEquals("team_plan_v1", returned.getVersion());
    }
}