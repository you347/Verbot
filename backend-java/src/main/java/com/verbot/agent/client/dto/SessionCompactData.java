package com.verbot.agent.client.dto;

/**
 * 会话上下文压缩结果（{@code POST /api/v1/sessions/{session_id}/compact} 的 data）。
 *
 * <p>字段来自 Python {@code CompactResult.to_payload()} + {@code summary}；
 * {@code before_tokens / after_tokens} 是 Qwen tokenizer 估算值，仅用于展示压缩收益。</p>
 */
public class SessionCompactData {

    private String sessionId;

    /** rules / llm */
    private String strategy;

    private int beforeTokens;

    private int afterTokens;

    private int sourceMessages;

    private int keptMessages;

    private String model;

    private String summary;

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }

    public String getStrategy() {
        return strategy;
    }

    public void setStrategy(String strategy) {
        this.strategy = strategy;
    }

    public int getBeforeTokens() {
        return beforeTokens;
    }

    public void setBeforeTokens(int beforeTokens) {
        this.beforeTokens = beforeTokens;
    }

    public int getAfterTokens() {
        return afterTokens;
    }

    public void setAfterTokens(int afterTokens) {
        this.afterTokens = afterTokens;
    }

    public int getSourceMessages() {
        return sourceMessages;
    }

    public void setSourceMessages(int sourceMessages) {
        this.sourceMessages = sourceMessages;
    }

    public int getKeptMessages() {
        return keptMessages;
    }

    public void setKeptMessages(int keptMessages) {
        this.keptMessages = keptMessages;
    }

    public String getModel() {
        return model;
    }

    public void setModel(String model) {
        this.model = model;
    }

    public String getSummary() {
        return summary;
    }

    public void setSummary(String summary) {
        this.summary = summary;
    }
}
