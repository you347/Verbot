package com.verbot.mcp.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

import java.util.List;
import java.util.Map;

/**
 * 添加 MCP 服务器请求体（java-api.yaml#McpServerCreateRequest）。
 *
 * <p>凭据（{@code env}/{@code headers}）只入站：服务端加密落库，响应只回掩码。</p>
 */
public class McpServerCreateRequest {

    /** 名称（同一用户下唯一；只允许小写字母/数字/下划线/短横线，且不含命名空间分隔符 __）。 */
    @NotBlank(message = "服务器名称不能为空")
    @Pattern(regexp = "^[A-Za-z0-9_-]{1,64}$", message = "名称只允许字母/数字/下划线/短横线，长度 1-64")
    private String name;

    private String presetKey;

    @NotBlank(message = "传输方式不能为空")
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

    public String getPresetKey() {
        return presetKey;
    }

    public void setPresetKey(String presetKey) {
        this.presetKey = presetKey;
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
