package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.response.TeamRunData;
import com.verbot.task.service.TeamPlanUpstreamException;
import com.verbot.task.service.TeamRunRejectedException;
import com.verbot.task.service.TeamRunService;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 团队执行接口（WB-15 Stage C1，additive，owner-only）。
 *
 * <p>端点：{@code POST /api/v1/tasks/{task_id}/team-run}。</p>
 * <ul>
 *   <li>前置：父任务有已确认的 {@code team_plan_v1} 快照、成员子任务/run 与计划一致、
 *       {@code verbot.team.enabled=true}；否则 400 + 稳定 {@code reason_code}；</li>
 *   <li>幂等：running 返回当前成员投影（{@code idempotent=true}），已终态返回
 *       {@code team_run_state=ended}；不重复启动；</li>
 *   <li>只调度 WB-14 已创建的成员 run（Python 团队 runner），**不新建 run/task/mandate**。</li>
 * </ul>
 */
@RestController
@RequestMapping("/api/v1/tasks")
public class TeamRunController {

    private final TeamRunService teamRunService;

    public TeamRunController(TeamRunService teamRunService) {
        this.teamRunService = teamRunService;
    }

    @PostMapping("/{task_id}/team-run")
    public ApiResponse<TeamRunData> start(@PathVariable("task_id") long taskId) {
        return ApiResponse.ok(teamRunService.start(requireLoginUserId(), taskId));
    }

    /** 团队执行被拒：按 reason 映射 HTTP 状态（404 归 run_not_found）。 */
    @ExceptionHandler(TeamRunRejectedException.class)
    public ResponseEntity<ApiResponse<Void>> handleRejected(TeamRunRejectedException ex) {
        int status = ex.getHttpStatus() == 404
                ? ResultCode.NOT_FOUND.getCode() : ResultCode.PARAM_INVALID.getCode();
        return ResponseEntity.status(ex.getHttpStatus())
                .body(ApiResponse.fail(status, ex.getReasonCode() + "：" + ex.getMessage()));
    }

    /** Python 上游失败：400/422/502（与团队方案同一映射口径）。 */
    @ExceptionHandler(TeamPlanUpstreamException.class)
    public ResponseEntity<ApiResponse<Void>> handleUpstream(TeamPlanUpstreamException ex) {
        return ResponseEntity.status(ex.getHttpStatus())
                .body(ApiResponse.fail(ex.getCode(), ex.getMessage()));
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}