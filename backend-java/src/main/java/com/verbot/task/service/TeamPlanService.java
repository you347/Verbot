package com.verbot.task.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.dto.response.AgentToolRef;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.DelegateWriteScope;
import com.verbot.task.dto.TeamPlanMember;
import com.verbot.task.dto.TeamPlanPythonPayload;
import com.verbot.task.dto.TeamPlanSnapshot;
import com.verbot.task.dto.TeamPlanV1;
import com.verbot.task.dto.request.TeamPlanConfirmRequest;
import com.verbot.task.dto.request.TeamPlanProposeRequest;
import com.verbot.task.dto.response.TeamPlanConfirmData;
import com.verbot.task.dto.response.TeamPlanProposeData;
import com.verbot.task.entity.Task;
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
import java.time.Duration;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;

import tools.jackson.databind.ObjectMapper;

/**
 * 团队方案业务服务（WB-14 Stage C1）。
 *
 * <p>职责：</p>
 * <ul>
 *   <li>{@link #propose(long, long, TeamPlanProposeRequest)}：owner-only + 仅顶层任务，
 *       组装当前用户 Agent 简目与父剩余预算，转发 Python 内部端点生成
 *       {@code team_plan_v1} 草案；<b>零副作用</b>（不写 tasks/task_runs/mandates，
 *       不执行工具、不回调、不派发）；</li>
 *   <li>{@link #confirm(long, long, TeamPlanConfirmRequest)}：confirm 是校验权威——
 *       归属/2..4/依赖无环/同 Agent 串行/限额/预算/权限交集/仅 shared 隔离全部通过后，
 *       由 {@link TeamPlanTxService#prepare} 在<b>一次事务</b>中复用 Stage B 路径创建
 *       子任务 + 收窄 mandate + 子 run，并把 {@code team_plan_v1} 快照写入父任务
 *       {@code work_reports}（C-D11，零 schema）；同一计划重放幂等，不同计划 409
 *       （确认后不静默换人）。</li>
 *   <li>{@link #getSnapshot(long)}（WB-16 Stage C2，只读）：owner-only 读取父任务
 *       {@code work_reports(status='team_plan')} 最新快照；无快照 → 404，不伪造；
 *       不要求 {@code verbot.team.enabled}（历史团队任务在开关关闭后仍可查看）。</li>
 * </ul>
 *
 * <p>开关：{@code verbot.team.enabled=false}（application.yml additive）时 propose/confirm
 * 返回 {@code team_disabled}；WB-16 的只读快照查询不受该开关影响（历史快照可读）。
 * 旧 decompose/supervise 路径不受影响。</p>
 *
 * <p>不新增表/列/事件/WS/状态；团队身份仍由 {@code tasks.parent_task_id} +
 * {@code task_runs.run_id} 派生。</p>
 */
@Service
public class TeamPlanService {

    private static final Logger log = LoggerFactory.getLogger(TeamPlanService.class);

    /** 团队计划版本（卡 §2 冻结）。 */
    public static final String TEAM_PLAN_VERSION = "team_plan_v1";

    /** 成员数上下限（卡 §3：2~4）。 */
    public static final int MIN_MEMBERS = 2;

    public static final int MAX_MEMBERS = 4;

    /**
     * 单成员最小 token 预算：系统提示 + 工具目录的固定输入开销约 6000 token，
     * 低于该值的成员会在第一轮就 budget_exceeded，团队任务必然失败。
     * 与 Python {@code team_plan.MIN_MEMBER_BUDGET} 保持一致。
     */
    public static final int MIN_MEMBER_BUDGET = 20000;

    static final int MAX_DESCRIPTION_CHARS = 500;

    static final int MAX_BRIEF_CHARS = 1000;

    static final int MAX_ROLE_CHARS = 32;

    static final int MAX_KEY_CHARS = 32;

    static final int MAX_INSTRUCTION_CHARS = 500;

    static final int MAX_TOOL_ALLOWLIST = 32;

    static final int MAX_TOOL_CHARS = 64;

    /** 子任务输入（description + 团队 brief + 角色）上限（与 Stage B 同口径）。 */
    static final int MAX_INPUT_CHARS = 8000;

    /** 父任务总超时（沿用 Stage B 1800s，不抬高）。 */
    public static final long MAX_PARENT_TIMEOUT_SECONDS = 1800L;

    private static final String STATUS_CREATED = "created";

    private static final String COMMAND_MODE_GOAL = "goal";

    private static final String ACTIVE_STATUS_SQL =
            "('created','planning','executing','waiting_input','retrying','paused')";

    private static final String MODE_READ_ONLY = "read_only";
    private static final String MODE_WORKSPACE_WRITE = "workspace_write";
    private static final String MODE_AUTO = "auto";
    private static final String MODE_DANGER_FULL_ACCESS = "danger_full_access";
    private static final Set<String> PERMISSION_MODES =
            Set.of(MODE_READ_ONLY, MODE_WORKSPACE_WRITE, MODE_AUTO, MODE_DANGER_FULL_ACCESS);

