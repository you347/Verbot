package com.verbot.learning.dto;

import java.util.List;

/**
 * 记忆关系 1 跳扩展请求（LA-13）。
 */
public class CallbackMemoryRelationsExpandRequest {

    private Long userId;
    private Long agentId;
    private List<CallbackMemoryRelationSeed> seeds;
    private String memoryTypeFilter;
    private Integer topK;

    public Long getUserId() { return userId; }
    public void setUserId(Long userId) { this.userId = userId; }
    public Long getAgentId() { return agentId; }
    public void setAgentId(Long agentId) { this.agentId = agentId; }
    public List<CallbackMemoryRelationSeed> getSeeds() { return seeds; }
    public void setSeeds(List<CallbackMemoryRelationSeed> seeds) { this.seeds = seeds; }
    public String getMemoryTypeFilter() { return memoryTypeFilter; }
    public void setMemoryTypeFilter(String memoryTypeFilter) { this.memoryTypeFilter = memoryTypeFilter; }
    public Integer getTopK() { return topK; }
    public void setTopK(Integer topK) { this.topK = topK; }
}
