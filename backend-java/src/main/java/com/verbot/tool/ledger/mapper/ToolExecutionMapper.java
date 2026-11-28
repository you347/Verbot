package com.verbot.tool.ledger.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.tool.ledger.entity.ToolExecution;

import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

/**
 * {@code tool_executions} 数据访问（C3-J）。
 *
 * <p><b>并发口径</b>：所有写迁移都先由 Service 对 execution 行做
 * {@link #selectForUpdate(String)} 串行化（同一 execution 的 attempt 创建/结束/收敛互斥），
 * 再用<b>条件 UPDATE</b>（WHERE 带当前 state）落库；影响行数为 0 视为并发变化 → 409。
 * 不使用无条件「读-改-写」，避免旧 attempt 或迟到请求覆盖新状态。</p>
 *
 * <p><b>时钟</b>：{@code now} 一律由 Java 传入（不依赖 DB NOW()），与 harness_jobs 口径一致；
 * {@code created_at/updated_at} 在创建时显式写入，其余更新显式刷新 {@code updated_at}。</p>
 */
public interface ToolExecutionMapper extends BaseMapper<ToolExecution> {

    /** 行锁读取（状态机临界区；同一 execution 的写操作串行化）。 */
    @Select("SELECT * FROM tool_executions WHERE execution_id = #{executionId} FOR UPDATE")
    ToolExecution selectForUpdate(@Param("executionId") String executionId);

    /** 普通读取（测试/只读复核；不加锁）。 */
    @Select("SELECT * FROM tool_executions WHERE execution_id = #{executionId}")
    ToolExecution selectByExecutionId(@Param("executionId") String executionId);

    /** 按幂等键读取（不加锁；唯一约束兜底并发创建）。 */
    @Select("SELECT * FROM tool_executions WHERE idempotency_key = #{idempotencyKey} LIMIT 1")
    ToolExecution selectByIdempotencyKey(@Param("idempotencyKey") String idempotencyKey);

    /**
     * 并发创建冲突后的读回（加共享锁读，绕过 REPEATABLE READ 快照，能看到已提交的赢家行）。
     *
     * <p>刻意用 {@code FOR SHARE} 而非 {@code FOR UPDATE}：duplicate-key INSERT 失败后
     * 事务通常已持有该唯一索引记录的共享锁，升级为排他锁会与仍在等待插入的并发事务形成死锁；
     * 共享锁读既能读到最新已提交行，又不触发锁升级。</p>
     */
    @Select("SELECT * FROM tool_executions WHERE idempotency_key = #{idempotencyKey}"
            + " LIMIT 1 FOR SHARE")
    ToolExecution selectByIdempotencyKeyForShare(@Param("idempotencyKey") String idempotencyKey);

    /**
     * 任务归属解析（C3-C：Java 反查 tasks，不信任客户端归属；本表不存 user_id）。
     *
     * @return {@code null}=任务不存在；否则含 user_id/agent_id/is_deleted
     */
    @Select("SELECT user_id, agent_id, is_deleted FROM tasks WHERE id = #{taskId}")
    Map<String, Object> selectTaskScope(@Param("taskId") long taskId);

    /**
     * 开始 attempt：pending/retry_wait/failed → running；累计 attempt_count、清 finished_at。
     *
     * <p>调用方已持有 execution 行锁；条件保留状态集合作为防御（0 行 → 409）。</p>
     *
     * @return 1=迁移成功；0=状态已被并发改变
     */
    @Update("UPDATE tool_executions SET state = 'running',"
            + " attempt_count = GREATEST(attempt_count, #{attemptNo}),"
            + " finished_at = NULL, updated_at = #{now}"
            + " WHERE execution_id = #{executionId}"
            + "   AND state IN ('pending','retry_wait','failed')")
    int markRunning(@Param("executionId") String executionId,
                    @Param("attemptNo") int attemptNo,
                    @Param("now") LocalDateTime now);

    /** attempt failed 且策略仍可重试 → retry_wait（非终态；finish 不写 finished_at）。 */
    @Update("UPDATE tool_executions SET state = 'retry_wait', updated_at = #{now}"
            + " WHERE execution_id = #{executionId} AND state = 'running'")
    int markRetryWait(@Param("executionId") String executionId,
                      @Param("now") LocalDateTime now);

    /**
     * 逻辑执行终态收敛（succeeded/failed/unknown）。条件带 fromState，防止并发双写。
     *
     * @return 1=成功；0=状态已变化
     */
    @Update("UPDATE tool_executions SET state = #{state},"
            + " attempt_count = GREATEST(attempt_count, #{attemptCount}),"
            + " result_ref = #{resultRef}, error_class = #{errorClass},"
            + " error_code = #{errorCode}, error_message = #{errorMessage},"
            + " finished_at = #{now}, updated_at = #{now}"
            + " WHERE execution_id = #{executionId} AND state = #{fromState}")
    int finish(@Param("executionId") String executionId,
               @Param("fromState") String fromState,
               @Param("state") String state,
               @Param("attemptCount") int attemptCount,
               @Param("resultRef") String resultRef,
               @Param("errorClass") String errorClass,
               @Param("errorCode") String errorCode,
               @Param("errorMessage") String errorMessage,
               @Param("now") LocalDateTime now);

    /** 内部查询（C3-C：task_id/state 过滤；稳定排序 created_at ASC, execution_id ASC）。 */
    @Select("<script>"
            + "SELECT * FROM tool_executions"
            + "<where>"
            + "<if test='taskId != null'> AND task_id = #{taskId}</if>"
            + "<if test='state != null'> AND state = #{state}</if>"
            + "</where>"
            + " ORDER BY created_at ASC, execution_id ASC"
            + " LIMIT #{limit}"
            + "</script>")
    List<ToolExecution> selectInternal(@Param("taskId") Long taskId,
                                       @Param("state") String state,
                                       @Param("limit") int limit);
}