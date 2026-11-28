package com.verbot.autonomy.outbox.dto;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 内部回写投递失败请求（{@code InternalAutonomyOutboxMarkFailedRequest}）。
 *
 * <p>{@code error_message} 必须是脱敏摘要（≤512，禁止正文/宿主路径）；
 * {@code retryable=false} 直接进入死信；{@code retry_after_seconds} 为退避秒数提示
 * （缺省由 Java 指数退避计算）。</p>
 */
public class InternalAutonomyOutboxMarkFailedRequest {

    @NotBlank(message = "error_message 不能为空")
    @Size(max = 512, message = "error_message 长度不能超过 512 个字符")
    private String errorMessage;

    private Boolean retryable;

    @Min(value = 0, message = "retry_after_seconds 不能为负数")
    @Max(value = 86400, message = "retry_after_seconds 不能超过 86400")
    private Integer retryAfterSeconds;

    public String getErrorMessage() {
        return errorMessage;
    }

    public void setErrorMessage(String errorMessage) {
        this.errorMessage = errorMessage;
    }

    public Boolean getRetryable() {
        return retryable;
    }

    public void setRetryable(Boolean retryable) {
        this.retryable = retryable;
    }

    public Integer getRetryAfterSeconds() {
        return retryAfterSeconds;
    }

    public void setRetryAfterSeconds(Integer retryAfterSeconds) {
        this.retryAfterSeconds = retryAfterSeconds;
    }
}