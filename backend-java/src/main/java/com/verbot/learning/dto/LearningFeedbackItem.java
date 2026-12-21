package com.verbot.learning.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import jakarta.validation.constraints.Size;

import java.math.BigDecimal;

/**
 * 单条记忆反馈（LA-1，POST /api/v1/callback/learning/feedback）。
 *
 * <p>字段 camelCase，由全局 Jackson snake_case 映射为 {@code memory_type / memory_id / delta}。</p>
 */
public class LearningFeedbackItem {

    @NotBlank
    @Size(max = 20)
    private String memoryType;

    @NotNull
    @Positive
    private Long memoryId;

    @NotNull
    private BigDecimal delta;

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

    public BigDecimal getDelta() {
        return delta;
    }

    public void setDelta(BigDecimal delta) {
        this.delta = delta;
    }
}
