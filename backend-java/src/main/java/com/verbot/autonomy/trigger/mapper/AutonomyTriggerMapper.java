package com.verbot.autonomy.trigger.mapper;

import com.verbot.autonomy.goal.entity.AgentGoal;

import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

/**
 * 事件触发器专用数据访问（K2-TRIGGER）。
 *
 * <p>只补既有 goal/inbox/task 服务未暴露的只读扫描与两处 additive 写入：</p>
 * <ul>
 *   <li>{@link #selectRecentTerminalRuns}：近期终态任务 + <b>当前 run</b>（最大 attempt_no）
 *       的 {@code goal_id}；只返回已回填 goal_id 的自主任务（无 goal 的任务天然不入选）；</li>
 *   <li>{@link #selectDueGoals}：{@code status=active} 且 {@code next_action_at<=now}、
 *       未过期的目标；<b>不推进 next_action_at</b>（由目标更新/用户/后续 Reflect 决定）；</li>
 *   <li>{@link #updateCurrentTask}：把自主任务关联到 {@code agent_goals.current_task_id}
 *       （K2-TRIGGER 卡要求；只写这一列，不碰状态机/version）。</li>
 * </ul>
 *
 * <p><b>归属</b>：update 带 {@code user_id} 条件；扫描为系统级（跨用户），事件写入时
 * 按行内 {@code user_id} 隔离。</p>
 */
public interface AutonomyTriggerMapper {

    /**
     * 近期终态任务及其当前 run（最大 attempt_no）的自主来源。
     *
     * <p>行字段（map key）：{@code task_id/user_id/task_status/run_id/goal_id/ended_at}。
     * {@code since} 以 {@code COALESCE(run.ended_at, task.updated_at)} 判定，避免只依赖其中一侧。</p>
     */
    @Select("SELECT t.id AS task_id, t.user_id AS user_id, t.status AS task_status,"
            + " r.run_id AS run_id, r.goal_id AS goal_id,"
            + " COALESCE(r.ended_at, t.updated_at) AS ended_at"
            + " FROM tasks t"
            + " JOIN task_runs r ON r.task_id = t.id"
            + "  AND r.id = (SELECT r2.id FROM task_runs r2 WHERE r2.task_id = t.id"
            + "              ORDER BY r2.attempt_no DESC, r2.id DESC LIMIT 1)"
            + " WHERE t.status IN ('done','error','cancelled')"
            + "   AND t.is_deleted = 0"
            + "   AND r.state = 'ended'"
            + "   AND r.goal_id IS NOT NULL"
            + "   AND COALESCE(r.ended_at, t.updated_at) >= #{since}"
            + " ORDER BY COALESCE(r.ended_at, t.updated_at) ASC, r.id ASC"
            + " LIMIT #{limit}")
    List<Map<String, Object>> selectRecentTerminalRuns(@Param("since") LocalDateTime since,
                                                       @Param("limit") int limit);

    /** 到期目标：active、next_action_at 已到且未过期（不推进 next_action_at）。 */
    @Select("SELECT * FROM agent_goals"
            + " WHERE status = 'active'"
            + "   AND next_action_at IS NOT NULL"
            + "   AND next_action_at <= #{now}"
            + "   AND (expires_at IS NULL OR expires_at > #{now})"
            + " ORDER BY next_action_at ASC, id ASC"
            + " LIMIT #{limit}")
    List<AgentGoal> selectDueGoals(@Param("now") LocalDateTime now,
                                   @Param("limit") int limit);

    /** 关联目标当前任务（只写 current_task_id；version 由目标编辑路径自行维护）。 */
    @Update("UPDATE agent_goals SET current_task_id = #{taskId}, updated_at = NOW()"
            + " WHERE id = #{goalId} AND user_id = #{userId}")
    int updateCurrentTask(@Param("goalId") long goalId,
                          @Param("userId") long userId,
                          @Param("taskId") long taskId);

    /**
     * K2-LOOP/P2-01：任务最新一次 run（校验 task_done 不是陈旧事件）。
     *
     * <p>P2-01 追加 {@code task_id/attempt_no/ended_at} 三列（additive，read-only）：
     * 达成 evaluator 需要 run 结束时间做新鲜度判定，并确认扫描到的 run 就是最新 attempt。</p>
     */
    @Select("SELECT run_id, task_id, attempt_no, state, ended_reason, report_status,"
            + " report_summary, goal_id, ended_at"
            + " FROM task_runs WHERE task_id = #{taskId}"
            + " ORDER BY attempt_no DESC, id DESC LIMIT 1")
    Map<String, Object> selectLatestRun(@Param("taskId") long taskId);

    /** K2-LOOP：行锁内 CAS 更新循环状态和下一次行动时间。 */
    @Update("UPDATE agent_goals SET loop_state_json = #{loopStateJson},"
            + " next_action_at = #{nextActionAt}, version = version + 1, updated_at = NOW()"
            + " WHERE id = #{goalId} AND user_id = #{userId} AND version = #{expectedVersion}")
    int updateLoopState(@Param("goalId") long goalId,
                        @Param("userId") long userId,
                        @Param("expectedVersion") int expectedVersion,
                        @Param("loopStateJson") String loopStateJson,
                        @Param("nextActionAt") LocalDateTime nextActionAt);
}