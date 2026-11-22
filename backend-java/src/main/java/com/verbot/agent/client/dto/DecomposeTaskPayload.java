package com.verbot.agent.client.dto;

import java.util.List;

/**
 * 自动拆解请求体（Java -> Python 内部端点 {@code POST /api/v1/tasks/decompose}，WB-7A）。
 *
 * <p>字段与 {@code python-internal.yaml} 的未冻结扩展保持一致（卡 §3.2）：
 * 父任务输入 + 当前用户 Agent 简目 + 上限 + 可选补充要求。
 * <b>不携带</b> API key / 密钥 / 工作区文件正文。</p>
 */
public class DecomposeTaskPayload {

    private Long parentTaskId;

    private Long userId;

    private String inputText;

    private String workspacePath;

    private Integer maxSubtasks;

    private String instruction;

    private List<DecomposeAgentPayload> agents;

    public Long getParentTaskId() {
        return parentTaskId;
    }

    public void setParentTaskId(Long parentTaskId) {
        this.parentTaskId = parentTaskId;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getInputText() {
        return inputText;
    }

    public void setInputText(String inputText) {
        this.inputText = inputText;
    }

    public String getWorkspacePath() {
        return workspacePath;
    }

    public void setWorkspacePath(String workspacePath) {
        this.workspacePath = workspacePath;
    }

    public Integer getMaxSubtasks() {
        return maxSubtasks;
    }

    public void setMaxSubtasks(Integer maxSubtasks) {
        this.maxSubtasks = maxSubtasks;
    }

    public String getInstruction() {
        return instruction;
    }

    public void setInstruction(String instruction) {
        this.instruction = instruction;
    }

    public List<DecomposeAgentPayload> getAgents() {
        return agents;
    }

    public void setAgents(List<DecomposeAgentPayload> agents) {
        this.agents = agents;
    }
}