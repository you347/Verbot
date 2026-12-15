package com.verbot.task.service;

import java.util.Map;
import java.util.Set;

/**
 * 任务状态机（单一事实来源）。
 *
 * <p>集中定义 tasks 表的状态集合与合法迁移，供回调守卫（{@code CallbackServiceImpl}）、
 * 写事务（{@code TaskWriteTxService}）与看门狗（{@code TaskWatchdog}）共用，避免各路径
 * 各自维护一套「允许的状态集合」导致口径漂移。</p>
 *
 * <p>区分两套口径：</p>
 * <ul>
 *   <li>{@link #LEGACY_NON_TERMINAL_TRANSITIONS}：旧协议（无 run_id）回调的非终态白名单，
 *       保持既有回调守卫语义（不做反向迁移）。</li>
 *   <li>{@link #canTransition}：内部派发/重试/取消/超时补偿的通用迁移校验：非终态之间
 *       按业务允许前进，任意非终态可收口到终态，终态不可回到非终态（重试是唯一例外：
 *       {@code error → retrying/executing}）。</li>
 * </ul>
 */
public final class TaskStateMachine {

    public static final String CREATED = "created";

    public static final String PLANNING = "planning";

    public static final String EXECUTING = "executing";

    public static final String WAITING_INPUT = "waiting_input";

    public static final String PAUSED = "paused";

    public static final String RETRYING = "retrying";

    public static final String DONE = "done";

    public static final String ERROR = "error";

    public static final String CANCELLED = "cancelled";

    /** 非终态集合：发号、取消、撤销收敛等「活跃任务」口径共用。 */
    public static final Set<String> ACTIVE_STATUSES =
            Set.of(CREATED, PLANNING, EXECUTING, WAITING_INPUT, RETRYING, PAUSED);

    /** 终态集合：进入后不再变更（除 error 允许人工重试）。 */
    public static final Set<String> TERMINAL_STATUSES = Set.of(DONE, ERROR, CANCELLED);

    /** 回调允许写入的状态集合（不含 created）。 */
    public static final Set<String> CALLBACK_STATUSES =
            Set.of(PLANNING, EXECUTING, WAITING_INPUT, PAUSED, DONE, ERROR, RETRYING, CANCELLED);

    /**
     * 无 {@code run_id} 的旧协议回调允许的非终态迁移（P5/B3）：当前状态 → 合法后继。
     *
     * <p>非终态同状态重报视为幂等更新（继续刷新摘要等字段）；任意非终态均可收口到终态。
     * 终态同状态幂等重放由 {@code CallbackServiceImpl} 前置单独处理。
     * 反向迁移（如 executing → planning）是乱序回调，一律拒绝。</p>
     */
    public static final Map<String, Set<String>> LEGACY_NON_TERMINAL_TRANSITIONS = Map.of(
            CREATED, Set.of(PLANNING, EXECUTING, WAITING_INPUT, RETRYING, PAUSED),
            PLANNING, Set.of(PLANNING, EXECUTING, WAITING_INPUT, RETRYING, PAUSED),
            EXECUTING, Set.of(EXECUTING, WAITING_INPUT, RETRYING, PAUSED),
            WAITING_INPUT, Set.of(WAITING_INPUT, EXECUTING, RETRYING),
            RETRYING, Set.of(RETRYING, PLANNING, EXECUTING, WAITING_INPUT, PAUSED),
            PAUSED, Set.of(PAUSED, EXECUTING, WAITING_INPUT, RETRYING));

    private TaskStateMachine() {
    }

    public static boolean isKnownStatus(String status) {
        return status != null && (ACTIVE_STATUSES.contains(status) || TERMINAL_STATUSES.contains(status));
    }

    public static boolean isTerminal(String status) {
        return status != null && TERMINAL_STATUSES.contains(status);
    }

    public static boolean isActive(String status) {
        return status != null && ACTIVE_STATUSES.contains(status);
    }

    /**
     * 旧协议回调迁移校验（与 {@code CallbackServiceImpl#isLegacyTransitionAllowed} 同口径）。
     */
    public static boolean isLegacyTransitionAllowed(String current, String next) {
        if (current == null || next == null) {
            return false;
        }
        if (TERMINAL_STATUSES.contains(next)) {
            return !TERMINAL_STATUSES.contains(current);
        }
        Set<String> allowed = LEGACY_NON_TERMINAL_TRANSITIONS.get(current);
        return allowed != null && allowed.contains(next);
    }

    /**
     * 内部路径（派发/重试/取消/超时补偿）迁移校验。
     *
     * <p>规则：同状态幂等允许；非终态 → 非终态需在旧协议白名单内；任意非终态可收口到终态；
     * 终态之间仅允许同状态与 {@code error → retrying/executing}（人工重试）。</p>
     */
    public static boolean canTransition(String from, String to) {
        if (!isKnownStatus(from) || !isKnownStatus(to)) {
            return false;
        }
        if (from.equals(to)) {
            return true;
        }
        if (isTerminal(from)) {
            return ERROR.equals(from) && (RETRYING.equals(to) || EXECUTING.equals(to));
        }
        if (isTerminal(to)) {
            return true;
        }
        return isLegacyTransitionAllowed(from, to);
    }
}
