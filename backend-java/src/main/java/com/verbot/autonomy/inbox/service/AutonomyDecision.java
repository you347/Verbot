package com.verbot.autonomy.inbox.service;

import java.util.Locale;

/**
 * 提案决策（K-C 契约 {@code AutonomyDecision}）：approve/reject/defer。
 *
 * <p>approve→done、reject→dropped、defer 保持 pending 并推迟 {@code available_at}。
 * 同一 decision 重复提交幂等；不同 decision 409。</p>
 */
public enum AutonomyDecision {

    APPROVE("approve"),
    REJECT("reject"),
    DEFER("defer");

    private final String code;

    AutonomyDecision(String code) {
        this.code = code;
    }

    public String code() {
        return code;
    }

    /** 解析（大小写不敏感）；非法返回 {@code null}。 */
    public static AutonomyDecision parse(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String normalized = raw.trim().toLowerCase(Locale.ROOT);
        for (AutonomyDecision decision : values()) {
            if (decision.code.equals(normalized)) {
                return decision;
            }
        }
        return null;
    }
}