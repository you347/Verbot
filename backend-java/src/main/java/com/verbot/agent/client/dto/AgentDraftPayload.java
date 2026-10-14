package com.verbot.agent.client.dto;

/**
 * 自然语言生成 Agent 定义草稿请求体（Java -> Python 内部接口）。
 *
 * <p>对应契约：{@code contracts/openapi/java-api.yaml#AgentDraftRequest}；
 * 下发目标为 Python {@code POST /api/v1/agents/draft}（M1-B，仅草稿不落库）。</p>
 *
 * <p>字段说明：{@code description} 为自然语言描述（中/英文）；
 * {@code language} 为可选输出本地化语言（zh/en）。</p>
 */
public class AgentDraftPayload {

    private String description;

    private String language;

    public AgentDraftPayload() {
    }

    public AgentDraftPayload(String description, String language) {
        this.description = description;
        this.language = language;
    }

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