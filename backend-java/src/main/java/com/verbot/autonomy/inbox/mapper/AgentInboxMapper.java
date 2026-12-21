package com.verbot.autonomy.inbox.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.autonomy.inbox.entity.AgentInbox;

import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

import java.time.LocalDateTime;
import java.util.List;

/**
 * {@code agent_inbox} 数据访问（K-J2）。
 *
 * <p><b>去重</b>：{@code dedupe_key} 有 UNIQUE 约束；服务层 INSERT 命中唯一键后改用
 * {@link #selectByDedupeKeyForUpdate}（锁定读，读已提交最新行，避免 REPEATABLE READ
 * 快照看不到并发事务已提交的行）返回已有行。</p>
 *
 * <p><b>租约</b>：{@link #claim} 是单条条件 UPDATE（单赢家）；影响行数为 0 时由服务层
 * 锁定读分类失败原因（不可领取 / 租约占用）。{@link #finish} 只在 pending/processing
 * 上生效，终态幂等由服务层先行判定。</p>
 *
 * <p><b>归属</b>：用户路径 SQL 均带 {@code user_id}；不存在/越权统一 404。</p>
 */
public interface AgentInboxMapper extends BaseMapper<AgentInbox> {

    /** 按去重键锁定读（重复写入/并发首写兜底）。 */
    @Select("SELECT * FROM agent_inbox WHERE dedupe_key = #{dedupeKey} FOR UPDATE")
    AgentInbox selectByDedupeKeyForUpdate(@Param("dedupeKey") String dedupeKey);

    /** 内部锁定读（claim 失败分类 / ack 临界区）。 */
    @Select("SELECT * FROM agent_inbox WHERE id = #{id} FOR UPDATE")
    AgentInbox selectByIdForUpdate(@Param("id") long id);

    /** 用户锁定读（决策临界区；不存在/越权返回 null）。 */
    @Select("SELECT * FROM agent_inbox WHERE id = #{id} AND user_id = #{userId} FOR UPDATE")
    AgentInbox selectOwnedForUpdate(@Param("id") long id, @Param("userId") long userId);

    /** 锁用户行（提案唯一性临界区，串行化同用户并发的 proposal 写入）。 */
    @Select("SELECT id FROM users WHERE id = #{userId} FOR UPDATE")
    Long lockUser(@Param("userId") long userId);

    /** 同 goal pending 提案数（服务层事务校验；DB 不建部分唯一索引）。 */
    @Select("SELECT COUNT(*) FROM agent_inbox WHERE user_id = #{userId}"
            + " AND event_type = 'proposal' AND goal_id = #{goalId} AND status = 'pending'")
    long countPendingProposals(@Param("userId") long userId, @Param("goalId") long goalId);

    /** 游标解析：该用户下 cursor 行的 created_at；不存在/越权返回 null。 */
    @Select("SELECT created_at FROM agent_inbox WHERE id = #{id} AND user_id = #{userId}")
    LocalDateTime selectCursorCreatedAt(@Param("id") long id, @Param("userId") long userId);

    /** 用户收件箱列表：稳定排序 {@code created_at DESC, id DESC} 的 keyset 分页。 */
    @Select("<script>"
            + "SELECT * FROM agent_inbox WHERE user_id = #{userId}"
            + "<if test='status != null'> AND status = #{status}</if>"
            + "<if test='eventType != null'> AND event_type = #{eventType}</if>"
            + "<if test='cursorCreatedAt != null'>"
            + "  AND (created_at &lt; #{cursorCreatedAt}"
            + "       OR (created_at = #{cursorCreatedAt} AND id &lt; #{cursorId}))"
            + "</if>"
            + " ORDER BY created_at DESC, id DESC"
            + " LIMIT #{limit}"
            + "</script>")
    List<AgentInbox> selectUserInbox(@Param("userId") long userId,
                                     @Param("status") String status,
                                     @Param("eventType") String eventType,
                                     @Param("cursorCreatedAt") LocalDateTime cursorCreatedAt,
                                     @Param("cursorId") Long cursorId,
                                     @Param("limit") int limit);

    /** 内部到期查询：{@code available_at ASC, id ASC}（先到先领）。 */
    @Select("SELECT * FROM agent_inbox WHERE status = #{status}"
            + " AND available_at <= #{availableBefore}"
            + " ORDER BY available_at ASC, id ASC LIMIT #{limit}")
    List<AgentInbox> selectAvailable(@Param("status") String status,
                                     @Param("availableBefore") LocalDateTime availableBefore,
                                     @Param("limit") int limit);

    /** LA-14：扫描 pending 提案（供审批超时按拒绝的定时清理）。 */
    @Select("SELECT * FROM agent_inbox WHERE event_type = 'proposal' AND status = 'pending'"
            + " ORDER BY id ASC LIMIT #{limit}")
    List<AgentInbox> selectPendingProposals(@Param("limit") int limit);

    /**
     * 领取（单赢家）：仅 pending/processing、到期且租约未生效的行可领取；成功租约写入、
     * attempts+1、状态置 processing。
     *
     * @return 1=领取成功；0=不可领取或租约被占用（由服务层锁定读分类）
     */
    @Update("UPDATE agent_inbox SET status = 'processing', claimed_by = #{claimedBy},"
            + " lease_until = #{leaseUntil}, attempts = attempts + 1"
            + " WHERE id = #{id} AND status IN ('pending', 'processing')"
            + " AND available_at <= #{now}"
            + " AND (lease_until IS NULL OR lease_until <= #{now})")
    int claim(@Param("id") long id,
              @Param("claimedBy") String claimedBy,
              @Param("leaseUntil") LocalDateTime leaseUntil,
              @Param("now") LocalDateTime now);

    /** 回写终态并清空租约；{@code lastError} 为 null 时保留原值。 */
    @Update("UPDATE agent_inbox SET status = #{status}, processed_at = #{processedAt},"
            + " claimed_by = NULL, lease_until = NULL,"
            + " last_error = COALESCE(#{lastError}, last_error)"
            + " WHERE id = #{id} AND status IN ('pending', 'processing')")
    int finish(@Param("id") long id,
               @Param("status") String status,
               @Param("processedAt") LocalDateTime processedAt,
               @Param("lastError") String lastError);

    /** 决策回写（approve/reject/defer）；条件含原状态，防并发重复决策。 */
    @Update("UPDATE agent_inbox SET status = #{status}, available_at = #{availableAt},"
            + " payload_json = #{payloadJson}, processed_at = #{processedAt}"
            + " WHERE id = #{id} AND user_id = #{userId} AND status = #{expectedStatus}")
    int applyDecision(@Param("id") long id,
                      @Param("userId") long userId,
                      @Param("expectedStatus") String expectedStatus,
                      @Param("status") String status,
                      @Param("availableAt") LocalDateTime availableAt,
                      @Param("payloadJson") String payloadJson,
                      @Param("processedAt") LocalDateTime processedAt);
}