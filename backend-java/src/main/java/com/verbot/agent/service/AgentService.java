package com.verbot.agent.service;

import com.verbot.agent.dto.request.AgentCreateRequest;
import com.verbot.agent.dto.request.AgentUpdateRequest;
import com.verbot.agent.dto.response.AgentActionData;
import com.verbot.agent.dto.response.AgentDeleteData;
import com.verbot.agent.dto.response.AgentDetail;
import com.verbot.agent.dto.response.AgentListItem;
import com.verbot.agent.dto.response.AgentRestoreData;
import com.verbot.agent.dto.response.AgentStatusData;
import com.verbot.agent.dto.response.TrashAgentItem;
import com.verbot.common.api.PageResult;

/**
 * Agent 服务接口。
 *
 * <p>用途：Agent 配置 CRUD、启停、软删除与回收站、实时状态查询（直连 Redis 读取）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第五节（tag: agent）。</p>
 *
 * <p>隔离约束：本接口所有方法均从 Sa-Token 当前登录态取 userId，
 * 一切查询/写入强制带 {@code user_id} 过滤，防止越权访问他人 Agent。</p>
 */
public interface AgentService {

    PageResult<AgentListItem> list(int page, int size, String status, boolean includeDeleted);

    AgentDetail getDetail(long agentId);

    AgentDetail create(AgentCreateRequest request);

    AgentDetail update(long agentId, AgentUpdateRequest request);

    AgentDeleteData delete(long agentId);

    PageResult<TrashAgentItem> listTrash(int page, int size);

    AgentRestoreData restore(long agentId);

    AgentActionData start(long agentId);

    AgentActionData stop(long agentId);

    AgentStatusData status();
}