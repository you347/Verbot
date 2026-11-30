package com.verbot.harness.recovery.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.harness.recovery.entity.TaskRunRecovery;

import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

/**
 * {@code task_run_recoveries} 数据访问（H3-01）。
 *
 * <p><b>原子性口径</b>：claim 与状态迁移都是<b>条件 UPDATE</b>（CAS）——WHERE 带当前
 * {@code status}、{@code claimed_by} 与未过期 {@code lease_until}；影响行数为 0 即视为
 * 并发变化/非 owner/租约过期，由 Service 重读后映射为精确 reason_code。不做「读-改-写」的
 * 无条件 UPDATE，避免旧 worker 覆盖新状态或终态被回退。</p>
 *
 * <p><b>时钟</b>：{@code now}/{@code leaseUntil} 一律由 Java 传入，不依赖 DB {@code NOW()}，
 * 避免应用/数据库时区不一致导致租约误判。</p>
 *
 * <p><b>唯一约束兜底</b>：创建并发由 {@code dedup_key} 与
 * {@code (source_run_id, target_run_id)} 两个唯一键兜底；Service 捕获
 * {@code DuplicateKeyException} 后按幂等键重读。</p>
 */
public interface TaskRunRecoveryMapper extends BaseMapper<TaskRunRecovery> {

    /** 按恢复记录ID读取（不存在返回 null）。 */
    @Select("SELECT * FROM task_run_recoveries WHERE recovery_id = #{recoveryId}")
    TaskRunRecovery selectByRecoveryId(@Param("recoveryId") String recoveryId);

    /** 按幂等键读取（不加锁：唯一约束兜底并发创建）。 */
    @Select("SELECT * FROM task_run_recoveries WHERE dedup_key = #{dedupKey} LIMIT 1")
    TaskRunRecovery selectByDedupKey(@Param("dedupKey") String dedupKey);

    /** 按「源 run → 目标 run」读取（唯一键兜底后的回读，审计口径）。 */
    @Select("SELECT * FROM task_run_recoveries"
            + " WHERE source_run_id = #{sourceRunId} AND target_run_id = #{targetRunId} LIMIT 1")
    TaskRunRecovery selectBySourceAndTarget(@Param("sourceRunId") String sourceRunId,
                                            @Param("targetRunId") String targetRunId);

    /**
     * 某源 run 的在途恢复（非终态），最多一条返回；无则 null。
     *
     * <p>H3-02 恢复资格判定用：同一源 run 不允许并行在途恢复。</p>
     */
    @Select("SELECT * FROM task_run_recoveries"
            + " WHERE source_run_id = #{sourceRunId}"
            + "   AND status IN ('pending','claimed','dispatching','running')"
            + " ORDER BY id DESC LIMIT 1")
    TaskRunRecovery selectActiveBySourceRunId(@Param("sourceRunId") String sourceRunId);

    /** 任务维度的恢复记录（审计/排障；created_at DESC, id DESC）。 */
    @Select("SELECT * FROM task_run_recoveries"
            + " WHERE task_id = #{taskId} AND user_id = #{userId}"
            + " ORDER BY created_at DESC, id DESC LIMIT #{limit}")
    List<TaskRunRecovery> selectByTask(@Param("taskId") long taskId,
                                       @Param("userId") long userId,
                                       @Param("limit") int limit);

    /**
     * 按状态一次聚合（指标/统计的数据源）。
     *
     * <p>返回 {@code [{status, cnt}]}；无行即无记录。调用方按 {@link com.verbot.harness.recovery.service.RecoveryState#all()}
     * 取数、缺失按 0，不让「状态从未出现」变成缺序列。</p>
     */
    @Select("SELECT status, COUNT(*) AS cnt FROM task_run_recoveries GROUP BY status")
    List<Map<String, Object>> countByStatus();

    /**
     * pending → claimed（claim 单赢家）。同时写 holder/租约并累计 attempts。
     *
     * @return 1=领取成功；0=已被并发领取/状态不是 pending
     */
    @Update("UPDATE task_run_recoveries SET status = 'claimed', claimed_by = #{claimedBy},"
            + " lease_until = #{leaseUntil}, attempts = attempts + 1, updated_at = #{now}"
            + " WHERE recovery_id = #{recoveryId} AND status = 'pending'")
    int markClaimed(@Param("recoveryId") String recoveryId,
                    @Param("claimedBy") String claimedBy,
                    @Param("leaseUntil") LocalDateTime leaseUntil,
                    @Param("now") LocalDateTime now);

    /**
     * 非 claim 的状态迁移（CAS）。条件：
     * <ul>
     *   <li>{@code status = expectedStatus}（防并发覆盖/终态回退）；</li>
     *   <li>{@code claimed_by = claimedBy}（非 owner 拒绝）；</li>
     *   <li>{@code lease_until IS NOT NULL AND lease_until > now}（过期租约拒绝）。</li>
     * </ul>
     *
     * <p>终态（{@code clearLease=true}）清空 {@code lease_until} 并保留 {@code claimed_by}
     * 作审计；非终态续租到 {@code renewedLeaseUntil}。{@code lastError} 非空时覆盖。</p>
     *
     * @return 1=迁移成功；0=状态/owner/租约任一条件不满足
     */
    @Update("<script>"
            + "UPDATE task_run_recoveries SET status = #{targetStatus}, updated_at = #{now}"
            + "<if test='clearLease'>, lease_until = NULL</if>"
            + "<if test='!clearLease'>, lease_until = #{renewedLeaseUntil}</if>"
            + "<if test='lastError != null'>, last_error = #{lastError}</if>"
            + " WHERE recovery_id = #{recoveryId} AND status = #{expectedStatus}"
            + "   AND claimed_by = #{claimedBy}"
            + "   AND lease_until IS NOT NULL AND lease_until &gt; #{now}"
            + "</script>")
    int transition(@Param("recoveryId") String recoveryId,
                   @Param("expectedStatus") String expectedStatus,
                   @Param("targetStatus") String targetStatus,
                   @Param("claimedBy") String claimedBy,
                   @Param("clearLease") boolean clearLease,
                   @Param("renewedLeaseUntil") LocalDateTime renewedLeaseUntil,
                   @Param("lastError") String lastError,
                   @Param("now") LocalDateTime now);

    /**
     * pending 旁路（无 owner/租约）：pending → failed/cancelled。
     *
     * <p>H3-01 状态机允许 pending 直接旁路，但 pending 尚未 claim，没有 claimed_by/lease；
     * 因此单独用 CAS 只校验 status='pending'。</p>
     *
     * @return 1=迁移成功；0=状态已变化（并发 claim/取消）
     */
    @Update("UPDATE task_run_recoveries SET status = #{targetStatus}, lease_until = NULL,"
            + " last_error = #{lastError}, updated_at = #{now}"
            + " WHERE recovery_id = #{recoveryId} AND status = 'pending'")
    int abandonPending(@Param("recoveryId") String recoveryId,
                       @Param("targetStatus") String targetStatus,
                       @Param("lastError") String lastError,
                       @Param("now") LocalDateTime now);
}