package com.verbot.memory.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 修改全局记忆请求体，对应 {@code contracts/openapi/java-api.yaml#GlobalMemoryUpdateRequest}（文档 11.3）。
 *
 * <p>{@code content} 必填；{@code category} 可选，用于同步调整分类。</p>
 */
public class GlobalMemoryUpdateRequest {

    @NotBlank(message = "content 不能为空")
    private String content;

    @Size(max = 30, message = "category 长度不能超过 30")
    private String category;

    public String getContent() {
        return content;
    }

    public void setContent(String content) {
        this.content = content;
    }

    public String getCategory() {
        return category;
    }

    public void setCategory(String category) {
        this.category = category;
    }
}
