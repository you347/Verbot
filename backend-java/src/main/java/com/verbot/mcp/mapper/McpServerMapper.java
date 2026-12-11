package com.verbot.mcp.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.mcp.entity.McpServer;

import org.apache.ibatis.annotations.Mapper;

/**
 * MCP 服务器 Mapper（{@code mcp_servers}）。
 */
@Mapper
public interface McpServerMapper extends BaseMapper<McpServer> {
}
