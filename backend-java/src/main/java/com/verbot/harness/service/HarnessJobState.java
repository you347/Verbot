package com.verbot.harness.service;

import java.util.Map;
import java.util.Set;

/**
 * Harness Job 状态机（H3A-J · R-Batch3A-规划 §3.1/§3.3）。
 *
 * <p>本类只放**纯常量与纯函数**：状态集合、终态判定、取消决策、事件名映射。
 * 所有落库迁移仍由 {@link HarnessJobService} 以条件 UPDATE 完成；纯函数化的目的是把
 * 状态机语义从 SQL/事务里抽出来单测（不依赖 DB），避免「跑一遍才知道对不对」。</p>
 *
 * <p>关键口径：</p>
 * <ul>
 *   <li>终态 = {@code succeeded/failed/timed_out/cancelled/cancel_failed}，终态不可逆；</li>
 *   <li>{@code unknown} 非终态但禁止自动重跑（租约清扫产物，只有运维/3B 对账处理）；</li>
 *   <li>只有 kill 确认后才写 {@code cancelled}，否则 {@code cancel_failed}（不假成功）。</li>
 * </ul>
 */
public final class HarnessJobState {

    public static final String QUEUED = "queued";

    public static final String RUNNING = "running";

    public static final String CANCEL_REQUESTED = "cancel_requested";

    public static final String SUCCEEDED = "succeeded";

    public static final String FAILED = "failed";

    public static final String TIMED_OUT = "timed_out";

    public static final String CANCELLED = "cancelled";

    public static final String CANCEL_FAILED = "cancel_failed";

    public static final String UNKNOWN = "unknown";

    /** 全部合法状态（创建/结果入参校验用）。 */
    public static final Set<String> ALL = Set.of(QUEUED, RUNNING, CANCEL_REQUESTED, SUCCEEDED,
            FAILED, TIMED_OUT, CANCELLED, CANCEL_FAILED, UNKNOWN);

    /** 终态：一经进入不可再迁移（重复上报同状态幂等，异状态 409）。 */
    public static final Set<String> TERMINAL = Set.of(SUCCEEDED, FAILED, TIMED_OUT, CANCELLED,
            CANCEL_FAILED);

    /** 结果上报允许的目标状态（不含 running/queued/cancel_requested）。 */
    public static final Set<String> RESULT_TARGETS = Set.of(SUCCEEDED, FAILED, TIMED_OUT, CANCELLED,
            CANCEL_FAILED, UNKNOWN);

    /** 人工重试仅允许失败/超时；unknown 与其它终态、非终态均不可重试。 */
    private static final Set<String> RETRYABLE = Set.of(FAILED, TIMED_OUT);

    /** 非终态（含 unknown）：租约清扫/取消只在这些状态上动作。 */
    private static final Set<String> ACTIVE = Set.of(QUEUED, RUNNING, CANCEL_REQUESTED, UNKNOWN);

    private HarnessJobState() {
    }

    public static boolean isKnown(String state) {
        return state != null && ALL.contains(state);
    }

    public static boolean isTerminal(String state) {
        return state != null && TERMINAL.contains(state);
    }

    public static boolean isActive(String state) {
        return state != null && ACTIVE.contains(state);
    }

    /** 是否可执行「claim → running」（只有 queued）。 */
    public static boolean isClaimable(String state) {
        return QUEUED.equals(state);
    }

    /** 是否允许人工重试（只有 failed/timed_out）。 */
    public static boolean isRetryable(String state) {
        return state != null && RETRYABLE.contains(state);
    }

    /** 执行者是否仍可心跳/上报结果（running/cancel_requested 才持有租约）。 */
    public static boolean isLeaseHolder(String state) {
        return RUNNING.equals(state) || CANCEL_REQUESTED.equals(state);
    }

    /** 状态 → canonical 事件名；非法状态返回 {@code null}。 */
    public static String eventName(String state) {
        if (state == null) {
            return null;
        }
        return switch (state) {
            case QUEUED -> "job_queued";
            case RUNNING -> "job_started";
            case SUCCEEDED -> "job_succeeded";
            case FAILED -> "job_failed";
            case TIMED_OUT -> "job_timed_out";
            case CANCEL_REQUESTED -> "job_cancel_requested";
            case CANCELLED -> "job_cancelled";
            case CANCEL_FAILED -> "job_cancel_failed";
            case UNKNOWN -> "job_unknown";
            default -> null;
        };
    }

    /**
     * 事件幂等键：{@code job:{job_id}:{state}}；{@code job_unknown} 可重复发生 → {@code null}。
     */
    public static String semanticKey(String jobId, String state) {
        return UNKNOWN.equals(state) ? null : "job:" + jobId + ":" + state;
    }

    /** 公共取消决策（用户点「取消」时对当前状态的处理）。 */
    public enum CancelAction {
        /** queued → cancelled，confirmed=true（无容器，直接取消）。 */
        CANCEL_NOW,
        /** running → cancel_requested，confirmed=false（等 Python kill 后确认）。 */
        REQUEST_CANCEL,
        /** 已在 cancel_requested：幂等返回 confirmed=false，不重复写事件。 */
        ALREADY_REQUESTED,
        /** 已是 cancelled：幂等返回 confirmed=true。 */
        ALREADY_CANCELLED,
        /** unknown：409 JOB_UNKNOWN（不做假确认）。 */
        REJECT_UNKNOWN,
        /** 其它终态：409（不可取消）。 */
        REJECT_FINISHED
    }

    /**
     * 用户取消状态机：只返回决策，不落库。
     *
     * @param state 当前状态，必须已登记
     */
    public static CancelAction userCancelAction(String state) {
        if (QUEUED.equals(state)) {
            return CancelAction.CANCEL_NOW;
        }
        if (RUNNING.equals(state)) {
            return CancelAction.REQUEST_CANCEL;
        }
        if (CANCEL_REQUESTED.equals(state)) {
            return CancelAction.ALREADY_REQUESTED;
        }
        if (CANCELLED.equals(state)) {
            return CancelAction.ALREADY_CANCELLED;
        }
        if (UNKNOWN.equals(state)) {
            return CancelAction.REJECT_UNKNOWN;
        }
        return CancelAction.REJECT_FINISHED;
    }

    /**
     * 内部 cancel（worker 上报 kill 结果）的目标状态：confirmed → cancelled，否则 cancel_failed。
     */
    public static String internalCancelTarget(boolean confirmed) {
        return confirmed ? CANCELLED : CANCEL_FAILED;
    }

    /** 终态重复上报是否幂等（同状态幂等；异状态 409）。 */
    public static boolean isIdempotentResult(String currentState, String targetState) {
        return isTerminal(currentState) && currentState.equals(targetState);
    }

    /** 结果入参是否可接受：只允许 {@link #RESULT_TARGETS}。 */
    public static boolean isResultTarget(String state) {
        return state != null && RESULT_TARGETS.contains(state);
    }

    /** 状态 → 中文/英文混合的可读文案（错误 message 用，不含宿主路径）。 */
    public static String describe(String state) {
        return state == null ? "null" : state;
    }

    /** 仅用于测试/日志的只读视图。 */
    public static Map<String, String> eventIndex() {
        return Map.of(QUEUED, "job_queued", RUNNING, "job_started", SUCCEEDED, "job_succeeded",
                FAILED, "job_failed", TIMED_OUT, "job_timed_out",
                CANCEL_REQUESTED, "job_cancel_requested", CANCELLED, "job_cancelled",
                CANCEL_FAILED, "job_cancel_failed", UNKNOWN, "job_unknown");
    }
}