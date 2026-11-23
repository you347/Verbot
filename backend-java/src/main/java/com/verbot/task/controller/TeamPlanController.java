package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.ResultCode;
import com.verbot.task.dto.request.TeamPlanConfirmRequest;
import com.verbot.task.dto.request.TeamPlanProposeRequest;
import com.verbot.task.dto.response.TeamPlanConfirmData;
import com.verbot.task.dto.response.TeamPlanProposeData;
import com.verbot.task.service.TeamPlanRejectedException;
import com.verbot.task.service.TeamPlanService;
import com.verbot.task.service.TeamPlanUpstreamException;

import jakarta.validation.Valid;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 团队方案接口（WB-14 Stage C1，additive）。
 *
 * <p>端点（与卡 §2 冻结一致，owner-only，登录态）：</p>
 * <ul>
 *   <li>{@code POST /api/v1/tasks/{task_id}/team-plan}：Leader LLM 生成
 *       {@code team_plan_v1} 草案 + 成员建议；请求可带 {@code instruction}；
 *       <b>确认前零副作用</b>（不写 tasks/task_runs/mandates、不执行工具）；</li>
 *   <li>{@code POST /api/v1/tasks/{task_id}/team-plan/confirm}：携带（可编辑后的）
 *       {@code team_plan_v1}；校验后一次事务创建 2~4 个子任务 + run + mandate，
 *       返回成员 {@code task_id/agent_run_id}；同一计划重放幂等。</li>
 * </ul>
 *
 * <p>错误映射：flag 关闭/校验拒绝 → HTTP 400 + 40001（message 前缀为稳定
 * reason_code）；已有确认方案且计划不同 → HTTP 409 + 40001；Python 上游 →
 * 400/422/502（安全文案）。不新增错误码语义。</p>
 */
@RestController
@RequestMapping("/api/v1/tasks")
public class TeamPlanController {

    private final TeamPlanService teamPlanService;

    public TeamPlanController(TeamPlanService teamPlanService) {
        this.teamPlanService = teamPlanService;
    }

    @PostMapping("/{task_id}/team-plan")
    public ApiResponse<TeamPlanProposeData> propose(
            @PathVariable("task_id") long taskId,
            @Valid @RequestBody(required = false) TeamPlanProposeRequest request) {
        return ApiResponse.ok(teamPlanService.propose(taskId,
                request == null ? new TeamPlanProposeRequest() : request));
    }

    @PostMapping("/{task_id}/team-plan/confirm")
    public ApiResponse<TeamPlanConfirmData> confirm(
            @PathVariable("task_id") long taskId,
            @Valid @RequestBody TeamPlanConfirmRequest request) {
        return ApiResponse.ok(teamPlanService.confirm(taskId, request));
    }

    /** 团队方案被拒：400（team_plan_exists 为 409）+ 冻结码 40001 + reason_code 前缀。 */
    @ExceptionHandler(TeamPlanRejectedException.class)
    public ResponseEntity<ApiResponse<Void>> handleRejected(TeamPlanRejectedException ex) {
        return ResponseEntity.status(ex.getHttpStatus())
                .body(ApiResponse.fail(ResultCode.PARAM_INVALID,
                        ex.getReasonCode() + "：" + ex.getMessage()));
    }

    /** Python 上游失败：400/422/502（与 Stage A decompose 映射口径一致）。 */
    @ExceptionHandler(TeamPlanUpstreamException.class)
    public ResponseEntity<ApiResponse<Void>> handleUpstream(TeamPlanUpstreamException ex) {
        return ResponseEntity.status(ex.getHttpStatus())
                .body(ApiResponse.fail(ex.getCode(), ex.getMessage()));
    }
}