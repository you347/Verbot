package com.verbot.model.dto.response;

/**
 * 模型连接测试结果（POST /api/v1/models/{model_id}/test）。
 *
 * <p>安全说明：不返回 API Key、Authorization 头、完整响应体或内部服务拓扑；
 * 只给可行动的 reason_code 与用户可读 message，供首次使用引导与模型设置页展示。</p>
 */
public class ModelTestResult {

    /** 是否连通 */
    private Boolean ok;

    /** 结果码：ok / not_configured / invalid_key / model_not_found / rate_limited / upstream_error / unreachable / http_error */
    private String reasonCode;

    /** 用户可读说明（不含密钥） */
    private String message;

    /** 往返耗时（毫秒）；未发出请求时为 0 */
    private Long latencyMs;

    public Boolean getOk() {
        return ok;
    }

    public void setOk(Boolean ok) {
        this.ok = ok;
    }

    public String getReasonCode() {
        return reasonCode;
    }

    public void setReasonCode(String reasonCode) {
        this.reasonCode = reasonCode;
    }

    public String getMessage() {
        return message;
    }

    public void setMessage(String message) {
        this.message = message;
    }

    public Long getLatencyMs() {
        return latencyMs;
    }

    public void setLatencyMs(Long latencyMs) {
        this.latencyMs = latencyMs;
    }
}
