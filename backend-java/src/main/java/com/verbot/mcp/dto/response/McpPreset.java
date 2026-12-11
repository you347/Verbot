package com.verbot.mcp.dto.response;

import java.util.List;

/**
 * 内置 MCP 服务器模板（java-api.yaml#McpPreset），仅用于前端渲染「添加服务器」表单。
 */
public class McpPreset {

    /** 模板键：gitee / qqmail。 */
    private String key;

    private String name;

    private String description;

    private String transport;

    private String command;

    private List<String> args;

    private List<McpPresetEnvField> envFields;

    private String url;

    public McpPreset() {
    }

    public McpPreset(String key, String name, String description, String transport,
                     String command, List<String> args, List<McpPresetEnvField> envFields,
                     String url) {
        this.key = key;
        this.name = name;
        this.description = description;
        this.transport = transport;
        this.command = command;
        this.args = args;
        this.envFields = envFields;
        this.url = url;
    }

    public String getKey() {
        return key;
    }

    public void setKey(String key) {
        this.key = key;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getDescription() {
        return description;
    }

    public void setDescription(String description) {
        this.description = description;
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

    public List<McpPresetEnvField> getEnvFields() {
        return envFields;
    }

    public void setEnvFields(List<McpPresetEnvField> envFields) {
        this.envFields = envFields;
    }

    public String getUrl() {
        return url;
    }

    public void setUrl(String url) {
        this.url = url;
    }
}
