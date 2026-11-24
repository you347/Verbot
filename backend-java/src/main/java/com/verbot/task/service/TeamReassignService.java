package com.verbot.task.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.TeamPlanMember;
import com.verbot.task.dto.TeamPlanSnapshot;
import com.verbot.task.dto.TeamPlanV1;
import com.verbot.task.dto.request.TeamReassignRequest;
import com.verbot.task.dto.response.TeamPlanConfirmData;
import com.verbot.task.dto.response.TeamReassignData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;

import tools.jackson.databind.ObjectMapper;

/**
 * 团队成员显式改派（WB-17 Stage C2，additive）。
 *
 * <p>端点 {@code POST /api/v1/tasks/{parent_task_id}/team-reassign} 的业务层：
 * owner-only、团队快照存在、被替换成员属于该父、旧 run 已结束（不自动停止/重试）、
 * 新 Agent 属于当前用户、预算 ≤ 父剩余、工具/模式沿用原成员并取交集（只收紧）。
 * 事务边界见 {@link TeamReassignTxService}。</p>
 *
 * <p>零 schema/枚举/事件/WS：不改表、不加列、不新增任务状态或事件类型；改派引用写既有
 * {@code task_mandates.origin_ref}。旧 run/任务保留；新 run 只建为 pending，
 * <b>不自动启动执行</b>。reason 仅做长度校验（审计输入），不落库、不进入 prompt。</p>
 *
 * <p>reason_code（stable，供前端/单测）：{@code team_disabled / invalid_request /
 * parent_not_top_level / team_plan_missing / parent_state_invalid / agent_not_allowed /
 * parent_not_authorized / member_not_authorized / no_effective_tools / budget_exhausted /
 * member_state_invalid / run_not_current / member_run_active / reassign_conflict}；
 * 父/成员/run 不存在或不属于当前用户统一 404（40401，不枚举）。</p>
 */
@Service
public class TeamReassignService {

    private static final Logger log = LoggerFactory.getLogger(TeamReassignService.class);

    static final String SNAPSHOT_STATUS = "team_plan";

    static final int MAX_DESCRIPTION_CHARS = 500;

    static final int MAX_INPUT_CHARS = 8000;

    static final int MAX_REASON_CHARS = 200;

    private static final Set<String> TERMINAL_STATUSES = Set.of("done", "error", "cancelled");

    private static final String STATUS_DONE = "done";

    private static final String RUN_ENDED = "ended";

    private final TaskMapper taskMapper;

    private final AgentMapper agentMapper;

    private final TaskRunService taskRunService;

    private final TaskMandateService taskMandateService;

    private final TeamReassignTxService teamReassignTxService;

    private final JdbcTemplate jdbcTemplate;

    private final ObjectMapper objectMapper;

    private final boolean teamEnabled;

    public TeamReassignService(TaskMapper taskMapper,
                               AgentMapper agentMapper,
                               TaskRunService taskRunService,
                               TaskMandateService taskMandateService,
                               TeamReassignTxService teamReassignTxService,
                               JdbcTemplate jdbcTemplate,
                               ObjectMapper objectMapper,
                               @Value("${verbot.team.enabled:false}") boolean teamEnabled) {
        this.taskMapper = taskMapper;
        this.agentMapper = agentMapper;
        this.taskRunService = taskRunService;
        this.taskMandateService = taskMandateService;
        this.teamReassignTxService = teamReassignTxService;
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
        this.teamEnabled = teamEnabled;
    }

    /** 带登录态的入口（owner-only）。 */
    public TeamReassignData reassign(long parentTaskId, TeamReassignRequest request) {
        return reassign(requireLoginUserId(), parentTaskId, request);
    }

