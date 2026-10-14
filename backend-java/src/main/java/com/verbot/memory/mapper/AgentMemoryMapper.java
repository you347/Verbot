package com.verbot.memory.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.memory.entity.AgentMemory;

/**
 * 私有长期记忆数据访问，表 {@code agent_memories}。
 *
 * <p><b>权限边界</b>：本表写入权限归 Python（Python 直连 MySQL，ADR D4 / R4）；
 * 本 Mapper 在 Java 侧<b>仅用于只读查询与软删除</b>，不得用于新增或更新记忆内容。</p>
 */
public interface AgentMemoryMapper extends BaseMapper<AgentMemory> {
}
