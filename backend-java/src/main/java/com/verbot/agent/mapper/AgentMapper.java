package com.verbot.agent.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.agent.entity.Agent;

/**
 * Agent 配置数据访问，表 {@code agent_configs}。
 *
 * <p>查询一律由 Service 层以 {@code user_id} + {@code is_deleted} 过滤（多用户隔离）。</p>
 */
public interface AgentMapper extends BaseMapper<Agent> {
}