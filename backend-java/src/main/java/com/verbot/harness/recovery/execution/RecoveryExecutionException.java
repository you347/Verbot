package com.verbot.harness.recovery.execution;

/**
 * 恢复执行失败（H3-02 执行层）。
 *
 * <p>只携带机器可读 {@code reasonCode} 与安全文案；禁止正文/密钥/宿主路径。
 * 失败时执行层已显式补偿（recovery failed + target run ended error），调用方无需猜测。</p>
 */
public class RecoveryExecutionException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    /** 资格判定拒绝（reasonCode 见 {@code RecoveryEligibilityService}）。 */
    public static final String NOT_ELIGIBLE = "RECOVERY_NOT_ELIGIBLE";

    /** 任务不存在或已软删。 */
    public static final String TASK_NOT_FOUND = "RECOVERY_TASK_NOT_FOUND";

    /** 恢复记录不存在（状态查询端点）。 */
    public static final String RECOVERY_NOT_FOUND = "RECOVERY_NOT_FOUND";

    /** H3-01 创建命中既有记录（并发/幂等冲突），本次不接管。 */
    public static final String ALREADY_EXISTS = "RECOVERY_ALREADY_EXISTS";

    /** 创建/claim/状态迁移/Python 重挂/run 收口任一失败。 */
    public static final String EXECUTION_FAILED = "RECOVERY_EXECUTION_FAILED";

    private final String reasonCode;

    public RecoveryExecutionException(String reasonCode, String message) {
        super(message);
        this.reasonCode = reasonCode;
    }

    public RecoveryExecutionException(String reasonCode, String message, Throwable cause) {
        super(message, cause);
        this.reasonCode = reasonCode;
    }

    public String getReasonCode() {
        return reasonCode;
    }
}