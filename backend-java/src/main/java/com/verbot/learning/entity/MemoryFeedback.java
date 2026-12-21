package com.verbot.learning.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * 记忆反馈审计账本（表 {@code memory_feedback}，LA-1，只追加）。
 *
 * <p>Java 唯一写者；payload/审计行只存枚举、ID、delta 与效用快照，禁止记忆正文。</p>
 */
@TableName("memory_feedback")
public class MemoryFeedback {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long userId;

    private Long taskId;

    private String runId;

    private Long agentId;

    /** agent_memory / global_memory。 */
    private String memoryType;

    private Long memoryId;

    /** §5.1 信号枚举。 */
    private String signal;

    /** Python 计算并经 Java 校验的 delta（[-0.3, 0.3]）。 */
    private BigDecimal delta;

    /** 应用后效用分快照。 */
    private BigDecimal utilityAfter;

    private LocalDateTime createdAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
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

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getMemoryType() {
        return memoryType;
    }

    public void setMemoryType(String memoryType) {
        this.memoryType = memoryType;
    }

    public Long getMemoryId() {
        return memoryId;
    }

    public void setMemoryId(Long memoryId) {
        this.memoryId = memoryId;
    }

    public String getSignal() {
        return signal;
    }

    public void setSignal(String signal) {
        this.signal = signal;
    }

    public BigDecimal getDelta() {
        return delta;
    }

    public void setDelta(BigDecimal delta) {
        this.delta = delta;
    }

    public BigDecimal getUtilityAfter() {
        return utilityAfter;
    }

    public void setUtilityAfter(BigDecimal utilityAfter) {
        this.utilityAfter = utilityAfter;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }
}
