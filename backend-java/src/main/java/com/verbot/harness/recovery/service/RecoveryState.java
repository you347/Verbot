package com.verbot.harness.recovery.service;

import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 任务运行恢复状态机（H3-01 · Harness Phase 3 §8.2）。
 *
 * <p>本类只放<b>纯常量与纯函数</b>：合法状态、终态判定、迁移矩阵。所有落库迁移仍由
 * {@link TaskRunRecoveryService} 以条件 UPDATE（CAS）完成；纯函数化的目的是把状态机语义
 * 从 SQL/事务里抽出来单测，避免「跑一遍才知道对不对」。</p>
 *
 * <p>关键口径：</p>
 * <ul>
 *   <li>主链：{@code pending → claimed → dispatching → running → succeeded}；</li>
 *   <li>旁路：非终态 → {@code failed} / {@code cancelled}；</li>
 *   <li>终态 = {@code succeeded/failed/cancelled}，终态不可回退（任何出边都不允许）；</li>
 *   <li>{@code claimed} 只能由 claim（CAS 仅 pending）进入，不是普通 transition 目标。</li>
 * </ul>
 */
public final class RecoveryState {

    public static final String PENDING = "pending";

    public static final String CLAIMED = "claimed";

    public static final String DISPATCHING = "dispatching";

    public static final String RUNNING = "running";

    public static final String SUCCEEDED = "succeeded";

    public static final String FAILED = "failed";

    public static final String CANCELLED = "cancelled";

    /** 全部合法状态（查询/入参校验用）。 */
    public static final Set<String> ALL = Set.of(PENDING, CLAIMED, DISPATCHING, RUNNING,
            SUCCEEDED, FAILED, CANCELLED);

    /** 终态：一经进入不可再迁移。 */
    public static final Set<String> TERMINAL = Set.of(SUCCEEDED, FAILED, CANCELLED);

    /** 非终态（在途恢复；claim 配额/活跃判定用）。 */
    public static final Set<String> ACTIVE = Set.of(PENDING, CLAIMED, DISPATCHING, RUNNING);

    /** 允许迁移的目标（claim 单独处理，不在此表）。 */
    private static final Map<String, Set<String>> ALLOWED = Map.of(
            PENDING, Set.of(FAILED, CANCELLED),
            CLAIMED, Set.of(DISPATCHING, FAILED, CANCELLED),
            DISPATCHING, Set.of(RUNNING, FAILED, CANCELLED),
            RUNNING, Set.of(SUCCEEDED, FAILED, CANCELLED),
            SUCCEEDED, Set.of(),
            FAILED, Set.of(),
            CANCELLED, Set.of());

    private RecoveryState() {
    }

    public static boolean isKnown(String status) {
        return status != null && ALL.contains(status);
    }

    public static boolean isTerminal(String status) {
        return status != null && TERMINAL.contains(status);
    }

    public static boolean isActive(String status) {
        return status != null && ACTIVE.contains(status);
    }

    /** 是否可 claim（只有 pending）。 */
    public static boolean isClaimable(String status) {
        return PENDING.equals(status);
    }

    /**
     * 状态迁移是否合法（不含同状态幂等；同状态由调用方先判定为 no-op）。
     *
     * @return {@code false} = 非法迁移（终态出边、跳级、claim 走 transition 等）
     */
    public static boolean canTransition(String from, String to) {
        if (from == null || to == null) {
            return false;
        }
        return ALLOWED.getOrDefault(from, Set.of()).contains(to);
    }

    /** 只读视图（测试/日志用）。 */
    public static Map<String, Set<String>> transitions() {
        return ALLOWED;
    }

    /** 状态列表（统计补零用，顺序稳定）。 */
    public static List<String> all() {
        return List.of(PENDING, CLAIMED, DISPATCHING, RUNNING, SUCCEEDED, FAILED, CANCELLED);
    }

    public static String describe(String status) {
        return status == null ? "null" : status;
    }
}