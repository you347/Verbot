package com.verbot.learning.controller;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.learning.dto.TaskFeedbackData;
import com.verbot.learning.dto.TaskFeedbackRequest;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.Set;

/**
 * 任务显式「有用 / 没用」评价入口（LA-11 / D1）。
 *
 * <p>{@code POST /api/v1/tasks/{task_id}/feedback}：用户侧 JWT 鉴权、owner-only；
 * Java 校验任务归属与终态后转发 Python 内部端点（delta 由 Python 规则统一计算，
 * 私有直写 / 共享回调复用 LA-1 通道；默认由 {@code learning_feedback_enabled} 控制）。</p>
 */
@RestController
@RequestMapping("/api/v1/tasks")
public class LearningTaskFeedbackController {

    private static final Set<String> TERMINAL_STATUSES = Set.of("done", "error", "cancelled");

    private final TaskMapper taskMapper;
    private final PythonInternalClient pythonInternalClient;

    public LearningTaskFeedbackController(TaskMapper taskMapper,
                                          PythonInternalClient pythonInternalClient) {
        this.taskMapper = taskMapper;
        this.pythonInternalClient = pythonInternalClient;
    }

    @PostMapping("/{task_id}/feedback")
    public ApiResponse<TaskFeedbackData> feedback(
            @PathVariable("task_id") long taskId,
            @RequestBody(required = false) TaskFeedbackRequest request) {
        long userId = currentUserId();
        if (request == null || request.getUseful() == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "useful 不能为空（true/false）");
        }
        Task task = taskMapper.selectById(taskId);
        if (task == null || (task.getIsDeleted() != null && task.getIsDeleted() != 0)) {
            throw new BusinessException(ResultCode.NOT_FOUND, "任务不存在");
        }
        if (task.getUserId() == null || !task.getUserId().equals(userId)) {
            throw new BusinessException(ResultCode.NOT_FOUND, "任务不存在或不属于当前用户");
        }
        String status = task.getStatus() == null ? "" : task.getStatus().trim().toLowerCase();
        if (!TERMINAL_STATUSES.contains(status)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "仅已结束任务可提交显式评价");
        }
        if (task.getAgentId() == null || task.getAgentId() <= 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "任务缺少 Agent 归属");
        }
        TaskFeedbackData data = pythonInternalClient.submitTaskFeedback(
                taskId, userId, task.getAgentId(), Boolean.TRUE.equals(request.getUseful()));
        return ApiResponse.ok(data);
    }

    private long currentUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}
