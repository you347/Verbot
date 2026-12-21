package com.verbot.skill.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 技能草案实体，映射表 {@code skill_drafts}（LA-3 / LA-12）。
 *
 * <p>程序性经验（Reflect 产出）待人工审核；采纳后生成 {@code skills} + {@code agent_skills}。</p>
 */
@TableName("skill_drafts")
public class SkillDraft {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long userId;

    private Long agentId;

    private String name;

    private String description;

    private String triggerText;

    private String workflow;

    private String constraints;

    /** 工具编码 JSON 数组文本。 */
    private String requiredTools;

    /** 来源任务 ID JSON 数组文本（≥1）。 */
    private String evidenceTaskIds;

    /** pending/approved/rejected/superseded。 */
    private String status;

    private Long approvedSkillId;

    private Long reviewedBy;

    private LocalDateTime reviewedAt;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    public Long getId() { return id; }
    public void setId(Long id) { this.id = id; }
    public Long getUserId() { return userId; }
    public void setUserId(Long userId) { this.userId = userId; }
    public Long getAgentId() { return agentId; }
    public void setAgentId(Long agentId) { this.agentId = agentId; }
    public String getName() { return name; }
    public void setName(String name) { this.name = name; }
    public String getDescription() { return description; }
    public void setDescription(String description) { this.description = description; }
    public String getTriggerText() { return triggerText; }
    public void setTriggerText(String triggerText) { this.triggerText = triggerText; }
    public String getWorkflow() { return workflow; }
    public void setWorkflow(String workflow) { this.workflow = workflow; }
    public String getConstraints() { return constraints; }
    public void setConstraints(String constraints) { this.constraints = constraints; }
    public String getRequiredTools() { return requiredTools; }
    public void setRequiredTools(String requiredTools) { this.requiredTools = requiredTools; }
    public String getEvidenceTaskIds() { return evidenceTaskIds; }
    public void setEvidenceTaskIds(String evidenceTaskIds) { this.evidenceTaskIds = evidenceTaskIds; }
    public String getStatus() { return status; }
    public void setStatus(String status) { this.status = status; }
    public Long getApprovedSkillId() { return approvedSkillId; }
    public void setApprovedSkillId(Long approvedSkillId) { this.approvedSkillId = approvedSkillId; }
    public Long getReviewedBy() { return reviewedBy; }
    public void setReviewedBy(Long reviewedBy) { this.reviewedBy = reviewedBy; }
    public LocalDateTime getReviewedAt() { return reviewedAt; }
    public void setReviewedAt(LocalDateTime reviewedAt) { this.reviewedAt = reviewedAt; }
    public LocalDateTime getCreatedAt() { return createdAt; }
    public void setCreatedAt(LocalDateTime createdAt) { this.createdAt = createdAt; }
    public LocalDateTime getUpdatedAt() { return updatedAt; }
    public void setUpdatedAt(LocalDateTime updatedAt) { this.updatedAt = updatedAt; }
}
