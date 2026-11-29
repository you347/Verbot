package com.verbot.harness.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.harness.entity.HarnessJob;

import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

/**
 * {@code harness_jobs} 数据访问（H3A-J）。
 *
 * <p><b>原子性口径</b>：claim 走 {@link #selectForUpdate(String)}（{@code SELECT ... FOR UPDATE}）
 * 串行化同一 Job 的并发领取；所有状态迁移都是**条件 UPDATE**（WHERE 带当前 state 与
 * fencing_token），影响行数为 0 即视为并发变化/旧令牌，由 Service 映射为 409。
 * 不使用「读-改-写」的无条件 update，避免旧 worker 覆盖新状态。</p>
 *
 * <p><b>时钟</b>：租约与过期的比较阈值一律由 Java 传入（{@code now}），不依赖 DB
 * {@code NOW()}，避免应用/数据库时区不一致导致误清扫；{@code created_at} 由列默认值写入。</p>
 */
public interface HarnessJobMapper extends BaseMapper<HarnessJob> {

    /** 行锁读取（claim/取消/结果的状态机临界区）。 */
    @Select("SELECT * FROM harness_jobs WHERE job_id = #{jobId} FOR UPDATE")
    HarnessJob selectForUpdate(@Param("jobId") String jobId);

    /** 幂等键读取（不加锁：唯一约束兜底并发创建）。 */
    @Select("SELECT * FROM harness_jobs WHERE idempotency_key = #{idempotencyKey} LIMIT 1")
    HarnessJob selectByIdempotencyKey(@Param("idempotencyKey") String idempotencyKey);

    /** 锁未软注销用户行，串行化同一用户的重试创建与 queued 配额检查。 */
    @Select("SELECT id FROM users WHERE id = #{userId} AND is_deleted = 0 FOR UPDATE")
    Long lockActiveUser(@Param("userId") long userId);

    /**
     * 锁用户行（<b>不过滤</b> {@code is_deleted}），串行化同一用户的 queued 配额检查与插入。
     *
     * <p>与 {@link #lockActiveUser(long)} 的区别：create 的 404 语义只由 {@code tasks} 归属决定，
     * 用户软删不能因为「加锁」变成新的 404（retry 是用户主动操作，软删即 404，故仍用
     * {@code lockActiveUser}）。两者锁的是同一条 {@code users.id} 主键行，加锁顺序一致。</p>
     *
     * @return {@code null}=users 行不存在（tasks 归属数据异常）
     */
    @Select("SELECT id FROM users WHERE id = #{userId} FOR UPDATE")
    Long lockUserRow(@Param("userId") long userId);

    /**
     * 任务归属解析（A9：Java 反查 tasks，不信任 Python 传入的归属）。
     *
     * @return {@code null}=任务不存在；否则含 user_id/agent_id/is_deleted
     */
    @Select("SELECT user_id, agent_id, is_deleted FROM tasks WHERE id = #{taskId}")
    Map<String, Object> selectTaskScope(@Param("taskId") long taskId);

    /**
     * 任务归属解析（<b>当前读</b>）：{@code SELECT ... FOR UPDATE} 锁住 tasks 行。
     *
     * <p>create 专用。MySQL 默认 REPEATABLE READ 下，事务的第一次<b>普通</b> SELECT 会建立
     * 一致性快照；若在拿用户行锁之前用它读 tasks，后续 {@code countQueuedByUser} 与幂等重读
     * 都基于这个早于行锁的快照，看不到锁等待期间并发事务已提交的 Job——配额与幂等仍有
     * TOCTOU 窗口。先做当前读（当前读不建立快照），快照就建立在用户行锁之后
     * （同类先例：{@code TaskRunService#ensureTeamParentRun}）。</p>
     *
     * @return {@code null}=任务不存在；否则含 user_id/agent_id/is_deleted
     */
    @Select("SELECT user_id, agent_id, is_deleted FROM tasks WHERE id = #{taskId} FOR UPDATE")
    Map<String, Object> selectTaskScopeForUpdate(@Param("taskId") long taskId);