    TeamReassignData reassign(long userId, long parentTaskId, TeamReassignRequest request) {
        if (!teamEnabled) {
            throw new TeamPlanRejectedException("team_disabled",
                    "团队功能未开启（verbot.team.enabled=false）");
        }
        if (request == null || request.getReplacedTaskId() == null
                || !StringUtils.hasText(request.getReplacedRunId())) {
            throw new TeamPlanRejectedException("invalid_request",
                    "replaced_task_id 与 replaced_run_id 必填");
        }
        if (request.getReason() != null && request.getReason().length() > MAX_REASON_CHARS) {
            throw new TeamPlanRejectedException("invalid_request",
                    "reason 不能超过 " + MAX_REASON_CHARS + " 字");
        }

        Task parent = findOwnedTask(userId, parentTaskId);
        if (parent.getParentTaskId() != null) {
            throw new TeamPlanRejectedException("parent_not_top_level",
                    "仅顶层任务支持团队改派");
        }
        TeamPlanSnapshot snapshot = readLatestSnapshot(parent.getId());
        if (snapshot == null || snapshot.getMembers() == null || snapshot.getMembers().isEmpty()) {
            throw new TeamPlanRejectedException("team_plan_missing",
                    "父任务没有已确认的团队方案（请先确认 team_plan_v1）");
        }

        // 被替换成员：必须属于该父且未软删（不存在/越权统一 404，不枚举）
        Task replaced = findChildOfParent(userId, parent.getId(), request.getReplacedTaskId());
        String replacedRunId = request.getReplacedRunId().strip();
        TaskRun replacedRun = taskRunService.findByRunIdAndTaskId(replacedRunId, replaced.getId());
        if (replacedRun == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "被替换 run 不属于该成员");
        }

        // 新 Agent：缺省沿用原成员；必须属于当前用户且未删除
        long effectiveAgentId = request.getAgentId() == null
                ? (replaced.getAgentId() == null ? 0L : replaced.getAgentId())
                : request.getAgentId();
        if (effectiveAgentId <= 0L) {
            throw new TeamPlanRejectedException("invalid_request", "被替换成员缺少 Agent");
        }
        Agent newAgent = findOwnedAgent(userId, effectiveAgentId);
        if (newAgent == null) {
            throw new TeamPlanRejectedException("agent_not_allowed",
                    "agent_id=" + effectiveAgentId + " 不存在、已删除或不属于当前用户");
        }

        // 计划快照中的原成员（改派过的成员可能不在原快照 → 回退原任务字段）
        TeamPlanMember plannedMember = findPlannedMember(snapshot, replaced.getId());
        String role = plannedMember == null || plannedMember.getRole() == null
                ? "" : plannedMember.getRole().strip();
        String permissionMode = plannedMember == null ? null : plannedMember.getPermissionMode();

        String childInput = resolveChildInput(request.getDescription(), snapshot, plannedMember,
                role, replaced);

        // 预算：请求 > 原成员任务预算 > 快照成员预算（预检在重放之后做，见 TX）
        Integer budget = request.getBudget() != null ? request.getBudget()
                : replaced.getTokenBudget();
        if (budget == null && plannedMember != null) {
            budget = plannedMember.getBudget();
        }
        if (budget != null && budget <= 0) {
            throw new TeamPlanRejectedException("invalid_request", "budget 必须为正整数");
        }
        boolean critical = request.getCritical() != null
                ? request.getCritical()
                : plannedMember != null && Boolean.TRUE.equals(plannedMember.getCritical());

        // 工具：父 mandate ∩ 原成员 mandate ∩ 新 Agent 技能（只收紧；不扩大权限）
        TaskMandateService.Mandate parentMandate = taskMandateService.findByTaskId(parent.getId());
        if (parentMandate == null || !parentMandate.active()) {
            throw new TeamPlanRejectedException("parent_not_authorized",
                    "父任务授权缺失或已撤销");
        }
        TaskMandateService.Mandate replacedMandate =
                taskMandateService.findByTaskId(replaced.getId());
        if (replacedMandate == null) {
            throw new TeamPlanRejectedException("member_not_authorized",
                    "被替换成员授权缺失，无法确定可沿用的工具集", 409);
        }
        List<String> allowedTools = intersectTools(
                extractAllowedTools(parentMandate.scope()),
                extractAllowedTools(replacedMandate.scope()),
                taskMandateService.loadBoundToolCodes(effectiveAgentId));

        String fingerprint = fingerprint(parent.getId(), replaced.getId(), replacedRunId,
                effectiveAgentId, childInput, budget, critical, allowedTools, permissionMode);

        // 幂等优先：同一 (parent, replaced_run, 指纹) 重放返回首次结果；
        // 既不受父任务之后进入终态/旧成员之后被 retry 影响，也不会重复建。
        TeamReassignData replay = teamReassignTxService.findReplay(
                parent.getId(), replacedRunId, fingerprint);
        if (replay != null) {
            return new TeamReassignData(parent.getId(), replay.getNewTaskId(),
                    replay.getNewAgentRunId(), replaced.getId(), replacedRunId,
                    effectiveAgentId, budget, critical, permissionMode, allowedTools, true);
        }

