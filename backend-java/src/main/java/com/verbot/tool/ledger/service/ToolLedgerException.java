package com.verbot.tool.ledger.service;

import com.verbot.common.api.ResultCode;

import org.springframework.http.HttpStatus;

/**
 * 工具执行账本领域异常（C3-J）。
 *
 * <p>为什么不用 {@code BusinessException} 直传：契约要求 404/409/503 三种 HTTP 语义，
 * 而冻结码表只有 40001/40401/50001。本类携带 {@code (HTTP status, body code, reason_code)}，
 * 由 {@code ToolLedgerExceptionHandler} 统一转换；<b>不扩充</b> {@link ResultCode}，
 * reason_code 放在 {@code data.reason_code} 供 Python 机器识别（与 Harness 同思路）。</p>
 */
public class ToolLedgerException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final HttpStatus status;

    /** 响应体 code：复用冻结码表（40001/40401/50001）。 */
    private final int code;

    /** 机器可读原因码（TOOL_LEDGER_DISABLED / TOOL_EXECUTION_NOT_FOUND / ...）。 */
    private final String reasonCode;

    public ToolLedgerException(HttpStatus status, ResultCode resultCode, String reasonCode,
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
    // 工厂方法（语义集中，Service 不直接拼 HTTP 状态）
    // ------------------------------------------------------------------

    /** 404：execution 不存在（含归属任务不存在/软删的统一口径）。 */
    public static ToolLedgerException notFound() {
        return new ToolLedgerException(HttpStatus.NOT_FOUND, ResultCode.NOT_FOUND,
                "TOOL_EXECUTION_NOT_FOUND", "工具执行不存在");
    }

    /** 404：attempt 不存在。 */
    public static ToolLedgerException attemptNotFound() {
        return new ToolLedgerException(HttpStatus.NOT_FOUND, ResultCode.NOT_FOUND,
                "TOOL_ATTEMPT_NOT_FOUND", "工具尝试不存在");
    }

    /** 400：入参非法（非终态、非法状态/枚举等）。 */
    public static ToolLedgerException badRequest(String message) {
        return new ToolLedgerException(HttpStatus.BAD_REQUEST, ResultCode.PARAM_INVALID, null,
                message);
    }

    /** 409：幂等键已存在但坐标/args_hash 与首写不一致。 */
    public static ToolLedgerException ledgerConflict(String message) {
        return conflict("TOOL_LEDGER_CONFLICT", message);
    }

    /** 409：execution 状态迁移冲突。 */
    public static ToolLedgerException stateConflict(String message) {
        return conflict("TOOL_EXECUTION_STATE_CONFLICT", message);
    }

    /** 409：旧 attempt 已被新 attempt 取代/重复回写其它终态。 */
    public static ToolLedgerException attemptStale(String message) {
        return conflict("TOOL_ATTEMPT_STALE", message);
    }

    /** 通用 409。 */
    public static ToolLedgerException conflict(String reasonCode, String message) {
        return new ToolLedgerException(HttpStatus.CONFLICT, ResultCode.PARAM_INVALID, reasonCode,
                message);
    }

    /** 503：开关关闭。 */
    public static ToolLedgerException disabled() {
        return new ToolLedgerException(HttpStatus.SERVICE_UNAVAILABLE, ResultCode.INTERNAL_ERROR,
                "TOOL_LEDGER_DISABLED",
                "工具执行账本未启用（verbot.tool-exec-ledger.enabled=false）");
    }
}