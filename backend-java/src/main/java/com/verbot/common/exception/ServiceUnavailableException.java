package com.verbot.common.exception;

import com.verbot.common.api.ResultCode;

/**
 * 上游依赖暂不可用（如 Python 快照服务不可达 / 5xx）。
 *
 * <p>用于把「依赖不可用」与「资源不存在/参数非法」区分开：契约要求 Python 快照服务
 * 不可达时返回 HTTP 503 + 业务码 50001，而不是伪装成「没有变更」或 404。
 * 冻结码表不扩充，业务码复用 {@link ResultCode#INTERNAL_ERROR}。</p>
 */
public class ServiceUnavailableException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final int code;

    public ServiceUnavailableException(String message) {
        this(ResultCode.INTERNAL_ERROR.getCode(), message);
    }

    public ServiceUnavailableException(int code, String message) {
        super(message);
        this.code = code;
    }

    public int getCode() {
        return code;
    }
}