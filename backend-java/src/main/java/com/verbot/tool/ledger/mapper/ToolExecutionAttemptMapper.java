package com.verbot.tool.ledger.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.tool.ledger.entity.ToolExecutionAttempt;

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
}