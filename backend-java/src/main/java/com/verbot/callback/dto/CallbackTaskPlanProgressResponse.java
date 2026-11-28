package com.verbot.callback.dto;

import com.fasterxml.jackson.annotation.JsonInclude;

/**
 * 计划执行对账回调响应体（R-02J2），对应
 * {@code java-api.yaml#CallbackTaskPlanProgressResponse.data}。
 *
 * <p>{@code upserted} 为本次请求**处理（插入或更新）的步骤行数**，不是数据库
 * affected rows：同一批重放仍返回相同值，便于 Python 侧做 best-effort 校验。</p>
 *
 * <p>类级 {@code @JsonInclude(ALWAYS)}：全局配置为 {@code non_null}，但契约要求
 * legacy（{@code run_id=null}）时也显式输出 {@code run_id: null}。</p>
 */
@JsonInclude(JsonInclude.Include.ALWAYS)
public class CallbackTaskPlanProgressResponse {

    private Long taskId;

    /** 实际落库的 run 维度；请求传空时为 null（legacy）。 */
    private String runId;

    /** 本次处理（插入或更新）的步骤行数。 */
    private int upserted;

    public CallbackTaskPlanProgressResponse() {
    }

    public CallbackTaskPlanProgressResponse(Long taskId, String runId, int upserted) {
        this.taskId = taskId;
        this.runId = runId;
        this.upserted = upserted;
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

    public int getUpserted() {
        return upserted;
    }

    public void setUpserted(int upserted) {
        this.upserted = upserted;
    }
}