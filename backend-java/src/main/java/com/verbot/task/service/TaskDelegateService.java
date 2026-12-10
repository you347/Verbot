package com.verbot.task.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.client.dto.AgentConfigPayload;
import com.verbot.agent.client.dto.ToolRefPayload;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.agent.support.AgentModelResolver;
import com.verbot.common.util.AesUtils;
import com.verbot.model.entity.Model;
import com.verbot.model.mapper.ModelMapper;
import com.verbot.task.dto.DelegateWriteScope;
import com.verbot.task.dto.request.InternalDelegateRequest;
import com.verbot.task.dto.response.InternalDelegateData;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.time.Duration;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.TreeSet;

/**
 * 内部 delegate 业务服务（WB-8 / L1-C3 additive）。
 *
 * <p>职责：校验「父任务 + 子 Agent + 工具交集 + 配额/预算/超时」，复用
 * {@link TaskWriteTxService#prepareDelegate} 在同一事务内创建
 * <b>child task + run + 收窄 Mandate</b>，返回 {@code agent_run_id = task_runs.run_id}。
 * <b>不执行</b>子任务：执行由 Python {@code delegate} 工具用现有单子任务 worker 完成。</p>
 *
 * <p>关键口径（WB-6 2026-11-23 已签）：</p>
 * <ul>
 *   <li>D2：父保留最终回答；delegate 只建一个子 run；不做 handoff；</li>
 *   <li>D7（基础）：有效工具 = 父 mandate.allowed_tools ∩ 子 agent 技能 ∩ tool_allowlist，
 *       只收紧；请求里出现交集外的工具即 {@code permission_widening}；交集为空即
 *       {@code no_effective_tools}。请求 {@code permission_mode} 可选，非法枚举拒绝、
 *       {@code auto} 归一为 {@code workspace_write}（WB-10）；</li>
 *   <li>D8：单父 ≤4 子、嵌套 ≤2（父本身不得是子任务）、单 Agent 在父下并发 ≤1、
 *       父总超时 1800s、子预算 ≤ 父剩余预算。WB-13：父剩余 = 父 {@code token_budget}
 *       − 父 llm_usage − 已分配子预算之和；未传 {@code budget} 时按父剩余封顶写入
 *       {@code tasks.token_budget}；未使用预算首版**不回收**（已分配额度永久占用，保守口径）；</li>
 *   <li>WB-11 / D6 additive：{@code isolation=shared|worktree}（缺省 shared）、
 *       {@code write_scope}、{@code base_ref} 只做形态/枚举校验并回显；Java **不执行 git**、
 *       不创建 worktree、不做跨进程写作用域租约（Python 进程内 unique-writer 执行）；</li>
 *   <li>不新增表/列/WS/事件类型；拒绝一律 {@code accepted=false + reason_code}。</li>
 * </ul>
 *
 * <p>归属：请求无 {@code user_id}，父任务归属只取 {@code tasks.user_id}（内部信任链保证来源），
 * 子 Agent 必须属于同一用户且未软删（无独立 enabled 列，非软删即启用）。</p>
 */
@Service
public class TaskDelegateService {

    private static final Logger log = LoggerFactory.getLogger(TaskDelegateService.class);

    /** 单父任务子任务上限（D8；与 Python SchedulerLimits.max_children_per_parent 一致）。 */
    public static final int MAX_CHILDREN_PER_PARENT = 4;

    /** 父任务总超时（D8 建议值 1800s）。 */
    public static final long MAX_PARENT_TIMEOUT_SECONDS = 1800L;

    /** 子任务说明 + 约束 + 引用组装后的上限（tasks.input_text 可承载，无需新列）。 */
    static final int MAX_INPUT_CHARS = 8000;

    private static final String STATUS_CREATED = "created";

    private static final String STATUS_REJECTED = "rejected";

    private static final String COMMAND_MODE_GOAL = "goal";

    private static final String COMMAND_MODE_PLAN = "plan";

    private static final String CONTEXT_POLICY_ISOLATED = "isolated";

