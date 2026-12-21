package com.verbot.learning.dto;

/**
 * 关系扩展种子记忆（LA-13）。
 */
public class CallbackMemoryRelationSeed {

    private String memoryType;
    private Long memoryId;

    public String getMemoryType() { return memoryType; }
    public void setMemoryType(String memoryType) { this.memoryType = memoryType; }
    public Long getMemoryId() { return memoryId; }
    public void setMemoryId(Long memoryId) { this.memoryId = memoryId; }
}
