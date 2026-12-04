package com.verbot.task.service;

import com.verbot.task.dto.TeamPlanSnapshot;
import com.verbot.task.dto.TeamPlanV1;
import com.verbot.task.dto.response.TeamPlanConfirmData;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import tools.jackson.databind.ObjectMapper;

/**
 * 团队方案确认事务边界（WB-14 Stage C1）。
 *
 * <p>为什么独立 Bean：{@code @Transactional} 只在代理调用时生效；本类由
 * {@link TeamPlanService} 注入后调用，保证「父行锁 + 幂等复查 + 2~4 子任务行 +
 * 收窄 Mandate + 子 run + 计划快照」在<b>同一事务</b>提交，任一步失败整体回滚。
 * 网络调用（Python 提议）全部在事务外。</p>
 *
 * <p>与 Stage B {@link TaskWriteTxService#prepareDelegate} 的差异：</p>
 * <ul>
 *   <li>一个请求建 2~4 个子任务/run/mandate（一次事务，不逐条提交）；</li>
 *   <li>幂等依据 = 父任务 {@code work_reports} 中的 {@code team_plan_v1} 快照
 *       （{@code status='team_plan'}，{@code summary='team_plan_v1|<fingerprint>'}，
 *       {@code conclusions} 为 JSON）：同一 fingerprint 重放返回首次结果，不同即 409，
 *       不重复建、不静默换人（C-D11/R8）；</li>
 *   <li>预算/子任务数/同 Agent 活跃子任务在持父行锁后**复查**，关闭并发绕过；</li>
 *   <li>不新开父 run、不占父并发槽、不收口旧批次（父任务已在执行或待执行均可组队；
 *       重复确认由快照拦截）。</li>
 * </ul>
 */
@Service
public class TeamPlanTxService {

    private static final Logger log = LoggerFactory.getLogger(TeamPlanTxService.class);

    /** 单父任务子任务上限（沿用 Stage B，不抬高）。 */
    public static final int MAX_CHILDREN_PER_PARENT = 4;

    /** 团队快照在 {@code work_reports.status} 的标记值（无 schema 变更）。 */
    static final String SNAPSHOT_STATUS = "team_plan";

    /** 快照摘要前缀：{@code team_plan_v1|<sha256>}，供事务内快速比对 fingerprint。 */
    static final String SNAPSHOT_SUMMARY_PREFIX = "team_plan_v1|";

    private static final String ACTIVE_STATUS_SQL =
            "('created','planning','executing','waiting_input','retrying','paused')";

    private final TaskMapper taskMapper;

    private final TaskRunService taskRunService;

    private final TaskMandateService taskMandateService;

    private final JdbcTemplate jdbcTemplate;

    private final ObjectMapper objectMapper;

    public TeamPlanTxService(TaskMapper taskMapper,
                             TaskRunService taskRunService,
                             TaskMandateService taskMandateService,
                             JdbcTemplate jdbcTemplate,
                             ObjectMapper objectMapper) {
        this.taskMapper = taskMapper;
        this.taskRunService = taskRunService;
        this.taskMandateService = taskMandateService;
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
    }

