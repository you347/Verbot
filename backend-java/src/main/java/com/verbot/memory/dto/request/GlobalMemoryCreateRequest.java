package com.verbot.memory.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 添加全局记忆请求体，对应 {@code contracts/openapi/java-api.yaml#GlobalMemoryCreateRequest}（文档 11.2）。
 *
 * <p>用户手动添加，落库时 {@code source} 固定为 {@code manual}。</p>
 */
public class GlobalMemoryCreateRequest {

    @NotBlank(message = "category 不能为空")
    @Size(max = 30, message = "category 长度不能超过 30")
    private String category;

    @NotBlank(message = "content 不能为空")
    private String content;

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
