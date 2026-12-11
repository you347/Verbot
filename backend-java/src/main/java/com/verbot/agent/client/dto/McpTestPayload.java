package com.verbot.agent.client.dto;

import java.util.List;
import java.util.Map;

/**
 * MCP 连接测试请求体（Python 内部接口 {@code POST /api/v1/mcp/test}）。
 *
 * <p>安全说明：{@code env}/{@code headers} 为解密后的明文，仅用于本次建连测试，
 * <b>禁止</b>写日志。</p>
 */
public class McpTestPayload {

    private String name;

    private String transport;

    private String command;

    private List<String> args;

    private String url;

    private Map<String, String> env;

    private Map<String, String> headers;

    public McpTestPayload() {
    }

    public McpTestPayload(String name, String transport, String command, List<String> args,
                          String url, Map<String, String> env, Map<String, String> headers) {
        this.name = name;
        this.transport = transport;
        this.command = command;
        this.args = args;
        this.url = url;
        this.env = env;
        this.headers = headers;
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
}
