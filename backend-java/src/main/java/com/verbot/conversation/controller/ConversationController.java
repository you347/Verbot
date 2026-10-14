package com.verbot.conversation.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.PageResult;
import com.verbot.conversation.dto.response.ConversationMessage;
import com.verbot.conversation.service.ConversationService;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 对话模块接口（只读），路径与 {@code contracts/openapi/java-api.yaml} 第八节严格一致。
 *
 * <p>鉴权：需登录；越权访问他人 Agent 的对话返回 40402。</p>
 *
 * <p>写入侧由 Python 回调 {@code POST /api/v1/callback/conversations} 完成，不属本模块。</p>
 */
@RestController
@RequestMapping("/api/v1/agents/{agent_id}/conversations")
public class ConversationController {

    private final ConversationService conversationService;

    public ConversationController(ConversationService conversationService) {
        this.conversationService = conversationService;
    }

    /** GET /api/v1/agents/{agent_id}/conversations —— 历史对话（分页）。 */
    @GetMapping
    public ApiResponse<PageResult<ConversationMessage>> list(
            @PathVariable("agent_id") long agentId,
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "50") int size) {
        return ApiResponse.ok(conversationService.listByAgent(agentId, page, size));
    }
}
