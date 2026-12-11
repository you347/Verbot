package com.verbot.mcp.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.mcp.entity.AgentMcpServer;

import org.apache.ibatis.annotations.Mapper;

/**
 * Agent ↔ MCP 服务器绑定 Mapper（{@code agent_mcp_servers}）。
 */
@Mapper
public interface AgentMcpServerMapper extends BaseMapper<AgentMcpServer> {
}
