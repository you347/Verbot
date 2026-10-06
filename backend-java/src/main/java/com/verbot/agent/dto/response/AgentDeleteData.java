package com.verbot.agent.dto.response;

import java.time.LocalDateTime;

/**
 * 删除 Agent 响应 data，对应 {@code java-api.yaml#AgentDeleteData}（文档 5.5）。
 */
public class AgentDeleteData {

    private LocalDateTime expireAt;

    public AgentDeleteData() {
    }

    public AgentDeleteData(LocalDateTime expireAt) {
        this.expireAt = expireAt;
    }

    public LocalDateTime getExpireAt() {
        return expireAt;
    }

    public void setExpireAt(LocalDateTime expireAt) {
        this.expireAt = expireAt;
    }
}