    /**
     * 按重试来源回读（M4：{@code uk_harness_jobs_retry_of} 兜底后的重读）。
     *
     * @return 该原 Job 的直接 retry；无则 {@code null}
     */
    @Select("SELECT * FROM harness_jobs WHERE retry_of_job_id = #{retryOfJobId} LIMIT 1")
    HarnessJob selectByRetryOfJobId(@Param("retryOfJobId") String retryOfJobId);

    /** 任务是否已软删（公共读路径统一 404 用）。 */
    @Select("SELECT is_deleted FROM tasks WHERE id = #{taskId}")
    Integer selectTaskDeleted(@Param("taskId") long taskId);

    /** 全局 running+cancel_requested（claim 配额）。 */
    @Select("SELECT COUNT(*) FROM harness_jobs WHERE state IN ('running','cancel_requested')")
    long countActiveRunning();

    /** 单用户 running+cancel_requested（claim 配额）。 */
    @Select("SELECT COUNT(*) FROM harness_jobs"
            + " WHERE state IN ('running','cancel_requested') AND user_id = #{userId}")
    long countActiveRunningByUser(@Param("userId") long userId);

    /** 单 run running+cancel_requested（claim 配额）。 */
    @Select("SELECT COUNT(*) FROM harness_jobs"
            + " WHERE state IN ('running','cancel_requested') AND run_id = #{runId}")
    long countActiveRunningByRun(@Param("runId") String runId);

    /** 单用户 queued（创建配额，防队列洪水）。 */
    @Select("SELECT COUNT(*) FROM harness_jobs WHERE state = 'queued' AND user_id = #{userId}")
    long countQueuedByUser(@Param("userId") long userId);

    /**
     * H2-02：按 state 一次聚合（指标 gauge 的数据源）。
     *
     * <p>返回 {@code [{state, cnt}]}；无行即无 Job。调用方按 state 取数、缺失按 0，
     * 不让「状态从未出现」变成缺序列（否则告警表达式会因序列不存在而静默）。</p>
     */
    @Select("SELECT state, COUNT(*) AS cnt FROM harness_jobs GROUP BY state")
    List<Map<String, Object>> countByState();

    /**
     * queued → running（claim）。条件：state 仍为 queued；同时写 worker/token/租约并累计 attempt_no。
     *
     * @return 1=领取成功；0=已被并发领取
     */
    @Update("UPDATE harness_jobs SET state = 'running', worker_id = #{workerId},"
            + " fencing_token = #{fencingToken}, lease_expires_at = #{leaseExpiresAt},"
            + " started_at = COALESCE(started_at, #{now}), attempt_no = attempt_no + 1,"
            + " spool_ref = CASE WHEN spool_ref = '' THEN #{spoolRef} ELSE spool_ref END"
            + " WHERE job_id = #{jobId} AND state = 'queued'")
    int markRunning(@Param("jobId") String jobId,
                    @Param("workerId") String workerId,
                    @Param("fencingToken") String fencingToken,
                    @Param("leaseExpiresAt") LocalDateTime leaseExpiresAt,
                    @Param("now") LocalDateTime now,
                    @Param("spoolRef") String spoolRef);

    /**
     * 心跳续约（只接受当前 token 且仍处于 running/cancel_requested）。
     *
     * @return 1=续约成功；0=token/状态不匹配
     */
    @Update("UPDATE harness_jobs SET lease_expires_at = #{leaseExpiresAt},"
            + " container_name = COALESCE(#{containerName}, container_name),"
            + " stdout_bytes = COALESCE(#{stdoutBytes}, stdout_bytes),"
            + " stderr_bytes = COALESCE(#{stderrBytes}, stderr_bytes)"
            + " WHERE job_id = #{jobId} AND fencing_token = #{fencingToken}"
            + "   AND state IN ('running','cancel_requested')")
    int renewLease(@Param("jobId") String jobId,
                   @Param("fencingToken") String fencingToken,
                   @Param("leaseExpiresAt") LocalDateTime leaseExpiresAt,
                   @Param("containerName") String containerName,
                   @Param("stdoutBytes") Long stdoutBytes,
                   @Param("stderrBytes") Long stderrBytes);

