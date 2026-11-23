package com.verbot.task.service;

/**
 * delegate 派发被拒（WB-8 / L1-C3）。
 *
 * <p>用途：把「父状态/配额检查」中可预期的拒绝原因从事务内带到端点层，
 * 由 {@link TaskDelegateService} 统一映射为 HTTP 200 + {@code accepted=false + reason_code}
 * （卡 §2：拒绝不得静默创建半套数据；HTTP 200 与既有 callback 风格一致）。</p>
 *
 * <p>约定：{@link #reasonCode} 是稳定枚举（见 {@link TaskDelegateService} 常量），
 * {@link #getMessage()} 是可读说明，不含密钥/堆栈。</p>
 */
public class DelegateRejectedException extends RuntimeException {

    private final String reasonCode;

    public DelegateRejectedException(String reasonCode, String message) {
        super(message);
        this.reasonCode = reasonCode;
    }

    public String getReasonCode() {
        return reasonCode;
    }
}