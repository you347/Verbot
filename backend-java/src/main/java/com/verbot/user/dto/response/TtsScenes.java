package com.verbot.user.dto.response;

/**
 * 播报场景开关，对应 {@code contracts/openapi/java-api.yaml#TtsScenes}（文档 3.1）。
 *
 * <p>命名说明：Java 字段保持 camelCase，对外由 Jackson 全局 snake_case 映射输出
 * （如 {@code waitingInput} → {@code waiting_input}）。</p>
 *
 * <p>更新语义：作为 {@code PUT /api/v1/users/settings} 的子字段时支持部分更新，
 * Service 层按子字段合并进已存储的 JSON。</p>
 */
public class TtsScenes {

    /** 出错时是否播报。 */
    private Boolean error;

    /** 等待用户输入时是否播报。 */
    private Boolean waitingInput;

    /** 任务完成时是否播报。 */
    private Boolean done;

    /** 状态变化时是否播报。 */
    private Boolean statusChange;

    public Boolean getError() {
        return error;
    }

    public void setError(Boolean error) {
        this.error = error;
    }

    public Boolean getWaitingInput() {
        return waitingInput;
    }

    public void setWaitingInput(Boolean waitingInput) {
        this.waitingInput = waitingInput;
    }

    public Boolean getDone() {
        return done;
    }

    public void setDone(Boolean done) {
        this.done = done;
    }

    public Boolean getStatusChange() {
        return statusChange;
    }

    public void setStatusChange(Boolean statusChange) {
        this.statusChange = statusChange;
    }
}