package com.verbot.memory.service;

/**
 * 向量同步失败（可重试）。
 *
 * <p>只携带稳定错误码（如 {@code http_500} / {@code timeout} / {@code protocol}），
 * 不携带正文、响应体或密钥；worker 据此记录 {@code last_error_code} 并重试。</p>
 */
public class MemoryVectorSyncException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final String errorCode;

    public MemoryVectorSyncException(String errorCode) {
        super(errorCode);
        this.errorCode = errorCode;
    }

    public String getErrorCode() {
        return errorCode;
    }
}
