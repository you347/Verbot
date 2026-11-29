package com.verbot.autonomy.center.service;

import com.verbot.autonomy.center.dto.AutonomyOverviewView;
import com.verbot.autonomy.center.dto.AutonomyPauseAllData;
import com.verbot.autonomy.center.mapper.AutonomyCenterMapper;
import com.verbot.autonomy.event.AgentEventStore;
import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.policy.dto.AutonomyPolicyView;
import com.verbot.autonomy.policy.entity.AgentPolicy;
import com.verbot.autonomy.policy.mapper.AgentPolicyMapper;
import com.verbot.autonomy.policy.service.AutonomyPolicyService;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Autonomy Center 服务（K-02）：overview / pause-all / resume-all。
 *
 * <p><b>pause-all 语义（不是 UI 开关）</b>：</p>
 * <ol>
 *   <li>user 作用域策略置 {@code enabled=false}：调度器评估器对事件直接 DROP
 *       （{@code policy_disabled}），既执行也不生成提案；</li>
 *   <li>本用户 {@code active} 目标批量置 {@code paused} 并打 pause-all 标记：
 *       {@code GoalTimerTrigger} 只扫描 {@code status='active'}，暂停后不再产生 timer 事件；
 *       已在队列中的事件被调度器按 {@code goal_not_active}/{@code policy_disabled} DROP。</li>
 * </ol>
 *
 * <p><b>resume-all 语义</b>：只恢复带 pause-all 标记的目标（用户手动暂停的不动），
 * 恢复时不补跑：暂停期间的事件已在暂停期被 DROP，且已过期的 {@code next_action_at}
 * 推迟到 {@code now + resume.grace-minutes}。</p>
 *
 * <p><b>幂等</b>：重复 pause-all/resume-all 返回 200 且 {@code affected_*=0}，不重复发事件、
 * 不递增目标/策略版本。</p>
 *
 * <p><b>越权</b>：所有 SQL 带 {@code user_id}；Center 三端点不带目标 id，因此不存在可
 * 枚举的 404 面；跨用户隔离通过“只改自己的行”保证（与既有 404 口径不冲突）。</p>
 */
@Service
public class AutonomyCenterService {

    private static final Logger log = LoggerFactory.getLogger(AutonomyCenterService.class);

    private static final String STATUS_ACTIVE = "active";

    private static final String STATUS_PAUSED = "paused";

    private static final String SCOPE_USER = "user";

    private static final String DEFAULT_AUTONOMY_LEVEL = "L2";

    /** 事件 payload 的来源短码（只允许短码/枚举，不含正文）。 */
    private static final String EVENT_SOURCE = "pause_all";

    private final AutonomyCenterMapper centerMapper;

    private final AgentPolicyMapper policyMapper;

    private final AutonomyPolicyService policyService;

    private final AgentEventStore agentEventStore;

    private final AutonomyProperties properties;

    private final ObjectMapper objectMapper;

    public AutonomyCenterService(AutonomyCenterMapper centerMapper, AgentPolicyMapper policyMapper,
                                 AutonomyPolicyService policyService,
                                 AgentEventStore agentEventStore,
                                 AutonomyProperties properties, ObjectMapper objectMapper) {
        this.centerMapper = centerMapper;
        this.policyMapper = policyMapper;
        this.policyService = policyService;
        this.agentEventStore = agentEventStore;
        this.properties = properties;
        this.objectMapper = objectMapper;
    }

    // ==================================================================
    // overview
    // ==================================================================

    /** 只读聚合；策略缺失时按默认策略（L2 / enabled=true / 默认 DND）返回。 */
    @Transactional(readOnly = true)
    public AutonomyOverviewView overview(long userId) {
        AutonomyPolicyView policy = policyService.get(userId);
        return new AutonomyOverviewView(
                centerMapper.countGoals(userId, STATUS_ACTIVE),
                centerMapper.countGoals(userId, STATUS_PAUSED),
                centerMapper.countPendingProposals(userId),
                centerMapper.countActiveInbox(userId),
                centerMapper.countOutbox(userId, "pending"),
                centerMapper.countOutbox(userId, "failed"),
                centerMapper.countOutbox(userId, "dead"),
                !policy.enabled(),
                policy.autonomyLevel(),
                policy.budgetJson(),
                policy.dndJson(),
                centerMapper.selectNextActionAt(userId));
    }

    // ==================================================================
    // pause-all / resume-all
    // ==================================================================

    /** 暂停全部自主能力（幂等）；只影响自主执行，不停止用户任务。 */
    @Transactional
    public AutonomyPauseAllData pauseAll(long userId) {
        centerMapper.lockUser(userId);
        int affectedPolicies = applyPolicyEnabled(userId, false);
        List<Long> activeGoalIds = centerMapper.lockActiveGoalIds(userId);
        int affectedGoals = 0;
        for (Long goalId : activeGoalIds) {
            if (goalId == null) {
                continue;
            }
            if (centerMapper.pauseGoalByAll(goalId, userId) == 0) {
                continue;
            }
            affectedGoals++;
            appendGoalEvent(userId, goalId, "goal_paused", STATUS_PAUSED);
        }
        log.info("autonomy pause-all：user_id={} goals={} policies={}",
                userId, affectedGoals, affectedPolicies);
        return new AutonomyPauseAllData(true, affectedGoals, affectedPolicies);
    }

