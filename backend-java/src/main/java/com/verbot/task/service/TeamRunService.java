package com.verbot.task.service;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.AgentConfigPayload;
import com.verbot.agent.client.dto.TaskExecutePayload;
import com.verbot.agent.client.dto.TaskMandatePayload;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.agent.support.AgentModelResolver;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.AesUtils;
import com.verbot.model.entity.Model;
import com.verbot.model.mapper.ModelMapper;
import com.verbot.task.dto.TeamPlanMember;
import com.verbot.task.dto.TeamPlanSnapshot;
import com.verbot.task.dto.TeamPlanV1;
import com.verbot.task.dto.TeamRunMemberPayload;
import com.verbot.task.dto.TeamRunPayload;
import com.verbot.task.dto.request.InternalRunExecuteRequest;
import com.verbot.task.dto.response.InternalRunExecuteData;
import com.verbot.task.dto.response.TeamPlanConfirmData;
import com.verbot.task.dto.response.TeamRunData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;

import tools.jackson.databind.ObjectMapper;

/**
 * 团队执行与汇总（WB-15 Stage C1，执行模型：只调度/触发 WB-14 已创建的成员 run）。
 *
 * <p>职责边界：</p>
 * <ul>
 *   <li>{@link #start(long, long)}：owner-only 启动团队 runner（Python 内部 {@code /team-run}）。
 *       前置 = 已确认 {@code team_plan_v1} 快照 + 成员子任务/run 与计划一致 + 开关；
 *       幂等：running 返回当前成员投影、已终态返回 {@code ended}；成员实体（子任务/成员
 *       run/mandate）不新建；R-10J 额外为父任务建立/复用一条<b>不占并发槽</b>的父 run，
 *       作为 Python 父任务心跳（{@code task_runs.heartbeat_at}）的承载。</li>
 *   <li>{@link #executeRun(long, String, InternalRunExecuteRequest)}：Python 团队 runner
 *       触发/轮询**既有 run** 的内部通道。首次调用用既有 run 调 Python
 *       {@code /api/v1/tasks/execute}；重复调用只返回 {@code run_state/task_status}
 *       （幂等，绝不另建 run/task/mandate）。可选请求体携带成员权限模式/审批归属。</li>
 * </ul>
 *
 * <p>零 schema/WS/事件：run 真源仍是 {@code task_runs}，状态投影仍是 {@code tasks.status}，
 * 团队结论只写既有 {@code tasks.result_summary} / {@code work_reports}（由 Python 既有
 * callback 路径完成）。R-10J 复用既有 {@code task_runs} 行承载父任务心跳，不新增表/字段。</p>
 */
@Service
public class TeamRunService {

    private static final Logger log = LoggerFactory.getLogger(TeamRunService.class);

    /** 已有确认方案的快照标记（与 {@link TeamPlanTxService} 同值）。 */
    static final String SNAPSHOT_STATUS = "team_plan";

    private static final Set<String> TERMINAL_STATUSES = Set.of("done", "error", "cancelled");

    /** 允许开始团队执行/派发成员 run 的父/成员状态（非终态、未在跑）。 */
    private static final Set<String> STARTABLE_STATUSES =
            Set.of("created", "planning", "waiting_input");

    private static final String STATUS_EXECUTING = "executing";

    private static final String STATUS_ERROR = "error";

    private static final String RUN_STATE_PENDING = "pending";

    private static final String RUN_STATE_RUNNING = "running";

    private static final String RUN_STATE_ENDED = "ended";

    private final TaskMapper taskMapper;

    private final JdbcTemplate jdbcTemplate;

    private final ObjectMapper objectMapper;

    private final TaskRunService taskRunService;

    private final TaskMandateService taskMandateService;

    private final AgentMapper agentMapper;

    private final ApiKeyMapper apiKeyMapper;

    private final AesUtils aesUtils;

    private final AgentConfigAssembler agentConfigAssembler;

    /** 模型 Mapper（2026-12-10 多模型切换；字段注入以保持既有单测构造器签名不变）。 */
    @Autowired(required = false)
    private ModelMapper modelMapper;

    private final PythonInternalClient pythonInternalClient;

    private final TeamRunPythonClient teamRunPythonClient;

    private final boolean teamEnabled;

