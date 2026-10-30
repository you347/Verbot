package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.task.dto.request.SessionMessageRequest;
import com.verbot.task.dto.response.SessionMessageData;
import com.verbot.task.service.TaskService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 会话接口（2026-10-28）。
 *
 * <p>一个 session = 前端侧栏里的一行 = 同一个聊天区的多轮任务。用户只看到「发送」，
 * 由后端按会话最新一条任务的状态决定续写还是新开，前端不需要懂任务状态机。</p>
 *
 * <p>鉴权：由 {@code SaTokenConfig} 的 {@code /api/v1/**} 统一拦截；
 * 未登录 40101，会话不属于当前用户时 {@code session_id} 会被拒（40001）。</p>
 */
@RestController
@RequestMapping("/api/v1/sessions")
public class SessionController {

    private final TaskService taskService;

    public SessionController(TaskService taskService) {
        this.taskService = taskService;
    }

    /**
     * 在会话里发一条消息。
     *
     * @param sessionId 会话标识（与 {@code tasks.session_id} 同值）
     * @param request   消息内容；需要新开任务时还要带 agent_id / command_mode / workspace_path
     * @return 走了哪条路（input=续写 / created=新开）以及对应任务
     */
    @PostMapping("/{session_id}/messages")
    public ApiResponse<SessionMessageData> sendMessage(
            @PathVariable("session_id") String sessionId,
            @Valid @RequestBody SessionMessageRequest request) {
        return ApiResponse.ok(taskService.sendMessage(sessionId, request));
    }
}