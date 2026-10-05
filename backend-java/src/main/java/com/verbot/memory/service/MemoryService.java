package com.verbot.memory.service;

import org.springframework.stereotype.Service;

/**
 * 记忆模块服务（空骨架）。
 *
 * <p>用途：承载全局记忆增删改查与 Agent 私有记忆的只读/软删，对应表
 * {@code global_memories} 与 {@code agent_memories}（后者 Python 直连写入）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第十一节（tag: memory）；
 * {@code database/schema.sql} global_memories / agent_memories 表。</p>
 *
 * <p>边界：Java 对 {@code agent_memories} 只读 + 软删（is_deleted=1），不负责写入。
 * TODO(P1)：实现 listGlobal / createGlobal / updateGlobal / deleteGlobal /
 * listAgentPrivate / softDeleteAgentPrivate。本文件为骨架，未包含任何方法或伪造数据。</p>
 */
@Service
public class MemoryService {
}