    public TeamRunService(TaskMapper taskMapper,
                          JdbcTemplate jdbcTemplate,
                          ObjectMapper objectMapper,
                          TaskRunService taskRunService,
                          TaskMandateService taskMandateService,
                          AgentMapper agentMapper,
                          ApiKeyMapper apiKeyMapper,
                          AesUtils aesUtils,
                          AgentConfigAssembler agentConfigAssembler,
                          PythonInternalClient pythonInternalClient,
                          TeamRunPythonClient teamRunPythonClient,
                          @Value("${verbot.team.enabled:false}") boolean teamEnabled) {
        this.taskMapper = taskMapper;
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
        this.taskRunService = taskRunService;
        this.taskMandateService = taskMandateService;
        this.agentMapper = agentMapper;
        this.apiKeyMapper = apiKeyMapper;
        this.aesUtils = aesUtils;
        this.agentConfigAssembler = agentConfigAssembler;
        this.pythonInternalClient = pythonInternalClient;
        this.teamRunPythonClient = teamRunPythonClient;
        this.teamEnabled = teamEnabled;
    }

    // ---------------------------------------------------------------------
    // 启动团队执行（owner-only）
    // ---------------------------------------------------------------------

    /**
     * 启动团队 runner（幂等）。
     *
     * @throws TeamRunRejectedException flag 关闭/无方案/成员不一致/父状态不允许
     * @throws TeamPlanUpstreamException Python 未启动（400/422/502）
     */
    public TeamRunData start(long userId, long taskId) {
        if (!teamEnabled) {
            throw new TeamRunRejectedException("team_disabled",
                    "团队功能未开启（verbot.team.enabled=false）");
        }
        Task parent = findOwnedTask(userId, taskId);
        if (parent.getParentTaskId() != null) {
            throw new TeamRunRejectedException("parent_not_top_level", "仅顶层任务支持团队执行");
        }
        TeamPlanSnapshot snapshot = readLatestSnapshot(taskId);
        if (snapshot == null || snapshot.getMembers() == null || snapshot.getMembers().isEmpty()) {
            throw new TeamRunRejectedException("team_plan_missing",
                    "父任务没有已确认的团队方案（请先确认 team_plan_v1）");
        }
        if (snapshot.getTeamPlan() == null) {
            throw new TeamRunRejectedException("team_plan_missing",
                    "团队方案快照缺少计划内容");
        }

        Map<String, TeamPlanMember> planByKey = new LinkedHashMap<>();
        for (TeamPlanMember member : snapshot.getTeamPlan().getMembers()) {
            if (member.getKey() != null) {
                planByKey.put(member.getKey(), member);
            }
        }
        Map<String, TeamPlanConfirmData.MemberResult> snapshotByKey = new LinkedHashMap<>();
        for (TeamPlanConfirmData.MemberResult member : snapshot.getMembers()) {
            snapshotByKey.put(member.getKey(), member);
        }

        List<TeamRunMemberPayload> payloadMembers = new ArrayList<>();
        for (TeamPlanConfirmData.MemberResult member : snapshot.getMembers()) {
            Task child = taskMapper.selectById(member.getTaskId());
            if (child == null || Integer.valueOf(1).equals(child.getIsDeleted())
                    || !Objects.equals(child.getParentTaskId(), parent.getId())) {
                throw new TeamRunRejectedException("team_members_mismatch",
                        "成员子任务不存在或不属于该父任务（task_id=" + member.getTaskId() + "）");
            }
            if (!Objects.equals(child.getAgentId(), member.getAgentId())) {
                throw new TeamRunRejectedException("team_members_mismatch",
                        "成员子任务的 Agent 与计划快照不一致（task_id=" + member.getTaskId() + "）");
            }
            TaskRun run = taskRunService.findByRunIdAndTaskId(member.getAgentRunId(),
                    member.getTaskId());
            if (run == null) {
                throw new TeamRunRejectedException("team_members_mismatch",
                        "成员子任务的 run 与计划快照不一致（task_id=" + member.getTaskId() + "）");
            }
            TeamPlanMember planned = planByKey.get(member.getKey());
            String isolation = planned == null ? "shared"
                    : (planned.getIsolation() == null ? "shared" : planned.getIsolation());
            if ("worktree".equalsIgnoreCase(isolation)) {
                throw new TeamRunRejectedException("team_isolation_unsupported",
                        "团队执行暂不支持 worktree 隔离成员（成员 " + member.getKey() + "）");
            }
            List<Long> dependsOn = new ArrayList<>();
            for (String dependencyKey : member.getDependsOn() == null
                    ? List.<String>of() : member.getDependsOn()) {
                TeamPlanConfirmData.MemberResult dependency = snapshotByKey.get(dependencyKey);
                if (dependency != null) {
                    dependsOn.add(dependency.getTaskId());
                }
            }
            TeamRunMemberPayload item = new TeamRunMemberPayload();
            item.setKey(member.getKey());
            item.setRole(member.getRole());
            item.setTaskId(member.getTaskId());
            item.setRunId(member.getAgentRunId());
            item.setAgentId(member.getAgentId());
            item.setDependsOn(dependsOn);
            item.setBudget(member.getBudget());
            item.setCritical(Boolean.TRUE.equals(member.getCritical()));
            item.setIsolation(isolation);
            if (planned != null) {
                item.setDescription(planned.getDescription());
                item.setPermissionMode(planned.getPermissionMode());
            }
            payloadMembers.add(item);
        }

        List<TeamRunData.Member> members = loadMemberView(payloadMembers);
        String parentStatus = parent.getStatus();
        if (TERMINAL_STATUSES.contains(parentStatus)) {
            return new TeamRunData(taskId, "ended", true, members);
        }
        if (STATUS_EXECUTING.equals(parentStatus)) {
            boolean anyRunActive = members.stream().anyMatch(item ->
                    "executing".equals(item.getStatus()) || "retrying".equals(item.getStatus()));
            if (anyRunActive) {
                return new TeamRunData(taskId, "running", true, members);
            }
            boolean allTerminal = members.stream()
                    .allMatch(item -> TERMINAL_STATUSES.contains(item.getStatus()));
            if (allTerminal) {
                return new TeamRunData(taskId, "ended", true, members);
            }
        }
        boolean claiming = STARTABLE_STATUSES.contains(parentStatus);
        if (!claiming && !STATUS_EXECUTING.equals(parentStatus)) {
            throw new TeamRunRejectedException("parent_state_invalid",
                    "父任务当前状态（" + parentStatus + "）不支持启动团队执行");
        }

        if (claiming) {
            // 条件推进父任务 executing（R-10J：随后建立父 run 承载心跳，父 run 不占并发槽）
            int updated = jdbcTemplate.update(
                    "UPDATE tasks SET status = ?, started_at = COALESCE(started_at, ?),"
                            + " updated_at = ? WHERE id = ? AND user_id = ? AND is_deleted = 0"
                            + " AND status IN ('created','planning','waiting_input')",
                    STATUS_EXECUTING, LocalDateTime.now(), LocalDateTime.now(), taskId, userId);
            if (updated < 1) {
                Task latest = taskMapper.selectById(taskId);
                String latestStatus = latest == null ? null : latest.getStatus();
                if (STATUS_EXECUTING.equals(latestStatus)) {
                    return new TeamRunData(taskId, "running", true, loadMemberView(payloadMembers));
                }
                if (latestStatus != null && TERMINAL_STATUSES.contains(latestStatus)) {
                    return new TeamRunData(taskId, "ended", true, loadMemberView(payloadMembers));
                }
                throw new TeamRunRejectedException("parent_state_invalid",
                        "父任务状态已变化，团队执行未启动，请刷新后重试");
            }
        }
        // parent 已是 executing 且无运行中成员：上一轮 runner 可能已崩溃/未触发成员。
        // 重新下发是安全的——Python 侧对同一父任务幂等（already_running=true 不重复启动）。

        // R-10J：团队父任务必须有 run 心跳承载（父任务不走普通派发；已有 active run 则复用）。
        // 不占并发槽：这里不申请 TaskDispatchLimiter，回填 SQL 也排除有子任务的父任务。
        TaskRun parentRun = null;
        try {
            parentRun = taskRunService.ensureTeamParentRun(parent);

            TeamRunPayload payload = new TeamRunPayload();
            payload.setParentTaskId(parent.getId());
            payload.setParentAgentId(parent.getAgentId());
            payload.setUserId(parent.getUserId());
            payload.setSessionId(parent.getSessionId());
            payload.setWorkspacePath(parent.getWorkspacePath());
            payload.setRunId(parentRun.getRunId());
            payload.setPlan(snapshot.getTeamPlan());
            payload.setMembers(payloadMembers);
            teamRunPythonClient.startTeamRun(parent.getId(), payload);
        } catch (RuntimeException ex) {
            // 父 run 收口 error：不留下永久 pending 的父 run（不能靠心跳自愈）
            if (parentRun != null) {
                taskRunService.markEnded(parentRun.getRunId(), STATUS_ERROR, STATUS_ERROR,
                        "团队执行下发失败");
            }
            // 启动失败：把父任务退回原状态（不留下 executing 假象；不伪造 done）
            jdbcTemplate.update(
                    "UPDATE tasks SET status = ?, updated_at = ?"
                            + " WHERE id = ? AND status = ?",
                    parentStatus, LocalDateTime.now(), taskId, STATUS_EXECUTING);
            log.warn("团队执行下发失败：parent_id={} parent_run_id={} status={}", taskId,
                    parentRun == null ? null : parentRun.getRunId(),
                    ex.getClass().getSimpleName());
            throw ex;
        }
        log.info("团队执行已启动：parent_id={} parent_run_id={} members={}", taskId,
                parentRun.getRunId(), payloadMembers.size());
        return new TeamRunData(taskId, "running", false, loadMemberView(payloadMembers));
    }

