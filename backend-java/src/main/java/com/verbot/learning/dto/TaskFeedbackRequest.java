package com.verbot.learning.dto;

/**
 * 任务显式「有用 / 没用」评价请求（LA-11 / D1）。
 *
 * <p>{@code POST /api/v1/tasks/{task_id}/feedback}；body {@code {"useful": true|false}}。</p>
 */
public class TaskFeedbackRequest {

    /** true=有用（explicit_positive）/ false=没用（explicit_negative）。 */
    private Boolean useful;

    public Boolean getUseful() {
        return useful;
    }

    public void setUseful(Boolean useful) {
        this.useful = useful;
    }
}
