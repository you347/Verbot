package com.verbot.message.service;

import com.verbot.common.api.PageResult;
import com.verbot.message.dto.response.AgentMessageItem;

/**
 * 通信审计消息只读查询服务（M1-D）。
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code GET /api/v1/messages}
 * （operationId {@code messageList}，tag {@code message}）。写入侧为 Python 回调
 * {@code POST /api/v1/callback/messages}。</p>
 *
 * <p>隔离约束：{@code agent_messages} 无 {@code user_id} 列，本服务以「当前登录用户的
 * Agent 集合」作为隔离边界（仅返回发送方或接收方属于当前用户的消息），与既有
 * {@code AgentService} 的 user_id 强隔离一致。</p>
 */
public interface MessageService {

    /**
     * 分页查询当前用户的通信审计消息。
     *
     * @param workspaceId 按工作区 ID 过滤（可选）
     * @param taskId      按任务 ID 过滤（可选）
     * @param agentId     按 Agent ID 过滤（匹配发送方或接收方，可选）
     * @param messageType 按消息类型过滤（可选）
     * @param status      按通信状态过滤（可选）
     * @param page        页码（&lt;1 归一为 1）
     * @param size        每页条数（&lt;1 取默认 20，上限 100）
     */
    PageResult<AgentMessageItem> list(Long workspaceId, Long taskId, Long agentId,
                                      String messageType, String status, int page, int size);
}