    // ---------------------------------------------------------------------
    // 既有 run 执行/查询（内部通道，幂等）
    // ---------------------------------------------------------------------

    /**
     * 用既有 run 触发（首次）或查询（重复）成员执行；不新建 run/task/mandate。
     *
     * <p>兼容旧调用：无请求体（不携带成员权限/审批归属）。</p>
     *
     * @throws TeamRunRejectedException run 不属于该任务/状态非法
     */
    public InternalRunExecuteData executeRun(long taskId, String runId) {
        return executeRun(taskId, runId, null);
    }

    /**
     * 用既有 run 触发（首次）或查询（重复）成员执行；不新建 run/task/mandate。
     *
     * <p>WB-15 C1：可选 {@code request} 携带成员 {@code permission_mode} 与
     * {@code approval_task_id}（父任务），原样写入 Python execute 请求体；
     * {@code null} 时行为与旧调用完全一致。</p>
     *
     * @throws TeamRunRejectedException run 不属于该任务/状态非法
     */
    public InternalRunExecuteData executeRun(long taskId, String runId,
                                             InternalRunExecuteRequest request) {
        if (!teamEnabled) {
            throw new TeamRunRejectedException("team_disabled",
                    "团队功能未开启（verbot.team.enabled=false）");
        }
        TaskRun run = taskRunService.findByRunIdAndTaskId(runId, taskId);
        if (run == null) {
            throw new TeamRunRejectedException("run_not_found",
                    "run 与任务不匹配（task_id=" + taskId + "）", 404);
        }
        Task task = taskMapper.selectById(taskId);
        if (task == null || Integer.valueOf(1).equals(task.getIsDeleted())) {
            throw new TeamRunRejectedException("run_not_found", "任务不存在或已删除", 404);
        }
        String taskStatus = task.getStatus();
        if (RUN_STATE_ENDED.equals(run.getState()) || TERMINAL_STATUSES.contains(taskStatus)) {
            return new InternalRunExecuteData(taskId, runId, true, false, RUN_STATE_ENDED,
                    taskStatus, "run_ended", task.getResultSummary(), task.getErrorMessage());
        }
        if (RUN_STATE_RUNNING.equals(run.getState()) || STATUS_EXECUTING.equals(taskStatus)) {
            return new InternalRunExecuteData(taskId, runId, true, false, RUN_STATE_RUNNING,
                    taskStatus, null, task.getResultSummary(), task.getErrorMessage());
        }
        if (!RUN_STATE_PENDING.equals(run.getState())) {
            throw new TeamRunRejectedException("run_state_invalid",
                    "run 状态不允许执行（state=" + run.getState() + "）");
        }
        if (!STARTABLE_STATUSES.contains(taskStatus)) {
            throw new TeamRunRejectedException("task_state_invalid",
                    "任务状态不允许执行（status=" + taskStatus + "）");
        }

        long userId = task.getUserId();
        // R-10J：parent_task_id additive 下发（不伪造）。成员子任务才携带；父必须存在且为顶层。
        Long parentTaskId = resolveParentTaskId(task);
        // P5/V3：授权必须仍有效（缺失/撤销 → 403，且不派发）
        TaskMandateService.Mandate mandate = taskMandateService.assertActive(taskId);
        Agent agent = findOwnedAgent(userId, task.getAgentId());
        Model model = AgentModelResolver.resolveForDispatch(modelMapper, userId, agent);
        ApiKey apiKey = loadOwnedApiKey(userId, model != null ? model.getApiKeyId() : agent.getApiKeyId());
        if (apiKey == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "Agent 绑定的 API Key 不存在或不属于当前用户");
        }
        String plainKey = aesUtils.decrypt(apiKey.getEncryptedKey());
        AgentConfigPayload config = agentConfigAssembler.assemble(agent, apiKey, model);
        config.setApiKey(plainKey);

