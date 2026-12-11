package com.verbot.mcp.dto.response;

import java.util.List;

/**
 * MCP 连接测试结果（java-api.yaml#McpTestResult）。
 */
public class McpTestResult {

    private Boolean ok;

    /** 拉取到的工具名（命名空间化 mcp__server__tool）。 */
    private List<String> tools;

    private String error;

    public McpTestResult() {
    }

    public McpTestResult(Boolean ok, List<String> tools, String error) {
        this.ok = ok;
        this.tools = tools;
        this.error = error;
    }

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
