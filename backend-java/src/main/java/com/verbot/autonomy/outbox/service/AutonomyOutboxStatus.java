package com.verbot.autonomy.outbox.service;

import java.util.Locale;

/**
 * 投递状态（K-C 契约 {@code AutonomyOutboxStatus}）。
 *
 * <p>{@code pending/failed} 为活动态（投递器可继续尝试）；{@code sent/dead} 为终态
 * （{@code dead} 是死信，需人工处理）。</p>
 */
public enum AutonomyOutboxStatus {

    PENDING("pending"),
    SENT("sent"),
    FAILED("failed"),
    DEAD("dead");

    private final String code;

    AutonomyOutboxStatus(String code) {
        this.code = code;
    }

    public String code() {
        return code;
    }

    /** 是否终态（mark-sent/mark-failed 冲突判定）。 */
    public boolean isTerminal() {
        return this == SENT || this == DEAD;
    }

    /** 解析（大小写不敏感）；非法返回 {@code null}。 */
    public static AutonomyOutboxStatus parse(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String normalized = raw.trim().toLowerCase(Locale.ROOT);
        for (AutonomyOutboxStatus status : values()) {
            if (status.code.equals(normalized)) {
                return status;
            }
        }
        return null;
    }
}