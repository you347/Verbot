package com.verbot.task.dto.response;

import com.verbot.task.dto.Attachment;

import java.time.LocalDateTime;
import com.verbot.task.dto.TaskPlanStep;

import java.util.List;

/**
 * 任务详情，对应 {@code java-api.yaml#TaskDetail}（文档 7.8）。
 */
public class TaskDetail {

    private Long id;

    private Long agentId;

    private String title;

    private String inputText;

    private String inputType;

    private String commandMode;

    private String status;

    /** 会话标识：同一聊天区的多轮任务共用；为空表示独立任务。 */
    private String sessionId;

    private String workspacePath;

    private List<Attachment> attachments;

    private String resultSummary;

    private String errorMessage;

    private Integer retryCount;

    /** 是否置顶（侧边栏任务管理） */
    private Boolean pinned;

    public Boolean getPinned() {
        return pinned;
    }

    public void setPinned(Integer pinned) {
        this.pinned = pinned != null && pinned != 0;
    }

    public void setPinned(Boolean pinned) {
        this.pinned = pinned;
    }

    private Long parentTaskId;

    private LocalDateTime startedAt;

    private LocalDateTime completedAt;

    private List<TaskStepData> steps;

    /** 已确认的计划步骤（plan 模式；null 表示无计划）。 */
    private List<TaskPlanStep> planSteps;

    /** token 预算（null = 不限制）。 */
    private Integer tokenBudget;

    /** 本任务已消耗 token（来自 llm_usage 汇总，用于预算进度条）。 */
    private Long tokensUsed;

    /** 是否因超出预算而停止（前端据此区分"等待输入"与"预算叫停"）。 */
    private Boolean budgetExceeded;

    /** 关联授权 ID（P5/V3，只读）。 */
    private Long mandateId;

    /** 阶段投影（P5/V6，只读、不落库；取值见 {@code TaskStageService}）。 */
    private String stage;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getTitle() {
        return title;
    }

    public void setTitle(String title) {
        this.title = title;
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

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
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

    public String getResultSummary() {
        return resultSummary;
    }

    public void setResultSummary(String resultSummary) {
        this.resultSummary = resultSummary;
    }

    public String getErrorMessage() {
        return errorMessage;
    }

    public void setErrorMessage(String errorMessage) {
        this.errorMessage = errorMessage;
    }

    public Integer getRetryCount() {
        return retryCount;
    }

    public void setRetryCount(Integer retryCount) {
        this.retryCount = retryCount;
    }

    public Long getParentTaskId() {
        return parentTaskId;
    }

    public void setParentTaskId(Long parentTaskId) {
        this.parentTaskId = parentTaskId;
    }

    public LocalDateTime getStartedAt() {
        return startedAt;
    }

    public void setStartedAt(LocalDateTime startedAt) {
        this.startedAt = startedAt;
    }

    public LocalDateTime getCompletedAt() {
        return completedAt;
    }

    public void setCompletedAt(LocalDateTime completedAt) {
        this.completedAt = completedAt;
    }

    public List<TaskStepData> getSteps() {
        return steps;
    }

    public void setSteps(List<TaskStepData> steps) {
        this.steps = steps;
    }

    public List<TaskPlanStep> getPlanSteps() {
        return planSteps;
    }

    public void setPlanSteps(List<TaskPlanStep> planSteps) {
        this.planSteps = planSteps;
    }

    public Integer getTokenBudget() {
        return tokenBudget;
    }

    public void setTokenBudget(Integer tokenBudget) {
        this.tokenBudget = tokenBudget;
    }

    public Long getTokensUsed() {
        return tokensUsed;
    }

    public void setTokensUsed(Long tokensUsed) {
        this.tokensUsed = tokensUsed;
    }

    public Boolean getBudgetExceeded() {
        return budgetExceeded;
    }

    public void setBudgetExceeded(Boolean budgetExceeded) {
        this.budgetExceeded = budgetExceeded;
    }

    public Long getMandateId() {
        return mandateId;
    }

    public void setMandateId(Long mandateId) {
        this.mandateId = mandateId;
    }

    public String getStage() {
        return stage;
    }

    public void setStage(String stage) {
        this.stage = stage;
    }
}