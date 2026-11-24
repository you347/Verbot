package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.request.TeamReassignRequest;
import com.verbot.task.dto.response.TeamReassignData;
import com.verbot.task.service.TeamPlanRejectedException;
import com.verbot.task.service.TeamReassignService;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 团队成员显式改派端点（WB-17 Stage C2，additive）。
 *
 * <p>{@code POST /api/v1/tasks/{parent_task_id}/team-reassign}：owner-only；校验父归属/
 * 团队快照/被替换成员属于该父/旧 run 已结束/新 Agent 归属/预算 ≤ 父剩余/工具模式交集只收紧，
 * 通过后在同一事务创建新子任务 + 新 run + 收窄 mandate（引用被替换 run），旧 run/任务保留。
 * <b>不自动启动执行、不自动重试</b>；不新增任务状态/事件类型/WS/表列。</p>
 *
 * <p>错误映射（与团队方案端点同口径）：可预期拒绝 → HTTP 400/409 + 冻结码 40001，
 * message 前缀为稳定 reason_code；父/成员/run 不存在或越权 → 404（40401，不枚举）。</p>
 */
@RestController
@RequestMapping("/api/v1/tasks")
public class TeamReassignController {

    private final TeamReassignService teamReassignService;

    public TeamReassignController(TeamReassignService teamReassignService) {
        this.teamReassignService = teamReassignService;
    }

    /**
     * 显式改派一个团队成员（owner-only；显式用户操作，不自动触发）。
     *
     * @param parentTaskId 父任务 ID（正整数；非法 400）
     * @param request      改派请求（replaced_task_id / replaced_run_id 必填）
     */
    @PostMapping("/{parent_task_id}/team-reassign")
    public ApiResponse<TeamReassignData> reassign(
            @PathVariable("parent_task_id") String parentTaskId,
            @RequestBody(required = false) TeamReassignRequest request) {
        return ApiResponse.ok(teamReassignService.reassign(parseTaskId(parentTaskId), request));
    }

    /** 团队改派被拒：400（状态/幂等/预算冲突为 409）+ 冻结码 40001 + reason_code 前缀。 */
    @ExceptionHandler(TeamPlanRejectedException.class)
    public ResponseEntity<ApiResponse<Void>> handleRejected(TeamPlanRejectedException ex) {
        return ResponseEntity.status(ex.getHttpStatus())
                .body(ApiResponse.fail(ResultCode.PARAM_INVALID,
                        ex.getReasonCode() + "：" + ex.getMessage()));
    }

    private static long parseTaskId(String raw) {
        try {
            long value = Long.parseLong(raw);
            if (value <= 0L) {
                throw new NumberFormatException("non-positive");
            }
            return value;
        } catch (NumberFormatException ex) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "parent_task_id 非法");
        }
    }
}