    /**
     * 非终态 → 结果/终态（result 与内部 cancel 共用）。条件带 token 与状态集合，
     * 旧令牌或已被清扫（token 置 NULL）时影响 0 行 → 409。
     */
    @Update("UPDATE harness_jobs SET state = #{state}, exit_code = #{exitCode},"
            + " timed_out = #{timedOut}, cancelled = #{cancelled}, truncated = #{truncated},"
            + " stdout_bytes = #{stdoutBytes}, stderr_bytes = #{stderrBytes},"
            + " spool_ref = #{spoolRef}, error_code = #{errorCode}, error_message = #{errorMessage},"
            + " finished_at = #{finishedAt}, output_retention_until = #{retentionUntil}"
            + " WHERE job_id = #{jobId} AND fencing_token = #{fencingToken}"
            + "   AND state IN ('queued','running','cancel_requested')")
    int finalizeWithToken(@Param("jobId") String jobId,
                          @Param("fencingToken") String fencingToken,
                          @Param("state") String state,
                          @Param("exitCode") Integer exitCode,
                          @Param("timedOut") boolean timedOut,
                          @Param("cancelled") boolean cancelled,
                          @Param("truncated") boolean truncated,
                          @Param("stdoutBytes") long stdoutBytes,
                          @Param("stderrBytes") long stderrBytes,
                          @Param("spoolRef") String spoolRef,
                          @Param("errorCode") String errorCode,
                          @Param("errorMessage") String errorMessage,
                          @Param("finishedAt") LocalDateTime finishedAt,
                          @Param("retentionUntil") LocalDateTime retentionUntil);

    /** queued → cancelled（用户取消 / Task stop 级联；无容器，直接终态）。 */
    @Update("UPDATE harness_jobs SET state = 'cancelled', cancelled = 1,"
            + " cancel_requested_at = COALESCE(cancel_requested_at, #{now}),"
            + " finished_at = #{now}, output_retention_until = #{retentionUntil}"
            + " WHERE job_id = #{jobId} AND state = 'queued'")
    int cancelQueued(@Param("jobId") String jobId,
                     @Param("now") LocalDateTime now,
                     @Param("retentionUntil") LocalDateTime retentionUntil);

    /** running → cancel_requested（等 Python kill 确认；confirmed 之前不写终态）。 */
    @Update("UPDATE harness_jobs SET state = 'cancel_requested',"
            + " cancel_requested_at = COALESCE(cancel_requested_at, #{now})"
            + " WHERE job_id = #{jobId} AND state = 'running'")
    int markCancelRequested(@Param("jobId") String jobId, @Param("now") LocalDateTime now);

    /** 某 run 下仍可级联的非终态 Job（queued/running/cancel_requested）。 */
    @Select("SELECT job_id FROM harness_jobs"
            + " WHERE run_id = #{runId} AND state IN ('queued','running','cancel_requested')"
            + " ORDER BY created_at ASC LIMIT 200")
    List<String> selectCancelableJobIdsByRun(@Param("runId") String runId);

    /** 租约已过期的在跑 Job（清扫候选）。 */
    @Select("SELECT job_id FROM harness_jobs"
            + " WHERE state IN ('running','cancel_requested')"
            + "   AND lease_expires_at IS NOT NULL AND lease_expires_at < #{now}"
            + " ORDER BY lease_expires_at ASC LIMIT 200")
    List<String> selectExpiredJobIds(@Param("now") LocalDateTime now);

    /**
     * spool 到期清理候选（H3B-J）：终态 + 保留期已过 + spool_ref 非空。
     *
     * <p>只读筛选；删除文件与清空 spool_ref 由 Service 逐条执行（文件 I/O 不进事务）。
     * 按 retention 升序，最老的先清。</p>
     */
    @Select("SELECT * FROM harness_jobs"
            + " WHERE state IN ('succeeded','failed','timed_out','cancelled','cancel_failed')"
            + "   AND output_retention_until IS NOT NULL AND output_retention_until < #{now}"
            + "   AND spool_ref <> ''"
            + " ORDER BY output_retention_until ASC LIMIT #{limit}")
    List<HarnessJob> selectSpoolCleanupCandidates(@Param("now") LocalDateTime now,
                                                  @Param("limit") int limit);

