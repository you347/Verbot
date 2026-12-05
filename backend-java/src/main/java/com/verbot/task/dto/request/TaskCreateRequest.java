package com.verbot.task.dto.request;

import com.verbot.task.dto.Attachment;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

import java.util.List;

/**
 * 创建任务请求体，对应 {@code java-api.yaml#TaskCreateRequest}（文档 7.1）。
 *
 * <p>必填：agentId / inputText / inputType / commandMode。</p>
 *
 * <p>{@code workspacePath} 为<b>可选</b>（工作区选择卡）：空白表示「默认工作区」，
 * 由服务端在 {@code create} 时于默认根下懒创建 {@code yyyyMMdd-HHmmss-xxxx} 目录；
 * 非空白则先做「宿主 → 容器」映射与 {@code WorkspacePathGuard} 白名单校验。</p>
 */
public class TaskCreateRequest {

    @NotNull(message = "不能为空")
    private Long agentId;

    @NotBlank(message = "不能为空")
    private String inputText;

    @NotBlank(message = "不能为空")
    private String inputType;

    @NotBlank(message = "不能为空")
    private String commandMode;

    /**
     * 任务工作区（可选）。
     *
     * <p>空白 = 默认工作区（首次发送时由服务端创建）；非空白必须是宿主根/容器根/白名单内的目录，
     * 校验与映射见 {@code WorkspacePathResolver}。前端原生选择器得到的宿主路径应先走
     * {@code POST /api/v1/workspaces/resolve} 换成容器路径。</p>
     */
    private String workspacePath;

    private List<Attachment> attachments;

    /** 可选 token 预算；为空时取用户设置里的默认预算。 */
    private Integer tokenBudget;

    /**
     * 可选会话标识：同一聊天区的多轮任务传同一个值。
     *
     * <p>为空表示开启新会话，由服务端生成 UUID；传了但属于其他用户的会话会被拒绝。</p>
     */
    private String sessionId;

    /**
     * 可选权限模式（Qoder/Trae 式新建任务设置）：
     * {@code read_only / workspace_write / auto / danger_full_access}。
     * 空 = 沿用全局默认（Python {@code ag_permission_mode}，默认 workspace_write）。
     */
    private String permissionMode;

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getInputText() {
        return inputText;
    }

    public void setInputText(String inputText) {
        this.inputText = inputText;
    }

    public String getInputType() {
        return inputType;
    }

    public void setInputType(String inputType) {
        this.inputType = inputType;
    }

    public String getCommandMode() {
        return commandMode;
    }

    public void setCommandMode(String commandMode) {
        this.commandMode = commandMode;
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

    public Integer getTokenBudget() {
        return tokenBudget;
    }

    public void setTokenBudget(Integer tokenBudget) {
        this.tokenBudget = tokenBudget;
    }

    public void setAttachments(List<Attachment> attachments) {
        this.attachments = attachments;
    }

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }

    public String getPermissionMode() {
        return permissionMode;
    }

    public void setPermissionMode(String permissionMode) {
        this.permissionMode = permissionMode;
    }
}