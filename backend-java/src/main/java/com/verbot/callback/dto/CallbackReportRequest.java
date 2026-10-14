package com.verbot.callback.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

/**
 * 回调结构化工作报告请求体。
 *
 * <p>用途：{@code POST /api/v1/callback/reports}，业务 Agent 完成并提交结构化工作报告时
 * 由 Python 回调，Java 写入 {@code work_reports} 表（M1-F）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.CallbackReportRequest}（M1 新增）。必填：
 * {@code agent_id} / {@code task_id} / {@code status} / {@code summary}。</p>
 *
 * <p>要点：{@code evidence} 须**保留证据来源**，不得因「多份报告雷同」即认定结论正确
 * （M1-F 已知陷阱③）。数组字段库中为 JSON。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case。</p>
 */
public class CallbackReportRequest {

    /** 幂等键（可选）。 */
    private String requestId;

    /** 工作区 ID。 */
    private Long workspaceId;

    /** 产出报告的 Agent ID（必填）。 */
    @NotNull(message = "不能为空")
    private Long agentId;

    /** 关联任务 ID（必填）。 */
    @NotNull(message = "不能为空")
    private Long taskId;

    /** 报告状态（如 done/partial/failed）。 */
    @NotBlank(message = "不能为空")
    private String status;

    /** 报告摘要。 */
    @NotBlank(message = "不能为空")
    private String summary;

    /** 交付物列表。 */
    private List<Map<String, Object>> deliverables;

    /** 结论列表（含来源）。 */
    private List<Map<String, Object>> conclusions;

    /** 证据/来源列表（须保留来源）。 */
    private List<Map<String, Object>> evidence;

    /** 未决问题列表。 */
    private List<Map<String, Object>> openIssues;

    /** 阻塞项。 */
    private String blockers;

    /** 后续跟进事项。 */
    private String followUps;

    /** 报告所基于信息的更新时间。 */
    private LocalDateTime infoUpdatedAt;

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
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

    public List<Map<String, Object>> getDeliverables() {
        return deliverables;
    }

    public void setDeliverables(List<Map<String, Object>> deliverables) {
        this.deliverables = deliverables;
    }

    public List<Map<String, Object>> getConclusions() {
        return conclusions;
    }

    public void setConclusions(List<Map<String, Object>> conclusions) {
        this.conclusions = conclusions;
    }

    public List<Map<String, Object>> getEvidence() {
        return evidence;
    }

    public void setEvidence(List<Map<String, Object>> evidence) {
        this.evidence = evidence;
    }

    public List<Map<String, Object>> getOpenIssues() {
        return openIssues;
    }

    public void setOpenIssues(List<Map<String, Object>> openIssues) {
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
}