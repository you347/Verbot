package com.verbot.agent.dto.response;

import java.time.LocalDateTime;

/**
 * 恢复 Agent 响应 data，对应 {@code java-api.yaml} 恢复接口（文档 5.6）。
 */
public class AgentRestoreData {

    private Long id;

    private String name;

    private String status;

    private Boolean isDeleted;

    private LocalDateTime expireAt;

    public AgentRestoreData() {
    }

    public AgentRestoreData(Long id, String name, String status, Boolean isDeleted, LocalDateTime expireAt) {
        this.id = id;
        this.name = name;
        this.status = status;
        this.isDeleted = isDeleted;
        this.expireAt = expireAt;
    }

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public Boolean getIsDeleted() {
        return isDeleted;
    }

    public void setIsDeleted(Boolean isDeleted) {
        this.isDeleted = isDeleted;
    }

    public LocalDateTime getExpireAt() {
        return expireAt;
    }

    public void setExpireAt(LocalDateTime expireAt) {
        this.expireAt = expireAt;
    }
}