    // ---- 权限模式（WB-10 / D7）：枚举与 AG-3 一致；auto 对子 run 视为 workspace_write ----
    private static final String MODE_READ_ONLY = "read_only";
    private static final String MODE_WORKSPACE_WRITE = "workspace_write";
    private static final String MODE_AUTO = "auto";
    private static final String MODE_DANGER_FULL_ACCESS = "danger_full_access";
    private static final Set<String> PERMISSION_MODES =
            Set.of(MODE_READ_ONLY, MODE_WORKSPACE_WRITE, MODE_AUTO, MODE_DANGER_FULL_ACCESS);

    // ---- 工作区隔离 / 写作用域（WB-11 / D6）：只校验形态并回显，不执行 git ----
    private static final String ISOLATION_SHARED = "shared";
    private static final String ISOLATION_WORKTREE = "worktree";
    private static final Set<String> ISOLATION_MODES = Set.of(ISOLATION_SHARED, ISOLATION_WORKTREE);

    private static final String WRITE_SCOPE_FILES = "files";
    private static final String WRITE_SCOPE_WORKSPACE = "workspace";
    private static final Set<String> WRITE_SCOPE_MODES =
            Set.of(WRITE_SCOPE_FILES, WRITE_SCOPE_WORKSPACE);
    private static final int MAX_WRITE_SCOPE_PATHS = 64;
    private static final int MAX_WRITE_SCOPE_PATH_CHARS = 300;

    /** 仍占用「单 Agent 并发 ≤1」的任务状态（与 TaskWriteTxService.ACTIVE_STATUSES 同口径）。 */
    private static final String ACTIVE_STATUS_SQL =
            "('created','planning','executing','waiting_input','retrying','paused')";

    // ---- 稳定 reason_code（拒绝矩阵见 WB-8 报告） ----
    public static final String REASON_PARENT_NOT_FOUND = "parent_not_found";
    public static final String REASON_PARENT_NOT_AUTHORIZED = "parent_not_authorized";
    public static final String REASON_DEPTH_LIMIT = "depth_limit";
    public static final String REASON_CHILDREN_LIMIT = "children_limit";
    public static final String REASON_AGENT_NOT_ALLOWED = "agent_not_allowed";
    public static final String REASON_AGENT_BUSY = "agent_busy";
    public static final String REASON_PERMISSION_WIDENING = "permission_widening";
    public static final String REASON_NO_EFFECTIVE_TOOLS = "no_effective_tools";
    public static final String REASON_BUDGET_EXHAUSTED = "budget_exhausted";
    public static final String REASON_TIMEOUT_EXHAUSTED = "timeout_exhausted";
    public static final String REASON_CONTEXT_POLICY_UNSUPPORTED = "context_policy_unsupported";
    public static final String REASON_PLAN_NOT_ALLOWED = "plan_not_allowed";
    public static final String REASON_INVALID_REQUEST = "invalid_request";

    private final TaskMapper taskMapper;

    private final AgentMapper agentMapper;

    private final ApiKeyMapper apiKeyMapper;

    private final TaskMandateService taskMandateService;

    private final TaskWriteTxService taskWriteTxService;

    private final AgentConfigAssembler agentConfigAssembler;

    private final JdbcTemplate jdbcTemplate;

    /** 模型 Mapper（2026-12-10 多模型切换；字段注入以保持既有单测构造器签名不变）。 */
    @Autowired(required = false)
    private ModelMapper modelMapper;

    /** AES 工具（子任务配置内联解密后的 Key；纯单测未注入时不下发密钥）。 */
    @Autowired(required = false)
    private AesUtils aesUtils;

    public TaskDelegateService(TaskMapper taskMapper,
                               AgentMapper agentMapper,
                               ApiKeyMapper apiKeyMapper,
                               TaskMandateService taskMandateService,
                               TaskWriteTxService taskWriteTxService,
                               AgentConfigAssembler agentConfigAssembler,
                               JdbcTemplate jdbcTemplate) {
        this.taskMapper = taskMapper;
        this.agentMapper = agentMapper;
        this.apiKeyMapper = apiKeyMapper;
        this.taskMandateService = taskMandateService;
        this.taskWriteTxService = taskWriteTxService;
        this.agentConfigAssembler = agentConfigAssembler;
        this.jdbcTemplate = jdbcTemplate;
    }

