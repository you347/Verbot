package com.verbot.callback.dto;

import java.time.LocalDateTime;

/**
 * 回调运行心跳请求体（P5/V2，T0-2a）。
 *
 * <p>用途：{@code PUT /api/v1/callback/tasks/{task_id}/runs/{run_id}/heartbeat}；
 * Python 每 30 秒调用一次，只更新 {@code task_runs.heartbeat_at}，不改 {@code tasks.status}。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code /api/v1/callback/tasks/{task_id}/runs/{run_id}/heartbeat}（请求体可空）。</p>
 */
public class CallbackRunHeartbeatRequest {

    /** 心跳时间（可选；缺省由 Java 取当前时间）。 */
    private LocalDateTime heartbeatAt;

    /** 上报方主机标识（可选）。 */
    private String host;

    public LocalDateTime getHeartbeatAt() {
        return heartbeatAt;
    }

    public void setHeartbeatAt(LocalDateTime heartbeatAt) {
        this.heartbeatAt = heartbeatAt;
    }

    public String getHost() {
        return host;
    }

    public void setHost(String host) {
        this.host = host;
    }
}
