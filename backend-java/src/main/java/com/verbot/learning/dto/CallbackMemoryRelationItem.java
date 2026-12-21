package com.verbot.learning.dto;

/**
 * Reflect relations 单条实体关系（LA-13 可选图谱，POST /api/v1/callback/learning/memory-relations）。
 */
public class CallbackMemoryRelationItem {

    private String subject;
    private String relation;
    private String object;
    private String sourceMemoryType;
    private Long sourceMemoryId;
    private Double confidence;

    public String getSubject() { return subject; }
    public void setSubject(String subject) { this.subject = subject; }
    public String getRelation() { return relation; }
    public void setRelation(String relation) { this.relation = relation; }
    public String getObject() { return object; }
    public void setObject(String object) { this.object = object; }
    public String getSourceMemoryType() { return sourceMemoryType; }
    public void setSourceMemoryType(String sourceMemoryType) { this.sourceMemoryType = sourceMemoryType; }
    public Long getSourceMemoryId() { return sourceMemoryId; }
    public void setSourceMemoryId(Long sourceMemoryId) { this.sourceMemoryId = sourceMemoryId; }
    public Double getConfidence() { return confidence; }
    public void setConfidence(Double confidence) { this.confidence = confidence; }
}
