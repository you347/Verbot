package com.verbot.agent.service;

import org.springframework.stereotype.Service;

/**
 * Agent 模块服务（空骨架）。
 *
 * <p>用途：承载 Agent 配置 CRUD、启停、回收站与实时状态读取，对应表 {@code agent_configs}
 * 与 {@code agent_skills}，实时状态读 Redis。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第五节（tag: agent）；
 * {@code database/schema.sql} agent_configs（is_deleted + expire_at 回收站，宽限期 2 天）。</p>
 *
 * <p>TODO(P1)：实现 CRUD/启停/恢复；启停经内部接口下发 Python
 * （{@code python-internal.yaml}：POST /api/v1/agents/{agent_id}/start|stop），
 * 实时状态经 {@code RedisTemplate} 读取。本文件为骨架，未包含任何方法或伪造数据。</p>
 */
@Service
public class AgentService {
}