    /**
     * 处理一次 delegate：校验 → 事务建子任务/run/mandate → 返回结果。
     *
     * <p>所有可预期拒绝都以 {@code accepted=false + reason_code} 返回（HTTP 200），
     * 不抛业务异常；只有数据库/序列化等非预期错误向上抛（由全局异常处理 50001）。</p>
     */
    public InternalDelegateData delegate(long parentTaskId, InternalDelegateRequest request) {
        // 1) 父任务存在 / 未软删（归属只由内部信任链 + tasks.user_id 保证）
        Task parent = taskMapper.selectOne(Wrappers.<Task>lambdaQuery()
                .eq(Task::getId, parentTaskId)
                .eq(Task::getIsDeleted, 0)
                .last("LIMIT 1"));
        if (parent == null) {
            return rejected(REASON_PARENT_NOT_FOUND, "父任务不存在或已删除");
        }
        long userId = parent.getUserId() == null ? 0L : parent.getUserId();

        // 2) 命令模式 / 上下文策略（首版只接受 goal + isolated）
        String commandMode = normalizeCommandMode(request.getCommandMode());
        if (COMMAND_MODE_PLAN.equals(commandMode)) {
            return rejected(REASON_PLAN_NOT_ALLOWED,
                    "子 run 首版不允许 plan 模式（避免等待用户确认卡死父任务）");
        }
        if (!COMMAND_MODE_GOAL.equals(commandMode)) {
            return rejected(REASON_INVALID_REQUEST, "command_mode 仅支持 goal");
        }
        String contextPolicy = StringUtils.hasText(request.getContextPolicy())
                ? request.getContextPolicy().trim()
                : CONTEXT_POLICY_ISOLATED;
        if (!CONTEXT_POLICY_ISOLATED.equals(contextPolicy)) {
            return rejected(REASON_CONTEXT_POLICY_UNSUPPORTED,
                    "context_policy 首版仅支持 isolated");
        }

        // 2.1) 请求权限模式（可选）：非法枚举 fail-closed；auto 对子 run 视为 workspace_write。
        //     父/子 Agent 的模式列当前 schema 不存在（本卡不加列）：最终 min 由执行侧
        //     （Python）与父全局模式再取一次，Java 只做校验/归一化并回显。
        String effectiveMode;
        try {
            effectiveMode = normalizePermissionMode(request.getPermissionMode());
        } catch (IllegalArgumentException ex) {
            return rejected(REASON_INVALID_REQUEST,
                    "permission_mode 非法（仅 read_only/workspace_write/auto/danger_full_access）");
        }

        // 2.2) WB-11 / D6：isolation / write_scope / base_ref 形态校验（additive）。
        //      Java 只校验并回显；worktree 创建、unique-writer 冲突由 Python 执行。
        String isolation;
        DelegateWriteScope writeScope;
        String normalizedBaseRef;
        try {
            isolation = normalizeIsolation(request.getIsolation());
            writeScope = normalizeWriteScope(request.getWriteScope());
            normalizedBaseRef = normalizeBaseRef(request.getBaseRef());
        } catch (IllegalArgumentException ex) {
            return rejected(REASON_INVALID_REQUEST, ex.getMessage());
        }
        if (normalizedBaseRef != null && !ISOLATION_WORKTREE.equals(isolation)) {
            return rejected(REASON_INVALID_REQUEST, "base_ref 仅 isolation=worktree 可用");
        }
        if (ISOLATION_WORKTREE.equals(isolation) && MODE_READ_ONLY.equals(effectiveMode)) {
            return rejected(REASON_INVALID_REQUEST, "只读子 run 不允许 worktree 隔离（应共享只读）");
        }

        // 3) 嵌套深度 ≤2：父本身不得是子任务（子不得再派发）
        if (parent.getParentTaskId() != null) {
            return rejected(REASON_DEPTH_LIMIT, "嵌套深度超过上限（子任务不得再派发）");
        }

        // 4) 父任务总超时（1800s）
        if (parentTimeoutExceeded(parent)) {
            return rejected(REASON_TIMEOUT_EXHAUSTED, "父任务总超时已耗尽（1800s）");
        }

        // 5) 子 Agent 存在、属于父任务用户、未软删（无独立 enabled 列）
        Long agentId = request.getAgentId();
        if (agentId == null) {
            return rejected(REASON_INVALID_REQUEST, "agent_id 不能为空");
        }
        Agent agent = agentMapper.selectOne(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId)
                .eq(Agent::getIsDeleted, false)
                .last("LIMIT 1"));
        if (agent == null) {
            return rejected(REASON_AGENT_NOT_ALLOWED, "agent_id 不存在、已删除或不属于父任务用户");
        }

