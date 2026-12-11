package com.verbot.agent.client.dto;

import java.util.List;

/**
 * MCP 连接测试结果（Python 内部接口 {@code POST /api/v1/mcp/test} 的 data）。
 */
public class McpTestData {

    private Boolean ok;

    /** 拉取到的工具名（命名空间化 mcp__server__tool）。 */
    private List<String> tools;

    private String error;

    public Boolean getOk() {
        return ok;
    }

    public void setOk(Boolean ok) {
        this.ok = ok;
    }

    public List<String> getTools() {
        return tools;
    }

    public void setTools(List<String> tools) {
        this.tools = tools;
    }

    public String getError() {
        return error;
    }

    public void setError(String error) {
        this.error = error;
    }
}
