package com.verbot.search.dto.response;

import java.time.LocalDateTime;

/**
 * 全局搜索命中历史对话项，对应 {@code contracts/openapi/java-api.yaml#SearchData.conversations} 项。
 */
public class SearchConversationItem {

    private Long id;

    /** 角色：user/assistant/system/tool。 */
    private String role;

    private String content;

    private LocalDateTime createdAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getRole() {
        return role;
    }

    public void setRole(String role) {
        this.role = role;
    }

    public String getContent() {
        return content;
    }

    public void setContent(String content) {
        this.content = content;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }
}