        // 6) 父 mandate 必须存在且有效；有效工具 = 父 mandate ∩ 子 agent 技能 ∩ allowlist
        TaskMandateService.Mandate parentMandate = taskMandateService.findByTaskId(parentTaskId);
        if (parentMandate == null || !parentMandate.active()) {
            return rejected(REASON_PARENT_NOT_AUTHORIZED, "父任务授权缺失或已撤销");
        }
        List<String> parentTools = extractAllowedTools(parentMandate.scope());
        List<String> childSkills = taskMandateService.loadBoundToolCodes(agent.getId());
        Set<String> intersect = new TreeSet<>(parentTools);
        intersect.retainAll(new LinkedHashSet<>(childSkills));
        List<String> requestedTools = normalizeTools(request.getToolAllowlist());
        if (!requestedTools.isEmpty()) {
            for (String tool : requestedTools) {
                if (!intersect.contains(tool)) {
                    return rejected(REASON_PERMISSION_WIDENING,
                            "tool_allowlist 含父授权或子 Agent 技能之外的工具有：" + tool);
                }
            }
            intersect.retainAll(new LinkedHashSet<>(requestedTools));
        }
        List<String> effectiveTools = List.copyOf(intersect);

        // 6.1) 交集为空 → 拒绝（D7：空授权在子 run 侧无法安全解释，等同无有效工具）。
        if (effectiveTools.isEmpty()) {
            return rejected(REASON_NO_EFFECTIVE_TOOLS,
                    "父授权、子 Agent 技能与派发 allowlist 的交集为空，拒绝创建子 run");
        }

        // 7) 配额：单父 ≤4 子、单 Agent 在父下并发 ≤1（事务内会再查一次 children）
        long childCount = countChildren(parentTaskId);
        if (childCount >= MAX_CHILDREN_PER_PARENT) {
            return rejected(REASON_CHILDREN_LIMIT,
                    "单父任务子任务数已达上限（" + MAX_CHILDREN_PER_PARENT + "）");
        }
        if (countActiveChildrenOfAgent(parentTaskId, agent.getId()) > 0) {
            return rejected(REASON_AGENT_BUSY, "同一 Agent 在该父任务下已有运行中的子任务");
        }

        // 8) 预算：子预算 ≤ 父剩余预算（父 token_budget 为空 = 不限额）。
        //    WB-13：父剩余 = 父 token_budget − 父自身 llm_usage − 已分配子预算之和
        //    （按派发分配；首版**不回收**未使用预算，已分配额度永久占用）；
        //    未显式传 budget 时按父剩余封顶下发，保证子 run 不得突破父剩余。
        Integer requestedBudget = request.getBudget();
        if (requestedBudget != null && requestedBudget <= 0) {
            return rejected(REASON_INVALID_REQUEST, "budget 必须为正整数");
        }
        Integer budget = requestedBudget;
        if (parent.getTokenBudget() != null) {
            long consumed = consumedTokens(parentTaskId);
            long allocated = allocatedChildTokens(parentTaskId);
            long remaining = Math.max(0L,
                    (long) parent.getTokenBudget() - consumed - allocated);
            if (remaining <= 0L) {
                return rejected(REASON_BUDGET_EXHAUSTED,
                        "父任务剩余预算不足（已用 " + consumed + "，已分配 " + allocated + "）");
            }
            if (requestedBudget != null && requestedBudget > remaining) {
                return rejected(REASON_BUDGET_EXHAUSTED,
                        "子预算 " + requestedBudget + " 超过父任务剩余预算 " + remaining);
            }
            if (budget == null) {
                // 未显式分配 → 默认按父剩余封顶（精确到 int；父预算本身为 Integer）。
                budget = (int) Math.min(Integer.MAX_VALUE, remaining);
            }
        }

