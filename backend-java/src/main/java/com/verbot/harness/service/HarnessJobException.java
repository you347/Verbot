package com.verbot.harness.service;

import com.verbot.common.api.ResultCode;

import org.springframework.http.HttpStatus;

/**
 * Harness Job 领域异常（H3A-J）。
 *
 * <p>为什么不用 {@code BusinessException} 直传：Job 控制面需要 409/410/429/503 四种
 * HTTP 语义，而冻结码表只有 40001/40401/42901/50001。本类携带
 * {@code (HTTP status, body code, reason_code)}，由 {@code HarnessExceptionHandler}
 * 统一转换；<b>不扩充</b> {@link ResultCode}，reason_code 放在 {@code data} 里供 Python/前端
 * 机器识别（与 ToolPermission 的 410 处理同思路）。</p>
 */
public class HarnessJobException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final HttpStatus status;

    /** 响应体 code：复用冻结码表（40001/40401/42901/50001）。 */
    private final int code;

    /** 机器可读原因码（如 STALE_FENCING_TOKEN / JOB_UNKNOWN / OUTPUT_EXPIRED），可为 null。 */
    private final String reasonCode;

    public HarnessJobException(HttpStatus status, ResultCode resultCode, String reasonCode,
                               String message) {
        super(message);
        this.status = status;
        this.code = resultCode.getCode();
        this.reasonCode = reasonCode;
    }

    public HttpStatus getStatus() {
        return status;
    }

    public int getCode() {
        return code;
    }

    public String getReasonCode() {
        return reasonCode;
    }

    // ------------------------------------------------------------------
    // 工厂方法（语义集中在此，Service 不直接拼 HTTP 状态）
    // ------------------------------------------------------------------

    /** 404：不存在 / 越权 / 任务软删（三者统一，避免探测）。 */
    public static HarnessJobException notFound() {
        return new HarnessJobException(HttpStatus.NOT_FOUND, ResultCode.NOT_FOUND, null,
                "Job 不存在");
    }

    /** 400：入参非法。 */
    public static HarnessJobException badRequest(String message) {
        return new HarnessJobException(HttpStatus.BAD_REQUEST, ResultCode.PARAM_INVALID, null,
                message);
    }

    /** 409：状态冲突（非 queued claim、终态不可逆、重复取消等）。 */
    public static HarnessJobException conflict(String reasonCode, String message) {
        return new HarnessJobException(HttpStatus.CONFLICT, ResultCode.PARAM_INVALID, reasonCode,
                message);
    }

    /** 409：fencing 令牌不匹配/已被清扫（旧 worker 迟到写入；契约原因码 FENCING_STALE）。 */
    public static HarnessJobException staleToken() {
        return conflict("FENCING_STALE", "fencing token 已失效（旧令牌或租约已被清扫）");
    }

    /** 410：输出已过期/已清理。 */
    public static HarnessJobException outputExpired() {
        return new HarnessJobException(HttpStatus.GONE, ResultCode.NOT_FOUND, "OUTPUT_EXPIRED",
                "输出已过期或不可用");
    }

    /** 429：配额超限。 */
    public static HarnessJobException quota(String reasonCode, String message) {
        return new HarnessJobException(HttpStatus.TOO_MANY_REQUESTS,
                ResultCode.TOO_MANY_REQUESTS, reasonCode, message);
    }

    /** 503：能力不可用（总开关关闭 / spool 不可写）。 */
    public static HarnessJobException unavailable(String reasonCode, String message) {
        return new HarnessJobException(HttpStatus.SERVICE_UNAVAILABLE, ResultCode.INTERNAL_ERROR,
                reasonCode, message);
    }
}