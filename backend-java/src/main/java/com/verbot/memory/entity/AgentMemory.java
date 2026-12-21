package com.verbot.memory.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 私有长期记忆实体，映射表 {@code agent_memories}（私有 + 长期）。
 *
 * <p>用途：本实体仅供 memory 模块做<b>只读查询与软删除</b>；该表的<b>写入权限归 Python</b>
 * （Python 直连 MySQL 写入，见 ADR §5 边界铁律、D4 / R4），Java 不参与写入。</p>
 *
 * <p>依据契约：{@code database/schema.sql} agent_memories 表（11 字段）。</p>
 *
 * <p>命名说明：字段保持 camelCase，由 {@code map-underscore-to-camel-case} 映射列名。</p>
 */
@TableName("agent_memories")
public class AgentMemory {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long userId;

    private Long agentId;

    /** 记忆分类：task_preference/experience/user_interaction_pattern。 */
    private String category;

    private String content;

    /** 来源：ai_auto=AI 自动提取。 */
    private String source;

    private String vectorId;

    /** 过期策略：permanent/temporary（AI 可清理 temporary）。 */
    private String expiryType;

    private Boolean isDeleted;

    /** LA-1：效用分 [0,1]，0.5=中性（Python 直写）。 */
    private java.math.BigDecimal utilityScore;

    /** LA-1：被召回进入上下文的次数（Python 直写）。 */
    private Integer useCount;

    /** LA-1：可信度 low/medium/high。 */
    private String confidence;

    /** LA-1：是否已验证。 */
    private Boolean verified;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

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

    public String getSource() {
        return source;
    }

    public void setSource(String source) {
        this.source = source;
    }

    public String getVectorId() {
        return vectorId;
    }

    public void setVectorId(String vectorId) {
        this.vectorId = vectorId;
    }

    public String getExpiryType() {
        return expiryType;
    }

    public void setExpiryType(String expiryType) {
        this.expiryType = expiryType;
    }

    public Boolean getIsDeleted() {
        return isDeleted;
    }

    public void setIsDeleted(Boolean isDeleted) {
        this.isDeleted = isDeleted;
    }

    public java.math.BigDecimal getUtilityScore() {
        return utilityScore;
    }

    public void setUtilityScore(java.math.BigDecimal utilityScore) {
        this.utilityScore = utilityScore;
    }

    public Integer getUseCount() {
        return useCount;
    }

    public void setUseCount(Integer useCount) {
        this.useCount = useCount;
    }

    public String getConfidence() {
        return confidence;
    }

    public void setConfidence(String confidence) {
        this.confidence = confidence;
    }

    public Boolean getVerified() {
        return verified;
    }

    public void setVerified(Boolean verified) {
        this.verified = verified;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public LocalDateTime getUpdatedAt() {
        return updatedAt;
    }

    public void setUpdatedAt(LocalDateTime updatedAt) {
        this.updatedAt = updatedAt;
    }
}
