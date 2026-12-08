package com.verbot.task.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 任务实体，映射表 {@code tasks}。
 *
 * <p>依据契约：{@code database/schema.sql} tasks 表、
 * {@code contracts/openapi/java-api.yaml} 第七节（tag: task）。</p>
 *
 * <p>状态说明：{@code status} 取值 created/planning/executing/waiting_input/done/error/retrying/cancelled
 * （与 Python 五态 idle/running/waiting_input/error/done 的映射见执行报告）。</p>
 */
@TableName("tasks")
public class Task {

    @TableId(type = IdType.AUTO)
    private Long id;

    /**
     * 会话标识：同一聊天区的多轮任务共用（2026-10-28）。
     *
     * <p>一个 session 在前端就是一个侧栏条目；为空表示独立任务。</p>
     */
    private String sessionId;

    private Long userId;

    private Long agentId;

    private String title;

    private String inputText;

    private String inputType;

    private String commandMode;

    /** 任务级权限模式（read_only/workspace_write/auto/danger_full_access；null=旧任务/未指定）。 */
    private String permissionMode;

    private String workspacePath;

    private String attachments;

    /** 已确认的计划步骤（JSON 数组字符串；plan 模式生成，null 表示无计划）。 */
    private String planSteps;

    /** 计划规范化 SHA-256（R-02；小写 hex；null=无计划/旧任务，确认时跳过校验）。 */
    private String planHash;

    /** 计划版本（R-02；每次生成/编辑 +1，与 plan_hash 同源更新）。 */
    private Integer planVersion;

    /** token 预算（null = 不限制）。达 80% 提示，达 100% 停止。 */
    private Integer tokenBudget;

    /** 是否因超出预算而停止（0/1）。 */
    private Boolean budgetExceeded;

    private String status;

    private String resultSummary;

    private String errorMessage;

    /** 用户发起停止请求的时间（R-07：进入 stop 即写；与"已确认"分离）。 */
    private LocalDateTime stopRequestedAt;

    /** Python 确认停止的时间（R-07：仅成功确认后写，best-effort 不伪造）。 */
    private LocalDateTime stopConfirmedAt;

    /** 停止失败原因（R-07；成功时为 null，列宽 255）。 */
    private String stopError;

    private Integer retryCount;

    /** 是否置顶：0-否 1-是（侧边栏任务管理，2026-10-17） */
    private Integer pinned;

    /** 软删除标记：0-正常 1-已删除（侧边栏任务管理，2026-10-17） */
    private Integer isDeleted;

    private Long parentTaskId;

    private LocalDateTime startedAt;

    private LocalDateTime completedAt;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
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

    public String getPermissionMode() {
        return permissionMode;
    }

    public void setPermissionMode(String permissionMode) {
        this.permissionMode = permissionMode;
    }

    public String getWorkspacePath() {
        return workspacePath;
    }

    public void setWorkspacePath(String workspacePath) {
        this.workspacePath = workspacePath;
    }

    public String getAttachments() {
        return attachments;
    }

    public void setAttachments(String attachments) {
        this.attachments = attachments;
    }

    public String getPlanSteps() {
        return planSteps;
    }

    public void setPlanSteps(String planSteps) {
        this.planSteps = planSteps;
    }

    public String getPlanHash() {
        return planHash;
    }

    public void setPlanHash(String planHash) {
        this.planHash = planHash;
    }

    public Integer getPlanVersion() {
        return planVersion;
    }

    public void setPlanVersion(Integer planVersion) {
        this.planVersion = planVersion;
    }

    public Integer getTokenBudget() {
        return tokenBudget;
    }

    public void setTokenBudget(Integer tokenBudget) {
        this.tokenBudget = tokenBudget;
    }

    public Boolean getBudgetExceeded() {
        return budgetExceeded;
    }

    public void setBudgetExceeded(Boolean budgetExceeded) {
        this.budgetExceeded = budgetExceeded;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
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

    public LocalDateTime getStopRequestedAt() {
        return stopRequestedAt;
    }

    public void setStopRequestedAt(LocalDateTime stopRequestedAt) {
        this.stopRequestedAt = stopRequestedAt;
    }

    public LocalDateTime getStopConfirmedAt() {
        return stopConfirmedAt;
    }

    public void setStopConfirmedAt(LocalDateTime stopConfirmedAt) {
        this.stopConfirmedAt = stopConfirmedAt;
    }

    public String getStopError() {
        return stopError;
    }

    public void setStopError(String stopError) {
        this.stopError = stopError;
    }

    public Integer getRetryCount() {
        return retryCount;
    }

    public void setRetryCount(Integer retryCount) {
        this.retryCount = retryCount;
    }

    public Integer getPinned() {
        return pinned;
    }

    public void setPinned(Integer pinned) {
        this.pinned = pinned;
    }

    public Integer getIsDeleted() {
        return isDeleted;
    }

    public void setIsDeleted(Integer isDeleted) {
        this.isDeleted = isDeleted;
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

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public LocalDateTime getUpdatedAt() {
        return updatedAt;
    }

    public void setUpdatedAt(LocalDateTime updatedAt) {
        this.updatedAt = updatedAt;
    }
}