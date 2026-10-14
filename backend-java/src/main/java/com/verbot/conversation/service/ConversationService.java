package com.verbot.conversation.service;

import com.verbot.common.api.PageResult;
import com.verbot.conversation.dto.response.ConversationMessage;

/**
 * 对话服务接口（只读）。
 *
 * <p>用途：Agent 历史对话查询，对应表 {@code conversation_logs}。
 * 写入侧由 Python 回调 {@code POST /api/v1/callback/conversations} 完成，不属本模块。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第八节（tag: conversation）。</p>
 */
public interface ConversationService {

    /**
     * 分页查询指定 Agent 的历史对话。
     *
     * @param agentId Agent ID（须归属当前登录用户，否则 40402）
     * @param page    页码（从 1 开始）
     * @param size    每页条数（默认 50）
     */
    PageResult<ConversationMessage> listByAgent(long agentId, int page, int size);
}
