package com.verbot.agent.dto.response;

import java.util.List;
import java.util.Map;

/**
 * 候选 Agent 项（M1-A 注册表只读查询结果）。
 *
 * <p>用途：按「可提供的信息类型」（{@code info_types}）与「能力标签」（{@code capability_tags}）
 * 筛选出可承接请求的候选 Agent，供通信中心选择接收方。</p>
 *
 * <p>设计说明：</p>
 * <ul>
 *   <li>刻意<b>不</b>包含 {@code system_prompt} / {@code capability_contract} —— 候选筛选只需
 *       标签与信息类型，避免每次通信读全量角色提示词（任务书 M1-A 已知陷阱②）；</li>
 *   <li>能力元数据在实体中以 {@code String}（JSON 文本）存储，本 DTO 按契约类型
 *       （{@code array<string>} / {@code object}）反序列化，不建强类型 Schema 模型
 *       （任务书 M1-A 已知陷阱①：勿强类型化过度）。</li>
 * </ul>
 */
public class AgentCandidate {

    private Long id;

    private String name;

    private String roleDescription;

    private String status;

    private Long workspaceId;

    /** 能力标签（string 数组）。 */
    private List<String> capabilityTags;

    /** 可提供的信息类型（string 数组）。 */
    private List<String> infoTypes;

    /** 通信权限策略（object）。 */
    private Map<String, Object> commPermissions;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getRoleDescription() {
        return roleDescription;
    }

    public void setRoleDescription(String roleDescription) {
        this.roleDescription = roleDescription;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public Long getWorkspaceId() {
        return workspaceId;
    }

    public void setWorkspaceId(Long workspaceId) {
        this.workspaceId = workspaceId;
    }

    public List<String> getCapabilityTags() {
        return capabilityTags;
    }

    public void setCapabilityTags(List<String> capabilityTags) {
        this.capabilityTags = capabilityTags;
    }

    public List<String> getInfoTypes() {
        return infoTypes;
    }

    public void setInfoTypes(List<String> infoTypes) {
        this.infoTypes = infoTypes;
    }

    public Map<String, Object> getCommPermissions() {
        return commPermissions;
    }

    public void setCommPermissions(Map<String, Object> commPermissions) {
        this.commPermissions = commPermissions;
    }
}