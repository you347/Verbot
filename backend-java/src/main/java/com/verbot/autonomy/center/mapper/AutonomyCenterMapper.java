package com.verbot.autonomy.center.mapper;

import com.verbot.autonomy.policy.entity.AgentPolicy;

import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

import java.time.LocalDateTime;
import java.util.List;

/**
 * Autonomy Center 数据访问（K-02）。
 *
 * <p><b>归属</b>：所有 SQL 都带 {@code user_id}，越权既读不到也改不到；不存在与越权
 * 对外统一 404（与 K-J1/K-J2 口径一致，Center 三端点本身不带 id 参数）。</p>
 *
 * <p><b>暂停来源</b>：{@code agent_goals.paused_by} 正式列（{@code user}/{@code pause_all}，
 * 迁移 {@code 2026-11-30_agent_goals_paused_by.sql}）。pause-all 只处理
 * {@code paused_by='pause_all'} 的目标，用户手动暂停写 {@code 'user'}，两者互不误恢复；
 * 不再依赖 {@code loop_state_json} 的保留键。</p>
 *
 * <p><b>resume-all 不补跑</b>：恢复时若 {@code next_action_at} 已过期，把它推到
 * {@code now + grace-minutes}，避免恢复瞬间对暂停期间错过的时间点补一次执行。</p>
 */
public interface AutonomyCenterMapper {

    /** 锁用户行（pause-all/resume-all 与目标创建/策略 PUT 共用同一串行化点）。 */
    @Select("SELECT id FROM users WHERE id = #{userId} FOR UPDATE")
    Long lockUser(@Param("userId") long userId);

    /** 单用户指定状态目标数。 */
    @Select("SELECT COUNT(*) FROM agent_goals WHERE user_id = #{userId} AND status = #{status}")
    long countGoals(@Param("userId") long userId, @Param("status") String status);

    /** 待审核提案数（event_type=proposal 且 pending）。 */
    @Select("SELECT COUNT(*) FROM agent_inbox WHERE user_id = #{userId}"
            + " AND event_type = 'proposal' AND status = 'pending'")
    long countPendingProposals(@Param("userId") long userId);

    /** 待处理收件箱行数（pending + processing）。 */
    @Select("SELECT COUNT(*) FROM agent_inbox WHERE user_id = #{userId}"
            + " AND status IN ('pending', 'processing')")
    long countActiveInbox(@Param("userId") long userId);

    /** 指定投递状态的消息数。 */
    @Select("SELECT COUNT(*) FROM agent_outbox WHERE user_id = #{userId} AND status = #{status}")
    long countOutbox(@Param("userId") long userId, @Param("status") String status);

    /** active 目标中最早的 next_action_at（无则 null）。 */
    @Select("SELECT MIN(next_action_at) FROM agent_goals WHERE user_id = #{userId}"
            + " AND status = 'active' AND next_action_at IS NOT NULL")
    LocalDateTime selectNextActionAt(@Param("userId") long userId);

    /** 锁定读本用户全部 active 目标 id（pause-all 临界区）。 */
    @Select("SELECT id FROM agent_goals WHERE user_id = #{userId} AND status = 'active'"
            + " ORDER BY id ASC FOR UPDATE")
    List<Long> lockActiveGoalIds(@Param("userId") long userId);

    /** 锁定读“由 pause-all 暂停”的目标 id（resume-all 只处理这一批）。 */
    @Select("SELECT id FROM agent_goals WHERE user_id = #{userId} AND status = 'paused'"
            + " AND paused_by = 'pause_all'"
            + " ORDER BY id ASC FOR UPDATE")
    List<Long> lockPauseAllPausedGoalIds(@Param("userId") long userId);

    /** active → paused，并记录暂停来源为 pause-all。 */
    @Update("UPDATE agent_goals SET status = 'paused', paused_by = 'pause_all',"
            + " version = version + 1"
            + " WHERE id = #{id} AND user_id = #{userId} AND status = 'active'")
    int pauseGoalByAll(@Param("id") long id, @Param("userId") long userId);

    /**
     * paused → active（只对 pause-all 暂停的目标生效），清空暂停来源。
     *
     * <p>已过期的 {@code next_action_at} 推到 {@code nextActionAt}（now + grace），
     * 不补跑暂停期间错过的执行。</p>
     */
    @Update("UPDATE agent_goals SET status = 'active', paused_by = NULL,"
            + " version = version + 1,"
            + " next_action_at = CASE WHEN next_action_at IS NOT NULL"
            + "   AND next_action_at <= #{now} THEN #{nextActionAt} ELSE next_action_at END"
            + " WHERE id = #{id} AND user_id = #{userId} AND status = 'paused'"
            + " AND paused_by = 'pause_all'")
    int resumeGoalByAll(@Param("id") long id,
                        @Param("userId") long userId,
                        @Param("now") LocalDateTime now,
                        @Param("nextActionAt") LocalDateTime nextActionAt);

    /** 锁定读 user 作用域策略行（不存在返回 null；重复行取最小 id）。 */
    @Select("SELECT * FROM agent_policies WHERE user_id = #{userId}"
            + " AND scope_type = 'user' AND scope_id IS NULL ORDER BY id ASC LIMIT 1 FOR UPDATE")
    AgentPolicy selectUserPolicyForUpdate(@Param("userId") long userId);

    /** 只切 enabled（保留等级/预算/DND/工具白名单），乐观锁失败返回 0。 */
    @Update("UPDATE agent_policies SET enabled = #{enabled}, version = version + 1"
            + " WHERE id = #{id} AND user_id = #{userId} AND version = #{expectedVersion}")
    int updateUserPolicyEnabled(@Param("id") long id,
                                @Param("userId") long userId,
                                @Param("expectedVersion") int expectedVersion,
                                @Param("enabled") boolean enabled);
}
