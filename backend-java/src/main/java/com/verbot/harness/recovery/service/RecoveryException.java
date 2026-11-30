package com.verbot.harness.recovery.service;

/**
 * 恢复记录领域异常（H3-01）。
 *
 * <p>只携带机器可读 {@code reasonCode}，不绑定 HTTP 语义：本卡不产出 Controller，
 * claim/status API 与 HTTP 映射留给 H3-03；届时可由控制器把 reasonCode 映射为 400/404/409。
 * 错误信息中禁止包含正文、密钥或宿主路径。</p>
 */
public class RecoveryException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    /** 记录不存在（或对调用方不可见）。 */
    public static final String NOT_FOUND = "RECOVERY_NOT_FOUND";

    /** 入参非法。 */
    public static final String BAD_REQUEST = "RECOVERY_BAD_REQUEST";

    /** 幂等键命中但归属/原因不一致（数据损坏/串台防御）。 */
    public static final String DEDUP_CONFLICT = "RECOVERY_DEDUP_CONFLICT";

    /** 同一「源 run → 目标 run」已有恢复记录（唯一约束口径）。 */
    public static final String RUN_PAIR_CONFLICT = "RECOVERY_RUN_PAIR_CONFLICT";

    /** 非 pending（或同 owner 但租约已过期），不可 claim。 */
    public static final String NOT_CLAIMABLE = "RECOVERY_NOT_CLAIMABLE";

    /** claim 竞争失败（CAS 影响 0 行，行仍是 pending）。 */
    public static final String CLAIM_LOST = "RECOVERY_CLAIM_LOST";

    /** 迁移者不是当前 claim 持有者。 */
    public static final String NOT_OWNER = "RECOVERY_NOT_OWNER";

    /** 租约已过期（或从未 claim），迁移被拒绝。 */
    public static final String LEASE_EXPIRED = "RECOVERY_LEASE_EXPIRED";

    /** 非法迁移（终态回退/跳级/claim 走 transition）。 */
    public static final String ILLEGAL_TRANSITION = "RECOVERY_ILLEGAL_TRANSITION";

    /** 并发迁移导致状态已变化（CAS 影响 0 行）。 */
    public static final String STATE_CONFLICT = "RECOVERY_STATE_CONFLICT";

    private final String reasonCode;

    public RecoveryException(String reasonCode, String message) {
        super(message);
        this.reasonCode = reasonCode;
    }

    public String getReasonCode() {
        return reasonCode;
    }

    public static RecoveryException notFound() {
        return new RecoveryException(NOT_FOUND, "恢复记录不存在");
    }

    public static RecoveryException badRequest(String message) {
        return new RecoveryException(BAD_REQUEST, message);
    }

    public static RecoveryException conflict(String reasonCode, String message) {
        return new RecoveryException(reasonCode, message);
    }
}