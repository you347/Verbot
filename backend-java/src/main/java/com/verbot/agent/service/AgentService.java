package com.verbot.agent.service;

import com.verbot.agent.dto.request.AgentCreateRequest;
import com.verbot.agent.dto.request.AgentDraftRequest;
import com.verbot.agent.dto.request.AgentUpdateRequest;
import com.verbot.agent.dto.response.AgentActionData;
import com.verbot.agent.dto.response.AgentCandidate;
import com.verbot.agent.dto.response.AgentDeleteData;
import com.verbot.agent.dto.response.AgentDetail;
import com.verbot.agent.dto.response.AgentDraftData;
import com.verbot.agent.dto.response.AgentListItem;
import com.verbot.agent.dto.response.AgentRestoreData;
import com.verbot.agent.dto.response.AgentStatusData;
import com.verbot.agent.dto.response.TrashAgentItem;
import com.verbot.common.api.PageResult;

import java.util.List;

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

    /**
     * 自然语言生成 Agent 定义草稿（M1-B，{@code POST /api/v1/agents/draft}）。
     *
     * <p><b>仅草稿、不落库</b>：调用 Python 生成结构化定义（含输入/输出 JSON Schema），
     * 前端预览/编辑后再调用 {@link #create} 保存。LLM 失败或 Python 不可用时返回
     * <b>兜底草稿</b>（{@code fallback=true}），<b>不阻塞创建</b>。</p>
     */
    AgentDraftData draft(AgentDraftRequest request);

    AgentDetail update(long agentId, AgentUpdateRequest request);

    AgentDeleteData delete(long agentId);

    PageResult<TrashAgentItem> listTrash(int page, int size);

    AgentRestoreData restore(long agentId);

    AgentActionData start(long agentId);

    AgentActionData stop(long agentId);

    AgentStatusData status();

    /**
     * 按「可提供的信息类型」/「能力标签」筛选候选 Agent（M1-A 注册表只读查询）。
     *
     * <p>两个参数均可为 {@code null}（该维度不过滤）；仅返回当前登录用户的、未软删的 Agent。
     * 用于通信中心选择接收方，避免每次通信读全量角色提示词。</p>
     *
     * @param infoType      需要的信息类型（匹配 {@code info_types}，可选）
     * @param capabilityTag 需要的能力标签（匹配 {@code capability_tags}，可选）
     */
    List<AgentCandidate> findCandidates(String infoType, String capabilityTag);
}