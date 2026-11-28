package com.verbot.tool.ledger.service;

import java.util.Set;

/**
 * 工具执行账本状态机（C3-J · C3-C / Harness 设计 §7.2）。
 *
 * <p>本类只放纯常量与纯函数：状态集合、终态判定、序号/重试快照判定。
 * 落库迁移仍由 {@link ToolLedgerService} 在 execution 行锁下以条件 UPDATE 完成，
 * 纯函数化的目的是把状态机语义从 SQL/事务里抽出来单测。</p>
 *
 * <p>关键口径：</p>
 * <ul>
 *   <li>execution：{@code pending → running → succeeded/failed/unknown}；
 *       {@code failed → retry_wait → running}（仅服务端重试策略允许时）；</li>
 *   <li>{@code succeeded/unknown} 是不可逆终态；{@code failed} 可被重试推进，
 *       但对 finish 端点而言「已落库 failed」不允许再改写为其它终态（409）；</li>
 *   <li>attempt 只承载 {@code running/succeeded/failed/unknown}（不含 retry_wait）。</li>
 * </ul>
 */
public final class ToolLedgerState {

    public static final String PENDING = "pending";

    public static final String RUNNING = "running";

    public static final String SUCCEEDED = "succeeded";

    public static final String FAILED = "failed";

    public static final String UNKNOWN = "unknown";

    public static final String RETRY_WAIT = "retry_wait";

    /** execution 全部合法状态（查询入参校验用）。 */
    public static final Set<String> EXECUTION_ALL = Set.of(PENDING, RUNNING, SUCCEEDED, FAILED,
            UNKNOWN, RETRY_WAIT);

    /** execution 不可逆终态（succeeded/unknown）；failed 可由重试策略推进。 */
    public static final Set<String> EXECUTION_IRREVERSIBLE = Set.of(SUCCEEDED, UNKNOWN);

    /** finish 端点允许的目标态（客户端不得直接写 retry_wait）。 */
    public static final Set<String> EXECUTION_FINISH_TARGETS = Set.of(SUCCEEDED, FAILED, UNKNOWN);

    /** finish 端点一旦落库就不再接受改写（含 failed；重试只能走 attempt start）。 */
    public static final Set<String> EXECUTION_FINISH_LOCKED = Set.of(SUCCEEDED, FAILED, UNKNOWN);

    /** 允许开始 attempt 的 execution 状态（running 只允许同序号幂等，不开新 attempt）。 */
    public static final Set<String> EXECUTION_STARTABLE = Set.of(PENDING, RETRY_WAIT, FAILED);

    /** attempt 全部合法状态。 */
    public static final Set<String> ATTEMPT_ALL = Set.of(RUNNING, SUCCEEDED, FAILED, UNKNOWN);

    /** attempt 终态。 */
    public static final Set<String> ATTEMPT_TERMINAL = Set.of(SUCCEEDED, FAILED, UNKNOWN);

    /** 重试策略快照（C2：never/transient/idempotent）。 */
    public static final Set<String> RETRY_MODES = Set.of("never", "transient", "idempotent");

    /** 错误分类（设计 §7.4）。 */
    public static final Set<String> ERROR_CLASSES = Set.of("RetryableTransient", "NonRetryable",
            "OutcomeUnknown", "SideEffectCommitted");

    private ToolLedgerState() {
    }

    public static boolean isExecutionState(String state) {
        return state != null && EXECUTION_ALL.contains(state);
    }

    public static boolean isIrreversible(String state) {
        return state != null && EXECUTION_IRREVERSIBLE.contains(state);
    }

    public static boolean isFinishTarget(String state) {
        return state != null && EXECUTION_FINISH_TARGETS.contains(state);
    }

    public static boolean isFinishLocked(String state) {
        return state != null && EXECUTION_FINISH_LOCKED.contains(state);
    }

    public static boolean isStartable(String state) {
        return state != null && EXECUTION_STARTABLE.contains(state);
    }

    public static boolean isAttemptTerminal(String state) {
        return state != null && ATTEMPT_TERMINAL.contains(state);
    }

    public static boolean isRetryMode(String mode) {
        return mode != null && RETRY_MODES.contains(mode);
    }

    public static boolean isErrorClass(String errorClass) {
        return errorClass != null && ERROR_CLASSES.contains(errorClass);
    }

    /**
     * 本次失败后是否允许进入 retry_wait（只判断策略快照，不决定是否真的重试）。
     *
     * <p>{@code retry_mode=never} 或已达 {@code max_attempts} 时不进入 retry_wait；
     * 实际是否重试仍由 Python 策略（C3-R）决定。</p>
     */
    public static boolean retryAvailable(String retryMode, int attemptNo, int maxAttempts) {
        return retryMode != null && !"never".equals(retryMode) && attemptNo < Math.max(1, maxAttempts);
    }
}