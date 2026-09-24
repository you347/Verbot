package com.verbot.callback.dto;

import jakarta.validation.constraints.NotBlank;

/**
 * 回调全局记忆请求体。
 *
 * <p>用途：{@code POST /api/v1/callback/memories}，AI 从对话中提取用户记忆时回调，
 * 由 Java 写入 {@code global_memories} 表。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.CallbackMemoryRequest}（文档 11.7 / 第十五节表 24）。</p>
 *
 * <p>注意：契约在原文档中未明确 {@code user_id} 是否随回调传入（java-api.yaml 标为待确认），
 * 此处按契约 schema 保留该字段但不设为必填；P1 联调前须与 Python 侧确认。</p>
 */
public class CallbackMemoryRequest {

    /** 用户 ID（契约标注「待确认是否随回调传入」）。 */
    private Long userId;

    /** 分类：preference/personal_info/habit/special_memory。 */
    @NotBlank(message = "不能为空")
    private String category;

    /** 记忆内容。 */
    @NotBlank(message = "不能为空")
    private String content;

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getCategory() {
        return category;
    }

    public void setCategory(String category) {
        this.category = category;
    }

    public String getContent() {
        return content;
    }

    public void setContent(String content) {
        this.content = content;
    }
}