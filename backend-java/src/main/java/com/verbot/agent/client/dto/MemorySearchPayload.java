package com.verbot.agent.client.dto;

/**
 * 记忆语义检索请求体，对应 {@code python-internal.yaml#MemorySearchRequest}（P3 / T38）。
 *
 * <p>字段经 Jackson snake_case 序列化为 {@code user_id / scope / agent_id / query / top_k}。</p>
 */
public class MemorySearchPayload {

    private long userId;

    /** global / agent。 */
    private String scope;

    private Long agentId;

    private String query;

    private int topK;

    public MemorySearchPayload() {
    }

    public MemorySearchPayload(long userId, String scope, Long agentId, String query, int topK) {
        this.userId = userId;
        this.scope = scope;
        this.agentId = agentId;
        this.query = query;
        this.topK = topK;
    }

    public long getUserId() {
        return userId;
    }

    public void setUserId(long userId) {
        this.userId = userId;
    }

    public String getScope() {
        return scope;
    }

    public void setScope(String scope) {
        this.scope = scope;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getQuery() {
        return query;
    }

    public void setQuery(String query) {
        this.query = query;
    }

    public int getTopK() {
        return topK;
    }

    public void setTopK(int topK) {
        this.topK = topK;
    }
}