        TaskExecutePayload payload = new TaskExecutePayload();
        payload.setTaskId(task.getId());
        payload.setParentTaskId(parentTaskId);
        payload.setAgentId(task.getAgentId());
        payload.setUserId(userId);
        // 成员执行使用 worker 风格会话（{session}:{task_id}，≤64）：主图 thread_id 与
        // 短期记忆按成员隔离（C-D4），避免多成员共用父 session 互相覆盖 checkpoint；
        // tasks.session_id 落库值仍是父会话（侧栏归属不变）。
        payload.setSessionId(memberSessionId(task.getSessionId(), task.getId()));
        payload.setAgentConfig(config);
        payload.setInputText(task.getInputText());
        payload.setCommandMode(task.getCommandMode());
        payload.setWorkspacePath(task.getWorkspacePath());
        payload.setTokenBudget(task.getTokenBudget());
        payload.setRunId(runId); // 既有 run：绝不另建
        payload.setMandate(new TaskMandatePayload(
                mandate.id(), mandate.scope(), mandate.policyVersion()));
        // WB-15 C1：成员权限模式/审批归属（团队通道下发；缺省 null → 沿用父/本任务）。
        if (request != null) {
            if (request.getPermissionMode() != null
                    && !request.getPermissionMode().isBlank()) {
                payload.setPermissionMode(request.getPermissionMode().strip());
            }
            if (request.getApprovalTaskId() != null && request.getApprovalTaskId() > 0) {
                payload.setApprovalTaskId(request.getApprovalTaskId());
            }
        }

