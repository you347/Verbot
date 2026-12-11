package com.verbot.mcp.dto.request;

import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

import java.util.List;
import java.util.Map;

/**
 * 更新 MCP 服务器请求体（java-api.yaml#McpServerUpdateRequest）。
 *
 * <p>部分更新语义：</p>
 * <ul>
 *   <li>{@code env}/{@code headers} 省略（null）= 不修改；空对象 = 清空；</li>
 *   <li>对象内某键的值为空串 = 保留旧值（前端不回填掩码，保持「不填=不改」）；</li>
 *   <li>其余字段 null = 不更新。</li>
 * </ul>
 */
public class McpServerUpdateRequest {

    @Pattern(regexp = "^[A-Za-z0-9_-]{1,64}$", message = "名称只允许字母/数字/下划线/短横线，长度 1-64")
    private String name;

    private String transport;

    @Size(max = 255, message = "启动命令长度不能超过 255 个字符")
    private String command;

    private List<String> args;

    @Size(max = 500, message = "URL 长度不能超过 500 个字符")
    private String url;

    private Map<String, String> env;

    private Map<String, String> headers;

    private List<String> allowedTools;

    private Boolean enabled;

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getTransport() {
        return transport;
    }

    public void setTransport(String transport) {
        this.transport = transport;
    }

    public String getCommand() {
        return command;
    }

    public void setCommand(String command) {
        this.command = command;
    }

    public List<String> getArgs() {
        return args;
    }

    public void setArgs(List<String> args) {
        this.args = args;
    }

    public String getUrl() {
        return url;
    }

    public void setUrl(String url) {
        this.url = url;
    }

    public Map<String, String> getEnv() {
        return env;
    }

    public void setEnv(Map<String, String> env) {
        this.env = env;
    }

    public Map<String, String> getHeaders() {
        return headers;
    }

    public void setHeaders(Map<String, String> headers) {
        this.headers = headers;
    }

    public List<String> getAllowedTools() {
        return allowedTools;
    }

    public void setAllowedTools(List<String> allowedTools) {
        this.allowedTools = allowedTools;
    }

    public Boolean getEnabled() {
        return enabled;
    }

    public void setEnabled(Boolean enabled) {
        this.enabled = enabled;
    }
}
