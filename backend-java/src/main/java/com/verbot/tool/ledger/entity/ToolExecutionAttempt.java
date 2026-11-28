package com.verbot.tool.ledger.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 工具执行账本实体：每次实际尝试，映射表 {@code tool_execution_attempts}（C3-J · C3-C 契约）。
 *
 * <p>{@code (execution_id, attempt_no)} UNIQUE：同一逻辑执行同一序号只允许一行；
 * {@code attempt_no} 从 1 起。attempt 状态只承载 {@code running/succeeded/failed/unknown}
 * （不承载 {@code retry_wait}）。旧 attempt 的迟到回写由 Service 条件更新拒绝。</p>
 */
@TableName("tool_execution_attempts")
public class ToolExecutionAttempt {

    @TableId(type = IdType.INPUT)
    private String attemptId;

    private String executionId;

    private Integer attemptNo;

    private String state;

    private String workerId;

    private String fencingToken;

    private LocalDateTime startedAt;

    private LocalDateTime finishedAt;

    private Integer durationMs;

    private String errorClass;

    private String resultRef;

    public String getAttemptId() {
        return attemptId;
    }

    public void setAttemptId(String attemptId) {
        this.attemptId = attemptId;
    }

    public String getExecutionId() {
        return executionId;
    }

    public void setExecutionId(String executionId) {
        this.executionId = executionId;
    }

    public Integer getAttemptNo() {
        return attemptNo;
    }

    public void setAttemptNo(Integer attemptNo) {
        this.attemptNo = attemptNo;
    }

    public String getState() {
        return state;
    }

    public void setState(String state) {
        this.state = state;
    }

    public String getWorkerId() {
        return workerId;
    }

    public void setWorkerId(String workerId) {
        this.workerId = workerId;
    }

    public String getFencingToken() {
        return fencingToken;
    }

    public void setFencingToken(String fencingToken) {
        this.fencingToken = fencingToken;
    }

    public LocalDateTime getStartedAt() {
        return startedAt;
    }

    public void setStartedAt(LocalDateTime startedAt) {
        this.startedAt = startedAt;
    }

    public LocalDateTime getFinishedAt() {
        return finishedAt;
    }

    public void setFinishedAt(LocalDateTime finishedAt) {
        this.finishedAt = finishedAt;
    }

    public Integer getDurationMs() {
        return durationMs;
    }

    public void setDurationMs(Integer durationMs) {
        this.durationMs = durationMs;
    }

    public String getErrorClass() {
        return errorClass;
    }

    public void setErrorClass(String errorClass) {
        this.errorClass = errorClass;
    }

    public String getResultRef() {
        return resultRef;
    }

    public void setResultRef(String resultRef) {
        this.resultRef = resultRef;
    }
}