        // 以下为可变状态/预算预检；事务内持父行锁会再复查一次（权威）
        String parentStatus = parent.getStatus();
        if (TERMINAL_STATUSES.contains(parentStatus)) {
            throw new TeamPlanRejectedException("parent_state_invalid",
                    "父任务已结束（" + parentStatus + "），不能改派", 409);
        }
        if (STATUS_DONE.equals(replaced.getStatus())) {
            throw new TeamPlanRejectedException("member_state_invalid",
                    "被替换成员已完成（done），无需改派", 409);
        }
        Integer maxAttempt = jdbcTemplate.queryForObject(
                "SELECT COALESCE(MAX(attempt_no), 0) FROM task_runs WHERE task_id = ?",
                Integer.class, replaced.getId());
        if (replacedRun.getAttemptNo() == null || maxAttempt == null
                || replacedRun.getAttemptNo().intValue() != maxAttempt.intValue()) {
            throw new TeamPlanRejectedException("run_not_current",
                    "被替换 run 不是该成员的最新 attempt，请刷新后重试", 409);
        }
        if (!RUN_ENDED.equals(replacedRun.getState())) {
            throw new TeamPlanRejectedException("member_run_active",
                    "被替换成员的 run 仍在运行（" + replacedRun.getState()
                            + "）；请先显式停止该成员，本接口不自动停止/重试", 409);
        }
        Integer parentBudget = parent.getTokenBudget();
        if (parentBudget != null) {
            long remaining = Math.max(0L, parentBudget.longValue()
                    - consumedTokens(parent.getId())
                    - allocatedChildTokens(parent.getId()));
            if (remaining <= 0L || budget == null || budget.longValue() > remaining) {
                throw new TeamPlanRejectedException("budget_exhausted",
                        "改派预算 " + (budget == null ? "未指定" : budget)
                                + " 超过父任务剩余预算 " + remaining + "（旧成员预算不回收）", 409);
            }
        }
        if (allowedTools.isEmpty()) {
            throw new TeamPlanRejectedException("no_effective_tools",
                    "父授权、原成员授权与新 Agent 技能的交集为空（agent_id=" + effectiveAgentId + "）");
        }

        TeamReassignPrepared prepared = new TeamReassignPrepared(userId, parent, replaced,
                replacedRunId, effectiveAgentId, childInput, budget, critical, allowedTools,
                permissionMode, fingerprint);
        TeamReassignData data = teamReassignTxService.prepare(prepared);
        log.info("团队改派返回：parent_id={} replaced_task={} replaced_run={} replayed={}",
                parent.getId(), replaced.getId(), replacedRunId, data.getReplayed());
        return data;
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    /** 新成员输入：显式 description > 快照原成员 description（均拼角色/团队 brief）；否则沿用原任务输入。 */
    private String resolveChildInput(String requestedDescription, TeamPlanSnapshot snapshot,
                                     TeamPlanMember plannedMember, String role, Task replaced) {
        String description = null;
        if (StringUtils.hasText(requestedDescription)) {
            description = requestedDescription.strip();
            if (description.length() > MAX_DESCRIPTION_CHARS) {
                throw new TeamPlanRejectedException("invalid_request",
                        "description 不能超过 " + MAX_DESCRIPTION_CHARS + " 字");
            }
        } else if (plannedMember != null && StringUtils.hasText(plannedMember.getDescription())) {
            description = plannedMember.getDescription().strip();
        }
        String input;
        if (description != null) {
            StringBuilder builder = new StringBuilder(description);
            if (StringUtils.hasText(role)) {
                builder.append("\n\n【角色】").append(role);
            }
            String brief = snapshot.getTeamPlan() == null ? null
                    : snapshot.getTeamPlan().getBrief();
            if (StringUtils.hasText(brief)) {
                builder.append("\n\n【团队 brief（共享目标/接口/产物引用，不含同伴对话）】\n")
                        .append(brief.strip());
            }
            input = builder.toString();
        } else {
            input = replaced.getInputText();
        }
        if (!StringUtils.hasText(input)) {
            throw new TeamPlanRejectedException("invalid_request",
                    "新成员输入为空（请提供 description）");
        }
        if (input.length() > MAX_INPUT_CHARS) {
            throw new TeamPlanRejectedException("invalid_request",
                    "改派成员输入超过 " + MAX_INPUT_CHARS + " 字符");
        }
        return input;
    }