    /**
     * 一次事务落地团队方案。
     *
     * @param parent    已校验归属/顶层/预算/权限的父任务（事务内会锁行复核）
     * @param userId    登录用户（条件写入隔离）
     * @param members   已组装的 2..4 名成员（子任务行 + 收窄工具集）
     * @param fingerprint 计划内容 SHA-256（幂等/防换人）
     * @param plan      规范化后的 {@code team_plan_v1}
     * @return 成员 {@code task_id/agent_run_id} 结果；重放时 {@code replayed=true}
     * @throws TeamPlanRejectedException 结构性拒绝（children_limit/budget_exhausted/
     *                                   agent_busy/team_plan_exists 409 等）
     */
    @Transactional
    public TeamPlanConfirmData prepare(Task parent, long userId,
                                       List<TeamPlanPreparedMember> members,
                                       String fingerprint, TeamPlanV1 plan) {
        if (parent == null || parent.getId() == null) {
            throw new TeamPlanRejectedException("parent_not_found", "父任务不存在");
        }
        // 1) 锁父任务行：把「快照复查 + 配额复查 + 插入」串行化
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT id, parent_task_id, is_deleted, user_id, token_budget"
                        + " FROM tasks WHERE id = ? FOR UPDATE",
                parent.getId());
        if (rows.isEmpty()) {
            throw new TeamPlanRejectedException("parent_not_found", "父任务不存在");
        }
        Map<String, Object> row = rows.get(0);
        Object deleted = row.get("is_deleted");
        if (deleted instanceof Number number && number.intValue() != 0) {
            throw new TeamPlanRejectedException("parent_not_found", "父任务已删除");
        }
        Object owner = row.get("user_id");
        if (owner instanceof Number number && number.longValue() != userId) {
            throw new TeamPlanRejectedException("parent_not_found", "父任务不属于当前用户");
        }
        if (row.get("parent_task_id") != null) {
            throw new TeamPlanRejectedException("parent_not_top_level", "仅顶层任务支持团队方案");
        }

        // 2) 幂等：父任务已有 team_plan 快照时只允许同一 fingerprint 重放
        List<Map<String, Object>> snapshots = jdbcTemplate.queryForList(
                "SELECT conclusions FROM work_reports WHERE task_id = ? AND status = ?"
                        + " ORDER BY id DESC LIMIT 1",
                parent.getId(), SNAPSHOT_STATUS);
        if (!snapshots.isEmpty()) {
            Object rawJson = snapshots.get(0).get("conclusions");
            String snapshotJson = rawJson == null ? null : String.valueOf(rawJson);
            TeamPlanSnapshot snapshot = parseSnapshot(snapshotJson);
            if (snapshot != null && fingerprint != null
                    && fingerprint.equals(snapshot.getFingerprint())) {
                log.info("团队方案重放：parent_id={} members={}", parent.getId(),
                        snapshot.getMembers() == null ? 0 : snapshot.getMembers().size());
                return new TeamPlanConfirmData(parent.getId(), snapshot.getTeamPlan(),
                        snapshot.getMembers(), true);
            }
            throw TeamPlanRejectedException.conflict(
                    "该父任务已有确认过的团队方案，不能静默替换成员（请先停止/改派或新建任务）");
        }

