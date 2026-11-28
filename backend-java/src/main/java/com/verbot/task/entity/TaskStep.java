package com.verbot.task.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 任务执行步骤实体，映射表 {@code task_steps}。
 *
 * <p>步骤由 Python 回调（{@code /api/v1/callback/**}）写入，属 T9 范围；
 * 本模块负责读取以组装任务详情时间线，并在 execute 时写入初始步骤。</p>
 */
@TableName("task_steps")
public class TaskStep {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long taskId;

    /**
     * 来源运行 ID（{@code task_runs.run_id}；R-07 引入）。
     *
     * <p>重试不覆盖历史：同一 {@code task_id} 的不同 run 各自持有独立步骤，
     * 唯一键为 {@code (task_id, run_id, step_order)}。历史/legacy 行为 {@code null}
     * （不伪造；MySQL 唯一索引对 NULL 不判重）。</p>
     */
    private String runId;

    /** 父步骤 ID（分层/嵌套；NULL 为顶层，P2.7 引入）。 */
    private Long parentStepId;

    private Integer stepOrder;

    private String description;

    /** 步骤类型：search/action/subaction/deadend/running/finish（P2.7 引入）。 */
    private String stepType;

    private String toolUsed;

    private String inputParams;

    private String outputResult;

    /** 步骤标签 JSON（文件/来源，如 [{"icon":"ts","label":"router.ts"}]，P2.7 引入）。 */
    private String tags;

    private String status;

    private Integer durationMs;

    private LocalDateTime createdAt;

    private LocalDateTime startedAt;

    private LocalDateTime completedAt;

    private LocalDateTime updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public Long getParentStepId() {
        return parentStepId;
    }

    public void setParentStepId(Long parentStepId) {
        this.parentStepId = parentStepId;
    }

    public Integer getStepOrder() {
        return stepOrder;
    }

    public void setStepOrder(Integer stepOrder) {
        this.stepOrder = stepOrder;
    }

    public String getDescription() {
        return description;
    }

    public void setDescription(String description) {
        this.description = description;
    }

    public String getStepType() {
        return stepType;
    }

    public void setStepType(String stepType) {
        this.stepType = stepType;
    }

    public String getToolUsed() {
        return toolUsed;
    }

    public void setToolUsed(String toolUsed) {
        this.toolUsed = toolUsed;
    }

    public String getInputParams() {
        return inputParams;
    }

    public void setInputParams(String inputParams) {
        this.inputParams = inputParams;
    }

    public String getOutputResult() {
        return outputResult;
    }

    public void setOutputResult(String outputResult) {
        this.outputResult = outputResult;
    }

    public String getTags() {
        return tags;
    }

    public void setTags(String tags) {
        this.tags = tags;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public Integer getDurationMs() {
        return durationMs;
    }

    public void setDurationMs(Integer durationMs) {
        this.durationMs = durationMs;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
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

    public LocalDateTime getUpdatedAt() {
        return updatedAt;
    }

    public void setUpdatedAt(LocalDateTime updatedAt) {
        this.updatedAt = updatedAt;
    }
}