    private TeamPlanMember findPlannedMember(TeamPlanSnapshot snapshot, Long replacedTaskId) {
        TeamPlanV1 plan = snapshot.getTeamPlan();
        if (plan == null || plan.getMembers() == null) {
            return null;
        }
        String key = null;
        for (TeamPlanConfirmData.MemberResult member : snapshot.getMembers()) {
            if (member != null && replacedTaskId.equals(member.getTaskId())) {
                key = member.getKey();
                break;
            }
        }
        if (key == null) {
            return null;
        }
        for (TeamPlanMember member : plan.getMembers()) {
            if (member != null && key.equals(member.getKey())) {
                return member;
            }
        }
        return null;
    }

    /** 三方交集：父 mandate ∩ 原成员 mandate ∩ 新 Agent 技能（空集由调用方拒绝）。 */
    private static List<String> intersectTools(List<String> parentTools, List<String> memberTools,
                                               List<String> agentSkills) {
        Set<String> intersect = new TreeSet<>(parentTools);
        intersect.retainAll(new LinkedHashSet<>(memberTools));
        intersect.retainAll(new LinkedHashSet<>(agentSkills));
        return List.copyOf(intersect);
    }

    private static List<String> extractAllowedTools(Map<String, Object> scope) {
        if (scope == null) {
            return List.of();
        }
        Object raw = scope.get("allowed_tools");
        if (!(raw instanceof List<?> list)) {
            return List.of();
        }
        TreeSet<String> tools = new TreeSet<>();
        for (Object item : list) {
            if (item instanceof String text && StringUtils.hasText(text)) {
                tools.add(text.trim());
            }
        }
        return List.copyOf(tools);
    }

    TeamPlanSnapshot readLatestSnapshot(long parentTaskId) {
        List<String> rows = jdbcTemplate.queryForList(
                "SELECT conclusions FROM work_reports WHERE task_id = ? AND status = ?"
                        + " ORDER BY id DESC LIMIT 1",
                String.class, parentTaskId, SNAPSHOT_STATUS);
        if (rows.isEmpty() || !StringUtils.hasText(rows.get(0))) {
            return null;
        }
        try {
            return objectMapper.readValue(rows.get(0), TeamPlanSnapshot.class);
        } catch (RuntimeException ex) {
            log.warn("团队方案快照解析失败：parent_id={}", parentTaskId);
            return null;
        }
    }

    /** 请求内容指纹（字段顺序固定；reason 不参与，避免仅备注不同被判为不同请求）。 */
    String fingerprint(long parentTaskId, long replacedTaskId, String replacedRunId,
                       long agentId, String childInput, Integer budget, boolean critical,
                       List<String> allowedTools, String permissionMode) {
        StringBuilder canonical = new StringBuilder();
        canonical.append(parentTaskId).append('\n')
                .append(replacedTaskId).append('\n')
                .append(replacedRunId).append('\n')
                .append(agentId).append('\n')
                .append(childInput).append('\n')
                .append(budget == null ? "" : budget).append('\n')
                .append(critical ? "1" : "0").append('\n')
                .append(String.join(",", allowedTools)).append('\n')
                .append(permissionMode == null ? "" : permissionMode);
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(
                    digest.digest(canonical.toString().getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 不可用", ex);
        }
    }

    private Task findOwnedTask(long userId, long taskId) {
        Task task = taskMapper.selectOne(Wrappers.<Task>lambdaQuery()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .eq(Task::getIsDeleted, 0)
                .last("LIMIT 1"));
        if (task == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "任务不存在或不属于当前用户");
        }
        return task;
    }

    private Task findChildOfParent(long userId, long parentTaskId, long childTaskId) {
        Task task = taskMapper.selectOne(Wrappers.<Task>lambdaQuery()
                .eq(Task::getId, childTaskId)
                .eq(Task::getUserId, userId)
                .eq(Task::getIsDeleted, 0)
                .last("LIMIT 1"));
        if (task == null || task.getParentTaskId() == null
                || task.getParentTaskId() != parentTaskId) {
            throw new BusinessException(ResultCode.NOT_FOUND, "被替换成员不存在或不属于该父任务");
        }
        return task;
    }

    private Agent findOwnedAgent(long userId, long agentId) {
        return agentMapper.selectOne(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId)
                .eq(Agent::getIsDeleted, false)
                .last("LIMIT 1"));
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

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}