        int claimed = jdbcTemplate.update(
                "UPDATE tasks SET status = ?, started_at = COALESCE(started_at, ?),"
                        + " updated_at = ? WHERE id = ? AND is_deleted = 0"
                        + " AND status IN ('created','planning','waiting_input')",
                STATUS_EXECUTING, LocalDateTime.now(), LocalDateTime.now(), taskId);
        if (claimed < 1) {
            Task latest = taskMapper.selectById(taskId);
            String latestStatus = latest == null ? null : latest.getStatus();
            if (STATUS_EXECUTING.equals(latestStatus)) {
                return new InternalRunExecuteData(taskId, runId, true, false,
                        RUN_STATE_RUNNING, latestStatus, null, null, null);
            }
            if (latestStatus != null && TERMINAL_STATUSES.contains(latestStatus)) {
                return new InternalRunExecuteData(taskId, runId, true, false,
                        RUN_STATE_ENDED, latestStatus, "run_ended",
                        latest.getResultSummary(), latest.getErrorMessage());
            }
            throw new TeamRunRejectedException("task_state_invalid",
                    "任务状态已变化，成员执行未派发");
        }

        try {
            pythonInternalClient.executeTask(payload);
        } catch (RuntimeException ex) {
            String message = truncate(ex.getMessage());
            // 派发失败：收口既有 run + 成员任务 error（不留下永久 pending 的 run）
            taskRunService.markEnded(runId, STATUS_ERROR, STATUS_ERROR, message);
            jdbcTemplate.update(
                    "UPDATE tasks SET status = ?, error_message = ?, completed_at = ?,"
                            + " updated_at = ? WHERE id = ? AND status = ?",
                    STATUS_ERROR, message, LocalDateTime.now(), LocalDateTime.now(),
                    taskId, STATUS_EXECUTING);
            log.warn("团队成员 run 派发失败：task_id={} run_id={}", taskId, runId);
            return new InternalRunExecuteData(taskId, runId, true, false, RUN_STATE_ENDED,
                    STATUS_ERROR, "dispatch_failed", null, message);
        }
        log.info("团队成员 run 已派发（既有 run）：task_id={} run_id={}", taskId, runId);
        return new InternalRunExecuteData(taskId, runId, true, true, RUN_STATE_RUNNING,
                STATUS_EXECUTING, null, null, null);
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    /**
     * R-10J：解析成员下发用 {@code parent_task_id}（契约 additive，最小校验、不伪造）。
     *
     * <p>成员子任务必须能证明父子关系链完整：父任务存在于 {@code tasks}、未软删、
     * 属于同一用户且自身为顶层任务（深度 ≤2）。校验失败拒绝派发（{@code parent_task_invalid}），
     * 而不是省略父 ID —— 否则 Python 会把成员当顶层任务执行。</p>
     *
     * @return 合法父任务 ID；任务无父（理论上的顶层执行）返回 {@code null}，不伪造
     */
    private Long resolveParentTaskId(Task task) {
        Long parentTaskId = task.getParentTaskId();
        if (parentTaskId == null) {
            return null;
        }
        if (parentTaskId.equals(task.getId())) {
            throw new TeamRunRejectedException("parent_task_invalid",
                    "parent_task_id 不能指向任务自身（task_id=" + task.getId() + "）");
        }
        Task parent = taskMapper.selectById(parentTaskId);
        if (parent == null || Integer.valueOf(1).equals(parent.getIsDeleted())) {
            throw new TeamRunRejectedException("parent_task_invalid",
                    "父任务不存在或已删除（parent_task_id=" + parentTaskId + "）");
        }
        if (!Objects.equals(parent.getUserId(), task.getUserId())) {
            throw new TeamRunRejectedException("parent_task_invalid",
                    "父任务不属于该任务用户（parent_task_id=" + parentTaskId + "）");
        }
        if (parent.getParentTaskId() != null) {
            throw new TeamRunRejectedException("parent_task_invalid",
                    "嵌套深度超过 2（parent_task_id=" + parentTaskId + "）");
        }
        return parentTaskId;
    }

