package com.verbot.task.dto.request;

import com.verbot.task.dto.Attachment;

import jakarta.validation.constraints.NotBlank;

import java.util.List;

/**
 * 会话内发消息请求体（2026-10-28）。
 *
 * <p>语义：在同一个聊天区里发一条提示词。服务端按会话最新一条任务的状态决定
 * 「续写」还是「新开一条」——用户只看到一个入口，不再由前端判断。</p>
 *
 * <p>agent_id / command_mode / workspace_path 仅在需要新开任务时必填（会话里还没有任务，
 * 或最新一条已经结束）。{@code content} 与 {@code inputType} 恒必填。</p>
 */
public class SessionMessageRequest {

    @NotBlank(message = "不能为空")
    private String content;

    @NotBlank(message = "不能为空")
    private String inputType;

    /** 新开任务时必填：执行该消息的 Agent。 */
    private Long agentId;

    /** 新开任务时必填：plan / goal。 */
    private String commandMode;

    /** 新开任务时所属项目（优先于 workspacePath）；未归档项目不能新建任务。 */
    private Long projectId;

    /** 新开任务时必填：任务工作区（传了 projectId 时由项目派生，客户端值仅作兼容）。 */
    private String workspacePath;

    private List<Attachment> attachments;

    /** 可选 token 预算；为空时取用户设置里的默认预算。 */
    private Integer tokenBudget;

    /**
     * 新开任务时的权限模式（P0 权限语义收敛）：
     * 空 = 新任务默认 workspace_write；等待输入续写（action=input）时服务端忽略该字段，
     * 沿用原任务权限，不继承上一任务的完全访问。
     */
    private String permissionMode;

    public String getContent() {
        return content;
    }

    public void setContent(String content) {
        this.content = content;
    }

    public String getInputType() {
        return inputType;
    }

    public void setInputType(String inputType) {
        this.inputType = inputType;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getCommandMode() {
        return commandMode;
    }

    public void setCommandMode(String commandMode) {
        this.commandMode = commandMode;
    }

    public Long getProjectId() {
        return projectId;
    }

    public void setProjectId(Long projectId) {
        this.projectId = projectId;
    }

    public String getWorkspacePath() {
        return workspacePath;
    }

    public void setWorkspacePath(String workspacePath) {
        this.workspacePath = workspacePath;
    }

    public List<Attachment> getAttachments() {
        return attachments;
    }

    public void setAttachments(List<Attachment> attachments) {
        this.attachments = attachments;
    }

    public Integer getTokenBudget() {
        return tokenBudget;
    }

    public void setTokenBudget(Integer tokenBudget) {
        this.tokenBudget = tokenBudget;
    }

    public String getPermissionMode() {
        return permissionMode;
    }

    public void setPermissionMode(String permissionMode) {
        this.permissionMode = permissionMode;
    }
}