        // 3) 子任务上限（持锁后复查；沿用 Stage B 的 4 子/父）
        Long existing = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM tasks WHERE parent_task_id = ? AND is_deleted = 0",
                Long.class, parent.getId());
        long existingCount = existing == null ? 0L : existing;
        if (existingCount + members.size() > MAX_CHILDREN_PER_PARENT) {
            throw new TeamPlanRejectedException("children_limit",
                    "单父任务子任务数超过上限（" + MAX_CHILDREN_PER_PARENT + "），当前已有 "
                            + existingCount + " 个，本次 " + members.size() + " 个");
        }

        // 4) 预算复查（父剩余 = token_budget − 已用 − 已分配子预算；未用不回收）
        Object rawBudget = row.get("token_budget");
        Long parentBudget = rawBudget == null ? null : ((Number) rawBudget).longValue();
        if (parentBudget != null) {
            long consumed = consumedTokens(parent.getId());
            long allocated = allocatedChildTokens(parent.getId());
            long remaining = Math.max(0L, parentBudget - consumed - allocated);
            long requested = members.stream()
                    .mapToLong(member -> member.budget() == null ? 0L : member.budget())
                    .sum();
            if (remaining <= 0L || requested > remaining) {
                throw new TeamPlanRejectedException("budget_exhausted",
                        "团队成员预算合计 " + requested + " 超过父任务剩余预算 " + remaining);
            }
        }

        // 5) 同 Agent 并发复查：父任务下已有该 Agent 的活跃子任务即拒绝
        java.util.Set<Long> agentIds = new java.util.LinkedHashSet<>();
        for (TeamPlanPreparedMember member : members) {
            if (member.child().getAgentId() != null) {
                agentIds.add(member.child().getAgentId());
            }
        }
        for (Long agentId : agentIds) {
            Long active = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM tasks WHERE parent_task_id = ? AND agent_id = ?"
                            + " AND is_deleted = 0 AND status IN " + ACTIVE_STATUS_SQL,
                    Long.class, parent.getId(), agentId);
            if (active != null && active > 0) {
                throw new TeamPlanRejectedException("agent_busy",
                        "同一 Agent 在该父任务下已有运行中的子任务（agent_id=" + agentId + "）");
            }
        }

        // 6) 插入子任务行 + 收窄 Mandate + 子 run（同一事务；与 Stage B 同路径）
        List<TeamPlanConfirmData.MemberResult> results = new ArrayList<>(members.size());
        for (TeamPlanPreparedMember member : members) {
            Task child = member.child();
            taskMapper.insert(child);
            taskMandateService.issueScoped(child, member.effectiveTools());
            String runId = taskRunService.startRun(child).getRunId();
            TeamPlanConfirmData.MemberResult result = new TeamPlanConfirmData.MemberResult(
                    member.key(), member.role(), child.getAgentId(), child.getId(), runId,
                    member.dependsOn(), member.budget(), member.critical());
            results.add(result);
            log.info("团队方案已建成员：parent_id={} child_id={} agent_id={} run_id={} budget={}",
                    parent.getId(), child.getId(), child.getAgentId(), runId, member.budget());
        }

        // 7) 计划快照写入父任务 work_reports（C-D11：不改 schema；刷新/审计/幂等依据）
        TeamPlanSnapshot snapshot = new TeamPlanSnapshot();
        snapshot.setKind("team_plan_v1");
        snapshot.setFingerprint(fingerprint);
        snapshot.setParentTaskId(parent.getId());
        snapshot.setConfirmedAt(LocalDateTime.now().toString());
        snapshot.setTeamPlan(plan);
        snapshot.setMembers(results);
        String snapshotJson;
        try {
            snapshotJson = objectMapper.writeValueAsString(snapshot);
        } catch (RuntimeException ex) {
            throw new TeamPlanRejectedException("invalid_request",
                    "团队方案快照序列化失败，已回滚");
        }
        jdbcTemplate.update(
                "INSERT INTO work_reports (agent_id, task_id, status, summary, conclusions,"
                        + " created_at, updated_at) VALUES (?, ?, ?, ?, ?, NOW(), NOW())",
                parent.getAgentId(), parent.getId(), SNAPSHOT_STATUS,
                SNAPSHOT_SUMMARY_PREFIX + fingerprint, snapshotJson);

        log.info("团队方案确认完成：parent_id={} members={} fingerprint={}",
                parent.getId(), results.size(), fingerprint);
        return new TeamPlanConfirmData(parent.getId(), plan, results, false);
    }

    private TeamPlanSnapshot parseSnapshot(String json) {
        if (json == null || json.isBlank()) {
            return null;
        }
        try {
            return objectMapper.readValue(json, TeamPlanSnapshot.class);
        } catch (RuntimeException ex) {
            log.warn("团队方案快照解析失败（按已有方案处理，不覆盖）");
            return null;
        }
    }

    private long consumedTokens(long taskId) {
        Long sum = jdbcTemplate.queryForObject(
                "SELECT COALESCE(SUM(input_tokens + output_tokens), 0) FROM llm_usage WHERE task_id = ?",
                Long.class, taskId);
        return sum == null ? 0L : sum;
    }

    private long allocatedChildTokens(long parentTaskId) {
        Long sum = jdbcTemplate.queryForObject(
                "SELECT COALESCE(SUM(token_budget), 0) FROM tasks WHERE parent_task_id = ? AND is_deleted = 0",
                Long.class, parentTaskId);
        return sum == null ? 0L : sum;
    }
}