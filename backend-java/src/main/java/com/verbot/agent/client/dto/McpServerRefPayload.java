package com.verbot.agent.client.dto;

import java.util.List;
import java.util.Map;

/**
 * 下发 Python 的单个 MCP 服务器配置（python-internal.yaml#McpServerRef）。
 *
 * <p>安全说明：{@code env}/{@code headers} 为 Java 解密后的<b>明文</b>，仅用于启动子进程/建连；
 * <b>禁止</b>写日志、禁止出现在事件 payload 或任何对外响应中。</p>
 */
public class McpServerRefPayload {

    private String name;

    private String transport;

    private String command;

    private List<String> args;

    private String url;

    private Map<String, String> env;

    private Map<String, String> headers;

    private List<String> allowedTools;

    public McpServerRefPayload() {
    }

    public McpServerRefPayload(String name, String transport, String command, List<String> args,
                               String url, Map<String, String> env, Map<String, String> headers,
                               List<String> allowedTools) {
        this.name = name;
        this.transport = transport;
        this.command = command;
        this.args = args;
        this.url = url;
        this.env = env;
        this.headers = headers;
        this.allowedTools = allowedTools;
    }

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
}
