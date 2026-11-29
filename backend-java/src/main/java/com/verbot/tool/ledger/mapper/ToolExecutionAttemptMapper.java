package com.verbot.tool.ledger.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.tool.ledger.entity.ToolExecutionAttempt;

import org.apache.ibatis.annotations.Delete;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

import java.time.LocalDateTime;

/**
 * {@code tool_execution_attempts} 数据访问（C3-J）。
 *
 * <p>唯一键 {@code (execution_id, attempt_no)} 是「attempt 唯一」的库层真源；
 * 所有读写在 Service 持 execution 行锁的前提下执行，避免并发开始/回写交错。</p>
 */
public interface ToolExecutionAttemptMapper extends BaseMapper<ToolExecutionAttempt> {

    /** 按序号读取某 execution 的 attempt（不存在返回 null）。 */
    @Select("SELECT * FROM tool_execution_attempts"
            + " WHERE execution_id = #{executionId} AND attempt_no = #{attemptNo}")
    ToolExecutionAttempt selectByNo(@Param("executionId") String executionId,
                                    @Param("attemptNo") int attemptNo);

    /** 最大已创建序号（无 attempt 返回 null；判断「下一个序号」用）。 */
    @Select("SELECT MAX(attempt_no) FROM tool_execution_attempts WHERE execution_id = #{executionId}")
    Integer selectMaxAttemptNo(@Param("executionId") String executionId);

    /** attempts 实际行数（finish 时收敛 attempt_count，不采信更小提示值）。 */
    @Select("SELECT COUNT(*) FROM tool_execution_attempts WHERE execution_id = #{executionId}")
    int countByExecution(@Param("executionId") String executionId);

    /**
     * 回写 attempt 终态（只接受 running → 终态；重复终态由 Service 幂等返回，不再 UPDATE）。
     *
     * @return 1=成功；0=已被并发回写
     */
    @Update("UPDATE tool_execution_attempts SET state = #{state}, finished_at = #{finishedAt},"
            + " duration_ms = #{durationMs}, error_class = #{errorClass}, result_ref = #{resultRef}"
            + " WHERE attempt_id = #{attemptId} AND state = 'running'")
    int finishRunning(@Param("attemptId") String attemptId,
                      @Param("state") String state,
                      @Param("finishedAt") LocalDateTime finishedAt,
                      @Param("durationMs") Integer durationMs,
                      @Param("errorClass") String errorClass,
                      @Param("resultRef") String resultRef);

    // ------------------------------------------------------------------
    // H2-01：attempt TTL 清理（只删终态且已过保留期；running 永不删）
    // ------------------------------------------------------------------

    /**
     * 过期终态 attempt 计数（reaper 用来算「跳过数」，不参与删除决策）。
     *
     * <p><b>时间口径</b>：一律用库时钟 {@code NOW(3)}。{@code finished_at} 由本表写入方
     * 以库时间落值，若改用应用时钟做阈值，应用时钟快于库时钟时会提前删除尚未过期的行。
     * 保留期以「小时」为粒度，不做秒级精度竞争。</p>
     */
    @Select("SELECT COUNT(*) FROM tool_execution_attempts"
            + " WHERE state IN ('succeeded','failed','unknown')"
            + "   AND finished_at IS NOT NULL"
            + "   AND finished_at < DATE_SUB(NOW(3), INTERVAL #{retentionHours} HOUR)")
    long countExpiredTerminalAttempts(@Param("retentionHours") int retentionHours);

    /**
     * 删除过期终态 attempt（单轮上限 {@code limit}，避免一次长事务锁表）。
     *
     * <p><b>只删三类终态</b>：{@code running} 是唯一活跃态，谓词里不出现即永不删；
     * {@code finished_at IS NULL} 的行（终态但缺结束时间，属脏数据）不删也不猜，
     * 交给人工排查。不级联 {@code tool_executions}：主表是逻辑调用的真源，必须保留。</p>
     *
     * @return 实际删除行数（≤ limit）
     */
    @Delete("DELETE FROM tool_execution_attempts"
            + " WHERE state IN ('succeeded','failed','unknown')"
            + "   AND finished_at IS NOT NULL"
            + "   AND finished_at < DATE_SUB(NOW(3), INTERVAL #{retentionHours} HOUR)"
            + " LIMIT #{limit}")
    int deleteExpiredTerminalAttempts(@Param("retentionHours") int retentionHours,
                                      @Param("limit") int limit);
}