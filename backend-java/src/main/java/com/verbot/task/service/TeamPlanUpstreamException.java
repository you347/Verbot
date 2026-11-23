package com.verbot.task.service;

/**
 * 团队方案上游（Python）失败（WB-14）。
 *
 * <p>映射口径沿用 Stage A decompose：HTTP 400 参数不合法 / 422 模型输出不合法 /
 * 502 上游不可用；body 使用冻结码 40001（400/422）或 50001（502）。
 * message 为安全文案，不包含 prompt/密钥/Python 响应体细节。</p>
 */
public class TeamPlanUpstreamException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final int httpStatus;

    private final int code;

    public TeamPlanUpstreamException(int httpStatus, int code, String message) {
        super(message);
        this.httpStatus = httpStatus;
        this.code = code;
    }

    public int getHttpStatus() {
        return httpStatus;
    }

    public int getCode() {
        return code;
    }
}