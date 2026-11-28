package com.verbot.autonomy.inbox.service;

import java.util.Locale;

/**
 * 收件箱状态（K-C 契约 {@code AutonomyInboxStatus}）。
 *
 * <p>{@code pending/processing} 为活动态；{@code done/dropped/failed} 为终态。
 * 提案决策：approve→done、reject→dropped、defer 保持 pending。</p>
 */
public enum AutonomyInboxStatus {

    PENDING("pending"),
    PROCESSING("processing"),
    DONE("done"),
    DROPPED("dropped"),
    FAILED("failed");

    private final String code;

    AutonomyInboxStatus(String code) {
        this.code = code;
    }

    public String code() {
        return code;
    }

    /** 是否终态（ack/决策幂等判定）。 */
    public boolean isTerminal() {
        return this == DONE || this == DROPPED || this == FAILED;
    }

    /** 解析（大小写不敏感）；非法返回 {@code null}。 */
    public static AutonomyInboxStatus parse(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String normalized = raw.trim().toLowerCase(Locale.ROOT);
        for (AutonomyInboxStatus status : values()) {
            if (status.code.equals(normalized)) {
                return status;
            }
        }
        return null;
    }
}