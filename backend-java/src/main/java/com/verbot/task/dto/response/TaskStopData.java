package com.verbot.task.dto.response;

import java.time.LocalDateTime;

/**
 * 停止任务响应 data，对应 {@code java-api.yaml} stop（文档 7.4）。
 *
 * <p>R-07 stop 确认语义：{@code stop_requested_at} 在进入 stop 时写；
 * {@code stop_confirmed_at} 只在 Python 明确确认后非空；{@code stop_error}
 * 记录 best-effort 失败原因。三个字段不互相冒充（不伪造成功）。</p>
 */
public class TaskStopData {

    private Long taskId;

    private String status;

    private LocalDateTime completedAt;

    private String message;

    /** 停止请求时间（进入 stop 即写）。 */
    private LocalDateTime stopRequestedAt;

    /** Python 确认停止时间；null=未确认（调用失败或异步未回执）。 */
    private LocalDateTime stopConfirmedAt;

    /** 停止失败原因；null=无失败记录。 */
    private String stopError;

    /**
     * {@link #stopError} 的人类可读解释（additive）；stop_error 为 null 时也为 null。
     * 保留 stop_error 机器码不变，前端/断言可继续按机器码判断。
     */
    private String humanMessage;

    public TaskStopData() {
    }

    public TaskStopData(Long taskId, String status, LocalDateTime completedAt, String message) {
        this(taskId, status, completedAt, message, null, null, null);
    }

    public TaskStopData(Long taskId, String status, LocalDateTime completedAt, String message,
                        LocalDateTime stopRequestedAt, LocalDateTime stopConfirmedAt, String stopError) {
        this.taskId = taskId;
        this.status = status;
        this.completedAt = completedAt;
        this.message = message;
        this.stopRequestedAt = stopRequestedAt;
        this.stopConfirmedAt = stopConfirmedAt;
        this.stopError = stopError;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public LocalDateTime getCompletedAt() {
        return completedAt;
    }

    public void setCompletedAt(LocalDateTime completedAt) {
        this.completedAt = completedAt;
    }

    public String getMessage() {
        return message;
    }

    public void setMessage(String message) {
        this.message = message;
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

    public String getHumanMessage() {
        return humanMessage;
    }

    public void setHumanMessage(String humanMessage) {
        this.humanMessage = humanMessage;
    }
}