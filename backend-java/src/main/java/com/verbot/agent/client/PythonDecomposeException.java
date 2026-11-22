package com.verbot.agent.client;

/**
 * 自动拆解上游失败（WB-7A Stage A）。
 *
 * <p>用途：Python 内部拆解端点返回 400/422/502 或连接失败时，由
 * {@link HttpPythonInternalClient} 抛出，携带**面向用户的安全文案**与应映射的
 * HTTP 状态（400/422/502）。{@code TaskController} 的控制器级
 * {@code @ExceptionHandler} 据此原样返回统一响应体。</p>
 *
 * <p>安全说明：message 只含固定文案，<b>不携带</b> Python 响应体、prompt、密钥；
 * Python 侧错误信息本身也不含这些内容（卡 §3.1 / V-6）。</p>
 */
public class PythonDecomposeException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    /** 对外 HTTP 状态：400 参数不合法 / 422 模型输出不合法 / 502 上游不可用。 */
    private final int httpStatus;

    /** 冻结业务错误码（40001 / 50001）。 */
    private final int code;

    public PythonDecomposeException(int httpStatus, int code, String message) {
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