        // 9) depends_on 必须是同父任务下既有子任务（WB-8 同步执行，仅校验/回显）
        List<Long> dependsOn = request.getDependsOn() == null
                ? List.of()
                : request.getDependsOn().stream().filter(Objects::nonNull).toList();
        for (Long dependency : dependsOn) {
            Long owned = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM tasks WHERE id = ? AND parent_task_id = ? AND is_deleted = 0",
                    Long.class, dependency, parentTaskId);
            if (owned == null || owned == 0) {
                return rejected(REASON_INVALID_REQUEST,
                        "depends_on 含不属于该父任务的子任务：" + dependency);
            }
        }

        // 10) 组装子任务行（description + constraints + references；不传父历史/CoT）
        String description = request.getDescription() == null ? "" : request.getDescription().trim();
        if (!StringUtils.hasText(description)) {
            return rejected(REASON_INVALID_REQUEST, "description 不能为空");
        }
        String childInput = composeChildInput(description, request.getConstraints(), request.getReferences());
        if (childInput.length() > MAX_INPUT_CHARS) {
            return rejected(REASON_INVALID_REQUEST,
                    "description + constraints + references 超过 " + MAX_INPUT_CHARS + " 字符");
        }

        LocalDateTime now = LocalDateTime.now();
        Task child = new Task();
        child.setUserId(userId);
        // 子任务继承父会话（事件流归属；D3 的「不写父会话消息」由 Python 隔离开关执行）
        child.setSessionId(parent.getSessionId());
        child.setAgentId(agent.getId());
        child.setTitle(deriveTitle(description));
        child.setInputText(childInput);
        child.setInputType("text");
        child.setCommandMode(COMMAND_MODE_GOAL);
        child.setWorkspacePath(parent.getWorkspacePath());
        child.setTokenBudget(budget);
        child.setStatus(STATUS_CREATED);
        child.setRetryCount(0);
        child.setParentTaskId(parent.getId());
        child.setCreatedAt(now);
        child.setUpdatedAt(now);

        // 11) 同一事务：父状态/配额复查 + 子任务行 + 收窄 Mandate + 子 run；失败整体回滚
        TaskWriteTxService.DelegatePreparation prepared;
        try {
            prepared = taskWriteTxService.prepareDelegate(
                    parent, userId, child, effectiveTools, MAX_CHILDREN_PER_PARENT);
        } catch (DelegateRejectedException ex) {
            return rejected(ex.getReasonCode(), ex.getMessage());
        }

        // 12) 子 Agent 配置（含模型快照；模型绑定时内联解密 Key，供 Python 子 run 使用）
        Model model = AgentModelResolver.resolveForDispatch(modelMapper, userId, agent);
        ApiKey apiKey = agent.getApiKeyId() == null && model == null ? null
                : apiKeyMapper.selectOne(Wrappers.<ApiKey>lambdaQuery()
                .eq(ApiKey::getId, model != null ? model.getApiKeyId() : agent.getApiKeyId())
                .eq(ApiKey::getUserId, userId)
                .last("LIMIT 1"));
        AgentConfigPayload agentConfig = agentConfigAssembler.assemble(agent, apiKey, model);
        if (apiKey != null && aesUtils != null) {
            agentConfig.setApiKey(aesUtils.decrypt(apiKey.getEncryptedKey()));
        }
        // 只收紧：下发给 Python 的技能清单裁到有效工具集（运行时还会按 allowlist 再过滤）
        if (agentConfig.getTools() != null) {
            List<ToolRefPayload> narrowed = new ArrayList<>();
            for (ToolRefPayload tool : agentConfig.getTools()) {
                if (tool != null && effectiveTools.contains(tool.getToolCode())) {
                    narrowed.add(tool);
                }
            }
            agentConfig.setTools(narrowed);
        }

        log.info("delegate 已受理：parent_id={} child_id={} agent_id={} run_id={} tools={} budget={} mode={} isolation={}",
                parent.getId(), prepared.childTaskId(), agent.getId(), prepared.runId(),
                effectiveTools.size(), budget, effectiveMode, isolation);

        InternalDelegateData data = new InternalDelegateData();
        data.setAccepted(true);
        data.setTaskId(prepared.childTaskId());
        data.setAgentRunId(prepared.runId());
        data.setStatus(STATUS_CREATED);
        data.setParentTaskId(parent.getId());
        data.setAgentId(agent.getId());
        data.setRole(request.getRole());
        data.setCommandMode(commandMode);
        data.setContextPolicy(contextPolicy);
        data.setInputText(childInput);
        data.setWorkspacePath(parent.getWorkspacePath());
        data.setSessionId(parent.getSessionId());
        data.setBudget(budget);
        data.setEffectiveTools(effectiveTools);
        data.setPermissionMode(effectiveMode);
        // WB-11 / D6：additive 回显（worktree 的目录/分支由 Python 创建，Java 不落库）。
        data.setIsolation(isolation);
        data.setWriteScope(writeScope);
        data.setBaseRef(normalizedBaseRef);
        data.setMandate(new InternalDelegateData.Mandate(
                prepared.mandateId(), prepared.policyVersion(), effectiveTools,
                parent.getWorkspacePath()));
        data.setAgentConfig(agentConfig);
        return data;
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    private InternalDelegateData rejected(String reasonCode, String reason) {
        InternalDelegateData data = new InternalDelegateData();
        data.setAccepted(false);
        data.setStatus(STATUS_REJECTED);
        data.setReasonCode(reasonCode);
        data.setReason(reason);
        return data;
    }

    private static String normalizeCommandMode(String commandMode) {
        if (!StringUtils.hasText(commandMode)) {
            return COMMAND_MODE_GOAL;
        }
        return commandMode.trim().toLowerCase(Locale.ROOT);
    }

    /**
     * 校验并归一化请求权限模式（WB-10 / D7）。
     *
     * @return null = 未指定（子 run 沿用父模式）；{@code auto} 归一为 {@code workspace_write}
     * @throws IllegalArgumentException 非法枚举（调用方转 {@code invalid_request}）
     */
    private static String normalizePermissionMode(String raw) {
        if (!StringUtils.hasText(raw)) {
            return null;
        }
        String mode = raw.trim().toLowerCase(Locale.ROOT);
        if (!PERMISSION_MODES.contains(mode)) {
            throw new IllegalArgumentException("invalid permission mode: " + raw);
        }
        // D7：子 run 不自动放行高风险动作，auto 在子 run 语义下等同 workspace_write。
        return MODE_AUTO.equals(mode) ? MODE_WORKSPACE_WRITE : mode;
    }

    /**
     * 归一隔离模式（WB-11）：空 → shared；仅 shared/worktree。
     *
     * @throws IllegalArgumentException 非法枚举（调用方转 {@code invalid_request}）
     */
    private static String normalizeIsolation(String raw) {
        if (!StringUtils.hasText(raw)) {
            return ISOLATION_SHARED;
        }
        String mode = raw.trim().toLowerCase(Locale.ROOT);
        if (!ISOLATION_MODES.contains(mode)) {
            throw new IllegalArgumentException("isolation 非法（仅 shared/worktree）");
        }
        return mode;
    }

    /**
     * 归一写作用域（WB-11）：缺省 mode=files；files 必须有非空 paths（≤64 条、每条 ≤300 字），
     * workspace 不允许 paths。Java 只做形态校验；路径越界/链接/重叠由 Python 判定。
     *
     * @throws IllegalArgumentException 形态非法（调用方转 {@code invalid_request}）
     */
    private static DelegateWriteScope normalizeWriteScope(DelegateWriteScope raw) {
        if (raw == null) {
            return null;
        }
        String mode = StringUtils.hasText(raw.getMode())
                ? raw.getMode().trim().toLowerCase(Locale.ROOT)
                : WRITE_SCOPE_FILES;
        if (!WRITE_SCOPE_MODES.contains(mode)) {
            throw new IllegalArgumentException("write_scope.mode 仅支持 files/workspace");
        }
        List<String> paths = new ArrayList<>();
        if (raw.getPaths() != null) {
            for (String path : raw.getPaths()) {
                if (!StringUtils.hasText(path)) {
                    continue;
                }
                String trimmed = path.trim();
                if (trimmed.length() > MAX_WRITE_SCOPE_PATH_CHARS) {
                    throw new IllegalArgumentException(
                            "write_scope 单条路径不能超过 " + MAX_WRITE_SCOPE_PATH_CHARS + " 字符");
                }
                paths.add(trimmed);
            }
        }
        if (WRITE_SCOPE_WORKSPACE.equals(mode)) {
            if (!paths.isEmpty()) {
                throw new IllegalArgumentException("write_scope.mode=workspace 不允许再声明 paths");
            }
        } else {
            if (paths.isEmpty()) {
                throw new IllegalArgumentException("write_scope.mode=files 必须提供非空 paths");
            }
            if (paths.size() > MAX_WRITE_SCOPE_PATHS) {
                throw new IllegalArgumentException(
                        "write_scope.paths 最多 " + MAX_WRITE_SCOPE_PATHS + " 条");
            }
        }
        return new DelegateWriteScope(mode, paths);
    }

    /**
     * 归一 worktree base_ref（WB-11）：拒绝空串以外的 git 选项注入形态。
     *
     * @throws IllegalArgumentException 形态非法（调用方转 {@code invalid_request}）
     */
    private static String normalizeBaseRef(String raw) {
        if (!StringUtils.hasText(raw)) {
            return null;
        }
        String ref = raw.trim();
        if (ref.length() > 200) {
            throw new IllegalArgumentException("base_ref 不能超过 200 字符");
        }
        if (ref.startsWith("-") || ref.contains("..")) {
            throw new IllegalArgumentException("base_ref 非法");
        }
        for (char ch : ref.toCharArray()) {
            if (Character.isWhitespace(ch) || ch < 32 || "~^:?*[\\".indexOf(ch) >= 0) {
                throw new IllegalArgumentException("base_ref 非法");
            }
        }
        return ref;
    }

    private static List<String> normalizeTools(List<String> tools) {
        if (tools == null || tools.isEmpty()) {
            return List.of();
        }
        TreeSet<String> normalized = new TreeSet<>();
        for (String tool : tools) {
            if (StringUtils.hasText(tool)) {
                normalized.add(tool.trim());
            }
        }
        return List.copyOf(normalized);
    }

    /** 从父 mandate scope_json 读取 allowed_tools（只接受字符串列表；未知结构按空集）。 */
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

    private boolean parentTimeoutExceeded(Task parent) {
        if (parent.getStartedAt() == null) {
            return false;
        }
        return Duration.between(parent.getStartedAt(), LocalDateTime.now()).getSeconds()
                > MAX_PARENT_TIMEOUT_SECONDS;
    }

    private long consumedTokens(long taskId) {
        Long sum = jdbcTemplate.queryForObject(
                "SELECT COALESCE(SUM(input_tokens + output_tokens), 0) FROM llm_usage WHERE task_id = ?",
                Long.class, taskId);
        return sum == null ? 0L : sum;
    }

    /**
     * 父任务下**已分配**的子预算之和（WB-13）。
     *
     * <p>按派发分配、首版不回收：子任务行一旦写入 {@code token_budget} 即永久占用父额度，
     * 即使子 run 实际未用完也不返还。这样父剩余不会因并发/多次派发被重复放大；
     * 代价是偏保守（可能提前 {@code budget_exhausted}），已在 WB-13 报告注明。</p>
     */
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

    private long countActiveChildrenOfAgent(long parentTaskId, long agentId) {
        Long count = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM tasks WHERE parent_task_id = ? AND agent_id = ?"
                        + " AND is_deleted = 0 AND status IN " + ACTIVE_STATUS_SQL,
                Long.class, parentTaskId, agentId);
        return count == null ? 0L : count;
    }

    /** 子任务输入 = description + 约束 + 引用（D3：只传任务，不传父历史/CoT）。 */
    private static String composeChildInput(String description,
                                            List<String> constraints,
                                            List<String> references) {
        StringBuilder builder = new StringBuilder(description);
        if (constraints != null && !constraints.isEmpty()) {
            builder.append("\n\n【约束】");
            for (String constraint : constraints) {
                if (StringUtils.hasText(constraint)) {
                    builder.append("\n- ").append(constraint.trim());
                }
            }
        }
        if (references != null && !references.isEmpty()) {
            builder.append("\n\n【引用（只放引用，不放正文）】");
            for (String reference : references) {
                if (StringUtils.hasText(reference)) {
                    builder.append("\n- ").append(reference.trim());
                }
            }
        }
        return builder.toString();
    }

    /** 子任务标题：与 TaskServiceImpl.deriveTitle 同口径（200 字符截断，不报错）。 */
    private static String deriveTitle(String inputText) {
        String trimmed = inputText.strip();
        return trimmed.length() > 200 ? trimmed.substring(0, 200) : trimmed;
    }
}