package com.verbot.autonomy.goal.service;

import java.util.Locale;

/**
 * 目标状态机（K-J1；{@code contracts/openapi/java-api.yaml#AutonomyGoalStatus}）。
 *
 * <p>允许的迁移（规划 §3 / 契约 PATCH 描述）：</p>
 * <pre>
 * active   → paused | achieved | abandoned
 * paused   → active | abandoned
 * achieved → （终态，只允许相同状态幂等）
 * abandoned→ （终态，只允许相同状态幂等）
 * </pre>
 *
 * <p>相同状态的重复提交由调用方按「幂等 200、不重复发事件」处理（本枚举返回
 * {@code null} 表示无需迁移）；其它非法迁移映射 409 {@code AUTONOMY_GOAL_STATE_CONFLICT}。
 * {@code paused → achieved} 不在契约允许集合内（契约只写 {@code active → achieved}）。</p>
 */
public enum AutonomyGoalStatus {

    ACTIVE("active", false),
    PAUSED("paused", false),
    ACHIEVED("achieved", true),
    ABANDONED("abandoned", true);

    private final String code;

    private final boolean terminal;

    AutonomyGoalStatus(String code, boolean terminal) {
        this.code = code;
        this.terminal = terminal;
    }

    public String code() {
        return code;
    }

    public boolean isTerminal() {
        return terminal;
    }

    /** 严格解析（trim 后小写匹配）；非法值返回 {@code null}，由服务层映射 400。 */
    public static AutonomyGoalStatus parse(String raw) {
        if (raw == null) {
            return null;
        }
        String normalized = raw.trim().toLowerCase(Locale.ROOT);
        for (AutonomyGoalStatus status : values()) {
            if (status.code.equals(normalized)) {
                return status;
            }
        }
        return null;
    }

    /**
     * 迁移是否合法；相同状态返回 true（幂等），终态/跨状态非法迁移返回 false。
     */
    public static boolean canTransition(AutonomyGoalStatus from, AutonomyGoalStatus to) {
        if (from == null || to == null) {
            return false;
        }
        if (from == to) {
            return true;
        }
        return switch (from) {
            case ACTIVE -> to == PAUSED || to == ACHIEVED || to == ABANDONED;
            case PAUSED -> to == ACTIVE || to == ABANDONED;
            case ACHIEVED, ABANDONED -> false;
        };
    }

    /**
     * 状态迁移对应的 canonical 事件名；相同状态（幂等）返回 {@code null}。
     *
     * @throws IllegalArgumentException 非法迁移（调用方应先校验 {@link #canTransition}）
     */
    public static String eventName(AutonomyGoalStatus from, AutonomyGoalStatus to) {
        if (from == to) {
            return null;
        }
        if (!canTransition(from, to)) {
            throw new IllegalArgumentException("非法目标状态迁移：" + from + " → " + to);
        }
        return switch (to) {
            case PAUSED -> "goal_paused";
            case ACTIVE -> "goal_resumed";
            case ACHIEVED -> "goal_achieved";
            case ABANDONED -> "goal_abandoned";
        };
    }

    /** 状态迁移事件（paused/resumed/achieved/abandoned）的稳定语义键。 */
    public static String semanticKey(long goalId, AutonomyGoalStatus to) {
        return switch (to) {
            case PAUSED -> "goal:" + goalId + ":paused";
            case ACTIVE -> "goal:" + goalId + ":resumed";
            case ACHIEVED -> "goal:" + goalId + ":achieved";
            case ABANDONED -> "goal:" + goalId + ":abandoned";
        };
    }
}