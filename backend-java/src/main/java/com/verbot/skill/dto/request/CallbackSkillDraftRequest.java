package com.verbot.skill.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import jakarta.validation.constraints.Size;

import java.util.List;

/**
 * Python Reflect 技能草案回调请求（LA-3 / LA-12，POST /api/v1/callback/skill-drafts）。
 */
public class CallbackSkillDraftRequest {

    /** 幂等键（可选；Python 回调自动注入 request_id）。 */
    private String requestId;

    private Long taskId;

    @Size(max = 36)
    private String runId;

    private Long userId;

    @NotNull
    @Positive
    private Long agentId;

    @NotBlank
    @Size(max = 80)
    private String name;

    @NotBlank
    @Size(max = 500)
    private String description;

    @Size(max = 500)
    private String triggerText;

    @NotBlank
    @Size(max = 2000)
    private String workflow;

    @Size(max = 8000)
    private String constraints;

    @Size(max = 20)
    private List<String> requiredTools;

    @NotEmpty
    @Size(max = 20)
    private List<@NotNull @Positive Long> evidenceTaskIds;

    public String getRequestId() { return requestId; }
    public void setRequestId(String requestId) { this.requestId = requestId; }
    public Long getTaskId() { return taskId; }
    public void setTaskId(Long taskId) { this.taskId = taskId; }
    public String getRunId() { return runId; }
    public void setRunId(String runId) { this.runId = runId; }
    public Long getUserId() { return userId; }
    public void setUserId(Long userId) { this.userId = userId; }
    public Long getAgentId() { return agentId; }
    public void setAgentId(Long agentId) { this.agentId = agentId; }
    public String getName() { return name; }
    public void setName(String name) { this.name = name; }
    public String getDescription() { return description; }
    public void setDescription(String description) { this.description = description; }
    public String getTriggerText() { return triggerText; }
    public void setTriggerText(String triggerText) { this.triggerText = triggerText; }
    public String getWorkflow() { return workflow; }
    public void setWorkflow(String workflow) { this.workflow = workflow; }
    public String getConstraints() { return constraints; }
    public void setConstraints(String constraints) { this.constraints = constraints; }
    public List<String> getRequiredTools() { return requiredTools; }
    public void setRequiredTools(List<String> requiredTools) { this.requiredTools = requiredTools; }
    public List<Long> getEvidenceTaskIds() { return evidenceTaskIds; }
    public void setEvidenceTaskIds(List<Long> evidenceTaskIds) { this.evidenceTaskIds = evidenceTaskIds; }
}
