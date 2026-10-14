package com.verbot.agent.dto.request;

import jakarta.validation.constraints.NotBlank;

/**
 * 自然语言生成 Agent 定义草稿请求体，对应 {@code java-api.yaml#AgentDraftRequest}。
 *
 * <p>必填：description（自然语言描述）；language（zh/en）可选。</p>
 */
public class AgentDraftRequest {

    @NotBlank(message = "不能为空")
    private String description;

    /** 描述语言（可选：zh / en），用于提示词与输出本地化。 */
    private String language;

    public String getDescription() {
        return description;
    }

    public void setDescription(String description) {
        this.description = description;
    }

    public String getLanguage() {
        return language;
    }

    public void setLanguage(String language) {
        this.language = language;
    }
}