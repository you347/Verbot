package com.verbot.task.dto.response;

/**
 * 运行中插话（steer）受理结果 data（{@code POST /api/v1/tasks/{task_id}/steer}）。
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml#TaskSteerData}（SE-0 契约冻结 / ADR D58）。
 * 字段 camelCase，对外由全局 Jackson 映射为
 * {@code ok} / {@code accepted} / {@code pending} / {@code reason} / {@code at_step}。</p>
 *
 * <p>语义（与 SE-7F {@code applySteerResponse} 对齐）：</p>
 * <ul>
 *   <li>{@code accepted=false} → 前端 steering 回 queued（内容不丢，{@code reason} 上浮）；</li>
 *   <li>{@code accepted=true, pending=true} → 临界区延迟，UI「将在当前步骤后生效」，
 *       **不**标 APPLIED；</li>
 *   <li>{@code accepted=true, at_step} 有值 → 已生效（幂等回放首次结果时可能带）；</li>
 *   <li>{@code accepted=true} 且无 {@code at_step} → 保持 steering，等
 *       {@code conversation_message} 的 {@code metadata{steered,queueId,atStep}} 作为
 *       **APPLIED 唯一信号**（无新 WS 事件）。</li>
 * </ul>
 */
public class SteerResponse {

    /** 请求是否合法受理。 */
    private Boolean ok;

    /** 是否接受注入（超限 / 非运行态为 false）。 */
    private Boolean accepted;

    /** 临界区延迟（accepted=true 时边界到达后生效）。 */
    private Boolean pending;

    /** 拒绝原因（如「建议新建任务」）；可选。 */
    private String reason;

    /** 生效步骤序号（已生效时）；可选。 */
    private Integer atStep;

    public SteerResponse() {
    }

    public SteerResponse(Boolean ok, Boolean accepted, Boolean pending, String reason, Integer atStep) {
        this.ok = ok;
        this.accepted = accepted;
        this.pending = pending;
        this.reason = reason;
        this.atStep = atStep;
    }

    public Boolean getOk() {
        return ok;
    }

    public void setOk(Boolean ok) {
        this.ok = ok;
    }

    public Boolean getAccepted() {
        return accepted;
    }

    public void setAccepted(Boolean accepted) {
        this.accepted = accepted;
    }

    public Boolean getPending() {
        return pending;
    }

    public void setPending(Boolean pending) {
        this.pending = pending;
    }

    public String getReason() {
        return reason;
    }

    public void setReason(String reason) {
        this.reason = reason;
    }

    public Integer getAtStep() {
        return atStep;
    }

    public void setAtStep(Integer atStep) {
        this.atStep = atStep;
    }
}