    /**
     * 清理成功后清空 spool_ref（保留 Job 行/事件）。条件带旧值，避免覆盖并发写入。
     *
     * @return 1=已清空；0=spool_ref 已被其它路径修改
     */
    @Update("UPDATE harness_jobs SET spool_ref = ''"
            + " WHERE job_id = #{jobId} AND spool_ref = #{spoolRef}")
    int clearSpoolRef(@Param("jobId") String jobId, @Param("spoolRef") String spoolRef);

    /**
     * 某 run 下尚未进入终态（含 unknown）的 Job 数（H3B-J stop 观测）。
     *
     * <p>unknown 计入「未确认」：它不是终态，不能据此声称后台任务已安全结束。</p>
     */
    @Select("SELECT COUNT(*) FROM harness_jobs WHERE run_id = #{runId}"
            + " AND state NOT IN ('succeeded','failed','timed_out','cancelled','cancel_failed')")
    long countNonTerminalByRun(@Param("runId") String runId);

    /**
     * 过期 → unknown，并清空 worker/token/租约（A6：不自动重跑，交人工/3B 对账）。
     *
     * @return 1=本轮成功置 unknown；0=租约已被心跳续约或状态已变化
     */
    @Update("UPDATE harness_jobs SET state = 'unknown', worker_id = NULL,"
            + " fencing_token = NULL, lease_expires_at = NULL"
            + " WHERE job_id = #{jobId} AND state = #{fromState}"
            + "   AND lease_expires_at IS NOT NULL AND lease_expires_at < #{now}")
    int markUnknownIfExpired(@Param("jobId") String jobId,
                             @Param("fromState") String fromState,
                             @Param("now") LocalDateTime now);

    /** 公共列表：当前用户、任务未软删、按 created_at DESC + job_id DESC 的 keyset 分页。 */
    @Select("<script>"
            + "SELECT j.* FROM harness_jobs j WHERE j.user_id = #{userId}"
            + " AND EXISTS (SELECT 1 FROM tasks t WHERE t.id = j.task_id AND t.is_deleted = 0)"
            + "<if test='taskId != null'> AND j.task_id = #{taskId}</if>"
            + "<if test='state != null'> AND j.state = #{state}</if>"
            + "<if test='cursorCreatedAt != null'>"
            + "  AND (j.created_at &lt; #{cursorCreatedAt}"
            + "       OR (j.created_at = #{cursorCreatedAt} AND j.job_id &lt; #{cursorJobId}))"
            + "</if>"
            + " ORDER BY j.created_at DESC, j.job_id DESC"
            + " LIMIT #{limit}"
            + "</script>")
    List<HarnessJob> selectUserJobs(@Param("userId") long userId,
                                    @Param("taskId") Long taskId,
                                    @Param("state") String state,
                                    @Param("cursorCreatedAt") LocalDateTime cursorCreatedAt,
                                    @Param("cursorJobId") String cursorJobId,
                                    @Param("limit") int limit);

    /** 游标解析：返回该用户下 cursor Job 的 created_at；不归属/不存在返回 null。 */
    @Select("SELECT created_at FROM harness_jobs WHERE job_id = #{jobId} AND user_id = #{userId}")
    LocalDateTime selectCursorCreatedAt(@Param("userId") long userId,
                                        @Param("jobId") String jobId);

    /** 内部列表（Python 轮询 queued；按 created_at ASC 先到先领）。 */
    @Select("<script>"
            + "SELECT * FROM harness_jobs"
            + "<if test='state != null'> WHERE state = #{state}</if>"
            + " ORDER BY created_at ASC, job_id ASC"
            + " LIMIT #{limit}"
            + "</script>")
    List<HarnessJob> selectInternalJobs(@Param("state") String state, @Param("limit") int limit);
}