    private static final String ISOLATION_SHARED = "shared";
    private static final String ISOLATION_WORKTREE = "worktree";
    private static final Set<String> ISOLATION_MODES =
            Set.of(ISOLATION_SHARED, ISOLATION_WORKTREE);

    private static final String WRITE_SCOPE_FILES = "files";
    private static final String WRITE_SCOPE_WORKSPACE = "workspace";
    private static final Set<String> WRITE_SCOPE_MODES =
            Set.of(WRITE_SCOPE_FILES, WRITE_SCOPE_WORKSPACE);
    private static final int MAX_WRITE_SCOPE_PATHS = 64;
    private static final int MAX_WRITE_SCOPE_PATH_CHARS = 300;

    private static final String SNAPSHOT_STATUS = TeamPlanTxService.SNAPSHOT_STATUS;

    private final TaskMapper taskMapper;

    private final AgentMapper agentMapper;

    private final AgentConfigAssembler agentConfigAssembler;

    private final TaskMandateService taskMandateService;

    private final TeamPlanTxService teamPlanTxService;

    private final TeamPlanPythonClient teamPlanPythonClient;

    private final JdbcTemplate jdbcTemplate;

    private final ObjectMapper objectMapper;

    /** WB-14 开关：默认 false；关闭时端点返回 team_disabled（入口另由前端 flag 控制）。 */
    private final boolean teamEnabled;

    public TeamPlanService(TaskMapper taskMapper,
                           AgentMapper agentMapper,
                           AgentConfigAssembler agentConfigAssembler,
                           TaskMandateService taskMandateService,
                           TeamPlanTxService teamPlanTxService,
                           TeamPlanPythonClient teamPlanPythonClient,
                           JdbcTemplate jdbcTemplate,
                           ObjectMapper objectMapper,
                           @Value("${verbot.team.enabled:false}") boolean teamEnabled) {
        this.taskMapper = taskMapper;
        this.agentMapper = agentMapper;
        this.agentConfigAssembler = agentConfigAssembler;
        this.taskMandateService = taskMandateService;
        this.teamPlanTxService = teamPlanTxService;
        this.teamPlanPythonClient = teamPlanPythonClient;
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
        this.teamEnabled = teamEnabled;
    }

    /** 提议（登录态入口）：owner-only、仅顶层、零副作用。 */
    public TeamPlanProposeData propose(long taskId, TeamPlanProposeRequest request) {
        return propose(requireLoginUserId(), taskId, request);
    }

    /** 确认（登录态入口）：校验后一次事务落地成员。 */
    public TeamPlanConfirmData confirm(long taskId, TeamPlanConfirmRequest request) {
        return confirm(requireLoginUserId(), taskId, request);
    }

    /** 团队方案快照只读查询（登录态入口；WB-16）。 */
    public TeamPlanSnapshot getSnapshot(long taskId) {
        return getSnapshot(requireLoginUserId(), taskId);
    }

    // ---------------------------------------------------------------------
    // 只读快照（WB-16 团队面板；不写回、不触发执行）
    // ---------------------------------------------------------------------

