package com.verbot.memory.service;

import com.verbot.common.api.PageResult;
import com.verbot.memory.dto.request.GlobalMemoryCreateRequest;
import com.verbot.memory.dto.request.GlobalMemoryUpdateRequest;
import com.verbot.memory.dto.response.AgentPrivateMemoryItem;
import com.verbot.memory.dto.response.GlobalMemoryItem;
import com.verbot.memory.dto.response.MemoryDeleteData;
import com.verbot.memory.dto.response.MemoryReindexData;
import com.verbot.memory.dto.response.MemorySemanticSearchData;

/**
 * 记忆服务接口。
 *
 * <p>用途：全局长期记忆（{@code global_memories}）的用户侧增删改查；
 * Agent 私有记忆（{@code agent_memories}）的<b>只读 + 软删</b>。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第十一节（tag: memory）。</p>
 *
 * <p>边界（ADR §5 / D4 / R4）：私有记忆写入权限归 Python（Python 直连 MySQL），
 * Java 侧<b>不参与写入</b>，仅提供查询与软删除。</p>
 */
public interface MemoryService {

    /** 分页查询全局长期记忆（可按 category 过滤；仅 approved）。 */
    PageResult<GlobalMemoryItem> listGlobal(String category, int page, int size);

    /** 分页查询当前用户待审核（pending）的全局记忆（R-09）。 */
    PageResult<GlobalMemoryItem> listPendingGlobal(int page, int size);

    /** 审核通过一条待审核全局记忆（owner-only；重复 approve 幂等）。 */
    GlobalMemoryItem approveGlobal(long memoryId);

    /** 审核拒绝一条待审核全局记忆（owner-only；重复 reject 幂等）。 */
    GlobalMemoryItem rejectGlobal(long memoryId);

    /** 用户手动添加全局记忆（source=manual，review_status=approved）。 */
    GlobalMemoryItem createGlobal(GlobalMemoryCreateRequest request);

    /** 修改全局记忆内容 / 分类。 */
    GlobalMemoryItem updateGlobal(long memoryId, GlobalMemoryUpdateRequest request);

    /** 软删除全局记忆（仅用户可删）。 */
    MemoryDeleteData deleteGlobal(long memoryId);

    /** 分页查询指定 Agent 的私有记忆（只读）。 */
    PageResult<AgentPrivateMemoryItem> listAgentPrivate(long agentId, int page, int size);

    /** 软删除指定 Agent 的私有记忆。 */
    MemoryDeleteData deleteAgentPrivate(long agentId, long memoryId);

    /**
     * 语义检索记忆（P3 / T38）：Java 转发 Python ChromaDB 检索，再按 memory_id 回查本库。
     *
     * @param query 自然语言查询文本（非空）
     * @param scope global / agent
     * @param agentId scope=agent 时必填
     * @param topK 返回条数（1-20）
     */
    MemorySemanticSearchData semanticSearch(String query, String scope, Long agentId, int topK);

    /**
     * 全量对账当前用户的全局长期记忆索引（CLC-R1 / R1-A）。
     *
     * <p>按批扫描全部记忆并写入同步箱：approved 且未删且未过期 → {@code upsert}，
     * 其余（pending/rejected/deleted/过期）→ {@code delete}；由同步 worker 统一发送，
     * 本方法不再逐条调用 Python。</p>
     */
    MemoryReindexData reindexGlobal();
}
