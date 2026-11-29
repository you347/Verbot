package com.verbot.autonomy.goal.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.autonomy.goal.entity.AgentGoal;

import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

import java.time.LocalDateTime;
import java.util.List;

/**
 * {@code agent_goals} 数据访问（K-J1）。
 *
 * <p><b>归属</b>：所有用户路径的 SQL 都带 {@code user_id} 条件；不存在/越权统一由
 * 服务层映射为 404（不枚举）。</p>
 *
 * <p><b>乐观锁</b>：更新是条件 UPDATE（{@code WHERE id/user_id/version}），影响行数为 0
 * 由服务层映射为 409 {@code AUTONOMY_VERSION_CONFLICT}；不做「读-改-写」的无条件覆盖。</p>
 *
 * <p><b>创建上限</b>：{@link #lockUser(long)} 先锁 {@code users} 行，再
 * {@link #countActiveByUser(long)} 计数，串行化同一用户的并发创建，避免并发穿透上限。</p>
 */
public interface AgentGoalMapper extends BaseMapper<AgentGoal> {

    /** 行锁读取（PATCH 状态机临界区；不存在/越权返回 null）。 */
    @Select("SELECT * FROM agent_goals WHERE id = #{id} AND user_id = #{userId} FOR UPDATE")
    AgentGoal selectOwnedForUpdate(@Param("id") long id, @Param("userId") long userId);

    /** 普通读取（GET 详情/列表回读；不存在/越权返回 null）。 */
    @Select("SELECT * FROM agent_goals WHERE id = #{id} AND user_id = #{userId}")
    AgentGoal selectOwned(@Param("id") long id, @Param("userId") long userId);

    /**
     * 锁当前用户行（创建配额临界区）。返回 {@code null} 表示用户行缺失（理论上不会发生，
     * 登录态由 Sa-Token 保证）；此时不阻断写入，只失去并发串行化。
     */
    @Select("SELECT id FROM users WHERE id = #{userId} FOR UPDATE")
    Long lockUser(@Param("userId") long userId);

    /** 单用户 active 目标数（创建上限判定）。 */
    @Select("SELECT COUNT(*) FROM agent_goals WHERE user_id = #{userId} AND status = 'active'")
    long countActiveByUser(@Param("userId") long userId);

    /** 游标解析：该用户下 cursor 目标的 created_at；不存在/越权返回 null。 */
    @Select("SELECT created_at FROM agent_goals WHERE id = #{id} AND user_id = #{userId}")
    LocalDateTime selectCursorCreatedAt(@Param("id") long id, @Param("userId") long userId);

    /** 用户目标列表：稳定排序 {@code created_at DESC, id DESC} 的 keyset 分页。 */
    @Select("<script>"
            + "SELECT * FROM agent_goals WHERE user_id = #{userId}"
            + "<if test='status != null'> AND status = #{status}</if>"
            + "<if test='cursorCreatedAt != null'>"
            + "  AND (created_at &lt; #{cursorCreatedAt}"
            + "       OR (created_at = #{cursorCreatedAt} AND id &lt; #{cursorId}))"
            + "</if>"
            + " ORDER BY created_at DESC, id DESC"
            + " LIMIT #{limit}"
            + "</script>")
    List<AgentGoal> selectUserGoals(@Param("userId") long userId,
                                    @Param("status") String status,
                                    @Param("cursorCreatedAt") LocalDateTime cursorCreatedAt,
                                    @Param("cursorId") Long cursorId,
                                    @Param("limit") int limit);

    /**
     * 部分更新后的整行回写（status/title/success_criteria/priority/autonomy_level/
     * budget_json/expires_at 由服务层合并当前行后传入；未 patch 的列保持原值）。
     *
     * @return 1=更新成功；0=版本已变化（并发更新）或行已不可见
     */
    @Update("UPDATE agent_goals SET title = #{title}, success_criteria = #{successCriteria},"
            + " status = #{status}, priority = #{priority}, autonomy_level = #{autonomyLevel},"
            + " budget_json = #{budgetJson}, expires_at = #{expiresAt}, version = version + 1"
            + " WHERE id = #{id} AND user_id = #{userId} AND version = #{expectedVersion}")
    int updateOwned(@Param("id") long id,
                    @Param("userId") long userId,
                    @Param("expectedVersion") int expectedVersion,
                    @Param("title") String title,
                    @Param("successCriteria") String successCriteria,
                    @Param("status") String status,
                    @Param("priority") int priority,
                    @Param("autonomyLevel") String autonomyLevel,
                    @Param("budgetJson") String budgetJson,
                    @Param("expiresAt") LocalDateTime expiresAt);

    /**
     * 清除 {@code pause-all} 标记（用户手动改状态时调用，K-02）。
     *
     * <p>标记只存在于内部列 {@code loop_state_json} 的保留键 {@code pause_all_paused}：
     * 用户手动暂停/恢复后，resume-all 不应再把该目标当成“由 pause-all 暂停”。</p>
     *
     * @return 1=清理了标记；0=本就没有标记（幂等）
     */
    @Update("UPDATE agent_goals SET loop_state_json ="
            + " JSON_REMOVE(loop_state_json, '$.pause_all_paused')"
            + " WHERE id = #{id} AND user_id = #{userId} AND loop_state_json IS NOT NULL")
    int clearPauseAllMarker(@Param("id") long id, @Param("userId") long userId);
}