    /**
     * 读取父任务 {@code team_plan_v1} 快照（owner-only，只读）。
     *
     * <p>口径：快照原文来自 {@link TeamPlanTxService} 确认时写入的
     * {@code work_reports(status='team_plan')} 最新一行；任务不存在/越权/软删统一 404，
     * 无快照（非团队任务/尚未确认）/解析失败同样 404——不伪造成员、不触发任何写操作。
     * 快照是成员身份（role/task_id/agent_run_id/depends_on/budget/critical）的唯一
     * 真源；运行态由 WB-7 AgentRun 读模型另行读取（本方法不 join）。</p>
     *
     * @param userId 当前登录用户
     * @param taskId 父任务 ID
     * @return 已确认快照（与确认响应同形）
     * @throws BusinessException 40401 任务不存在/不属于当前用户/无快照
     */
    TeamPlanSnapshot getSnapshot(long userId, long taskId) {
        findOwnedTask(userId, taskId);
        TeamPlanSnapshot snapshot = readLatestSnapshot(taskId);
        if (snapshot == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "团队方案快照不存在");
        }
        return snapshot;
    }

    // ---------------------------------------------------------------------
    // 提议（零副作用）
    // ---------------------------------------------------------------------

    TeamPlanProposeData propose(long userId, long taskId, TeamPlanProposeRequest request) {
        requireEnabled();
        Task parent = findOwnedTask(userId, taskId);
        requireTopLevel(parent);
        String instruction = normalizeInstruction(request == null ? null : request.getInstruction());

        List<Agent> agents = agentMapper.selectList(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getUserId, userId)
                .eq(Agent::getIsDeleted, false)
                .orderByAsc(Agent::getId));
        if (agents == null || agents.isEmpty()) {
            throw new TeamPlanRejectedException("invalid_request",
                    "当前没有可用 Agent，请先创建 Agent 后再组建团队");
        }
        List<TeamPlanPythonPayload.TeamPlanAgentPayload> catalog = new ArrayList<>(agents.size());
        for (Agent agent : agents) {
            List<String> tools = agentConfigAssembler.loadToolRefs(agent.getId()).stream()
                    .map(AgentToolRef::getToolCode)
                    .filter(StringUtils::hasText)
                    .toList();
            catalog.add(new TeamPlanPythonPayload.TeamPlanAgentPayload(
                    agent.getId(), agent.getName(), agent.getRoleDescription(), tools));
        }

        Long remainingBudget = remainingBudget(parent);
        TeamPlanPythonPayload payload = new TeamPlanPythonPayload();
        payload.setParentTaskId(parent.getId());
        payload.setUserId(userId);
        payload.setInputText(parent.getInputText());
        payload.setWorkspacePath(parent.getWorkspacePath());
        payload.setRemainingBudget(remainingBudget);
        payload.setInstruction(instruction);
        payload.setAgents(catalog);

        TeamPlanV1 plan = teamPlanPythonClient.propose(parent.getId(), payload);
        if (plan == null || plan.getMembers() == null || plan.getMembers().isEmpty()) {
            throw new TeamPlanUpstreamException(502, ResultCode.INTERNAL_ERROR.getCode(),
                    "团队方案服务返回空方案，请重试");
        }
        log.info("团队方案提议完成：task_id={} user_id={} members={} remaining_budget={}",
                taskId, userId, plan.getMembers().size(), remainingBudget);
        return new TeamPlanProposeData(plan, remainingBudget);
    }

    // ---------------------------------------------------------------------
    // 确认（一次事务；校验权威）
    // ---------------------------------------------------------------------

    TeamPlanConfirmData confirm(long userId, long taskId, TeamPlanConfirmRequest request) {
        requireEnabled();
        Task parent = findOwnedTask(userId, taskId);
        requireTopLevel(parent);
        if (request == null || request.getTeamPlan() == null) {
            throw new TeamPlanRejectedException("invalid_request", "team_plan 不能为空");
        }
        TeamPlanV1 plan = normalizePlan(request.getTeamPlan());
        String fingerprint = fingerprint(plan);

        // 幂等/防换人：父任务已有确认快照时，同一计划直接返回首次结果，不同即 409
        TeamPlanSnapshot existing = readLatestSnapshot(parent.getId());
        if (existing != null) {
            if (fingerprint.equals(existing.getFingerprint())) {
                return new TeamPlanConfirmData(parent.getId(), existing.getTeamPlan(),
                        existing.getMembers(), true);
            }
            throw TeamPlanRejectedException.conflict(
                    "该父任务已有确认过的团队方案，不能静默替换成员（请先停止/改派或新建任务）");
        }

        // 父任务总超时（1800s，沿用 Stage B）
        if (parent.getStartedAt() != null
                && Duration.between(parent.getStartedAt(), LocalDateTime.now()).getSeconds()
                > MAX_PARENT_TIMEOUT_SECONDS) {
            throw new TeamPlanRejectedException("timeout_exhausted",
                    "父任务总超时已耗尽（1800s）");
        }

        // 子任务数（事务内持锁再复查一次）
        long existingChildren = countChildren(parent.getId());
        if (existingChildren + plan.getMembers().size() > TeamPlanTxService.MAX_CHILDREN_PER_PARENT) {
            throw new TeamPlanRejectedException("children_limit",
                    "单父任务子任务数超过上限（" + TeamPlanTxService.MAX_CHILDREN_PER_PARENT
                            + "），当前已有 " + existingChildren + " 个，本次 "
                            + plan.getMembers().size() + " 个");
        }

        // 预算：团队预算 = 父剩余；Σ成员预算 ≤ 团队预算；非正已在归一化拒绝
        Long remaining = remainingBudget(parent);
        if (remaining != null) {
            long requested = plan.getMembers().stream()
                    .mapToLong(member -> member.getBudget() == null ? 0L : member.getBudget())
                    .sum();
            if (remaining <= 0L || requested > remaining) {
                throw new TeamPlanRejectedException("budget_exhausted",
                        "团队成员预算合计 " + requested + " 超过父任务剩余预算 " + remaining);
            }
        }

        // 成员 Agent 归属/未删除
        Set<Long> agentIds = new LinkedHashSet<>();
        for (TeamPlanMember member : plan.getMembers()) {
            agentIds.add(member.getAgentId());
        }
        Map<Long, Agent> agents = loadOwnedAgents(userId, agentIds);
        for (TeamPlanMember member : plan.getMembers()) {
            if (!agents.containsKey(member.getAgentId())) {
                throw new TeamPlanRejectedException("agent_not_allowed",
                        "agent_id=" + member.getAgentId() + " 不存在、已删除或不属于当前用户");
            }
        }

        // 同 Agent 并发 ≤1：计划内已要求串行；父任务下已有该 Agent 活跃子任务则拒绝
        for (Long agentId : agentIds) {
            if (hasActiveChildOfAgent(parent.getId(), agentId)) {
                throw new TeamPlanRejectedException("agent_busy",
                        "同一 Agent 在该父任务下已有运行中的子任务（agent_id=" + agentId + "）");
            }
        }

        // 父 mandate 有效；每成员有效工具 = 父 mandate ∩ 子 Agent 技能 ∩ 计划 allowlist
        TaskMandateService.Mandate parentMandate = taskMandateService.findByTaskId(parent.getId());
        if (parentMandate == null || !parentMandate.active()) {
            throw new TeamPlanRejectedException("parent_not_authorized",
                    "父任务授权缺失或已撤销");
        }
        List<String> parentTools = extractAllowedTools(parentMandate.scope());
        Map<String, List<String>> effectiveToolsByKey = new LinkedHashMap<>();
        for (TeamPlanMember member : plan.getMembers()) {
            effectiveToolsByKey.put(member.getKey(),
                    effectiveTools(parentTools, member.getToolAllowlist(), member.getAgentId()));
        }

        // 组装子任务行（description + 团队 brief + 角色；不传父历史/CoT）
        LocalDateTime now = LocalDateTime.now();
        List<TeamPlanPreparedMember> prepared = new ArrayList<>(plan.getMembers().size());
        for (TeamPlanMember member : plan.getMembers()) {
            String childInput = composeChildInput(member.getDescription(), plan.getBrief(),
                    member.getRole());
            if (childInput.length() > MAX_INPUT_CHARS) {
                throw new TeamPlanRejectedException("invalid_request",
                        "成员 description + 团队 brief 超过 " + MAX_INPUT_CHARS + " 字符");
            }
            Task child = new Task();
            child.setUserId(userId);
            child.setSessionId(parent.getSessionId());
            child.setAgentId(member.getAgentId());
            child.setTitle(deriveTitle(member.getDescription()));
            child.setInputText(childInput);
            child.setInputType("text");
            child.setCommandMode(COMMAND_MODE_GOAL);
            child.setWorkspacePath(parent.getWorkspacePath());
            child.setTokenBudget(member.getBudget());
            child.setStatus(STATUS_CREATED);
            child.setRetryCount(0);
            child.setParentTaskId(parent.getId());
            child.setCreatedAt(now);
            child.setUpdatedAt(now);
            prepared.add(new TeamPlanPreparedMember(
                    child,
                    effectiveToolsByKey.get(member.getKey()),
                    member.getKey(),
                    member.getRole(),
                    member.getDependsOn() == null ? List.of() : member.getDependsOn(),
                    member.getBudget(),
                    Boolean.TRUE.equals(member.getCritical())));
        }

        TeamPlanConfirmData data = teamPlanTxService.prepare(
                parent, userId, prepared, fingerprint, plan);
        log.info("团队方案确认返回：parent_id={} members={} replayed={}",
                parent.getId(), data.getMembers() == null ? 0 : data.getMembers().size(),
                data.getReplayed());
        return data;
    }

    // ---------------------------------------------------------------------
    // 计划归一化与校验（confirm 权威）
    // ---------------------------------------------------------------------

    /**
     * WB-19 additive：模板保存/更新时的 {@code team_plan_v1} 形态校验。
     *
     * <p>与 confirm 共用 {@link #normalizePlan(TeamPlanV1)}（版本/成员数 2..4/key 唯一/
     * 依赖无环/同 Agent 串行/预算正数/枚举/长度），只返回规范化计划，<b>不校验 Agent
     * 归属、父预算、mandate，不写任何表、不执行</b>；使用模板时仍由 confirm 做权威校验。</p>
     *
     * @param raw 客户端提交的计划（模板 PUT）或已确认快照中的计划（模板保存）
     * @return 规范化后的 {@code team_plan_v1}
     * @throws TeamPlanRejectedException 形态非法（reason_code 与 confirm 一致）
     */
    public TeamPlanV1 validatePlanShape(TeamPlanV1 raw) {
        return normalizePlan(raw);
    }

    TeamPlanV1 normalizePlan(TeamPlanV1 raw) {
        String version = raw.getVersion() == null ? "" : raw.getVersion().strip();
        if (!TEAM_PLAN_VERSION.equals(version)) {
            throw new TeamPlanRejectedException("invalid_request",
                    "team_plan.version 必须为 " + TEAM_PLAN_VERSION);
        }
        String brief = raw.getBrief() == null ? "" : raw.getBrief().strip();
        if (brief.length() > MAX_BRIEF_CHARS) {
            throw new TeamPlanRejectedException("invalid_request",
                    "team_plan.brief 不能超过 " + MAX_BRIEF_CHARS + " 字");
        }
        List<TeamPlanMember> rawMembers = raw.getMembers();
        if (rawMembers == null) {
            throw new TeamPlanRejectedException("invalid_request", "team_plan.members 不能为空");
        }
        if (rawMembers.size() < MIN_MEMBERS || rawMembers.size() > MAX_MEMBERS) {
            throw new TeamPlanRejectedException("members_limit",
                    "团队成员数必须在 " + MIN_MEMBERS + ".." + MAX_MEMBERS + " 之间");
        }

        List<TeamPlanMember> members = new ArrayList<>(rawMembers.size());
        Map<String, Integer> indexByKey = new LinkedHashMap<>();
        for (int index = 0; index < rawMembers.size(); index++) {
            TeamPlanMember rawMember = rawMembers.get(index);
            if (rawMember == null) {
                throw new TeamPlanRejectedException("invalid_request",
                        "members[" + index + "] 不能为空");
            }
            String key = rawMember.getKey() == null ? "" : rawMember.getKey().strip();
            if (key.isEmpty() || key.length() > MAX_KEY_CHARS
                    || !key.matches("[A-Za-z0-9_-]+")) {
                throw new TeamPlanRejectedException("invalid_request",
                        "members[" + index + "].key 必须为 1~" + MAX_KEY_CHARS
                                + " 位字母/数字/下划线/连字符");
            }
            if (indexByKey.containsKey(key)) {
                throw new TeamPlanRejectedException("invalid_request", "成员 key 重复：" + key);
            }
            indexByKey.put(key, index);

            String role = rawMember.getRole() == null ? "" : rawMember.getRole().strip();
            if (role.isEmpty() || role.length() > MAX_ROLE_CHARS) {
                throw new TeamPlanRejectedException("invalid_request",
                        "members[" + index + "].role 不能为空且不超过 " + MAX_ROLE_CHARS + " 字符");
            }
            Long agentId = rawMember.getAgentId();
            if (agentId == null) {
                throw new TeamPlanRejectedException("invalid_request",
                        "members[" + index + "].agent_id 不能为空");
            }
            String description = rawMember.getDescription() == null
                    ? "" : rawMember.getDescription().strip();
            if (description.isEmpty() || description.length() > MAX_DESCRIPTION_CHARS) {
                throw new TeamPlanRejectedException("invalid_request",
                        "members[" + index + "].description 不能为空且不超过 "
                                + MAX_DESCRIPTION_CHARS + " 字");
            }
            Integer budget = rawMember.getBudget();
            if (budget == null || budget <= 0) {
                throw new TeamPlanRejectedException("invalid_request",
                        "members[" + index + "].budget 必须为正整数");
            }
            if (budget < MIN_MEMBER_BUDGET) {
                throw new TeamPlanRejectedException("invalid_request",
                        "members[" + index + "].budget 不能小于 " + MIN_MEMBER_BUDGET
                                + "（系统提示与上下文基础开销约 6000 token，低于该值必然超预算）");
            }
            List<String> toolAllowlist = normalizeTools(rawMember.getToolAllowlist());
            if (toolAllowlist.size() > MAX_TOOL_ALLOWLIST) {
                throw new TeamPlanRejectedException("invalid_request",
                        "members[" + index + "].tool_allowlist 最多 " + MAX_TOOL_ALLOWLIST + " 条");
            }
            String permissionMode = normalizePermissionMode(rawMember.getPermissionMode());
            if (INVALID_PERMISSION_MODE.equals(permissionMode)) {
                throw new TeamPlanRejectedException("invalid_request",
                        "members[" + index + "].permission_mode 非法（仅 read_only/"
                                + "workspace_write/auto/danger_full_access）");
            }
            String isolation = normalizeIsolation(rawMember.getIsolation());
            if (isolation == null) {
                throw new TeamPlanRejectedException("invalid_request",
                        "members[" + index + "].isolation 非法（仅 shared/worktree）");
            }
            // WB-15 C1（2026-11-23 用户拍板）：团队通道只支持 shared（成员共享父工作区）；
            // worktree 确认即拒绝（不静默降级），执行侧 TeamRunService 保留双保险拒绝。
            if (ISOLATION_WORKTREE.equals(isolation)) {
                throw new TeamPlanRejectedException("team_isolation_unsupported",
                        "C1 团队通道仅支持 shared（成员共享父工作区）；members[" + index
                                + "].isolation=worktree 暂不支持（worktree 另卡）");
            }
            DelegateWriteScope writeScope;
            try {
                writeScope = normalizeWriteScope(rawMember.getWriteScope());
            } catch (IllegalArgumentException ex) {
                throw new TeamPlanRejectedException("invalid_request",
                        "members[" + index + "].write_scope " + ex.getMessage());
            }
            List<String> dependsOn = normalizeDependsOn(rawMember.getDependsOn(), index);
            TeamPlanMember member = new TeamPlanMember();
            member.setKey(key);
            member.setRole(role);
            member.setAgentId(agentId);
            member.setDescription(description);
            member.setBudget(budget);
            member.setToolAllowlist(toolAllowlist);
            member.setPermissionMode(permissionMode);
            member.setIsolation(isolation);
            member.setWriteScope(writeScope);
            member.setCritical(Boolean.TRUE.equals(rawMember.getCritical()));
            member.setDependsOn(dependsOn);
            members.add(member);
        }

        // 依赖引用存在、无自环、无环
        for (int index = 0; index < members.size(); index++) {
            TeamPlanMember member = members.get(index);
            for (String dependency : member.getDependsOn()) {
                if (dependency.equals(member.getKey())) {
                    throw new TeamPlanRejectedException("dependency_self",
                            "members[" + index + "] 不能依赖自身");
                }
                if (!indexByKey.containsKey(dependency)) {
                    throw new TeamPlanRejectedException("dependency_unknown",
                            "members[" + index + "].depends_on 引用了不存在的 key：" + dependency);
                }
            }
        }
        assertAcyclic(members, indexByKey);
        assertSameAgentSerialized(members, indexByKey);

        TeamPlanV1 normalized = new TeamPlanV1();
        normalized.setVersion(TEAM_PLAN_VERSION);
        normalized.setBrief(brief);
        normalized.setMembers(members);
        return normalized;
    }

    /** Kahn 拓扑排序；有环抛 {@code dependency_cycle}。 */
    private void assertAcyclic(List<TeamPlanMember> members, Map<String, Integer> indexByKey) {
        int total = members.size();
        int[] indegree = new int[total];
        List<List<Integer>> children = new ArrayList<>(total);
        for (int i = 0; i < total; i++) {
            children.add(new ArrayList<>());
        }
        for (int position = 0; position < total; position++) {
            for (String dependency : members.get(position).getDependsOn()) {
                indegree[position]++;
                children.get(indexByKey.get(dependency)).add(position);
            }
        }
        List<Integer> ready = new ArrayList<>();
        for (int i = 0; i < total; i++) {
            if (indegree[i] == 0) {
                ready.add(i);
            }
        }
        int visited = 0;
        while (!ready.isEmpty()) {
            int node = ready.remove(ready.size() - 1);
            visited++;
            for (int child : children.get(node)) {
                if (--indegree[child] == 0) {
                    ready.add(child);
                }
            }
        }
        if (visited != total) {
            throw new TeamPlanRejectedException("dependency_cycle", "团队成员依赖存在环");
        }
    }

    /** 同 Agent 多成员必须存在传递依赖（串行）；并行安排拒绝。 */
    private void assertSameAgentSerialized(List<TeamPlanMember> members,
                                           Map<String, Integer> indexByKey) {
        int total = members.size();
        List<List<Integer>> adjacency = new ArrayList<>(total);
        for (int i = 0; i < total; i++) {
            adjacency.add(new ArrayList<>());
        }
        for (int position = 0; position < total; position++) {
            for (String dependency : members.get(position).getDependsOn()) {
                adjacency.get(indexByKey.get(dependency)).add(position);
            }
        }
        for (int left = 0; left < total; left++) {
            for (int right = left + 1; right < total; right++) {
                if (!members.get(left).getAgentId().equals(members.get(right).getAgentId())) {
                    continue;
                }
                if (!reaches(adjacency, left, right) && !reaches(adjacency, right, left)) {
                    throw new TeamPlanRejectedException("agent_duplicate_parallel",
                            "同一 Agent 的多名成员必须通过 depends_on 串行（"
                                    + members.get(left).getKey() + " 与 "
                                    + members.get(right).getKey() + " 并行）");
                }
            }
        }
    }

    private boolean reaches(List<List<Integer>> adjacency, int start, int target) {
        boolean[] seen = new boolean[adjacency.size()];
        List<Integer> stack = new ArrayList<>();
        stack.add(start);
        while (!stack.isEmpty()) {
            int node = stack.remove(stack.size() - 1);
            if (node == target) {
                return true;
            }
            if (seen[node]) {
                continue;
            }
            seen[node] = true;
            stack.addAll(adjacency.get(node));
        }
        return false;
    }

    // ---------------------------------------------------------------------
    // 计划内容指纹（幂等/防换人）
    // ---------------------------------------------------------------------

    /** 计划规范字段的 SHA-256（与 JSON 字段顺序无关，依赖/工具清单排序后参与）。 */
    String fingerprint(TeamPlanV1 plan) {
        StringBuilder canonical = new StringBuilder();
        canonical.append(plan.getVersion()).append('\n');
        canonical.append(plan.getBrief() == null ? "" : plan.getBrief()).append('\n');
        for (TeamPlanMember member : plan.getMembers()) {
            List<String> deps = new ArrayList<>(member.getDependsOn() == null
                    ? List.of() : member.getDependsOn());
            java.util.Collections.sort(deps);
            List<String> tools = new ArrayList<>(member.getToolAllowlist() == null
                    ? List.of() : member.getToolAllowlist());
            java.util.Collections.sort(tools);
            canonical.append(member.getKey()).append('|')
                    .append(member.getRole()).append('|')
                    .append(member.getAgentId()).append('|')
                    .append(member.getDescription()).append('|')
                    .append(String.join(",", deps)).append('|')
                    .append(member.getBudget()).append('|')
                    .append(String.join(",", tools)).append('|')
                    .append(member.getPermissionMode() == null ? "" : member.getPermissionMode())
                    .append('|')
                    .append(member.getIsolation()).append('|');
            DelegateWriteScope scope = member.getWriteScope();
            if (scope == null) {
                canonical.append("none");
            } else {
                List<String> paths = new ArrayList<>(scope.getPaths() == null
                        ? List.of() : scope.getPaths());
                java.util.Collections.sort(paths);
                canonical.append(scope.getMode()).append(':').append(String.join(",", paths));
            }
            canonical.append('|')
                    .append(Boolean.TRUE.equals(member.getCritical()) ? "1" : "0")
                    .append('\n');
        }
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] hash = digest.digest(canonical.toString().getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(hash);
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 不可用", ex);
        }
    }

    // ---------------------------------------------------------------------
    // 快照读取（幂等依据）
    // ---------------------------------------------------------------------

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
            log.warn("团队方案快照解析失败：parent_id={}（按已有方案处理，不覆盖）", parentTaskId);
            return null;
        }
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    private void requireEnabled() {
        if (!teamEnabled) {
            throw new TeamPlanRejectedException("team_disabled",
                    "团队功能未开启（verbot.team.enabled=false）");
        }
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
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

    private static void requireTopLevel(Task task) {
        if (task.getParentTaskId() != null) {
            throw new TeamPlanRejectedException("parent_not_top_level",
                    "仅顶层任务支持团队方案（子任务不得再组建团队）");
        }
    }

    private static String normalizeInstruction(String value) {
        if (!StringUtils.hasText(value)) {
            return "";
        }
        String text = value.strip();
        if (text.length() > MAX_INSTRUCTION_CHARS) {
            throw new TeamPlanRejectedException("invalid_request",
                    "instruction 不能超过 " + MAX_INSTRUCTION_CHARS + " 字");
        }
        return text;
    }

    /** 父剩余预算 = 父 token_budget − 父 llm_usage − 已分配子预算（null = 不限额）。 */
    Long remainingBudget(Task parent) {
        if (parent.getTokenBudget() == null) {
            return null;
        }
        long consumed = consumedTokens(parent.getId());
        long allocated = allocatedChildTokens(parent.getId());
        return Math.max(0L, (long) parent.getTokenBudget() - consumed - allocated);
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

    private long countChildren(long parentTaskId) {
        Long count = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM tasks WHERE parent_task_id = ? AND is_deleted = 0",
                Long.class, parentTaskId);
        return count == null ? 0L : count;
    }

    private boolean hasActiveChildOfAgent(long parentTaskId, long agentId) {
        Long count = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM tasks WHERE parent_task_id = ? AND agent_id = ?"
                        + " AND is_deleted = 0 AND status IN " + ACTIVE_STATUS_SQL,
                Long.class, parentTaskId, agentId);
        return count != null && count > 0;
    }

    private Map<Long, Agent> loadOwnedAgents(long userId, Set<Long> agentIds) {
        if (agentIds.isEmpty()) {
            return Map.of();
        }
        List<Agent> agents = agentMapper.selectList(Wrappers.<Agent>lambdaQuery()
                .in(Agent::getId, agentIds)
                .eq(Agent::getUserId, userId)
                .eq(Agent::getIsDeleted, false));
        Map<Long, Agent> byId = new LinkedHashMap<>();
        if (agents != null) {
            for (Agent agent : agents) {
                byId.put(agent.getId(), agent);
            }
        }
        return byId;
    }

    /** 有效工具 = 父 mandate ∩ 子 Agent 技能 ∩ 计划 allowlist；只收紧、空集拒绝。 */
    private List<String> effectiveTools(List<String> parentTools, List<String> requested,
                                        long agentId) {
        List<String> childSkills = taskMandateService.loadBoundToolCodes(agentId);
        Set<String> intersect = new TreeSet<>(parentTools);
        intersect.retainAll(new LinkedHashSet<>(childSkills));
        if (requested != null && !requested.isEmpty()) {
            for (String tool : requested) {
                if (!intersect.contains(tool)) {
                    throw new TeamPlanRejectedException("permission_widening",
                            "tool_allowlist 含父授权或子 Agent 技能之外的工具：" + tool);
                }
            }
            intersect.retainAll(new LinkedHashSet<>(requested));
        }
        if (intersect.isEmpty()) {
            throw new TeamPlanRejectedException("no_effective_tools",
                    "父授权、子 Agent 技能与计划 allowlist 的交集为空（agent_id=" + agentId + "）");
        }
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

    private static List<String> normalizeDependsOn(List<String> raw, int index) {
        if (raw == null || raw.isEmpty()) {
            return List.of();
        }
        List<String> normalized = new ArrayList<>();
        for (String item : raw) {
            if (!StringUtils.hasText(item)) {
                throw new TeamPlanRejectedException("invalid_request",
                        "members[" + index + "].depends_on 含空 key");
            }
            String key = item.strip();
            if (normalized.contains(key)) {
                throw new TeamPlanRejectedException("invalid_request",
                        "members[" + index + "].depends_on 引用重复：" + key);
            }
            normalized.add(key);
        }
        return normalized;
    }

    private static List<String> normalizeTools(List<String> tools) {
        if (tools == null || tools.isEmpty()) {
            return List.of();
        }
        TreeSet<String> normalized = new TreeSet<>();
        for (String tool : tools) {
            if (!StringUtils.hasText(tool)) {
                continue;
            }
            String trimmed = tool.trim();
            if (trimmed.length() > MAX_TOOL_CHARS) {
                throw new TeamPlanRejectedException("invalid_request",
                        "tool_allowlist 单条不能超过 " + MAX_TOOL_CHARS + " 字符");
            }
            normalized.add(trimmed);
        }
        return List.copyOf(normalized);
    }

    /** 权限模式哨兵：非法枚举返回 {@link #INVALID_PERMISSION_MODE}（null = 未指定）。 */
    private static final String INVALID_PERMISSION_MODE = "__invalid__";

    private static String normalizePermissionMode(String raw) {
        if (!StringUtils.hasText(raw)) {
            return null;
        }
        String mode = raw.strip().toLowerCase(Locale.ROOT);
        if (!PERMISSION_MODES.contains(mode)) {
            return INVALID_PERMISSION_MODE;
        }
        return MODE_AUTO.equals(mode) ? MODE_WORKSPACE_WRITE : mode;
    }

    /** 隔离模式：空 → shared；非法返回 null（调用方拒绝）。 */
    private static String normalizeIsolation(String raw) {
        if (!StringUtils.hasText(raw)) {
            return ISOLATION_SHARED;
        }
        String mode = raw.strip().toLowerCase(Locale.ROOT);
        return ISOLATION_MODES.contains(mode) ? mode : null;
    }

    private static DelegateWriteScope normalizeWriteScope(DelegateWriteScope raw) {
        if (raw == null) {
            return null;
        }
        String mode = StringUtils.hasText(raw.getMode())
                ? raw.getMode().strip().toLowerCase(Locale.ROOT)
                : WRITE_SCOPE_FILES;
        if (!WRITE_SCOPE_MODES.contains(mode)) {
            throw new IllegalArgumentException("mode 仅支持 files/workspace");
        }
        List<String> paths = new ArrayList<>();
        if (raw.getPaths() != null) {
            for (String path : raw.getPaths()) {
                if (!StringUtils.hasText(path)) {
                    continue;
                }
                String trimmed = path.strip();
                if (trimmed.length() > MAX_WRITE_SCOPE_PATH_CHARS) {
                    throw new IllegalArgumentException(
                            "单条路径不能超过 " + MAX_WRITE_SCOPE_PATH_CHARS + " 字符");
                }
                paths.add(trimmed);
            }
        }
        if (WRITE_SCOPE_WORKSPACE.equals(mode)) {
            if (!paths.isEmpty()) {
                throw new IllegalArgumentException("mode=workspace 不允许再声明 paths");
            }
            return new DelegateWriteScope(mode, List.of());
        }
        if (paths.isEmpty()) {
            throw new IllegalArgumentException("mode=files 必须提供非空 paths");
        }
        if (paths.size() > MAX_WRITE_SCOPE_PATHS) {
            throw new IllegalArgumentException("paths 最多 " + MAX_WRITE_SCOPE_PATHS + " 条");
        }
        return new DelegateWriteScope(mode, paths);
    }

    /** 子任务输入 = description + 角色 + 团队 brief（D4：只传任务/共享 brief，不传父历史/CoT）。 */
    private static String composeChildInput(String description, String brief, String role) {
        StringBuilder builder = new StringBuilder(description);
        if (StringUtils.hasText(role)) {
            builder.append("\n\n【角色】").append(role.strip());
        }
        if (StringUtils.hasText(brief)) {
            builder.append("\n\n【团队 brief（共享目标/接口/产物引用，不含同伴对话）】\n")
                    .append(brief.strip());
        }
        return builder.toString();
    }

    /** 子任务标题：与 Stage B 同口径（200 字符截断，不报错）。 */
    private static String deriveTitle(String inputText) {
        String trimmed = inputText.strip();
        return trimmed.length() > 200 ? trimmed.substring(0, 200) : trimmed;
    }
}