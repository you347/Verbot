package com.verbot.callback.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 结构化工作报告实体，映射表 {@code work_reports}（M1-F）。
 *
 * <p>用途：由 Python 回调（{@code POST /api/v1/callback/reports}）写入；
 * 读侧为 {@code GET /api/v1/reports}。</p>
 *
 * <p>依据契约：{@code database/schema.sql} §8.4 {@code work_reports} 表。</p>
 *
 * <p>命名说明：字段保持 camelCase，由 {@code map-underscore-to-camel-case} 映射列名；
 * {@code deliverables} / {@code conclusions} / {@code evidence} / {@code open_issues}
 * 为 JSON 列，实体以 JSON 字符串承接。</p>
 */
@TableName("work_reports")
public class WorkReport {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long workspaceId;

    private Long agentId;

    private Long taskId;

    private String status;

    private String summary;

    /** JSON 列（交付物列表），实体以 JSON 字符串承接。 */
    private String deliverables;

    /** JSON 列（结论列表，含来源）。 */
    private String conclusions;

    /** JSON 列（证据/来源，须保留来源）。 */
    private String evidence;

    /** JSON 列（未决问题列表）。 */
    private String openIssues;

    private String blockers;

    private String followUps;

    private LocalDateTime infoUpdatedAt;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getWorkspaceId() {
        return workspaceId;
    }

    public void setWorkspaceId(Long workspaceId) {
        this.workspaceId = workspaceId;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public String getSummary() {
        return summary;
    }

    public void setSummary(String summary) {
        this.summary = summary;
    }

    public String getDeliverables() {
        return deliverables;
    }

    public void setDeliverables(String deliverables) {
        this.deliverables = deliverables;
    }

    public String getConclusions() {
        return conclusions;
    }

    public void setConclusions(String conclusions) {
        this.conclusions = conclusions;
    }

    public String getEvidence() {
        return evidence;
    }

    public void setEvidence(String evidence) {
        this.evidence = evidence;
    }

    public String getOpenIssues() {
        return openIssues;
    }

    public void setOpenIssues(String openIssues) {
        this.openIssues = openIssues;
    }

    public String getBlockers() {
        return blockers;
    }

    public void setBlockers(String blockers) {
        this.blockers = blockers;
    }

    public String getFollowUps() {
        return followUps;
    }

    public void setFollowUps(String followUps) {
        this.followUps = followUps;
    }

    public LocalDateTime getInfoUpdatedAt() {
        return infoUpdatedAt;
    }

    public void setInfoUpdatedAt(LocalDateTime infoUpdatedAt) {
        this.infoUpdatedAt = infoUpdatedAt;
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