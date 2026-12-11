package com.verbot.mcp.service;

import com.verbot.agent.client.dto.McpServerRefPayload;
import com.verbot.mcp.dto.request.McpServerCreateRequest;
import com.verbot.mcp.dto.request.McpServerUpdateRequest;
import com.verbot.mcp.dto.response.McpPreset;
import com.verbot.mcp.dto.response.McpServerItem;
import com.verbot.mcp.dto.response.McpTestResult;

import java.util.List;

/**
 * MCP 服务器管理服务（全局服务器 + Agent 勾选绑定，2026-12-11）。
 *
 * <p>职责边界：</p>
 * <ul>
 *   <li>服务器的增删改查、启停、连接测试与凭据加解密（明文不回显）；</li>
 *   <li>Agent 绑定关系读写（{@code agent_mcp_servers}）；</li>
 *   <li>向 {@code AgentConfigAssembler} 提供「启用且已绑定」的下发配置（解密明文，仅内部链路）。</li>
 * </ul>
 */
public interface McpServerService {

    /** 内置预设模板（gitee / qqmail）。 */
    List<McpPreset> presets();

    /** 当前用户的服务器列表；{@code includeInactive=false} 时只回启用项。 */
    List<McpServerItem> list(boolean includeInactive);

    McpServerItem create(McpServerCreateRequest request);

    McpServerItem update(long serverId, McpServerUpdateRequest request);

    /** 软删除服务器并解绑所有 Agent。 */
    void delete(long serverId);

    /** 连接测试（经 Python 内部接口建连并拉取工具目录）；同时刷新 last_status/last_error。 */
    McpTestResult test(long serverId);

    /** Agent 已绑定的服务器 ID（不校验归属，仅供详情装配）。 */
    List<Long> listBoundServerIds(long agentId);

    /** 替换 Agent 绑定；{@code serverIds} 为 null 时按空处理（清空）。 */
    void replaceBindings(long userId, long agentId, List<Long> serverIds);

    /** 下发 Python 的「启用且已绑定」服务器配置（env/headers 已解密；调用方禁止写日志）。 */
    List<McpServerRefPayload> loadEnabledRefs(long userId, long agentId);
}
