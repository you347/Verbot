package com.verbot.conversation.service;

import org.springframework.stereotype.Service;

/**
 * 对话模块服务（空骨架）。
 *
 * <p>用途：承载 Agent 历史对话的只读查询，对应表 {@code conversation_logs}。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第八节（tag: conversation）；
 * {@code database/schema.sql} conversation_logs 表。</p>
 *
 * <p>TODO(P1)：实现按 agent_id + 分页查询；所有查询必须带 user_id 做多用户隔离，
 * 并校验 agent 归属当前用户。本文件为骨架，未包含任何方法或伪造数据。</p>
 */
@Service
public class ConversationService {
}