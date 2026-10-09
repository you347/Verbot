package com.verbot.callback.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.callback.entity.GlobalMemory;

/**
 * 全局长期记忆数据访问，表 {@code global_memories}。
 *
 * <p>注意：本 Mapper 仅服务回调写入全局记忆；私有记忆 {@code agent_memories} Java 只读 + 软删，
 * 不在此模块提供写接口（ADR D4/R4）。</p>
 */
public interface GlobalMemoryMapper extends BaseMapper<GlobalMemory> {
}