    List<TeamRunData.Member> loadMemberView(List<TeamRunMemberPayload> members) {
        List<TeamRunData.Member> view = new ArrayList<>(members.size());
        for (TeamRunMemberPayload member : members) {
            Task child = taskMapper.selectById(member.getTaskId());
            String status = child == null ? "error" : child.getStatus();
            view.add(new TeamRunData.Member(member.getKey(), member.getRole(),
                    member.getTaskId(), member.getRunId(), member.getAgentId(), status,
                    member.getDependsOn(), member.getBudget(), member.getCritical()));
        }
        return view;
    }

    TeamPlanSnapshot readLatestSnapshot(long parentTaskId) {
        List<String> rows = jdbcTemplate.queryForList(
                "SELECT conclusions FROM work_reports WHERE task_id = ? AND status = ?"
                        + " ORDER BY id DESC LIMIT 1",
                String.class, parentTaskId, SNAPSHOT_STATUS);
        if (rows.isEmpty() || rows.get(0) == null || rows.get(0).isBlank()) {
            return null;
        }
        try {
            return objectMapper.readValue(rows.get(0), TeamPlanSnapshot.class);
        } catch (RuntimeException ex) {
            log.warn("团队方案快照解析失败：parent_id={}", parentTaskId);
            return null;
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

    private Agent findOwnedAgent(long userId, Long agentId) {
        Agent agent = agentMapper.selectOne(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId)
                .eq(Agent::getIsDeleted, false)
                .last("LIMIT 1"));
        if (agent == null) {
            throw new BusinessException(ResultCode.AGENT_NOT_FOUND);
        }
        return agent;
    }

    private ApiKey loadOwnedApiKey(long userId, Long apiKeyId) {
        if (apiKeyId == null) {
            return null;
        }
        return apiKeyMapper.selectOne(Wrappers.<ApiKey>lambdaQuery()
                .eq(ApiKey::getId, apiKeyId)
                .eq(ApiKey::getUserId, userId)
                .last("LIMIT 1"));
    }

    private static String truncate(String message) {
        if (message == null) {
            return "dispatch_failed";
        }
        return message.length() > 500 ? message.substring(0, 500) : message;
    }

    /** 成员执行会话：{@code {session}:{task_id}} 截断到契约上限 64；父会话为空则沿用空串。 */
    static String memberSessionId(String parentSession, long taskId) {
        if (parentSession == null || parentSession.isBlank()) {
            return "";
        }
        String suffix = ":" + taskId;
        int budget = 64 - suffix.length();
        if (budget <= 0) {
            return suffix.substring(1);
        }
        String base = parentSession.length() > budget
                ? parentSession.substring(0, budget) : parentSession;
        return base + suffix;
    }
}