package com.verbot.agent.client.dto;

import java.util.Map;

/**
 * 任务授权对象，对应 {@code python-internal.yaml#TaskExecuteRequest.mandate}。
 *
 * <p>字段名经全局 snake_case 序列化为 {@code mandate_id / scope / policy_version}。
 * 全部可选：Python 若收到缺失 mandate 的派发请求，按 V3-P 口径拒绝执行（本卡不改 Python）。</p>
 */
public class TaskMandatePayload {

    /** {@code task_mandates.id}。 */
    private Long mandateId;

    /** 授权范围，结构对齐 {@code task_mandates.scope_json}。 */
    private Map<String, Object> scope;

    /** 签发时的策略版本（scope + 工具清单的哈希）。 */
    private String policyVersion;

    public TaskMandatePayload() {
    }

    public TaskMandatePayload(Long mandateId, Map<String, Object> scope, String policyVersion) {
        this.mandateId = mandateId;
        this.scope = scope;
        this.policyVersion = policyVersion;
    }

    public Long getMandateId() {
        return mandateId;
    }

    public void setMandateId(Long mandateId) {
        this.mandateId = mandateId;
    }

    public Map<String, Object> getScope() {
        return scope;
    }

    public void setScope(Map<String, Object> scope) {
        this.scope = scope;
    }

    public String getPolicyVersion() {
        return policyVersion;
    }

    public void setPolicyVersion(String policyVersion) {
        this.policyVersion = policyVersion;
    }
}
