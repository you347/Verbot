package com.verbot.memory.service;

import com.verbot.memory.dto.request.GlobalShortTermCreateRequest;
import com.verbot.memory.dto.response.AgentShortTermClearData;
import com.verbot.memory.dto.response.AgentShortTermListData;
import com.verbot.memory.dto.response.GlobalShortTermClearData;
import com.verbot.memory.dto.response.GlobalShortTermCreateData;
import com.verbot.memory.dto.response.GlobalShortTermDeleteData;
import com.verbot.memory.dto.response.GlobalShortTermListData;

/**
 * 短期记忆服务（四象限中的「短期」两格）。
 *
 * <p>数据源是 Redis，<b>Java 直读直写</b>，不经过 Python（P3 §4.1 边界四）：
 * <ul>
 *   <li>共享短期 {@code session:global:{user_id}}：Hash，TTL 1800s，上限 20 条；</li>
 *   <li>私有短期 {@code session:agent:{user_id}:{agent_id}:ws:{digest}}：List，TTL 1800s，上限 50 条，
 *       只读 + 清空（不提供写接口、不提供单条删除）。</li>
 * </ul>
 *
 * <p>越权：私有短期的一切操作先校验 Agent 归属当前登录用户，不属于即 404（业务码 40401）。</p>
 */
public interface ShortTermMemoryService {

    /** 读取当前用户的共享短期记忆（时间倒序）。 */
    GlobalShortTermListData listGlobalShortTerm(int limit);

    /** 用户显式追加一条共享短期记忆（source=manual）。 */
    GlobalShortTermCreateData createGlobalShortTerm(GlobalShortTermCreateRequest request);

    /** 按 entry_id 删除一条共享短期记忆。 */
    GlobalShortTermDeleteData deleteGlobalShortTermEntry(String entryId);

    /** 清空当前用户的共享短期记忆。 */
    GlobalShortTermClearData clearGlobalShortTerm();

    /** 读取指定 Agent 的私有短期记忆（跨工作区扫描合并，时间倒序）。 */
    default AgentShortTermListData listAgentShortTerm(long agentId, int limit) {
        return listAgentShortTerm(agentId, limit, null);
    }

    /**
     * 读取指定 Agent 的私有短期记忆。
     *
     * <p>传 {@code sessionId} 时只读该会话的键
     * {@code session:agent:{user_id}:{agent_id}:s:{session_id}}（P4.5 §7.3，C-7 修复点）；
     * 不传则保持旧行为，跨 Session 合并该 Agent 的全部私有短期。</p>
     */
    AgentShortTermListData listAgentShortTerm(long agentId, int limit, String sessionId);

    /** 清空指定 Agent 在全部工作区下的私有短期记忆。 */
    AgentShortTermClearData clearAgentShortTerm(long agentId);
}