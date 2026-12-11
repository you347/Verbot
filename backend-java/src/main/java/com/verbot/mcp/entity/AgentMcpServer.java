package com.verbot.mcp.entity;

import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * Agent 与 MCP 服务器绑定，映射表 {@code agent_mcp_servers}（复合主键 agent_id + server_id）。
 *
 * <p>说明：MyBatis-Plus 不支持多列 {@code @TableId}，故实体不声明主键；
 * 读写一律走 Lambda 条件（按 agentId / serverId），与既有关系表处理方式一致。</p>
 */
@TableName("agent_mcp_servers")
public class AgentMcpServer {

    private Long agentId;

    private Long serverId;

    private LocalDateTime createdAt;

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public Long getServerId() {
        return serverId;
    }

    public void setServerId(Long serverId) {
        this.serverId = serverId;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }
}
