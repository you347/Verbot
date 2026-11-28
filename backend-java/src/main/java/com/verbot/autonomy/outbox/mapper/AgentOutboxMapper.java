package com.verbot.autonomy.outbox.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.autonomy.outbox.entity.AgentOutbox;

import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

import java.time.LocalDateTime;
import java.util.List;

/**
 * {@code agent_outbox} 数据访问（K-J2 · AA-10）。
 *
 * <p><b>去重</b>：{@code dedupe_key} 有 UNIQUE 约束；服务层 INSERT 命中唯一键后改用
 * {@link #selectByDedupeKeyForUpdate}（锁定读，读已提交最新行，避免 REPEATABLE READ
 * 快照看不到并发事务提交行）返回已有行。</p>
 *
 * <p><b>到期/过期</b>：{@link #selectDue} 只返回 {@code next_attempt_at <= now} 且
 * {@code expires_at} 为空或未过期的行；过期行不再投递。</p>
 *
 * <p><b>回写</b>：{@link #markSent}/{@link #markFailed} 只作用于活动态
 * （pending/failed）；影响行数为 0 时由服务层锁定读分类冲突。mark-failed 额外带
 * {@code expectedAttempts} 条件，防并发重复自增。</p>
 */
public interface AgentOutboxMapper extends BaseMapper<AgentOutbox> {

    /** 按去重键锁定读（重复入队/并发首写兜底）。 */
    @Select("SELECT * FROM agent_outbox WHERE dedupe_key = #{dedupeKey} FOR UPDATE")
    AgentOutbox selectByDedupeKeyForUpdate(@Param("dedupeKey") String dedupeKey);

    /** 内部锁定读（mark-sent / mark-failed 临界区）。 */
    @Select("SELECT * FROM agent_outbox WHERE id = #{id} FOR UPDATE")
    AgentOutbox selectByIdForUpdate(@Param("id") long id);

    /** 游标解析：该用户下 cursor 行的 created_at；不存在/越权返回 null。 */
    @Select("SELECT created_at FROM agent_outbox WHERE id = #{id} AND user_id = #{userId}")
    LocalDateTime selectCursorCreatedAt(@Param("id") long id, @Param("userId") long userId);

    /** 用户消息历史：稳定排序 {@code created_at DESC, id DESC} 的 keyset 分页。 */
    @Select("<script>"
            + "SELECT * FROM agent_outbox WHERE user_id = #{userId}"
            + "<if test='status != null'> AND status = #{status}</if>"
            + "<if test='cursorCreatedAt != null'>"
            + "  AND (created_at &lt; #{cursorCreatedAt}"
            + "       OR (created_at = #{cursorCreatedAt} AND id &lt; #{cursorId}))"
            + "</if>"
            + " ORDER BY created_at DESC, id DESC"
            + " LIMIT #{limit}"
            + "</script>")
    List<AgentOutbox> selectUserOutbox(@Param("userId") long userId,
                                       @Param("status") String status,
                                       @Param("cursorCreatedAt") LocalDateTime cursorCreatedAt,
                                       @Param("cursorId") Long cursorId,
                                       @Param("limit") int limit);

    /**
     * 内部到期查询：{@code next_attempt_at <= now}、未过期（{@code expires_at} 为空或未来）；
     * 稳定排序 {@code next_attempt_at ASC, id ASC}（先到先投）。
     */
    @Select("SELECT * FROM agent_outbox WHERE status = #{status}"
            + " AND (next_attempt_at IS NULL OR next_attempt_at <= #{now})"
            + " AND (expires_at IS NULL OR expires_at > #{now})"
            + " ORDER BY next_attempt_at ASC, id ASC LIMIT #{limit}")
    List<AgentOutbox> selectDue(@Param("status") String status,
                                @Param("now") LocalDateTime now,
                                @Param("limit") int limit);

    /** 回写成功：清空 next_attempt_at、写 sent_at；只作用于活动态。 */
    @Update("UPDATE agent_outbox SET status = 'sent', sent_at = #{sentAt},"
            + " next_attempt_at = NULL"
            + " WHERE id = #{id} AND status IN ('pending', 'failed')")
    int markSent(@Param("id") long id, @Param("sentAt") LocalDateTime sentAt);

    /**
     * 回写失败：attempts 自增后的值、failed/dead、下次尝试时间/清空、脱敏摘要。
     * 条件含原状态与 expectedAttempts，防并发重复自增。
     */
    @Update("UPDATE agent_outbox SET status = #{status}, attempts = #{attempts},"
            + " next_attempt_at = #{nextAttemptAt}, last_error = #{lastError}"
            + " WHERE id = #{id} AND status IN ('pending', 'failed')"
            + " AND attempts = #{expectedAttempts}")
    int markFailed(@Param("id") long id,
                   @Param("expectedAttempts") int expectedAttempts,
                   @Param("status") String status,
                   @Param("attempts") int attempts,
                   @Param("nextAttemptAt") LocalDateTime nextAttemptAt,
                   @Param("lastError") String lastError);
}