    /** 恢复自主能力（幂等）：只恢复 pause-all 暂停的目标，且不补跑。 */
    @Transactional
    public AutonomyPauseAllData resumeAll(long userId) {
        centerMapper.lockUser(userId);
        int affectedPolicies = applyPolicyEnabled(userId, true);
        LocalDateTime now = LocalDateTime.now();
        LocalDateTime nextActionAt = now.plusMinutes(
                Math.max(0, properties.getResume().getGraceMinutes()));
        List<Long> goalIds = centerMapper.lockPauseAllPausedGoalIds(userId);
        int affectedGoals = 0;
        for (Long goalId : goalIds) {
            if (goalId == null) {
                continue;
            }
            if (centerMapper.resumeGoalByAll(goalId, userId, now, nextActionAt) == 0) {
                continue;
            }
            affectedGoals++;
            appendGoalEvent(userId, goalId, "goal_resumed", STATUS_ACTIVE);
        }
        log.info("autonomy resume-all：user_id={} goals={} policies={} next_action_floor={}",
                userId, affectedGoals, affectedPolicies, nextActionAt);
        return new AutonomyPauseAllData(false, affectedGoals, affectedPolicies);
    }

    // ==================================================================
    // 策略开关 / 事件
    // ==================================================================

    /**
     * 切换 user 作用域策略的 {@code enabled}：保留等级/预算/DND/工具白名单。
     *
     * @return 实际变更行数（0=已是目标状态，幂等重放）
     */
    private int applyPolicyEnabled(long userId, boolean enabled) {
        AgentPolicy row = centerMapper.selectUserPolicyForUpdate(userId);
        if (row == null) {
            if (enabled) {
                // 无策略行 = 默认启用；resume-all 不凭空建行，避免覆盖用户后续 PUT 的版本预期
                return 0;
            }
            AgentPolicy policy = new AgentPolicy();
            policy.setUserId(userId);
            policy.setScopeType(SCOPE_USER);
            policy.setScopeId(null);
            policy.setAutonomyLevel(DEFAULT_AUTONOMY_LEVEL);
            policy.setAllowedToolsJson(null);
            policy.setBudgetJson(null);
            policy.setDndJson(defaultDndJson());
            policy.setEnabled(false);
            policy.setVersion(1);
            LocalDateTime now = LocalDateTime.now();
            policy.setCreatedAt(now);
            policy.setUpdatedAt(now);
            policyMapper.insert(policy);
            return 1;
        }
        boolean current = row.getEnabled() == null || row.getEnabled();
        if (current == enabled) {
            return 0;
        }
        int expectedVersion = row.getVersion() == null ? 0 : row.getVersion();
        int rows = centerMapper.updateUserPolicyEnabled(row.getId(), userId, expectedVersion,
                enabled);
        if (rows == 0) {
            // 行已被 FOR UPDATE 锁定，正常不可达；乐观锁兜底按冲突抛出，让事务回滚
            throw new IllegalStateException(
                    "autonomy 策略版本冲突（user_id=" + userId + "）");
        }
        return 1;
    }

    /** 默认 DND（取 {@code verbot.autonomy.dnd.*}，与 AutonomyPolicyService 默认值同源）。 */
    private String defaultDndJson() {
        Map<String, Object> dnd = new LinkedHashMap<>();
        dnd.put("start", properties.getDnd().getStart());
        dnd.put("end", properties.getDnd().getEnd());
        try {
            return objectMapper.writeValueAsString(dnd);
        } catch (RuntimeException e) {
            throw new IllegalStateException("默认 DND 序列化失败", e);
        }
    }

    /**
     * 同事务写目标状态审计事件（payload 只含 goal_id/status/来源短码，不含正文）。
     *
     * <p>语义键与 K-J1 的 PATCH 保持同一口径（{@code goal:{id}:paused|resumed}），
     * 同类型重复事件按 AgentEventStore 的幂等规则吸收。</p>
     */
    private void appendGoalEvent(long userId, long goalId, String eventType, String status) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("goal_id", goalId);
        payload.put("status", status);
        payload.put("by", EVENT_SOURCE);
        String payloadJson;
        try {
            payloadJson = objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw new IllegalStateException("goal 事件 payload 序列化失败", e);
        }
        String semanticKey = "goal:" + goalId + ":" + ("goal_paused".equals(eventType)
                ? "paused" : "resumed");
        agentEventStore.append(userId, eventType, payloadJson, semanticKey, goalId, null, null);
    }
}
