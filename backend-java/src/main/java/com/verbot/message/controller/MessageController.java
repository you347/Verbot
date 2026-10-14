package com.verbot.message.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.PageResult;
import com.verbot.message.dto.response.AgentMessageItem;
import com.verbot.message.service.MessageService;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 通信审计查询接口（M1-D），路径与 {@code contracts/openapi/java-api.yaml} 第五节
 * 「五·补 通信审计查询接口」严格一致。
 *
 * <p>鉴权：{@code SaTokenConfig} 已对 {@code /api/v1/**} 强制登录（回调路径除外），
 * 未登录返回 40101。</p>
 */
@RestController
@RequestMapping("/api/v1/messages")
public class MessageController {

    private final MessageService messageService;

    public MessageController(MessageService messageService) {
        this.messageService = messageService;
    }

    @GetMapping
    public ApiResponse<PageResult<AgentMessageItem>> list(
            @RequestParam(value = "workspace_id", required = false) Long workspaceId,
            @RequestParam(value = "task_id", required = false) Long taskId,
            @RequestParam(value = "agent_id", required = false) Long agentId,
            @RequestParam(value = "message_type", required = false) String messageType,
            @RequestParam(value = "status", required = false) String status,
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "20") int size) {
        return ApiResponse.ok(
                messageService.list(workspaceId, taskId, agentId, messageType, status, page, size));
    }
}