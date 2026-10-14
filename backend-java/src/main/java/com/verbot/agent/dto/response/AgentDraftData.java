package com.verbot.agent.dto.response;

/**
 * 自然语言生成 Agent 定义草稿响应 data，对应 {@code java-api.yaml#AgentDraftResponse.data}。
 *
 * <p>{@code draft} 为结构化定义草稿；{@code fallback} 表示是否走了兜底
 * （LLM 失败 / Python 不可用 / 输出无稳定 Schema → true，不阻塞创建）。</p>
 */
public class AgentDraftData {

    private AgentDraftDefinition draft;

    private boolean fallback;

    public AgentDraftData() {
    }

    public AgentDraftData(AgentDraftDefinition draft, boolean fallback) {
        this.draft = draft;
        this.fallback = fallback;
    }

    public AgentDraftDefinition getDraft() {
        return draft;
    }

    public void setDraft(AgentDraftDefinition draft) {
        this.draft = draft;
    }

    public boolean isFallback() {
        return fallback;
    }

    public void setFallback(boolean fallback) {
        this.fallback = fallback;
    }
}