package com.verbot.learning.dto;

/**
 * 按项拒绝结果（LA-1）。
 *
 * <p>{@code reason_code} 取值：NOT_FOUND / NOT_APPROVED / DELETED /
 * DELTA_OUT_OF_RANGE / UNSUPPORTED_MEMORY_TYPE / INVALID_MEMORY_TYPE。</p>
 */
public class LearningFeedbackRejectedItem {

    private Long memoryId;

    private String reasonCode;

    public LearningFeedbackRejectedItem() {
    }

    public LearningFeedbackRejectedItem(Long memoryId, String reasonCode) {
        this.memoryId = memoryId;
        this.reasonCode = reasonCode;
    }

    public Long getMemoryId() {
        return memoryId;
    }

    public void setMemoryId(Long memoryId) {
        this.memoryId = memoryId;
    }

    public String getReasonCode() {
        return reasonCode;
    }

    public void setReasonCode(String reasonCode) {
        this.reasonCode = reasonCode;
    }
}
