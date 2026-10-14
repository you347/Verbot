package com.verbot.agent.dto.response;

import java.util.List;
import java.util.Map;

/**
 * 结构化 Agent 定义草稿，对应 {@code java-api.yaml#AgentDraftDefinition}（M1-B）。
 *
 * <p>字段与 M1-B 提示词输出契约一致：{@code name, duty, capabilities[], boundaries,
 * tools[], memory_scope, comm_permissions, io_schema, done_conditions, error_policy}。
 * 仅草稿、不落库；前端预览/编辑后再调用 {@code POST /api/v1/agents} 保存。</p>
 */
public class AgentDraftDefinition {

    /** Agent 名称建议（对应 agent_configs.name，≤50 字）。 */
    private String name;

    /** 身份职能描述（对应 agent_configs.role_description）。 */
    private String duty;

    /** 能力列表（能力标签）。 */
    private List<String> capabilities;

    /** 职责边界 / 禁止事项。 */
    private List<String> boundaries;

    /** 建议使用的工具 / Skill 编码。 */
    private List<String> tools;

    /** 记忆范围（如 private/shared/none）。 */
    private String memoryScope;

    /** 通信权限（谁可向本 Agent 请求、本 Agent 可向谁请求；JSON 对象）。 */
    private Map<String, Object> commPermissions;

    /** 输入/输出 JSON Schema。 */
    private AgentDraftIOSchema ioSchema;

    /** 完成条件。 */
    private List<String> doneConditions;

    /** 错误处理策略。 */
    private String errorPolicy;

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getDuty() {
        return duty;
    }

    public void setDuty(String duty) {
        this.duty = duty;
    }

    public List<String> getCapabilities() {
        return capabilities;
    }

    public void setCapabilities(List<String> capabilities) {
        this.capabilities = capabilities;
    }

    public List<String> getBoundaries() {
        return boundaries;
    }

    public void setBoundaries(List<String> boundaries) {
        this.boundaries = boundaries;
    }

    public List<String> getTools() {
        return tools;
    }

    public void setTools(List<String> tools) {
        this.tools = tools;
    }

    public String getMemoryScope() {
        return memoryScope;
    }

    public void setMemoryScope(String memoryScope) {
        this.memoryScope = memoryScope;
    }

    public Map<String, Object> getCommPermissions() {
        return commPermissions;
    }

    public void setCommPermissions(Map<String, Object> commPermissions) {
        this.commPermissions = commPermissions;
    }

    public AgentDraftIOSchema getIoSchema() {
        return ioSchema;
    }

    public void setIoSchema(AgentDraftIOSchema ioSchema) {
        this.ioSchema = ioSchema;
    }

    public List<String> getDoneConditions() {
        return doneConditions;
    }

    public void setDoneConditions(List<String> doneConditions) {
        this.doneConditions = doneConditions;
    }

    public String getErrorPolicy() {
        return errorPolicy;
    }

    public void setErrorPolicy(String errorPolicy) {
        this.errorPolicy = errorPolicy;
    }
}