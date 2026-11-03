package com.verbot.session.dto.request;

/**
 * 更新会话请求体，对应 {@code contracts/openapi/java-api.yaml#SessionPatchRequest}（P4.5）。
 *
 * <p>三个字段均可选，但至少传一个；{@code agent_id / workspace_path} 创建后不可改，
 * 故请求体不接受这两个字段（未知字段按全局配置忽略）。</p>
 */
public class SessionPatchRequest {

    /** 会话标题；去首尾空白后需为 1~200 个字符。 */
    private String title;

    private Boolean pinned;

    /** 会话状态：active / archived。 */
    private String status;

    public String getTitle() {
        return title;
    }

    public void setTitle(String title) {
        this.title = title;
    }

    public Boolean getPinned() {
        return pinned;
    }

    public void setPinned(Boolean pinned) {
        this.pinned = pinned;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }
}