package com.verbot.task.dto.request;

import com.verbot.task.dto.Attachment;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

import java.util.List;

/**
 * 创建任务请求体，对应 {@code java-api.yaml#TaskCreateRequest}（文档 7.1）。
 *
 * <p>必填：agentId / inputText / inputType / commandMode / workspacePath。</p>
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

    @NotBlank(message = "不能为空")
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
}