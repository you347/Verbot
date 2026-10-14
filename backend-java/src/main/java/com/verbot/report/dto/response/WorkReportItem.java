package com.verbot.report.dto.response;

import java.time.LocalDateTime;

/**
 * 结构化工作报告项（M1-F）。
 *
 * <p>字段对应表 {@code work_reports}；交付物/结论/证据/未决问题为 JSON 列，
 * 以对象（数组）回传，保留证据来源，便于管理者汇总。</p>
 *
 * <p><b>契约缺口说明</b>：用户侧只读端点 {@code GET /api/v1/reports} 尚未在
 * {@code contracts/openapi/java-api.yaml} 定义（当前仅有回调 {@code POST /api/v1/callback/reports}）。
 * 本 DTO 依据落库实体 {@code WorkReport} 与 {@code CallbackReportRequest} 字段设计，
 * 待契约补齐后需与契约字段核对（见交付说明「未解决项」）。</p>
 */
public class WorkReportItem {

    private Long id;

    private Long workspaceId;

    private Long agentId;

    private Long taskId;

    private String status;

    private String summary;

    /** JSON 列（交付物列表）。 */
    private Object deliverables;

    /** JSON 列（关键结论，含来源）。 */
    private Object conclusions;

    /** JSON 列（证据/来源）。 */
    private Object evidence;

    /** JSON 列（未决问题）。 */
    private Object openIssues;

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

    public Object getDeliverables() {
        return deliverables;
    }

    public void setDeliverables(Object deliverables) {
        this.deliverables = deliverables;
    }

    public Object getConclusions() {
        return conclusions;
    }

    public void setConclusions(Object conclusions) {
        this.conclusions = conclusions;
    }

    public Object getEvidence() {
        return evidence;
    }

    public void setEvidence(Object evidence) {
        this.evidence = evidence;
    }

    public Object getOpenIssues() {
        return openIssues;
    }

    public void setOpenIssues(Object openIssues) {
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