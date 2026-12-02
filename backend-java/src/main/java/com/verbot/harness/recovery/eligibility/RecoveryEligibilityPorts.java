package com.verbot.harness.recovery.eligibility;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 恢复资格判定只读端口（H3-02 · Harness Phase 3 §8.3）。
 *
 * <p><b>只读契约</b>：所有方法只查询快照，不得产生副作用；实现方可直接读 MySQL / 查询
 * checkpoint / 调用 Java 内部 API，也可在测试中用内存桩替换。判定器本身不写 DB、不建
 * {@code task_runs}、不调用 Python。后续 Java/Python 接线只需实现本接口。</p>
 *
 * <p><b>脱敏契约</b>：快照只允许携带短枚举、计数与 run_id；<b>禁止</b>携带任务正文、
 * 工具参数、命令、密钥、token 或完整 checkpoint 内容。判定结果 evidence 同样只投影这些字段。</p>
 *
 * <p>各快照缺省值口径：调用方查不到记录时应返回 {@code null}（task/mandate/checkpoint/history）
 * 或空列表（runs），由判定器统一 fail-closed，不要用伪造的空快照掩盖缺失。</p>
 */
public interface RecoveryEligibilityPorts {

    /** 任务状态枚举（与 {@code tasks.status} 一致；用于 evidence 脱敏白名单）。 */
    String TASK_WAITING_INPUT = "waiting_input";

    /** run 终态。 */
    String RUN_ENDED = "ended";

    /** checkpoint 边界：干净边界。 */
    String BOUNDARY_CLEAN = "clean";

    /** checkpoint 边界：等待用户输入边界。 */
    String BOUNDARY_WAITING_INPUT = "waiting_input";

    /** checkpoint 边界：存在在途/未知副作用。 */
    String BOUNDARY_DIRTY = "dirty";

    /** checkpoint 边界：无法判定。 */
    String BOUNDARY_UNKNOWN = "unknown";

    /**
     * 读取任务快照。
     *
     * @param taskId 任务 ID
     * @return 不存在时返回 {@code null}；软删任务返回 {@code deleted=true}
     */
    TaskSnapshot loadTask(long taskId);

    /**
     * 读取任务的全部 run（按任意顺序；判定器自行按 run_id 匹配与统计）。
     *
     * @param taskId 任务 ID
     * @return 不存在时返回空列表，不得返回 {@code null}
     */
    List<RunSnapshot> listRuns(long taskId);

    /**
     * 读取任务授权（Mandate）快照。
     *
     * @param taskId 任务 ID
     * @return 未签发时返回 {@code null}
     */
    MandateSnapshot loadMandate(long taskId);

    /**
     * 读取指定源 run 的 checkpoint 边界快照。
     *
     * @param sourceRunId 源 run 的 {@code task_runs.run_id}（UUID）
     * @return checkpoint 不存在/不可读时返回 {@code null}
     */
    CheckpointSnapshot loadCheckpoint(String sourceRunId);

    /**
     * 读取副作用阻塞快照（H3-04）：unknown/未终态 Job、unknown/未终态工具、未消费审批。
     *
     * <p>判定器对「任一计数 &gt; 0」一律拒绝，防止在副作用未收口时恢复导致重复执行；
     * 实现方查询失败应返回 {@code null}，由判定器 fail-closed。</p>
     *
     * @param taskId 任务 ID
     * @return 阻塞快照；查询失败返回 {@code null}
     */
    SideEffectSnapshot loadSideEffects(long taskId);

    /**
     * 读取自动恢复历史计数。
     *
     * <p>口径：{@code sameSourceAutoRecovered} = 该源 run 是否已经自动恢复过（无论原因）；
     * {@code sameReasonAutoRecoveries} = 该任务在该原因下已自动恢复的次数（每类失败上限 1 次）。
     * 只统计<b>自动</b>恢复，人工触发的恢复不计入。</p>
     *
     * @param taskId      任务 ID
     * @param sourceRunId 源 run ID
     * @param reason      恢复原因（已 trim；非空）
     * @return 无历史时返回 {@code null}（判定器 fail-closed）
     */
    RecoveryHistory loadHistory(long taskId, String sourceRunId, String reason);

    /**
     * 任务快照。
     *
     * @param taskId    任务 ID
     * @param status    {@code tasks.status}
     * @param userId    归属用户 ID
     * @param agentId   智能体 ID
     * @param deleted   是否软删
     * @param updatedAt 最后更新时间
     */
    record TaskSnapshot(Long taskId, String status, Long userId, Long agentId,
                        boolean deleted, LocalDateTime updatedAt) {
    }

    /**
     * run 快照。
     *
     * @param runId      {@code task_runs.run_id}
     * @param state      pending/running/ended
     * @param endedReason completed/error/cancelled/restarted/revoked/superseded
     * @param endedAt    结束时间
     */
    record RunSnapshot(String runId, String state, String endedReason, LocalDateTime endedAt) {
    }

    /**
     * 授权快照。
     *
     * @param active    是否有效（未撤销）
     * @param revokedAt 撤销时间；null = 未撤销
     */
    record MandateSnapshot(boolean active, LocalDateTime revokedAt) {
    }

    /**
     * checkpoint 边界快照（只含判定所需字段，不含 checkpoint 正文）。
     *
     * @param state                        图状态（如 waiting_input/executing）
     * @param interrupts                   待处理中断数量
     * @param boundary                     clean/waiting_input/dirty/unknown
     * @param unknownTool                  是否存在 unknown 终态的工具执行
     * @param unfinishedNonIdempotentWrite 是否存在未完成的非幂等写
     */
    record CheckpointSnapshot(String state, int interrupts, String boundary,
                              boolean unknownTool, boolean unfinishedNonIdempotentWrite) {
    }

    /**
     * 自动恢复历史。
     *
     * @param sameSourceAutoRecovered  同一源 run 是否已自动恢复
     * @param sameReasonAutoRecoveries 同一原因已自动恢复次数
     */
    record RecoveryHistory(boolean sameSourceAutoRecovered, int sameReasonAutoRecoveries) {
    }

    /**
     * 副作用阻塞快照（H3-04；只含计数，不含命令/参数/正文）。
     *
     * @param unknownJobs         {@code harness_jobs.state='unknown'} 数
     * @param nonTerminalJobs     非终态 Job 数（queued/running/cancel_requested/cancel_failed）
     * @param unknownTools        {@code tool_executions.state='unknown'} 数
     * @param nonTerminalTools    非终态工具数（pending/running/retry_wait）
     * @param pendingApprovals    未消费审批数（requested/submitting 且未过期）
     */
    record SideEffectSnapshot(int unknownJobs, int nonTerminalJobs,
                              int unknownTools, int nonTerminalTools,
                              int pendingApprovals) {
    }
}