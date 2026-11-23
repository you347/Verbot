package com.verbot.task.dto;

import java.util.List;

/**
 * Java → Python 团队方案内部请求体（WB-14，{@code POST /api/v1/internal/tasks/{id}/team-plan}）。
 *
 * <p>只承载「父任务输入 + 当前用户 Agent 简目 + 父剩余预算 + 可选补充要求」；
 * <b>不含</b> API key / system_prompt / 工作区文件内容（与 Stage A decompose 同口径）。
 * 序列化由容器内 {@code ObjectMapper}（snake_case）完成。</p>
 */
public class TeamPlanPythonPayload {

    private Long parentTaskId;

    private Long userId;

    private String inputText;

    private String workspacePath;

    /** 父剩余 token 预算（null = 父任务不限额）。 */
    private Long remainingBudget;

    private String instruction;

    private List<TeamPlanAgentPayload> agents;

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

    public Long getRemainingBudget() {
        return remainingBudget;
    }

    public void setRemainingBudget(Long remainingBudget) {
        this.remainingBudget = remainingBudget;
    }

    public String getInstruction() {
        return instruction;
    }

    public void setInstruction(String instruction) {
        this.instruction = instruction;
    }

    public List<TeamPlanAgentPayload> getAgents() {
        return agents;
    }

    public void setAgents(List<TeamPlanAgentPayload> agents) {
        this.agents = agents;
    }

    /** Agent 简目项（id/name/description/skills；不含密钥）。 */
    public static class TeamPlanAgentPayload {

        private Long agentId;

        private String name;

        private String description;

        private List<String> skills;

        public TeamPlanAgentPayload() {
        }

        public TeamPlanAgentPayload(Long agentId, String name, String description,
                                    List<String> skills) {
            this.agentId = agentId;
            this.name = name;
            this.description = description;
            this.skills = skills;
        }

        public Long getAgentId() {
            return agentId;
        }

        public void setAgentId(Long agentId) {
            this.agentId = agentId;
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

        public List<String> getSkills() {
            return skills;
        }

        public void setSkills(List<String> skills) {
            this.skills = skills;
        }
    }
}