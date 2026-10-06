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

    public void setAttachments(List<Attachment> attachments) {
        this.attachments = attachments;
    }
}