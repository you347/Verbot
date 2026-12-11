package com.verbot.project.dto.request;

import jakarta.validation.constraints.Size;

/**
 * 更新项目请求体，对应 {@code java-api.yaml#ProjectUpdateRequest}。
 *
 * <p>支持改名 / 置顶 / 归档，至少传一个字段；未归档系统项目不可修改。</p>
 */
public class ProjectUpdateRequest {

    @Size(max = 100, message = "长度不能超过 100 个字符")
    private String name;

    private Boolean pinned;

    private Boolean archived;

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public Boolean getPinned() {
        return pinned;
    }

    public void setPinned(Boolean pinned) {
        this.pinned = pinned;
    }

    public Boolean getArchived() {
        return archived;
    }

    public void setArchived(Boolean archived) {
        this.archived = archived;
    }
}
