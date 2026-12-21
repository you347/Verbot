package com.verbot.task.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.client.PythonDecomposeException;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.AgentConfigPayload;
import com.verbot.agent.client.dto.DecomposeAgentPayload;
import com.verbot.agent.client.dto.DecomposeSubtaskPayload;
import com.verbot.agent.client.dto.DecomposeTaskPayload;
import com.verbot.agent.client.dto.DecomposeTaskResult;
import com.verbot.agent.client.dto.SubtaskDescriptorPayload;
import com.verbot.agent.client.dto.SupervisorTaskPayload;
import com.verbot.agent.client.dto.TaskExecutePayload;
import com.verbot.agent.client.dto.TaskMandatePayload;
import com.verbot.agent.client.dto.TaskInputPayload;
import com.verbot.agent.client.dto.TaskStopPayload;
import com.verbot.agent.dto.response.AgentToolRef;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.agent.support.AgentModelResolver;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.exception.PlanStateConflictException;
import com.verbot.common.util.AesUtils;
import com.verbot.harness.service.HarnessJobService;
import com.verbot.model.entity.Model;
import com.verbot.model.mapper.ModelMapper;
import com.verbot.task.dto.Attachment;
import com.verbot.task.dto.StepTag;
import com.verbot.task.dto.TaskPlanStep;
import com.verbot.task.dto.request.TaskPermissionRequest;
import com.verbot.task.dto.request.TaskConfirmRequest;
import com.verbot.task.dto.request.PlanDecisionPayload;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.dto.request.TaskInputRequest;
import com.verbot.task.dto.request.TaskMandateRevokeRequest;
import com.verbot.task.dto.request.SubtaskSpec;
import com.verbot.task.dto.request.TaskDecomposeRequest;
import com.verbot.task.dto.request.TaskSuperviseRequest;
import com.verbot.task.dto.request.TaskUpdateRequest;
import com.verbot.task.dto.response.TaskActionData;
import com.verbot.task.dto.response.TaskCreateData;
import com.verbot.task.dto.response.TaskDecomposeData;
import com.verbot.task.dto.response.TaskDetail;
import com.verbot.task.dto.response.TaskListItem;
import com.verbot.task.dto.response.TaskPlanProgressData;
import com.verbot.task.dto.response.TaskPlanStepsData;
import com.verbot.task.dto.response.TaskRetryData;
import com.verbot.task.dto.response.TaskStepData;
import com.verbot.task.dto.response.TaskStopData;
import com.verbot.task.dto.response.TaskSuperviseData;
import com.verbot.task.dto.response.ToolPermissionPendingData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.entity.TaskStep;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import com.verbot.user.entity.UserSetting;
import com.verbot.user.mapper.UserSettingMapper;
import com.verbot.workspace.service.WorkspacePathResolver;

import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import tools.jackson.databind.ObjectMapper;

import java.time.Duration;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;

/**
 * 任务服务实现。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：所有查询/写入强制带 {@code user_id}（越权即 404 {@code NOT_FOUND}）；</li>
 *   <li>下发执行：解密 Agent 绑定的 API Key（AES-256-GCM）后随
 *       {@code agent_config} 一并下发 Python {@code POST /api/v1/tasks/execute}，走
 *       {@code X-Internal-Key} 内部通道（{@code PythonInternalClient}）；</li>
 *   <li>硬上限：单 Agent 活跃任务数 &lt; 8（Auto 模式子任务不计入），超限返回参数错误；</li>
 *   <li>步骤时间线：由 Python 回调（T9 范围）写入 {@code task_steps}，本类另在 execute 时
 *       写入一条初始步骤；详情按 {@code step_order} 升序读取。</li>
 * </ul>
 *
 * <p>契约差异（记录待联调确认）：{@code python-internal.yaml} 未定义 confirm / retry 入口，
 * 故 confirm 仅在本地落库状态、retry 复用 execute 的下发通道；HTTP 409（任务数超限）因
 * 冻结错误码表无冲突码，暂以 {@code PARAM_INVALID(40001)} 表达，详见执行报告。</p>
 *
 * <p>安全说明：错误码仅复用冻结的 {@link ResultCode}；解密后的密钥只短暂驻留内存，
 * 不落盘、不写日志、不返回前端。</p>
 */
@Service
public class TaskServiceImpl implements TaskService {

    private static final Logger log = LoggerFactory.getLogger(TaskServiceImpl.class);

    private static final int DEFAULT_PAGE_SIZE = 20;

    private static final int MAX_PAGE_SIZE = 100;

    private static final int MAX_TASKS_PER_AGENT = 8;

    private static final int TITLE_MAX_LENGTH = 60;

    /* ---- 自动拆解（WB-7A Stage A）：与卡 §3.1 的 2..4 / ≤500 保持一致 ---- */

    private static final int DECOMPOSE_MIN_SUBTASKS = 2;

    private static final int DECOMPOSE_MAX_SUBTASKS = 4;

    private static final int DECOMPOSE_DEFAULT_SUBTASKS = 3;

    private static final int DECOMPOSE_INSTRUCTION_MAX_LENGTH = 500;

    private static final String STATUS_CREATED = "created";

    private static final String STATUS_PLANNING = "planning";

    private static final String STATUS_EXECUTING = "executing";

    private static final String STATUS_WAITING_INPUT = "waiting_input";

    /** AA-18：运行中安全暂停（Python checkpoint 停在 pause_gate）。 */
    private static final String STATUS_PAUSED = "paused";

    private static final String STATUS_ERROR = "error";

    private static final String STATUS_RETRYING = "retrying";

    private static final String STATUS_CANCELLED = "cancelled";

    private static final Set<String> TERMINAL_STATUSES = Set.of("done", "cancelled", "error");

    /**
     * 允许编辑计划的状态（T32）。
     *
     * <p>设计口径是「仅 planning」。但实测 plan 模式在发出 plan_review 后，
     * Python 回调把 {@code tasks.status} 置为 {@code waiting_input}（图在
     * await_confirmation 真正挂起），此刻才是用户在确认弹窗里改计划的时机。
     * 若只放行 planning，编辑入口在真实流程里永远 409，故把 waiting_input 一并放行；
     * 开始执行（executing/retrying）与终态一律锁定。偏差已记入 T32 报告。</p>
     */
    private static final Set<String> PLAN_EDITABLE_STATUSES = Set.of(STATUS_PLANNING, STATUS_WAITING_INPUT);

    private static final String INPUT_TYPE_TEXT = "text";

    private static final String INPUT_TYPE_VOICE = "voice";

    private static final Set<String> INPUT_TYPES = Set.of(INPUT_TYPE_TEXT, INPUT_TYPE_VOICE);

    private static final Set<String> COMMAND_MODES = Set.of("plan", "goal");

    /** 新建任务可选的权限模式（与 Python AG-3 枚举一致）。 */
    private static final Set<String> PERMISSION_MODES = Set.of(
            "read_only", "workspace_write", "auto", "danger_full_access");

    /** 任务级权限模式的运行期存储（不扩表；TTL 覆盖任务生命周期）。 */
    private static final String PERMISSION_MODE_KEY_PREFIX = "verbot:task:permission:";

    private static final Duration PERMISSION_MODE_TTL = Duration.ofDays(30);

    /**
     * confirm 允许推进的状态（P5/R7）：plan 模式 interrupt 挂起时 Python 回调置
     * {@code waiting_input}，生成计划阶段为 {@code planning}；其余状态一律拒绝。
     */
    private static final Set<String> CONFIRMABLE_STATUSES = Set.of(STATUS_PLANNING, STATUS_WAITING_INPUT);

    /** stop 允许收口的状态（P5/R7）：终态（done/cancelled/error）一律拒绝且不写库。 */
    private static final Set<String> STOPPABLE_STATUSES =
            Set.of(STATUS_CREATED, STATUS_PLANNING, STATUS_EXECUTING, STATUS_WAITING_INPUT,
                    STATUS_RETRYING, STATUS_PAUSED);

    /** 初始占位步骤的步骤类型（P2.7：task_steps.step_type，缺省 action）。 */
    private static final String STEP_TYPE_ACTION = "action";

    /** 计划决策合法值（R-02；Java 对外只开放三种，revise 由 Python /input 自由文本转译）。 */
    private static final Set<String> PLAN_DECISIONS = Set.of("approve", "reject", "edit");

    /** 用户拒绝计划的审计文案（R-02：写入 tasks.error_message，不新增任务状态）。 */
    static final String USER_REJECTED_PLAN = "user_rejected_plan";

    /** task_plan_steps 对账状态白名单（未知值归并 pending，不伪造 done）。 */
    private static final Set<String> PLAN_STEP_STATUSES =
            Set.of("pending", "done", "skipped", "failed", "extra");

    private final TaskMapper taskMapper;

    private final TaskStepMapper taskStepMapper;

    private final AgentMapper agentMapper;

    private final ApiKeyMapper apiKeyMapper;

    /**
     * 模型 Mapper（2026-12-10 多模型切换）。
     *
     * <p>字段注入而非构造器注入：既有单测用 16 参构造器手工实例化，本卡只新增、
     * 不改既有构造器签名；Spring 构造器注入后回填本字段（纯单测为 null 时按旧口径处理）。</p>
     */
    @Autowired(required = false)
    private ModelMapper modelMapper;

    /** LA-13：会话附加工作区快照（extra_workspace_paths）；纯单测未注入时回退单工作区。 */
    @Autowired(required = false)
    private com.verbot.session.mapper.SessionMapper sessionMapper;

    /**
     * 计划确认时转发给 Python 的文本。
     * Python 的 {@code submit_user_input} 当前把任何回复都视为"确认"，
     * 这里仍写一句明确的话，便于日志与后续区分「确认 / 修改计划」。
     */
    private static final String CONFIRM_MESSAGE = "确认执行计划";

    private final UserSettingMapper userSettingMapper;

    private final JdbcTemplate jdbcTemplate;

    private final PythonInternalClient pythonInternalClient;

    private final AesUtils aesUtils;

    private final AgentConfigAssembler agentConfigAssembler;

    private final ObjectMapper objectMapper;

    /** 运行态真源（P5/V2）：派发前创建 task_runs，run_id 贯通到 Python 与回调。 */
    private final TaskRunService taskRunService;

    /** 任务授权（P5/V3）：创建时签发，派发/重试前校验未撤销。 */
    private final TaskMandateService taskMandateService;

    /** 派发并发槽（P5/V5）：无槽不建 run、不调 Python，留在排队。 */
    private final TaskDispatchLimiter taskDispatchLimiter;

    /** AA-18：暂停时释放并发槽（默认 true），恢复时重新占槽；避免长暂停堵住同 Agent。 */
    @org.springframework.beans.factory.annotation.Value("${verbot.task.pause-release-slot:true}")
    private boolean pauseReleaseSlot = true;

    /** 阶段投影（P5/V6）：派生、不落库，详情/列表/创建响应填充。 */
    private final TaskStageService taskStageService;

    /** 写事务边界（P5/R1）：原子落库在本类之外提交，网络下发不进事务。 */
    private final TaskWriteTxService taskWriteTxService;

    /** 工作区边界（V2-A2）：创建/派发前规范化与根约束。 */
    private final WorkspacePathGuard workspacePathGuard;

    /** 任务级权限模式存储；纯单测未注入时为 null（不启用选择，沿用全局）。 */
    @Autowired(required = false)
    private StringRedisTemplate stringRedisTemplate;

    /**
     * 工作区选择解析（工作区选择卡）：宿主 → 容器映射 + 默认工作区懒创建。
     *
     * <p>字段注入而非构造器注入：既有单测用 16 参构造器手工实例化，本卡只允许新增、
     * 不改既有构造器签名（与 {@link #toolPermissionService} 同口径）。纯单测未注入时回落到
     * {@link WorkspacePathResolver#devDefaults(WorkspacePathGuard)}。</p>
     */
    @Autowired
    private WorkspacePathResolver workspacePathResolver;

    /**
     * 审批状态服务（V2-A1）。
     *
     * <p>字段注入而非构造器注入：既有单测用 15 参构造器手工实例化，本卡只允许新增、
     * 不改既有构造器签名；Spring 构造器注入后回填本字段。</p>
     */
    @Autowired
    private ToolPermissionService toolPermissionService;

    /**
     * 计划决策 Python 通道（R-02）。
     *
     * <p>同样字段注入：既有单测构造器签名保持不变；纯单测可经
     * {@link #setPlanDecisionPythonClient(PlanDecisionPythonClient)} 注入 mock。</p>
     */
    @Autowired
    private PlanDecisionPythonClient planDecisionPythonClient;

    /**
     * Harness 后台 Job 级联（H3A-J / A5）。
     *
     * <p>字段注入：既有单测用 16 参构造器手工实例化，本卡只允许新增，不改构造器签名；
     * 为 {@code null}（纯单测）时级联 no-op。</p>
     */
    @Autowired
    private HarnessJobService harnessJobService;

    public TaskServiceImpl(TaskMapper taskMapper,
                           TaskStepMapper taskStepMapper,
                           AgentMapper agentMapper,
                           ApiKeyMapper apiKeyMapper,
                           PythonInternalClient pythonInternalClient,
                           AesUtils aesUtils,
                           AgentConfigAssembler agentConfigAssembler,
                           ObjectMapper objectMapper,
                           UserSettingMapper userSettingMapper,
                           JdbcTemplate jdbcTemplate,
                           TaskRunService taskRunService,
                           TaskMandateService taskMandateService,
                           TaskDispatchLimiter taskDispatchLimiter,
                           TaskStageService taskStageService,
                           TaskWriteTxService taskWriteTxService,
                           WorkspacePathGuard workspacePathGuard) {
        this.taskMapper = taskMapper;
        this.taskStepMapper = taskStepMapper;
        this.agentMapper = agentMapper;
        this.apiKeyMapper = apiKeyMapper;
        this.pythonInternalClient = pythonInternalClient;
        this.aesUtils = aesUtils;
        this.agentConfigAssembler = agentConfigAssembler;
        this.objectMapper = objectMapper;
        this.userSettingMapper = userSettingMapper;
        this.jdbcTemplate = jdbcTemplate;
        this.taskRunService = taskRunService;
        this.taskMandateService = taskMandateService;
        this.taskDispatchLimiter = taskDispatchLimiter;
        this.taskStageService = taskStageService;
        this.taskWriteTxService = taskWriteTxService;
        this.workspacePathGuard = workspacePathGuard;
    }

    /** 纯单测注入计划决策通道（生产由 Spring 字段注入）。 */
    void setPlanDecisionPythonClient(PlanDecisionPythonClient planDecisionPythonClient) {
        this.planDecisionPythonClient = planDecisionPythonClient;
    }

    /** 纯单测注入工作区解析器（生产由 Spring 字段注入）。 */
    void setWorkspacePathResolver(WorkspacePathResolver workspacePathResolver) {
        this.workspacePathResolver = workspacePathResolver;
    }

    /** 工作区解析器：未注入时按 Guard + 开发机默认根兜底（不改变既有单测行为）。 */
    private WorkspacePathResolver workspaceResolver() {
        WorkspacePathResolver resolver = workspacePathResolver;
        if (resolver == null) {
            resolver = WorkspacePathResolver.devDefaults(workspacePathGuard);
            workspacePathResolver = resolver;
        }
        return resolver;
    }

    // ---------------------------------------------------------------------
    // 对外接口：从登录态取 userId 后委托给带 userId 的内部实现（便于单测）
    // ---------------------------------------------------------------------

    @Override
    public PageResult<TaskListItem> list(int page, int size, Long agentId, String status) {
        return list(requireLoginUserId(), page, size, agentId, status);
    }

    @Override
    public PageResult<TaskListItem> list(int page, int size, Long agentId, String status, String sessionId) {
        return list(requireLoginUserId(), page, size, agentId, status, sessionId);
    }

    @Override
    public TaskCreateData create(TaskCreateRequest request) {
        return create(requireLoginUserId(), request);
    }

    @Override
    public long createAndDispatch(long userId, TaskCreateRequest request) {
        TaskCreateData created = create(userId, request);
        execute(userId, created.getTaskId());
        return created.getTaskId();
    }

    @Override
    public TaskDetail getDetail(long taskId) {
        return getDetail(requireLoginUserId(), taskId);
    }

    @Override
    public TaskActionData execute(long taskId) {
        return execute(requireLoginUserId(), taskId);
    }

    @Override
    public void submitPermission(long taskId, TaskPermissionRequest request) {
        submitPermission(requireLoginUserId(), taskId, request);
    }

    @Override
    public TaskActionData confirm(long taskId, TaskConfirmRequest request) {
        return confirm(requireLoginUserId(), taskId, request);
    }

    @Override
    public TaskPlanStepsData updatePlanSteps(long taskId, List<TaskPlanStep> steps) {
        return updatePlanSteps(requireLoginUserId(), taskId, steps);
    }

    @Override
    public TaskActionData pause(long taskId) {
        return pause(requireLoginUserId(), taskId);
    }

    @Override
    public TaskActionData resume(long taskId) {
        return resume(requireLoginUserId(), taskId);
    }

    @Override
    public TaskStopData stop(long taskId) {
        return stop(requireLoginUserId(), taskId);
    }

    @Override
    public TaskRetryData retry(long taskId) {
        return retry(requireLoginUserId(), taskId);
    }

    @Override
    public TaskActionData replyInput(long taskId, TaskInputRequest request) {
        return replyInput(requireLoginUserId(), taskId, request);
    }

    @Override
    public TaskSuperviseData supervise(long taskId, TaskSuperviseRequest request) {
        return supervise(requireLoginUserId(), taskId, request);
    }

    @Override
    public TaskDecomposeData decompose(long taskId, TaskDecomposeRequest request) {
        return decompose(requireLoginUserId(), taskId, request);
    }

    // ---------------------------------------------------------------------
    // 内部实现（显式 userId，便于单元测试；生产由上方方法注入登录态 userId）
    // ---------------------------------------------------------------------

    PageResult<TaskListItem> list(long userId, int page, int size, Long agentId, String status) {
        return list(userId, page, size, agentId, status, null);
    }

    PageResult<TaskListItem> list(long userId, int page, int size, Long agentId, String status, String sessionId) {
        int p = normalizePage(page);
        int s = normalizeSize(size);
        LambdaQueryWrapper<Task> wrapper = Wrappers.<Task>lambdaQuery()
                .eq(Task::getUserId, userId)
                .eq(Task::getIsDeleted, 0);
        if (agentId != null) {
            wrapper.eq(Task::getAgentId, agentId);
        }
        if (StringUtils.hasText(sessionId)) {
            wrapper.eq(Task::getSessionId, sessionId.trim());
        }
        if (StringUtils.hasText(status)) {
            wrapper.eq(Task::getStatus, status);
        }
        long total = taskMapper.selectCount(wrapper);
        // 置顶优先，其次按创建时间倒序
        wrapper.orderByDesc(Task::getPinned).orderByDesc(Task::getCreatedAt);
        List<Task> tasks = taskMapper.selectList(wrapper.last(buildLimitSql(p, s)));
        // 列表页批量读取授权 ID，避免逐条查询（N+1）
        Map<Long, Long> mandateIds = taskMandateService.findMandateIds(
                tasks.stream().map(Task::getId).toList());
        // P5/V6：本页任务批量派生 stage（两次查询，避免 N+1）
        Map<Long, String> stages = taskStageService.deriveBatch(tasks);
        List<TaskListItem> records = tasks.stream().map(task -> {
            TaskListItem item = toListItem(task);
            item.setMandateId(mandateIds.get(task.getId()));
            item.setStage(stages.get(task.getId()));
            return item;
        }).toList();
        return PageResult.of(records, total, p, s);
    }

    @Override
    public TaskCreateData create(long userId, TaskCreateRequest request) {
        String inputType = normalizeInputType(request.getInputType());
        String commandMode = normalizeCommandMode(request.getCommandMode());
        String permissionMode = normalizePermissionMode(request.getPermissionMode());
        findOwnedAgent(userId, request.getAgentId());
        // V2-A2：workspace 校验/规范化必须在落库与 mandate 签发之前；失败不产生半任务/半授权。
        // 工作区选择卡：空白 = 默认工作区（本请求内懒创建一次 yyyyMMdd-HHmmss-xxxx）；
        // 非空 = 宿主 → 容器映射 + 白名单（原生选择器不绕过 allowed-roots）。
        String canonicalWorkspace = workspaceResolver()
                .resolveForCreate(request.getWorkspacePath()).normalizedPath();

        LocalDateTime now = LocalDateTime.now();
        Task task = new Task();
        task.setUserId(userId);
        String sessionId = resolveSessionId(userId, request.getSessionId());
        if (StringUtils.hasText(request.getSessionId())) {
            ensureSessionIdle(sessionId);
        }
        task.setSessionId(sessionId);
        task.setAgentId(request.getAgentId());
        task.setTitle(deriveTitle(request.getInputText()));
        task.setInputText(request.getInputText());
        task.setInputType(inputType);
        task.setCommandMode(commandMode);
        task.setPermissionMode(permissionMode);
        task.setWorkspacePath(canonicalWorkspace);
        task.setAttachments(serializeAttachments(request.getAttachments()));
        // 2026-12-13：默认任务 token 预算功能已移除（用户要求）：不再读取用户默认预算，
        // 普通请求（未显式传 token_budget）一律不设上限。
        // 2026-12-16：调用方显式传入正整数 token_budget（API/评测契约）时仍按请求生效。
        Integer explicitBudget = request.getTokenBudget();
        task.setTokenBudget(explicitBudget != null && explicitBudget > 0 ? explicitBudget : null);
        task.setStatus(STATUS_CREATED);
        task.setRetryCount(0);
        task.setCreatedAt(now);
        task.setUpdatedAt(now);
        // P5/R7：配额检查（锁 Agent 行后 COUNT）与 INSERT、Mandate 签发同一事务，避免并发超限
        TaskMandateService.Mandate mandate = taskWriteTxService.insertWithQuota(task, userId, MAX_TASKS_PER_AGENT);
        storePermissionMode(task.getId(), permissionMode);

        TaskCreateData created = new TaskCreateData(task.getId(), task.getStatus(), now);
        created.setSessionId(task.getSessionId());
        created.setMandateId(mandate.id());
        // 新建任务尚未派发：阶段恒为排队中
        created.setStage(TaskStageService.STAGE_WORKING_QUEUED);
        return created;
    }

    /**
     * 解析会话标识。
     *
     * <p>空 → 新会话（UUID）。非空 → 必须不属于其他用户：session 只是展示分组，
     * 但一旦被当成"续写目标"，别人拿到 id 就能往你的会话里塞任务，所以这里挡掉。
     * 传了一个自己还没用过的 session_id 是允许的（客户端先建会话再发第一条）。</p>
     */
    private String resolveSessionId(long userId, String sessionId) {
        if (!StringUtils.hasText(sessionId)) {
            return UUID.randomUUID().toString();
        }
        String trimmed = sessionId.trim();
        Long foreign = taskMapper.selectCount(Wrappers.<Task>lambdaQuery()
                .eq(Task::getSessionId, trimmed)
                .ne(Task::getUserId, userId));
        if (foreign != null && foreign > 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "session_id 不属于当前用户");
        }
        return trimmed;
    }

    /**
     * 转发操作许可决定。
     *
     * <p>先做归属校验再转发：Python 信任 Java 传入的 task_id，
     * 若这里不校验，任何人拿到别人的 task_id 就能替对方点"允许"。</p>
     */
    void submitPermission(long userId, long taskId, TaskPermissionRequest request) {
        if (toolPermissionService == null) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "审批服务未装配");
        }
        // V2-A1：归属校验 + 持久化 + 幂等 + 转发 Python（带 request_id/args_hash/policy_version/tool）。
        toolPermissionService.submit(userId, taskId, request);
    }

    @Override
    public List<ToolPermissionPendingData> listPendingPermissions(long taskId, String status) {
        if (toolPermissionService == null) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "审批服务未装配");
        }
        return toolPermissionService.listPending(requireLoginUserId(), taskId, status);
    }

    TaskDetail getDetail(long userId, long taskId) {
        return buildDetail(userId, taskId);
    }

    /** 立即执行（P5/R1：落库在 {@link TaskWriteTxService#prepareDispatch} 内提交，HTTP 在事务外）。 */
    @Override
    public TaskActionData execute(long userId, long taskId) {
        Task task = findOwnedTask(userId, taskId);
        if (STATUS_EXECUTING.equals(task.getStatus())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "任务已在执行中");
        }
        ensureNoActiveRun(taskId);
        if (!dispatchExecution(task, userId)) {
            // P5/V5：无并发槽 → 不建 run、不写 executing、不调 Python；状态保持 created 排队
            return new TaskActionData(taskId, STATUS_CREATED, "已进入排队");
        }
        return new TaskActionData(taskId, STATUS_EXECUTING, "已下发执行指令");
    }

    /**
     * 计划决策 / 旧版确认兼容（R-02）。
     *
     * <p><b>新路径（request.decision 非空）</b>：</p>
     * <ol>
     *   <li>状态守卫：仅 planning/waiting_input 可决策（计划已执行/终态一律拒绝）；</li>
     *   <li>陈旧校验：{@code tasks.plan_hash} 非空时，{@code expected_plan_hash} 必须一致
     *       （缺失也视为陈旧）→ {@link PlanStaleException} → HTTP 409 plan_stale；</li>
     *   <li>{@code edit}（或 approve 带 modified_steps）：先带 {@code plan_version} 乐观校验
     *       覆盖计划并重算 hash（hash/version 同源 +1），再调 Python plan-decision；</li>
     *   <li>Python 受理后：approve/edit → 条件推进 {@code executing}；
     *       reject → 条件置 {@code cancelled} + {@code error_message=user_rejected_plan}，
     *       <b>不调用 stop</b>（保留「用户拒绝计划」审计语义）。</li>
     * </ol>
     *
     * <p><b>旧路径（decision 缺省）</b>：保留 {@code confirmed/modified_steps} 语义
     * （HTTP 文本确认 / stop 取消），至少兼容 ≥2 个版本（V-6）。</p>
     */
    TaskActionData confirm(long userId, long taskId, TaskConfirmRequest request) {
        String decision = normalizePlanDecision(request.getDecision());
        if (decision == null) {
            return legacyConfirm(userId, taskId, request);
        }

        Task task = findOwnedTask(userId, taskId);
        // 计划决策只发生在计划尚未执行时；executing/终态一律拒绝（与可确认状态同口径）
        if (!CONFIRMABLE_STATUSES.contains(task.getStatus())) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "任务当前状态（" + task.getStatus() + "）不可做计划决策");
        }
        if (request.getModifiedSteps() != null && "reject".equals(decision)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "拒绝计划时不能修改计划步骤");
        }
        if ("edit".equals(decision)
                && (request.getModifiedSteps() == null || request.getModifiedSteps().isEmpty())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "edit 决策必须携带 modified_steps");
        }
        // R-02：确认前校验计划 hash；旧任务（plan_hash 为空）跳过，不回填假 hash
        verifyExpectedPlanHash(task, request.getExpectedPlanHash());

        // 恢复图前重校验授权（P5/V3）：拒绝是收口动作，不需要恢复图，保持旧取消语义不校验。
        // 放在编辑落库之前：授权已撤销时不得先写计划再 403（无半套副作用）。
        if (!"reject".equals(decision)) {
            assertActiveOrConverge(task, userId);
        }

        List<TaskPlanStep> decisionSteps = parsePlanSteps(task.getPlanSteps());
        if (request.getModifiedSteps() != null) {
            // edit 必带；approve 带 modified_steps 等价「先改后批」
            PlanEditResult edited = applyPlanEdit(userId, task, request.getModifiedSteps());
            decisionSteps = edited.steps();
            task.setPlanHash(edited.hash());
            task.setPlanVersion(edited.version());
        }

        if (planDecisionPythonClient == null) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "计划决策服务未装配");
        }
        PlanDecisionPayload payload = new PlanDecisionPayload(
                decision,
                decisionSteps,
                trimToNull(request.getInstruction()),
                StringUtils.hasText(task.getPlanHash())
                        ? task.getPlanHash()
                        : trimToNull(request.getExpectedPlanHash()),
                task.getSessionId());
        planDecisionPythonClient.submitPlanDecision(taskId, payload);

        if ("reject".equals(decision)) {
            if (!taskWriteTxService.rejectPlan(taskId, userId, USER_REJECTED_PLAN)) {
                throw new BusinessException(ResultCode.PARAM_INVALID,
                        "任务状态已变化，拒绝未生效，请刷新后重试");
            }
            return new TaskActionData(taskId, STATUS_CANCELLED, "已拒绝执行计划");
        }
        if (!taskWriteTxService.advanceStatus(taskId, userId, STATUS_EXECUTING, CONFIRMABLE_STATUSES)) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "任务状态已变化，确认未生效，请刷新后重试");
        }
        return new TaskActionData(taskId, STATUS_EXECUTING,
                "edit".equals(decision) ? "已保存修改并确认执行" : "已确认执行计划");
    }

    /**
     * 旧版确认/取消路径（decision 缺省）。
     *
     * <p><b>必须通知 Python</b>：plan 模式下编排图用 LangGraph {@code interrupt()} 真正挂起，
     * 只改数据库状态不会让它继续跑 —— 任务会永远停在 executing 却没有任何进展。
     * Python 侧的恢复通道是 {@code POST /api/v1/tasks/{task_id}/input}（12.5），
     * 内部用 {@code Command(resume=...)} 在同一 thread 上续跑。</p>
     *
     * <p>取消时调用 stop 让 Python 丢掉挂起的上下文（幂等：404 视为已无上下文）。</p>
     *
     * <p>P5/R1：本方法只做编排，不标 {@code @Transactional}（自调用会让注解失效）。
     * 计划落库与状态推进各自经 {@link TaskWriteTxService} 提交，Python 调用在事务之外。</p>
     */
    private TaskActionData legacyConfirm(long userId, long taskId, TaskConfirmRequest request) {
        Task task = findOwnedTask(userId, taskId);
        boolean confirmed = Boolean.TRUE.equals(request.getConfirmed());

        // P5/R7：状态守卫前置 —— 不可确认/已终态的任务不调 Python、不写库
        if (!(confirmed ? CONFIRMABLE_STATUSES : STOPPABLE_STATUSES).contains(task.getStatus())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, confirmed
                    ? "任务当前状态（" + task.getStatus() + "）不可确认"
                    : "任务已结束（" + task.getStatus() + "），无需取消");
        }

        // T32：确认弹窗里改过的计划先按同一套校验/状态约束落库，再续跑。
        // modified_steps 为空时完全保持改动前的行为。
        if (request.getModifiedSteps() != null) {
            if (!confirmed) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "取消计划时不能修改计划步骤");
            }
            updatePlanSteps(userId, taskId, request.getModifiedSteps());
        }

        if (confirmed) {
            // P5/V3：撤销后不得恢复图 —— 续跑前重校验授权，已撤销/缺失一律 403，且不调 Python。
            // 未撤销的授权维持原行为；取消分支（confirmed=false）不校验，保持原取消语义。
            // P5/R2：403 兜底收敛（任务仍是 waiting_input 时置 error），避免接口只能反复报错。
            assertActiveOrConverge(task, userId);
            // 先恢复图再落库：恢复失败时抛错、事务回滚，任务仍是 waiting_input，用户可重试
            pythonInternalClient.submitTaskInput(taskId, inputPayload(task.getSessionId(), CONFIRM_MESSAGE, "text"));
        } else {
            try {
                pythonInternalClient.stopTask(taskId, new TaskStopPayload(userId));
            } catch (RuntimeException ex) {
                // 与 stop 一致：Python 可能已无运行上下文（重启后内存态丢失），按已取消处理
                log.warn("取消计划时 Python 侧未找到运行上下文（task_id={}），按已取消处理", taskId, ex);
            }
        }

        // P5/R7：条件更新（WHERE status IN ...）校验影响行数，避免并发回调改写状态后被覆盖
        if (confirmed) {
            if (!taskWriteTxService.advanceStatus(taskId, userId, STATUS_EXECUTING, CONFIRMABLE_STATUSES)) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "任务状态已变化，确认未生效，请刷新后重试");
            }
            return new TaskActionData(taskId, STATUS_EXECUTING, "已确认执行计划");
        }
        if (!taskWriteTxService.advanceStatus(taskId, userId, STATUS_CANCELLED, STOPPABLE_STATUSES)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "任务状态已变化，取消未生效，请刷新后重试");
        }
        return new TaskActionData(taskId, STATUS_CANCELLED, "已取消执行计划");
    }

    /** 归一化决策值：空白 → null（旧路径）；非法值 → 400。 */
    private static String normalizePlanDecision(String decision) {
        if (!StringUtils.hasText(decision)) {
            return null;
        }
        String normalized = decision.trim().toLowerCase();
        if (!PLAN_DECISIONS.contains(normalized)) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "decision 仅支持 approve/reject/edit");
        }
        return normalized;
    }

    /**
     * 校验 expected_plan_hash 与当前计划一致（R-02）。
     *
     * <p>旧任务 {@code plan_hash} 为空时跳过（不回填假 hash）；非空时缺失也视为陈旧，
     * 防止「不传 hash 绕过确认」。失败抛 {@link PlanStaleException}（HTTP 409 + plan_stale）。</p>
     */
    private void verifyExpectedPlanHash(Task task, String expectedHash) {
        if (!StringUtils.hasText(task.getPlanHash())) {
            return;
        }
        if (!PlanHashSupport.sameHash(task.getPlanHash(), expectedHash)) {
            throw new PlanStaleException("计划已更新，请刷新后重新确认");
        }
    }

    /** 计划编辑结果（hash/version 与内容同源 +1）。 */
    private record PlanEditResult(List<TaskPlanStep> steps, String hash, int version) {
    }

    /**
     * 覆盖计划（R-02）：规范化 → 序列化 → 用**同一 JSON**算 hash → 带 plan_version 条件更新。
     *
     * <p>条件更新未命中说明计划被并发修改，抛 {@link PlanStaleException}（409），
     * 不覆盖别人的新计划。</p>
     */
    private PlanEditResult applyPlanEdit(long userId, Task task, List<TaskPlanStep> modifiedSteps) {
        List<TaskPlanStep> normalized = normalizePlanSteps(modifiedSteps);
        String json = writePlanSteps(normalized);
        String hash = PlanHashSupport.hashPlanJson(json);
        int currentVersion = task.getPlanVersion() == null ? 0 : task.getPlanVersion();
        if (!taskWriteTxService.savePlanSteps(task.getId(), userId, json, hash, currentVersion)) {
            throw new PlanStaleException("计划已被并发修改，请刷新后重新确认");
        }
        return new PlanEditResult(normalized, hash, currentVersion + 1);
    }

    private static String trimToNull(String value) {
        if (!StringUtils.hasText(value)) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    /**
     * 修改计划步骤（只保存、不触发执行；T32 / L1-P3-2）。
     *
     * <p>与 confirm 的 {@code modified_steps} 共用本方法：同一套归属/状态/格式校验，
     * 整体覆盖 {@code tasks.plan_steps}，order 重排 1..N。</p>
     */
    TaskPlanStepsData updatePlanSteps(long userId, long taskId, List<TaskPlanStep> steps) {
        Task task = findOwnedTask(userId, taskId);
        if (!PLAN_EDITABLE_STATUSES.contains(task.getStatus())) {
            throw new PlanStateConflictException(
                    "任务不在可编辑计划的状态（当前：" + task.getStatus() + "），计划已锁定");
        }
        List<TaskPlanStep> normalized = normalizePlanSteps(steps);
        String json = writePlanSteps(normalized);
        // R-02：hash 与落库 JSON 同一来源；version 条件更新防并发覆盖
        String hash = PlanHashSupport.hashPlanJson(json);
        int currentVersion = task.getPlanVersion() == null ? 0 : task.getPlanVersion();
        if (!taskWriteTxService.savePlanSteps(taskId, userId, json, hash, currentVersion)) {
            throw new PlanStateConflictException("计划已被并发修改，请刷新后重试");
        }
        return new TaskPlanStepsData(taskId, normalized, hash, currentVersion + 1);
    }

    /**
     * 校验并规范化计划步骤：非空、描述 1..500 字、工具缺省为 {@code none}，order 重排 1..N。
     *
     * <p>规则实现收敛在 {@link PlanHashSupport#canonicalSteps(List)}：回调/编辑/确认
     * 必须产出同一份规范化 JSON，hash 才能跨路径一致。</p>
     */
    private List<TaskPlanStep> normalizePlanSteps(List<TaskPlanStep> steps) {
        try {
            return PlanHashSupport.canonicalSteps(steps);
        } catch (IllegalArgumentException e) {
            throw new BusinessException(ResultCode.PARAM_INVALID, e.getMessage());
        }
    }

    private String writePlanSteps(List<TaskPlanStep> steps) {
        try {
            return objectMapper.writeValueAsString(steps);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "计划步骤序列化失败");
        }
    }

    /**
     * AA-18：请求暂停运行中任务。只有 Python 接受暂停请求后才把 Java 状态推进到 paused；
     * Python 会在下一个 ReAct turn 边界落 checkpoint，再回调 paused（重复同状态幂等）。
     */
    TaskActionData pause(long userId, long taskId) {
        Task task = findOwnedTask(userId, taskId);
        if (STATUS_PAUSED.equals(task.getStatus())) {
            return new TaskActionData(taskId, STATUS_PAUSED, "任务已暂停");
        }
        if (!Set.of(STATUS_EXECUTING, STATUS_RETRYING).contains(task.getStatus())) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "仅执行中任务可暂停（当前 " + task.getStatus() + "）");
        }
        try {
            pythonInternalClient.pauseTask(taskId);
        } catch (RuntimeException ex) {
            log.warn("Python 未接受暂停请求（task_id={}）：{}", taskId, ex.getMessage());
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "任务当前无法暂停，请稍后重试");
        }
        if (!taskWriteTxService.advanceStatus(taskId, userId, STATUS_PAUSED,
                Set.of(STATUS_EXECUTING, STATUS_RETRYING))) {
            Task latest = taskMapper.selectById(taskId);
            if (latest != null && STATUS_PAUSED.equals(latest.getStatus())) {
                return new TaskActionData(taskId, STATUS_PAUSED, "任务已暂停");
            }
            throw new BusinessException(ResultCode.PARAM_INVALID, "任务状态已变化，暂停未生效");
        }
        if (pauseReleaseSlot) {
            taskDispatchLimiter.release(taskId);
        }
        return new TaskActionData(taskId, STATUS_PAUSED, "暂停请求已生效，等待安全边界");
    }

    /**
     * AA-18：恢复暂停任务。先 CAS paused→executing 再调 Python；Python 失败则回滚 paused。
     */
    TaskActionData resume(long userId, long taskId) {
        Task task = findOwnedTask(userId, taskId);
        if (Set.of(STATUS_EXECUTING, STATUS_RETRYING).contains(task.getStatus())) {
            return new TaskActionData(taskId, task.getStatus(), "任务已在执行");
        }
        if (!STATUS_PAUSED.equals(task.getStatus())) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "仅暂停任务可恢复（当前 " + task.getStatus() + "）");
        }
        assertActiveOrConverge(task, userId);
        boolean slotAcquired = !pauseReleaseSlot || taskDispatchLimiter.tryAcquire(taskId, userId);
        if (!slotAcquired) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "并发槽已满，任务保持暂停，请稍后重试");
        }
        if (!taskWriteTxService.advanceStatus(taskId, userId, STATUS_EXECUTING,
                Set.of(STATUS_PAUSED))) {
            if (pauseReleaseSlot) {
                taskDispatchLimiter.release(taskId);
            }
            throw new BusinessException(ResultCode.PARAM_INVALID, "任务状态已变化，恢复未生效");
        }
        try {
            pythonInternalClient.resumeTask(taskId);
        } catch (RuntimeException ex) {
            taskWriteTxService.advanceStatus(taskId, userId, STATUS_PAUSED,
                    Set.of(STATUS_EXECUTING));
            if (pauseReleaseSlot) {
                taskDispatchLimiter.release(taskId);
            }
            log.warn("Python 恢复任务失败，已回滚 paused（task_id={}）：{}", taskId, ex.getMessage());
            throw new BusinessException(ResultCode.PARAM_INVALID, "恢复失败，任务仍保持暂停");
        }
        return new TaskActionData(taskId, STATUS_EXECUTING, "已从安全边界恢复执行");
    }

    /**
     * 停止（P5/R1：Python 调用在事务外，run 收口与状态写入由 {@link TaskWriteTxService} 原子提交）。
     *
     * <p>R-07 stop 确认语义（不伪造成功）：</p>
     * <ol>
     *   <li>进入时先写 {@code stop_requested_at}（"已请求"）；</li>
     *   <li>Python {@code stopTask} 成功返回后才写 {@code stop_confirmed_at}（"已确认"）；</li>
     *   <li>Python 调用抛错时只写 {@code stop_error}（"失败"），仍按既有 best-effort
     *       语义把本地状态收口为 cancelled（Python 可能已无运行上下文），
     *       但绝不写 confirmed —— 前端据此区分"已安全停止"与"请求已发/未确认"。</li>
     *   <li>H3B-J：级联后最多等 5s 观察该 run 的 Job 终态；未确认追加
     *       {@code stop_error=harness_jobs_not_confirmed}，Task 仍按 best-effort 收口。</li>
     * </ol>
     */
    TaskStopData stop(long userId, long taskId) {
        Task task = findOwnedTask(userId, taskId);
        // P5/R7：终态任务拒绝停止（乱序操作不写库、不调 Python）
        if (!STOPPABLE_STATUSES.contains(task.getStatus())) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "任务已结束（" + task.getStatus() + "），无需停止");
        }
        // R-07：先落"已请求"再调 Python；写失败说明状态被并发推进，下面 CAS 会按同一口径拒绝
        LocalDateTime requestedAt = LocalDateTime.now();
        taskWriteTxService.recordStopRequested(taskId, userId, requestedAt);

        // H3A-J：在 run 被收口前取一次 active run_id，供 Python stop 后的 Job 级联使用
        TaskRun activeRunBeforeStop = taskRunService.findActiveRun(taskId);

        LocalDateTime confirmedAt = null;
        String stopError = null;
        try {
            pythonInternalClient.stopTask(taskId, new TaskStopPayload(userId));
            // 只有 Python 明确成功返回才算"已确认停止"
            confirmedAt = LocalDateTime.now();
        } catch (RuntimeException ex) {
            // 停止是**幂等**操作：Python 侧可能已无该任务的运行上下文
            // （如服务重启后内存态丢失 → 404），此时仍应把本地状态收口为 cancelled，
            // 否则任务会永久卡在 executing。
            stopError = truncateStopError(ex.getMessage());
            log.warn("停止任务时 Python 侧未确认（task_id={}），按 best-effort 收口：{}", taskId, stopError);
        }
        // H3A-J / A5：Task stop 级联后台 Job（queued→cancelled、running→cancel_requested）。
        cancelHarnessJobsBestEffort(activeRunBeforeStop);
        // H3B-J：最多等待 stop-wait-seconds（默认 5s）观察 Job 终态；未确认只写 stop_error，
        // 仍按既有 best-effort 收口 Task（3B 不把等待失败变成新的 Task 状态）。
        boolean harnessJobsConfirmed = awaitHarnessJobsBestEffort(activeRunBeforeStop);
        if (!harnessJobsConfirmed) {
            stopError = mergeStopError(stopError, "harness_jobs_not_confirmed");
            log.warn("Task stop 后后台 Job 未确认终态（task_id={} run_id={}），写入 stop_error：{}",
                    taskId,
                    activeRunBeforeStop == null ? null : activeRunBeforeStop.getRunId(),
                    stopError);
        }
        // P5/V5：active run 立即收口并归还并发槽（不能只改 tasks.status，否则槽泄漏）
        LocalDateTime now = LocalDateTime.now();
        // P5/R7：条件更新；并发回调已把任务推进到终态时返回 false，不覆盖终态
        if (!taskWriteTxService.cancelTaskWithStop(taskId, userId, now, confirmedAt, stopError)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "任务已结束，停止指令未生效");
        }
        String message;
        if (confirmedAt != null && harnessJobsConfirmed) {
            message = "已停止执行";
        } else if (confirmedAt != null) {
            // Python 已确认但后台 Job 未确认：不声称安全停止，详情由 stop_error 说明
            message = "已停止执行，后台任务未确认结束（best-effort 收口）";
        } else {
            message = "停止请求已下发，Python 未确认（best-effort 收口）";
        }
        TaskStopData data = new TaskStopData(taskId, STATUS_CANCELLED, now, message,
                requestedAt, confirmedAt, stopError);
        data.setHumanMessage(humanStopError(stopError));
        return data;
    }

    /**
     * stop_error 的人话解释（additive）：机器码保持不变，前端可选用此字段展示。
     */
    private static String humanStopError(String stopError) {
        if (stopError == null || stopError.isBlank()) {
            return null;
        }
        if (stopError.contains("harness_jobs_not_confirmed")) {
            return "后台任务尚未确认停止，请稍后重试或查看任务详情";
        }
        return "停止请求未获确认：" + stopError;
    }

    /** stop_error 列宽 255：超长按字符截断（只影响错误摘要，不影响状态语义）。 */
    private static String truncateStopError(String message) {
        if (message == null || message.isBlank()) {
            return "Python stop 调用失败（无错误信息）";
        }
        String trimmed = message.strip();
        return trimmed.length() <= 255 ? trimmed : trimmed.substring(0, 255);
    }

    /** 合并 stop_error：已有 Python 错误时追加；合并结果仍按列宽截断。 */
    private static String mergeStopError(String existing, String extra) {
        if (existing == null || existing.isBlank()) {
            return extra;
        }
        return truncateStopError(existing + "; " + extra);
    }

    /**
     * H3A-J / A5：把该 run 下的后台 Job 级联为取消（queued→cancelled、running→cancel_requested）。
     *
     * <p><b>不阻塞 Task 收口</b>：任何异常只记日志，绝不让 stop 失败或回滚 Task 状态。
     * 纯单测（构造器实例化、字段未注入）时 {@code harnessJobService == null}，直接 no-op。</p>
     */
    private void cancelHarnessJobsBestEffort(TaskRun activeRun) {
        if (harnessJobService == null || activeRun == null
                || !StringUtils.hasText(activeRun.getRunId())) {
            return;
        }
        try {
            harnessJobService.cancelByRun(activeRun.getRunId());
        } catch (RuntimeException e) {
            log.warn("Task stop 级联 harness job 失败（不阻塞 Task 收口）：task_id={} run_id={}",
                    activeRun.getTaskId(), activeRun.getRunId(), e);
        }
    }

    /**
     * H3B-J：等待该 run 的后台 Job 全部进入终态（最多 {@code stop-wait-seconds}，默认 5s）。
     *
     * <p><b>只做观测</b>：false 只让调用方写 {@code stop_error}，不阻断/回滚 Task 收口；
     * 任何异常按「未确认」处理。纯单测未注入 {@code harnessJobService} 或没有 active run
     * 时直接视为确认（保持既有 stop 行为不变）。</p>
     */
    private boolean awaitHarnessJobsBestEffort(TaskRun activeRun) {
        if (harnessJobService == null || activeRun == null
                || !StringUtils.hasText(activeRun.getRunId())) {
            return true;
        }
        try {
            return harnessJobService.awaitRunTerminal(activeRun.getRunId());
        } catch (RuntimeException e) {
            log.warn("Task stop 等待 harness job 终态异常（按未确认处理，不阻断收口）："
                    + "task_id={} run_id={}", activeRun.getTaskId(), activeRun.getRunId(), e);
            return false;
        }
    }

    /**
     * 重新执行（失败重试 / 可恢复态重派）。
     *
     * <p>V6-J2：除 {@code status=error} 外，阶段为 {@code person/recovery} 的任务也允许重试。
     * {@code person/recovery} 覆盖两种常见情形：V6 规则 6（{@code status=executing} 但已无
     * running run）与规则 5（running run 心跳超时）。前端 Tasks 详情在 {@code person/recovery}
     * 展示「重新执行」并复用本接口。</p>
     *
     * <p><b>边界</b>：{@link #ensureNoActiveRun(long)} 仍保留。规则 5 的任务可能仍有一条
     * {@code state=pending/running} 的 run 未收口（心跳超时不等于 run 已结束），此时重试会被
     * 拒绝，需等 V2 {@code TaskRunWatchdog}（默认 90s）把 run 收口为 {@code restarted/error}
     * 后再点「重新执行」。规则 6 无 active run，可直接重试。</p>
     *
     * <p>P5/R1：{@code retry_count+1}、状态与建 run 由 {@link TaskWriteTxService#prepareRetry}
     * 同一事务提交，Python 下发在事务之外；失败走补偿。</p>
     */
    TaskRetryData retry(long userId, long taskId) {
        Task task = findOwnedTask(userId, taskId);
        String stage = taskStageService.derive(task);
        boolean retryable = STATUS_ERROR.equals(task.getStatus())
                || TaskStageService.STAGE_PERSON_RECOVERY.equals(stage);
        if (!retryable) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "仅失败（error）或可恢复（person/recovery）状态的任务可重试");
        }
        ensureNoActiveRun(taskId);
        // P5/V3：重试沿用原授权；无授权仍 403，且不得更新 retryCount/status。
        // P5/R2：撤销后的显式重试允许重新签发原授权（撤销三字段复位、scope 不变），
        // 否则 waiting_input → error 收敛后用户没有任何恢复出口。
        taskMandateService.reissue(userId, taskId);

        int currentRetryCount = task.getRetryCount() == null ? 0 : task.getRetryCount();
        // P5/V5：必须在更新 retryCount/status 之前占槽；无槽保持 error 并排队
        if (!taskDispatchLimiter.tryAcquire(taskId, userId)) {
            taskRunService.recordQueued(taskId, "{\"retry\":true}");
            log.info("并发槽已满，重试任务进入排队：task_id={} user_id={}", taskId, userId);
            return new TaskRetryData(taskId, STATUS_ERROR, currentRetryCount, "已进入排队");
        }

        int retryCount = currentRetryCount + 1;
        try {
            task.setRetryCount(retryCount);
            // R1：retry_count/status/run 同一事务落库，HTTP 在事务内不再持有
            if (!dispatchExecution(task, userId, retryCount, null)) {
                // 已持槽时不会返回排队（tryAcquire 对同一 taskId 幂等）；防御性保持一致语义
                return new TaskRetryData(taskId, STATUS_ERROR, currentRetryCount, "已进入排队");
            }
        } catch (RuntimeException ex) {
            // 状态更新或下发失败：归还本次占用的槽（dispatchExecution 内部已释放过，幂等）
            taskDispatchLimiter.release(taskId);
            throw ex;
        }
        return new TaskRetryData(taskId, STATUS_EXECUTING, retryCount, "已重新下发执行指令");
    }

    @Override
    public TaskActionData replyInput(long userId, long taskId, TaskInputRequest request) {
        Task task = findOwnedTask(userId, taskId);
        if (!STATUS_WAITING_INPUT.equals(task.getStatus())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "任务当前不在等待输入（waiting_input）状态");
        }
        // P5/V3：等待输入同样是续跑入口，撤销后不得再推进图；403 时不调 Python、不改 status。
        // P5/R2：403 兜底收敛（仍是 waiting_input 时置 error），接口调用本身即可解开悬挂。
        assertActiveOrConverge(task, userId);
        String inputType = normalizeInputType(request.getInputType());
        // P5/R7：先 CAS 到 executing 再调 Python —— 状态已被并发推进（如回调置 done）时直接拒绝，
        // 避免「Python 已续跑但 Java 状态未推进」。
        if (!taskWriteTxService.advanceStatus(taskId, userId, STATUS_EXECUTING,
                Set.of(STATUS_WAITING_INPUT))) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "任务状态已变化，未提交输入");
        }
        try {
            pythonInternalClient.submitTaskInput(taskId,
                    inputPayload(task.getSessionId(), request.getContent(), inputType));
        } catch (RuntimeException ex) {
            // 续跑失败：把状态退回 waiting_input（仅当仍是 executing）后原样抛出，用户可重试
            taskWriteTxService.advanceStatus(taskId, userId, STATUS_WAITING_INPUT,
                    Set.of(STATUS_EXECUTING));
            throw ex;
        }
        return new TaskActionData(taskId, STATUS_EXECUTING, "已提交用户输入");
    }

    /**
     * 多 Agent 编排（M1-E，阻塞 D 修复）：依据子任务描述建子任务行后派发 Python 编排。
     *
     * <p>步骤：</p>
     * <ol>
     *   <li>校验父任务归属；</li>
     *   <li>为每个子任务描述在 {@code tasks} 建行（{@code parent_task_id} = 父任务 id，
     *       即阻塞 D 要求的「{@code parent_task_id} 非空」）；</li>
     *   <li>把子任务依赖下标映射为实际 {@code task_id}，装配去重后的 Agent 配置；</li>
     *   <li>调 Python {@code POST /api/v1/tasks/supervisor} 触发编排，父任务置 executing。</li>
     * </ol>
     *
     * <p>业务表只有 Java 能写（ADR §5）：子任务行由本方法落库，Python 仅据 {@code task_id} 执行。</p>
     *
     * <p>P5/R1：先在事务外完成归属/Agent 校验与对象组装，再由
     * {@link TaskWriteTxService#prepareSupervise} 一次性提交「子任务行 + Mandate + 父子 run +
     * 父任务 executing」，最后下发 Python。任何校验失败都不会留下半套数据；下发失败走
     * {@link TaskWriteTxService#failSupervise} 显式补偿。</p>
     */
    TaskSuperviseData supervise(long userId, long taskId, TaskSuperviseRequest request) {
        Task parent = findOwnedTask(userId, taskId);
        List<SubtaskSpec> specs = request.getSubtasks();
        if (specs == null || specs.isEmpty()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "subtasks 不能为空");
        }
        // V2-A2：父/子任务与下发体统一使用 canonical workspace（在写任何行之前）。
        String canonicalWorkspace = workspacePathGuard.normalizeWorkspace(parent.getWorkspacePath());
        String defaultMode = request.getCommandMode() != null
                ? normalizeCommandMode(request.getCommandMode())
                : parent.getCommandMode();

        LocalDateTime now = LocalDateTime.now();
        Map<Long, Agent> agentCache = new LinkedHashMap<>();
        List<Task> children = new ArrayList<>(specs.size());
        List<Agent> childAgents = new ArrayList<>(specs.size());
        for (SubtaskSpec spec : specs) {
            Agent agent = resolveSubtaskAgent(userId, spec, agentCache);
            childAgents.add(agent);
            String mode = spec.getCommandMode() != null
                    ? normalizeCommandMode(spec.getCommandMode())
                    : defaultMode;
            Task child = new Task();
            child.setUserId(userId);
            // 子任务落在父任务同一个会话里，否则拆解一次会在侧栏多出 N 行
            child.setSessionId(parent.getSessionId());
            child.setAgentId(agent.getId());
            child.setTitle(deriveTitle(spec.getDescription()));
            child.setInputText(spec.getDescription());
            child.setInputType(INPUT_TYPE_TEXT);
            child.setCommandMode(mode);
            child.setWorkspacePath(canonicalWorkspace);
            child.setStatus(STATUS_CREATED);
            child.setRetryCount(0);
            child.setParentTaskId(parent.getId());
            child.setCreatedAt(now);
            child.setUpdatedAt(now);
            children.add(child);
        }

        // P5/R1：落库与状态推进一次提交（事务内），HTTP 在事务外
        TaskWriteTxService.SupervisePreparation prepared =
                taskWriteTxService.prepareSupervise(parent, userId, children);

        List<TaskSuperviseData.SubtaskItem> items = new ArrayList<>(specs.size());
        List<SubtaskDescriptorPayload> descriptors = new ArrayList<>(specs.size());
        Map<Long, AgentConfigPayload> configByAgent = new LinkedHashMap<>();
        for (int i = 0; i < specs.size(); i++) {
            SubtaskSpec spec = specs.get(i);
            Agent agent = childAgents.get(i);
            long childTaskId = prepared.childTaskIds().get(i);
            items.add(new TaskSuperviseData.SubtaskItem(childTaskId, agent.getId(), spec.getDescription()));

            SubtaskDescriptorPayload descriptor = new SubtaskDescriptorPayload();
            descriptor.setTaskId(childTaskId);
            descriptor.setRunId(prepared.childRunIds().get(i));
            descriptor.setAgentId(agent.getId());
            descriptor.setDescription(spec.getDescription());
            descriptor.setParentTaskId(parent.getId());
            descriptor.setWorkspaceId(agent.getWorkspaceId());
            descriptor.setCommandMode(spec.getCommandMode() != null
                    ? normalizeCommandMode(spec.getCommandMode())
                    : defaultMode);
            descriptor.setDependsOn(mapDependsOn(spec.getDependsOn(), prepared.childTaskIds()));
            descriptors.add(descriptor);
            if (!configByAgent.containsKey(agent.getId())) {
                configByAgent.put(agent.getId(), buildDispatchAgentConfig(userId, agent));
            }
        }

        SupervisorTaskPayload payload = new SupervisorTaskPayload();
        payload.setParentTaskId(parent.getId());
        payload.setRunId(prepared.parentRunId());
        payload.setUserId(userId);
        // 子任务已继承父任务 session（见上部 child.setSessionId），Python 据此拼 worker thread_id
        payload.setSessionId(parent.getSessionId());
        payload.setWorkspacePath(canonicalWorkspace);
        payload.setCommandMode(defaultMode);
        payload.setSubtasks(descriptors);
        payload.setAgentConfigs(new ArrayList<>(configByAgent.values()));
        payload.setReportStatus(request.getReportStatus() == null ? Boolean.TRUE : request.getReportStatus());

        try {
            pythonInternalClient.runSupervisor(payload);
        } catch (RuntimeException ex) {
            // P5/D4 + R1：下发失败时父子 run 一并收口，避免留下永久 pending 的 active run
            // （否则任务既不能重试，也会被失联看门狗反复扫到）。
            taskWriteTxService.failSupervise(parent.getId(), userId,
                    prepared.parentRunId(), prepared.childRunIds());
            log.error("多 Agent 编排下发失败：parent_task_id={}", parent.getId(), ex);
            throw ex;
        }

        log.info("多 Agent 编排已下发：parent_task_id={} 子任务数={}", parent.getId(), items.size());
        return new TaskSuperviseData(parent.getId(), items, STATUS_EXECUTING);
    }

    /**
     * 自动拆解（WB-7A Stage A）：Leader LLM 生成候选子任务方案，**零副作用**。
     *
     * <p>步骤：</p>
     * <ol>
     *   <li>校验归属（越权 404）与顶层约束（子任务不再二次拆解，400）；</li>
     *   <li>归一化 {@code max_subtasks}（2..4，缺省 3）与 {@code instruction}（≤500 字）；</li>
     *   <li>按当前用户归属/未删除组装 Agent 简目（id/name/description/skills）——
     *       <b>不带</b> API key、system_prompt、工作区文件内容；</li>
     *   <li>转发 Python {@code POST /api/v1/tasks/decompose}（内部 key 通道），
     *       失败按 400/422/502 抛 {@link PythonDecomposeException}。</li>
     * </ol>
     *
     * <p>本方法只读：不建子任务行、不建 run/mandate、不改任务状态、不调
     * {@code /tasks/supervisor}（Q-D2；用户确认后前端才调既有 supervise）。</p>
     */
    TaskDecomposeData decompose(long userId, long taskId, TaskDecomposeRequest request) {
        Task parent = findOwnedTask(userId, taskId);
        if (parent.getParentTaskId() != null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "仅顶层任务支持自动拆解");
        }
        int maxSubtasks = normalizeDecomposeMaxSubtasks(
                request == null ? null : request.getMaxSubtasks());
        String instruction = normalizeDecomposeInstruction(
                request == null ? null : request.getInstruction());

        List<Agent> agents = agentMapper.selectList(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getUserId, userId)
                .eq(Agent::getIsDeleted, false)
                .orderByAsc(Agent::getId));
        if (agents == null || agents.isEmpty()) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "当前没有可用 Agent，请先创建 Agent 后再自动拆解");
        }

        List<DecomposeAgentPayload> catalog = new ArrayList<>(agents.size());
        for (Agent agent : agents) {
            List<String> tools = agentConfigAssembler.loadToolRefs(agent.getId()).stream()
                    .map(AgentToolRef::getToolCode)
                    .filter(StringUtils::hasText)
                    .toList();
            DecomposeAgentPayload item = new DecomposeAgentPayload(
                    agent.getId(), agent.getName(), agent.getRoleDescription(), tools);
            catalog.add(item);
        }

        DecomposeTaskPayload payload = new DecomposeTaskPayload();
        payload.setParentTaskId(parent.getId());
        payload.setUserId(userId);
        payload.setInputText(parent.getInputText());
        payload.setWorkspacePath(workspacePathGuard.normalizeWorkspace(parent.getWorkspacePath()));
        payload.setMaxSubtasks(maxSubtasks);
        payload.setInstruction(instruction);
        payload.setAgents(catalog);

        DecomposeTaskResult result = pythonInternalClient.decomposeTask(payload);
        if (result == null || result.getSubtasks() == null || result.getSubtasks().isEmpty()) {
            throw new PythonDecomposeException(502, ResultCode.INTERNAL_ERROR.getCode(),
                    "自动拆解服务返回空方案，请重试或手工填写子任务");
        }

        List<TaskDecomposeData.SubtaskItem> items = new ArrayList<>(result.getSubtasks().size());
        for (DecomposeSubtaskPayload subtask : result.getSubtasks()) {
            items.add(new TaskDecomposeData.SubtaskItem(
                    subtask.getAgentId(),
                    subtask.getDescription(),
                    subtask.getDependsOn() == null ? List.of() : subtask.getDependsOn(),
                    subtask.getReason() == null ? "" : subtask.getReason()));
        }
        log.info("自动拆解完成：task_id={} user_id={} subtasks={} max_subtasks={}",
                taskId, userId, items.size(), maxSubtasks);
        return new TaskDecomposeData(items);
    }

    /** 归一化自动拆解上限：缺省 3，越界抛 400（冻结码 40001）。 */
    private static int normalizeDecomposeMaxSubtasks(Integer value) {
        int max = value == null ? DECOMPOSE_DEFAULT_SUBTASKS : value;
        if (max < DECOMPOSE_MIN_SUBTASKS || max > DECOMPOSE_MAX_SUBTASKS) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "max_subtasks 必须在 2..4 之间");
        }
        return max;
    }

    /** 归一化补充要求：去首尾空白，≤500 字；空值按无补充要求处理。 */
    private static String normalizeDecomposeInstruction(String value) {
        if (value == null) {
            return "";
        }
        String text = value.strip();
        if (text.length() > DECOMPOSE_INSTRUCTION_MAX_LENGTH) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "instruction 不能超过 500 字");
        }
        return text;
    }

    // ---------------------------------------------------------------------
    // 任务管理（侧边栏右键菜单，2026-10-17）
    // ---------------------------------------------------------------------

    @Override
    public TaskDetail updateTask(long taskId, TaskUpdateRequest request) {
        return updateTask(requireLoginUserId(), taskId, request);
    }

    @Override
    public void deleteTask(long taskId) {
        deleteTask(requireLoginUserId(), taskId);
    }

    @Transactional
    TaskDetail updateTask(long userId, long taskId, TaskUpdateRequest request) {
        Task task = findOwnedTask(userId, taskId);

        boolean changed = false;
        var update = Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .set(Task::getUpdatedAt, LocalDateTime.now());

        if (request.getTitle() != null) {
            String title = request.getTitle().strip();
            if (title.isEmpty()) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "任务标题不能为空");
            }
            if (title.length() > TITLE_MAX_LENGTH) {
                title = title.substring(0, TITLE_MAX_LENGTH);
            }
            update.set(Task::getTitle, title);
            changed = true;
        }
        if (request.getPinned() != null) {
            update.set(Task::getPinned, request.getPinned() ? 1 : 0);
            changed = true;
        }
        // 2026-12-13：token 预算功能已移除，更新接口不再接受预算修改（请求字段忽略）。
        if (changed) {
            taskMapper.update(null, update);
        }
        return buildDetail(userId, taskId);
    }

    /** 预算只在「还没下发」或「已经停下」时可改：这两态的下一轮执行会重新读库。 */
    private boolean isBudgetMutable(String status) {
        return STATUS_CREATED.equals(status) || TERMINAL_STATUSES.contains(status);
    }

    /**
     * 软删除：仅置标记，保留任务/步骤/对话数据以便追溯（P5/R9）。
     *
     * <p>删除不等于「什么都不做」：未终态任务若还有 active run，必须一并收口并归还并发槽，
     * 否则 Python 继续执行、run 心跳永不失效，槽位被永久占用（Backlog B2）。
     * Python 停止是 best-effort，与 {@code stop} 一致：404 视为已无运行上下文。</p>
     */
    void deleteTask(long userId, long taskId) {
        Task task = findOwnedTask(userId, taskId);
        if (STOPPABLE_STATUSES.contains(task.getStatus())) {
            try {
                pythonInternalClient.stopTask(taskId, new TaskStopPayload(userId));
            } catch (RuntimeException ex) {
                log.warn("删除任务时 Python 侧未找到运行上下文（task_id={}），按已停止处理", taskId, ex);
            }
        }
        taskWriteTxService.deleteTask(taskId, userId);
        log.info("任务已软删除：task_id={} user_id={}", taskId, userId);
    }

    @Override
    public MandateRevokeResult revokeMandate(long taskId, TaskMandateRevokeRequest request) {
        return revokeMandate(requireLoginUserId(), taskId,
                request == null ? null : request.getReason());
    }

    /** 撤销授权（仅所有者）：只写 Mandate 撤销字段与 task_events，不硬停 run（T0-3b）。 */
    MandateRevokeResult revokeMandate(long userId, long taskId, String reason) {
        LocalDateTime revokedAt = taskMandateService.revoke(userId, taskId, reason);
        // P5/R2：撤销必须给出任务出口。waiting_input 不在看门狗原扫描范围，而 confirm/replyInput
        // 又会被 403 拦截；无运行中工作可收尾时立即收敛 error，避免任务永久悬挂。
        convergeAfterRevoke(userId, taskId);
        // V3-P：撤销事务提交后 best-effort 通知 Python 在安全点重校验（T0-3b，不硬停）。
        // 通知失败只 WARN，不得回滚已提交的撤销、也不得让撤销接口报错。
        // 幂等重撤（已撤销）同样通知：Python 侧仍需感知以停止继续推进。
        try {
            pythonInternalClient.notifyMandateRevoked(taskId, reason);
        } catch (RuntimeException ex) {
            log.warn("推送 Mandate 撤销通知失败（task_id={}），撤销已生效", taskId, ex);
        }
        return new MandateRevokeResult(taskId, revokedAt);
    }

    /**
     * 撤销后的立即收敛判定（P5/R2）。
     *
     * <p>{@code created}/{@code waiting_input} 没有可收尾的运行中工作（挂起的图不会因撤销自行结束）
     * → 立即收敛；{@code planning}/{@code executing} 只有在没有 active run（Python 未运行或 run
     * 已收尾）时才立即收敛，否则交给 Python 安全点，超阈值由 {@link TaskWatchdog} 兜底。</p>
     */
    private void convergeAfterRevoke(long userId, long taskId) {
        Task task = findOwnedTask(userId, taskId);
        String status = task.getStatus();
        boolean idle = taskRunService.findActiveRun(taskId) == null;
        boolean converge = STATUS_CREATED.equals(status)
                || STATUS_WAITING_INPUT.equals(status)
                || STATUS_PAUSED.equals(status)
                || ((STATUS_PLANNING.equals(status) || STATUS_EXECUTING.equals(status)) && idle);
        if (!converge || !taskWriteTxService.convergeRevokedTask(taskId, userId, TaskMandateService.REVOKED_MESSAGE)) {
            return;
        }
        log.warn("任务授权撤销后已收敛为 error：task_id={} 原状态={}", taskId, status);
        if (!STATUS_WAITING_INPUT.equals(status) && !STATUS_PAUSED.equals(status)) {
            return;
        }
        // 挂起的图不会自行退出，且 Python 仍占用 task_id（内存态 _running_tasks）；
        // 不释放则 /retry 下发会被 Python 以「任务已在运行中」拒绝，撤销后的出口仍不成立。
        try {
            pythonInternalClient.stopTask(taskId, new TaskStopPayload(userId));
        } catch (RuntimeException ex) {
            log.warn("释放 Python 挂起上下文失败（task_id={}），任务已收敛为 error", taskId, ex);
        }
    }

    /** 撤销兜底（P5/R2）：confirm/replyInput 因撤销返回 403 时，顺手把仍是 waiting_input 的任务收敛 error。 */
    private void assertActiveOrConverge(Task task, long userId) {
        try {
            taskMandateService.assertActive(task.getId());
        } catch (BusinessException ex) {
            if (ex.getCode() == ResultCode.FORBIDDEN.getCode()
                    && STATUS_WAITING_INPUT.equals(task.getStatus())) {
                taskWriteTxService.convergeRevokedTask(task.getId(), userId, TaskMandateService.REVOKED_MESSAGE);
            }
            throw ex;
        }
    }

    /** 解析并缓存子任务执行 Agent（校验归属；{@code agent_id} 为空抛参数错误）。 */
    private Agent resolveSubtaskAgent(long userId, SubtaskSpec spec, Map<Long, Agent> cache) {
        Long agentId = spec.getAgentId();
        if (agentId == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "子任务 agent_id 不能为空");
        }
        return cache.computeIfAbsent(agentId, id -> findOwnedAgent(userId, id));
    }

    /** 把「本请求内子任务下标」依赖映射为实际 {@code task_id}；下标越界抛参数错误。 */
    private List<Long> mapDependsOn(List<Integer> indices, List<Long> createdIds) {
        if (indices == null || indices.isEmpty()) {
            return List.of();
        }
        List<Long> mapped = new ArrayList<>(indices.size());
        for (Integer index : indices) {
            if (index == null || index < 0 || index >= createdIds.size()) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "subtasks.depends_on 下标越界");
            }
            mapped.add(createdIds.get(index));
        }
        return mapped;
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    /** 组装用户输入下发体：P4.5 起必须携带 {@code session_id}，Python 才能复用同一 thread。 */
    private static TaskInputPayload inputPayload(String sessionId, String content, String inputType) {
        TaskInputPayload payload = new TaskInputPayload(content, inputType);
        payload.setSessionId(sessionId);
        return payload;
    }

    /**
     * 组装下发请求并调用 Python，随后更新任务状态并写入初始步骤。
     *
     * <p>P5/V2 顺序修正（修 baseline-runtime.md §4 分支 9 的竞态）：
     * <ol>
     *   <li>先创建 {@code task_runs}（state=pending）并取 {@code run_id}；</li>
     *   <li>把 {@code status=executing} 写到<b>调 Python 之前</b>（条件更新：终态不覆盖）；</li>
     *   <li>再调 Python 下发。回调只会把状态推进到终态，不会像旧实现那样被后写的
     *       executing 覆盖；</li>
     *   <li>Python 调用失败时把 run 收口为 {@code ended_reason='error'}、任务置 error，
     *       不留永久 executing / pending run。</li>
     * </ol>
     *
     * <p>P5/V5 顺序：授权校验 → 占并发槽 → 建 run → 写 executing → 下发。
     * 无槽时写 {@code task_events(queued)} 并返回 {@code false}，<b>不</b>创建 run、
     * <b>不</b>写 executing、<b>不</b>调 Python；占槽后任何失败都归还槽。</p>
     *
     * <p>P5/R1：建 run 与写 executing（重试时还有 retry_count/retrying）由
     * {@link TaskWriteTxService#prepareDispatch}/{@link TaskWriteTxService#prepareRetry}
     * 在同一事务内提交；{@code executeTask} 的 HTTP 调用不在事务内，
     * 失败由 {@link TaskWriteTxService#failDispatch} 显式补偿。</p>
     *
     * @param retryCount     非空表示重试派发（写 retry_count+1 与 retrying）
     * @param expectedStatus 非空时重试状态更新带前置状态条件（排队补位只接受 error）
     * @return {@code true}=已下发；{@code false}=无并发槽或前置状态已变，任务保持原状态排队
     */
    private boolean dispatchExecution(Task task, long userId) {
        return dispatchExecution(task, userId, null, null);
    }

    private boolean dispatchExecution(Task task, long userId, Integer retryCount, String expectedStatus) {
        // P5/V3：无授权/已撤销 → 403，且不得创建 run（必须在 startRun 之前）
        TaskMandateService.Mandate mandate = taskMandateService.assertActive(task.getId());
        // V2-A2：旧任务的 lazy 复核——workspace 与不可变 mandate scope 都必须可规范化且一致。
        String canonicalWorkspace = workspacePathGuard.normalizeWorkspace(task.getWorkspacePath());
        String canonicalMandateWorkspace;
        try {
            Object scopeWorkspace = mandate.scope() == null ? null : mandate.scope().get("workspace_path");
            canonicalMandateWorkspace = workspacePathGuard.normalizeWorkspace(
                    scopeWorkspace == null ? null : String.valueOf(scopeWorkspace));
        } catch (BusinessException ex) {
            throw new BusinessException(ResultCode.FORBIDDEN, "任务授权中的工作区不可用，拒绝派发");
        }
        if (!workspacePathGuard.sameCanonical(canonicalWorkspace, canonicalMandateWorkspace)) {
            throw new BusinessException(ResultCode.FORBIDDEN, "任务工作区与授权不一致，拒绝派发");
        }

        // R-10J：parent_task_id additive 下发（不伪造）。子任务才携带；父必须存在且为顶层。
        // 校验在占槽之前，避免非法父子关系占用并发槽。
        Long parentTaskId = resolveDispatchParentTaskId(task);

        // P5/V5：先占槽；无槽直接排队，不产生任何副作用（除 queued 审计事件）
        if (!taskDispatchLimiter.tryAcquire(task.getId(), userId)) {
            taskRunService.recordQueued(task.getId(), "{\"reason\":\"no_slot\"}");
            log.info("并发槽已满，任务进入排队：task_id={} user_id={}", task.getId(), userId);
            return false;
        }

        LocalDateTime now = LocalDateTime.now();
        String dispatchedRunId = null;
        try {
            Agent agent = findOwnedAgent(userId, task.getAgentId());
            Model model = AgentModelResolver.resolveForDispatch(modelMapper, userId, agent);
            ApiKey apiKey = loadOwnedApiKey(userId, model != null ? model.getApiKeyId() : agent.getApiKeyId());
            if (apiKey == null) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "Agent 绑定的 API Key 不存在或不属于当前用户");
            }
            String plainKey = aesUtils.decrypt(apiKey.getEncryptedKey());
            AgentConfigPayload config = agentConfigAssembler.assemble(agent, apiKey, model);
            config.setApiKey(plainKey);

            TaskExecutePayload payload = new TaskExecutePayload();
            payload.setTaskId(task.getId());
            payload.setParentTaskId(parentTaskId);
            payload.setRetryCount(task.getRetryCount() == null ? 0 : task.getRetryCount());
            payload.setAgentId(task.getAgentId());
            payload.setUserId(userId);
            payload.setSessionId(task.getSessionId());
            payload.setAgentConfig(config);
            payload.setInputText(task.getInputText());
            payload.setAttachments(parseAttachments(task.getAttachments()));
            payload.setCommandMode(task.getCommandMode());
            payload.setWorkspacePath(canonicalWorkspace);
            List<String> resolvedWorkspacePaths = resolveTaskWorkspacePaths(task, canonicalWorkspace);
            payload.setWorkspacePaths(resolvedWorkspacePaths);
            config.setWorkspacePaths(resolvedWorkspacePaths);
            payload.setPermissionMode(task.getPermissionMode() != null
                    ? task.getPermissionMode()
                    : loadPermissionMode(task.getId()));
            payload.setTokenBudget(task.getTokenBudget());
            payload.setMandate(new TaskMandatePayload(
                    mandate.id(), mandate.scope(), mandate.policyVersion()));

            // ① R1：run 真源 + executing（+重试字段）同一事务提交；重复派发由 startRun 拒绝
            TaskWriteTxService.DispatchPreparation prepared = retryCount == null
                    ? taskWriteTxService.prepareDispatch(task, userId)
                    : taskWriteTxService.prepareRetry(task, userId, retryCount, expectedStatus);
            if (prepared == null) {
                // 前置状态已被并发修改，且本事务未写任何行
                taskDispatchLimiter.release(task.getId());
                return false;
            }
            payload.setRunId(prepared.runId());
            dispatchedRunId = prepared.runId();

            // ② 下发（事务外）
            try {
                pythonInternalClient.executeTask(payload);
            } catch (RuntimeException ex) {
                String message = truncateError(ex.getMessage());
                taskWriteTxService.failDispatch(task.getId(), userId, prepared.runId(), message);
                throw ex;
            }
        } catch (RuntimeException ex) {
            // 占槽后的任何失败（API Key / startRun / 状态更新 / 下发）都要归还槽，
            // 否则任务永远排不到；markEnded 已释放过时这里是幂等 no-op。
            taskDispatchLimiter.release(task.getId());
            throw ex;
        }

        recordInitialStep(task.getId(), dispatchedRunId, now);
        return true;
    }

    /** LA-13：任务工作区集合 = 主工作区 + 会话继承的非主文件夹（去重、保持顺序）。 */
    private List<String> resolveTaskWorkspacePaths(Task task, String canonicalWorkspace) {
        java.util.LinkedHashSet<String> paths = new java.util.LinkedHashSet<>();
        if (canonicalWorkspace != null && !canonicalWorkspace.isBlank()) {
            paths.add(canonicalWorkspace);
        }
        if (sessionMapper != null && task != null && task.getSessionId() != null
                && !task.getSessionId().isBlank()) {
            try {
                com.verbot.session.entity.Session session = sessionMapper.selectById(task.getSessionId());
                String raw = session == null ? null : session.getExtraWorkspacePaths();
                if (raw != null && !raw.isBlank()) {
                    List<?> extras = objectMapper.readValue(raw, List.class);
                    for (Object item : extras) {
                        if (item == null) {
                            continue;
                        }
                        String path = String.valueOf(item).trim();
                        if (!path.isEmpty()) {
                            paths.add(path);
                        }
                    }
                }
            } catch (RuntimeException e) {
                log.warn("读取会话附加工作区失败（回退单工作区）：task_id={} error={}",
                        task.getId(), e.getClass().getSimpleName());
            }
        }
        return new ArrayList<>(paths);
    }

    /**
     * 排队补位（P5/V5，供 {@code TaskDispatchQueueScanner} 调用）。
     *
     * <p>无登录态：task_id 来自 {@code task_events(queued)}，不做用户鉴权，但仍逐项校验：
     * 任务存在且未删除、状态为 {@code created}（新任务）或 {@code error}（重试）、
     * 无 active run、授权有效、同一会话没有其他未结束的顶层任务
     * （{@code ensureSessionIdle} 语义不变：排队的新任务仍不能与同会话任务并行）。</p>
     *
     * <p>重试排队补位时会补记 {@code retry_count+1} 与 {@code status=retrying}，
     * 与 {@link #retry(long, long)} 有槽路径保持一致。</p>
     *
     * <p><b>重试路径必须先占槽再改状态</b>：若先把 status 改成 {@code retrying} 再发现无槽，
     * 任务会停在一个扫描器不认（只扫 {@code created}/{@code error}）的状态，永久不再补位。
     * 因此无槽时直接返回，任务保持 {@code error} + 已有 {@code queued} 事件，下一轮再试。</p>
     *
     * <p>P5/R1：本方法不再整段持有事务（原注解是自调用陷阱，且会把 HTTP 包进事务）。
     * 重试分支的 retry_count/状态与 run 由 {@link TaskWriteTxService#prepareRetry} 原子提交。</p>
     *
     * @return {@code true}=已下发；{@code false}=条件不满足（保持排队，下一轮再试）
     */
    boolean dispatchQueuedTask(long taskId) {
        Task task = taskMapper.selectOne(Wrappers.<Task>lambdaQuery()
                .eq(Task::getId, taskId)
                .eq(Task::getIsDeleted, 0)
                .last("LIMIT 1"));
        if (task == null) {
            log.warn("排队补位跳过：task_id={} 不存在或已删除", taskId);
            return false;
        }
        boolean queuedRetry = STATUS_ERROR.equals(task.getStatus());
        if (!STATUS_CREATED.equals(task.getStatus()) && !queuedRetry) {
            log.debug("排队补位跳过：task_id={} status={}", taskId, task.getStatus());
            return false;
        }
        if (taskRunService.findActiveRun(taskId) != null) {
            log.debug("排队补位跳过：task_id={} 已有 active run", taskId);
            return false;
        }
        if (!isSessionIdle(task.getSessionId(), taskId)) {
            // D56/ensureSessionIdle：排队的新任务仍受「同一会话一个未结束顶层任务」约束
            log.debug("排队补位跳过：task_id={} 会话内仍有未结束任务", taskId);
            return false;
        }

        if (queuedRetry) {
            // 先占槽：无槽时保持 error（扫描器本轮/下一轮仍能选中），不得先改 retrying
            if (!taskDispatchLimiter.tryAcquire(taskId, task.getUserId())) {
                log.debug("排队重试补位跳过：task_id={} 无并发槽", taskId);
                return false;
            }
            try {
                int retryCount = (task.getRetryCount() == null ? 0 : task.getRetryCount()) + 1;
                task.setRetryCount(retryCount);
                // R1：retry_count/retrying 与 run 同一事务；前置状态已变时 prepared=null
                boolean dispatched = dispatchExecution(task, task.getUserId(), retryCount, STATUS_ERROR);
                if (!dispatched) {
                    // 条件不满足（已被并发修改）或无槽：归还槽并保持 error，下一轮再补位
                    taskDispatchLimiter.release(taskId);
                }
                return dispatched;
            } catch (RuntimeException ex) {
                // 状态更新/下发失败：归还槽（dispatchExecution 内部也可能已释放，幂等）
                taskDispatchLimiter.release(taskId);
                throw ex;
            }
        }
        return dispatchExecution(task, task.getUserId());
    }

    /** 同一任务已有 pending/running 的 run 时拒绝再次派发（P5/V2）。 */
    private void ensureNoActiveRun(long taskId) {
        TaskRun active = taskRunService.findActiveRun(taskId);
        if (active != null) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "任务已有进行中的运行（run_id=" + active.getRunId() + "），请等待结束或重试");
        }
    }

    /**
     * R-10J：解析下发用 {@code parent_task_id}（契约 additive，最小校验、不伪造）。
     *
     * <p>只有任务行本身确有父时才下发；父必须同时满足：在 {@code tasks} 中存在、未软删、
     * 属于同一用户、自身是顶层任务（保证嵌套深度 ≤2）。任一不满足即拒绝派发（40001），
     * 不静默省略父 ID —— 数据不一致时继续执行会把子任务当成顶层任务，语义失真。</p>
     *
     * @return 合法父任务 ID；顶层任务返回 {@code null}（旧请求行为不变）
     * @throws BusinessException 父不存在/已删除/跨用户/深度超过 2
     */
    private Long resolveDispatchParentTaskId(Task task) {
        Long parentTaskId = task.getParentTaskId();
        if (parentTaskId == null) {
            return null;
        }
        if (Objects.equals(parentTaskId, task.getId())) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "parent_task_id 非法：不能指向任务自身");
        }
        Task parent = taskMapper.selectById(parentTaskId);
        if (parent == null || Integer.valueOf(1).equals(parent.getIsDeleted())) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "parent_task_id 非法：父任务不存在或已删除（" + parentTaskId + "）");
        }
        if (!Objects.equals(parent.getUserId(), task.getUserId())) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "parent_task_id 非法：父任务不属于当前用户（" + parentTaskId + "）");
        }
        if (parent.getParentTaskId() != null) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "parent_task_id 非法：嵌套深度超过 2（" + parentTaskId + "）");
        }
        return parentTaskId;
    }

    private static String truncateError(String message) {
        if (message == null) {
            return "下发执行失败";
        }
        return message.length() <= 500 ? message : message.substring(0, 500);
    }

    /**
     * 写入初始占位步骤（R-07：带 run 维度，步骤序号在本次 run 内从 1 重新计数）。
     *
     * <p>历史/无 run 的旧协议（{@code runId=null}）仍按 {@code run_id IS NULL} 归组，
     * 保持与旧行为一致；新派发必须有 run_id，否则不同 run 的 step_order 会互相覆盖。</p>
     */
    private void recordInitialStep(long taskId, String runId, LocalDateTime now) {
        LambdaQueryWrapper<TaskStep> countQuery = Wrappers.<TaskStep>lambdaQuery()
                .eq(TaskStep::getTaskId, taskId);
        if (runId == null) {
            countQuery.isNull(TaskStep::getRunId);
        } else {
            countQuery.eq(TaskStep::getRunId, runId);
        }
        Integer existing = Math.toIntExact(taskStepMapper.selectCount(countQuery));
        TaskStep step = new TaskStep();
        step.setTaskId(taskId);
        step.setRunId(runId);
        step.setStepOrder(existing + 1);
        step.setDescription("任务已下发执行");
        step.setStepType(STEP_TYPE_ACTION);
        step.setStatus(STATUS_EXECUTING);
        step.setStartedAt(now);
        step.setCreatedAt(now);
        step.setUpdatedAt(now);
        taskStepMapper.insert(step);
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
            throw new BusinessException(ResultCode.NOT_FOUND);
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

    /**
     * 装配派发用 Agent 配置（多 Agent 编排路径）：解析模型 → 归属 Key → 解密 Key。
     *
     * <p>与单任务派发同口径；Key 缺失时仍下发配置（Python 回落全局），不在此处吞掉
     * 模型被删/停用的显式错误。</p>
     */
    private AgentConfigPayload buildDispatchAgentConfig(long userId, Agent agent) {
        Model model = AgentModelResolver.resolveForDispatch(modelMapper, userId, agent);
        ApiKey apiKey = loadOwnedApiKey(userId, model != null ? model.getApiKeyId() : agent.getApiKeyId());
        AgentConfigPayload config = agentConfigAssembler.assemble(agent, apiKey, model);
        if (apiKey != null) {
            config.setApiKey(aesUtils.decrypt(apiKey.getEncryptedKey()));
        }
        return config;
    }

    /**
     * 同一会话内只允许存在一个未结束的顶层任务。
     *
     * <p>P4.5 §7.1 起主图 {@code thread_id} 直接等于 {@code session_id}（挂起态的续写
     * 必须回到同一个 thread，不能按 task 拆分）。因此同一会话并发两个顶层任务会写同一份
     * checkpoint：后一个覆盖前一个的挂起点，续写时 LangGraph 找不到断点会从 START 静默重跑。
     * 这里与 {@code /sessions/{id}/messages} 保持同一口径直接拒绝。子任务不算：它们走
     * {@code {session_id}:{task_id}} 的 worker thread，不共用主图 checkpoint。</p>
     */
    private void ensureSessionIdle(String sessionId) {
        if (!isSessionIdle(sessionId, null)) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "该会话有任务正在进行，请等待完成或先回复当前任务");
        }
    }

    /**
     * 会话是否空闲（P5/V5 抽出，供排队补位复用）。
     *
     * @param excludeTaskId 需要排除的任务（排队补位时排除任务自身，否则永远判定为忙）
     */
    private boolean isSessionIdle(String sessionId, Long excludeTaskId) {
        if (!StringUtils.hasText(sessionId)) {
            return true;
        }
        LambdaQueryWrapper<Task> wrapper = Wrappers.<Task>lambdaQuery()
                .eq(Task::getSessionId, sessionId)
                .isNull(Task::getParentTaskId)
                .notIn(Task::getStatus, TERMINAL_STATUSES);
        if (excludeTaskId != null) {
            wrapper.ne(Task::getId, excludeTaskId);
        }
        Long active = taskMapper.selectCount(wrapper);
        return active == null || active == 0;
    }

    private TaskDetail buildDetail(long userId, long taskId) {
        Task task = findOwnedTask(userId, taskId);
        TaskDetail detail = new TaskDetail();
        detail.setId(task.getId());
        detail.setAgentId(task.getAgentId());
        detail.setTitle(task.getTitle());
        detail.setInputText(task.getInputText());
        detail.setInputType(task.getInputType());
        detail.setCommandMode(task.getCommandMode());
        detail.setPermissionMode(task.getPermissionMode() != null
                ? task.getPermissionMode()
                : loadPermissionMode(task.getId()));
        detail.setStatus(task.getStatus());
        detail.setSessionId(task.getSessionId());
        detail.setWorkspacePath(task.getWorkspacePath());
        detail.setAttachments(parseAttachments(task.getAttachments()));
        detail.setResultSummary(task.getResultSummary());
        detail.setErrorMessage(task.getErrorMessage());
        // R-07：stop 请求/确认/失败三字段（旧客户端忽略；前端只在 confirmed 显示"已安全停止"）
        detail.setStopRequestedAt(task.getStopRequestedAt());
        detail.setStopConfirmedAt(task.getStopConfirmedAt());
        detail.setStopError(task.getStopError());
        detail.setRetryCount(task.getRetryCount());
        detail.setPinned(task.getPinned());
        detail.setParentTaskId(task.getParentTaskId());
        detail.setStartedAt(task.getStartedAt());
        detail.setCompletedAt(task.getCompletedAt());
        detail.setSteps(loadSteps(taskId));
        detail.setPlanSteps(parsePlanSteps(task.getPlanSteps()));
        // R-02：计划 hash/version + 计划 vs 实际对账（按 run 读 task_plan_steps）
        detail.setPlanHash(task.getPlanHash());
        detail.setPlanVersion(task.getPlanVersion() == null ? 0 : task.getPlanVersion());
        detail.setPlanProgress(loadPlanProgress(task));
        detail.setTokenBudget(task.getTokenBudget());
        detail.setTokensUsed(tokensUsed(taskId));
        detail.setBudgetExceeded(Boolean.TRUE.equals(task.getBudgetExceeded()));
        TaskMandateService.Mandate mandate = taskMandateService.findByTaskId(taskId);
        detail.setMandateId(mandate == null ? null : mandate.id());
        // P5/V6：详情单条派生（复用上面已查的 Mandate，避免重复查询）
        TaskRun activeRun = taskRunService.findActiveRun(taskId);
        detail.setStage(taskStageService.derive(task, activeRun, mandate != null && mandate.active()));
        return detail;
    }

    /** 用户设置里的默认预算（无设置/未配置时返回 null）。 */
    /**
     * 本任务已消耗 token（input + output）。
     *
     * <p>没有用量记录时返回 0 而不是 null：前端进度条要能直接除，不该自己判空。</p>
     */
    private long tokensUsed(long taskId) {
        Long used = jdbcTemplate.queryForObject(
                "SELECT COALESCE(SUM(input_tokens + output_tokens), 0) FROM llm_usage WHERE task_id = ?",
                Long.class, taskId);
        return used == null ? 0L : used;
    }

    private List<TaskStepData> loadSteps(long taskId) {
        List<TaskStep> steps = taskStepMapper.selectList(Wrappers.<TaskStep>lambdaQuery()
                .eq(TaskStep::getTaskId, taskId)
                .orderByAsc(TaskStep::getStepOrder));
        return steps.stream().map(this::toStepData).toList();
    }

    /**
     * 读取「计划 vs 实际」对账（R-02）。
     *
     * <p>数据源 {@code task_plan_steps}（Python 执行期 best-effort 写、Java 只读），
     * **按 run 读取**：优先 active run，否则取最近更新过的 run；无计划或无对账行返回
     * {@code null} —— 前端此时只展示计划，不伪造进度（V-7）。</p>
     *
     * <p>进度按实际状态计算：{@code (done+skipped+failed)/total}，extra 不计入总数，
     * 避免「计划 2 步、实际 1 步」被显示成 1/1 100%。</p>
     */
    private TaskPlanProgressData loadPlanProgress(Task task) {
        if (!StringUtils.hasText(task.getPlanSteps()) && !StringUtils.hasText(task.getPlanHash())) {
            return null;
        }
        String runId = null;
        TaskRun activeRun = taskRunService.findActiveRun(task.getId());
        if (activeRun != null) {
            runId = activeRun.getRunId();
        } else {
            List<String> latest = jdbcTemplate.queryForList(
                    "SELECT run_id FROM task_plan_steps"
                            + " WHERE task_id = ? AND run_id IS NOT NULL"
                            + " ORDER BY updated_at DESC, id DESC LIMIT 1",
                    String.class, task.getId());
            if (latest != null && !latest.isEmpty()) {
                runId = latest.get(0);
            }
        }
        List<Map<String, Object>> rows = runId == null
                ? jdbcTemplate.queryForList(
                        "SELECT step_order, description, tool, status, evidence_step_order"
                                + " FROM task_plan_steps WHERE task_id = ? AND run_id IS NULL"
                                + " ORDER BY step_order", task.getId())
                : jdbcTemplate.queryForList(
                        "SELECT step_order, description, tool, status, evidence_step_order"
                                + " FROM task_plan_steps WHERE task_id = ? AND run_id = ?"
                                + " ORDER BY step_order", task.getId(), runId);
        return buildPlanProgress(runId, rows);
    }

    /**
     * 把 {@code task_plan_steps} 行装配为对账 DTO（包级可见，便于纯单测）。
     *
     * <p>进度只按实际状态计算；{@code extra} 不计入 total。未知状态归并 pending。</p>
     */
    static TaskPlanProgressData buildPlanProgress(String runId, List<Map<String, Object>> rows) {
        if (rows == null || rows.isEmpty()) {
            return null;
        }
        int total = 0;
        int done = 0;
        int skipped = 0;
        int failed = 0;
        int pending = 0;
        int extra = 0;
        List<TaskPlanProgressData.Step> steps = new ArrayList<>(rows.size());
        for (Map<String, Object> row : rows) {
            String status = normalizePlanStepStatus(stringValue(row.get("status")));
            steps.add(new TaskPlanProgressData.Step(
                    intValue(row.get("step_order")),
                    stringValue(row.get("description")),
                    stringValue(row.get("tool")),
                    status,
                    intValue(row.get("evidence_step_order"))));
            if ("done".equals(status)) {
                done++;
            } else if ("skipped".equals(status)) {
                skipped++;
            } else if ("failed".equals(status)) {
                failed++;
            } else if ("extra".equals(status)) {
                extra++;
            } else {
                pending++;
            }
            if (!"extra".equals(status)) {
                total++;
            }
        }
        int settled = done + skipped + failed;
        int percent = total == 0 ? 0 : Math.round(settled * 100f / total);
        return new TaskPlanProgressData(runId, total, done, skipped, failed, pending, extra,
                percent, List.copyOf(steps));
    }

    /** 对账状态白名单：未知值归并 pending（不把脏数据冒充 done）。 */
    private static String normalizePlanStepStatus(String status) {
        return status != null && PLAN_STEP_STATUSES.contains(status) ? status : "pending";
    }

    private static String stringValue(Object value) {
        return value == null ? null : String.valueOf(value);
    }

    private static Integer intValue(Object value) {
        if (value instanceof Number number) {
            return number.intValue();
        }
        if (value instanceof String text && !text.isBlank()) {
            try {
                return Integer.valueOf(text.trim());
            } catch (NumberFormatException ignored) {
                return null;
            }
        }
        return null;
    }

    private TaskStepData toStepData(TaskStep step) {
        TaskStepData data = new TaskStepData();
        data.setId(step.getId());
        data.setStepOrder(step.getStepOrder());
        data.setRunId(step.getRunId());
        data.setParentStepId(step.getParentStepId());
        data.setDescription(step.getDescription());
        data.setStepType(step.getStepType());
        data.setToolUsed(step.getToolUsed());
        data.setTags(parseTags(step.getTags()));
        data.setStatus(step.getStatus());
        data.setDurationMs(step.getDurationMs());
        data.setInputParams(parseInputParams(step.getInputParams()));
        data.setOutputResult(step.getOutputResult());
        return data;
    }

    /**
     * 工具入参反序列化。
     *
     * <p>{@code task_steps.input_params} 是 JSON 列，Python 侧写入的是对象（如
     * {@code {"query":"*.pdf"}}）。这里解析成对象再对外，前端 L3 工具卡可直接渲染，
     * 不必自己 {@code JSON.parse} 一次再判空。</p>
     *
     * <p>解析失败按「无入参」处理并留日志：一条历史脏数据不该把整个任务详情打成 500，
     * 前端也能正常显示卡片骨架。</p>
     */
    private Object parseInputParams(String json) {
        if (!StringUtils.hasText(json)) {
            return null;
        }
        try {
            return objectMapper.readValue(json, Object.class);
        } catch (RuntimeException e) {
            log.warn("任务步骤工具入参反序列化失败，按无入参处理");
            return null;
        }
    }

    private List<StepTag> parseTags(String json) {
        if (!StringUtils.hasText(json)) {
            return null;
        }
        try {
            StepTag[] array = objectMapper.readValue(json, StepTag[].class);
            return List.of(array);
        } catch (RuntimeException e) {
            log.warn("任务步骤标签反序列化失败，返回空标签列表");
            return null;
        }
    }

    private TaskListItem toListItem(Task task) {
        TaskListItem item = new TaskListItem();
        item.setId(task.getId());
        item.setSessionId(task.getSessionId());
        item.setParentTaskId(task.getParentTaskId());
        item.setAgentId(task.getAgentId());
        item.setTitle(task.getTitle());
        item.setStatus(task.getStatus());
        item.setCommandMode(task.getCommandMode());
        item.setInputType(task.getInputType());
        item.setRetryCount(task.getRetryCount());
        item.setPinned(task.getPinned() != null && task.getPinned() == 1);
        item.setStartedAt(task.getStartedAt());
        item.setCompletedAt(task.getCompletedAt());
        item.setCreatedAt(task.getCreatedAt());
        return item;
    }

    private String normalizeInputType(String inputType) {
        if (inputType == null || !INPUT_TYPES.contains(inputType)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "input_type 仅支持 text/voice");
        }
        return inputType;
    }

    private String normalizeCommandMode(String commandMode) {
        if (commandMode == null || !COMMAND_MODES.contains(commandMode)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "command_mode 仅支持 plan/goal");
        }
        return commandMode;
    }

    /** 校验任务级权限模式；空白 = 未指定（沿用全局）。 */
    private String normalizePermissionMode(String permissionMode) {
        if (!StringUtils.hasText(permissionMode)) {
            return null;
        }
        String mode = permissionMode.trim().toLowerCase(java.util.Locale.ROOT);
        if (!PERMISSION_MODES.contains(mode)) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "permission_mode 仅支持 read_only/workspace_write/auto/danger_full_access");
        }
        return mode;
    }

    private void storePermissionMode(long taskId, String mode) {
        if (mode == null || stringRedisTemplate == null) {
            return;
        }
        try {
            stringRedisTemplate.opsForValue().set(
                    PERMISSION_MODE_KEY_PREFIX + taskId, mode, PERMISSION_MODE_TTL);
        } catch (RuntimeException ex) {
            // Redis 短暂不可用不应阻止建任务：落回全局默认模式。
            log.warn("任务权限模式暂存失败，沿用全局默认：task_id={} error={}",
                    taskId, ex.getClass().getSimpleName());
        }
    }

    /** 读取任务级权限模式；未选择/不可用时返回 null（Python 沿用全局 default）。 */
    private String loadPermissionMode(long taskId) {
        if (stringRedisTemplate == null) {
            return null;
        }
        try {
            String mode = stringRedisTemplate.opsForValue().get(PERMISSION_MODE_KEY_PREFIX + taskId);
            return mode != null && PERMISSION_MODES.contains(mode) ? mode : null;
        } catch (RuntimeException ex) {
            log.warn("读取任务权限模式失败，沿用全局默认：task_id={} error={}",
                    taskId, ex.getClass().getSimpleName());
            return null;
        }
    }

    private String deriveTitle(String inputText) {
        if (inputText == null) {
            return null;
        }
        String trimmed = inputText.strip();
        return trimmed.length() > TITLE_MAX_LENGTH ? trimmed.substring(0, TITLE_MAX_LENGTH) : trimmed;
    }

    private String serializeAttachments(List<Attachment> attachments) {
        if (attachments == null || attachments.isEmpty()) {
            return null;
        }
        if (attachments.size() > 20) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "附件数量超出上限（最多 20 个）");
        }
        for (Attachment attachment : attachments) {
            if (attachment == null) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "附件不能为空");
            }
            String type = attachment.getType();
            if (!StringUtils.hasText(type)) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "附件类型不能为空");
            }
            if ("file".equals(type)) {
                String path = attachment.getPath();
                if (!StringUtils.hasText(path) || path.length() > 1024
                        || path.indexOf('\0') >= 0) {
                    throw new BusinessException(ResultCode.PARAM_INVALID, "附件路径非法");
                }
            } else if ("skill".equals(type) || "output".equals(type)) {
                if (attachment.getId() == null) {
                    throw new BusinessException(ResultCode.PARAM_INVALID, "附件标识不能为空");
                }
            } else {
                throw new BusinessException(ResultCode.PARAM_INVALID, "不支持的附件类型：" + type);
            }
        }
        try {
            return objectMapper.writeValueAsString(attachments);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "附件序列化失败");
        }
    }

    /**
     * 解析已确认的计划步骤。
     *
     * <p>解析失败返回 null 而不是抛错：计划是"参考资料"，
     * 坏掉的计划不该让整个任务详情打不开。</p>
     */
    private List<TaskPlanStep> parsePlanSteps(String json) {
        if (!StringUtils.hasText(json)) {
            return null;
        }
        try {
            TaskPlanStep[] array = objectMapper.readValue(json, TaskPlanStep[].class);
            return array.length == 0 ? null : List.of(array);
        } catch (RuntimeException e) {
            log.warn("任务计划步骤反序列化失败，按无计划处理");
            return null;
        }
    }

    private List<Attachment> parseAttachments(String json) {
        if (!StringUtils.hasText(json)) {
            return null;
        }
        try {
            Attachment[] array = objectMapper.readValue(json, Attachment[].class);
            return List.of(array);
        } catch (RuntimeException e) {
            log.warn("任务附件反序列化失败，返回空附件列表");
            return null;
        }
    }

    private int normalizePage(int page) {
        return page < 1 ? 1 : page;
    }

    private int normalizeSize(int size) {
        if (size < 1) {
            return DEFAULT_PAGE_SIZE;
        }
        return Math.min(size, MAX_PAGE_SIZE);
    }

    /**
     * 手工分页 SQL。
     *
     * <p>说明：MyBatis-Plus 3.5.17 起 {@code PaginationInnerInterceptor} 迁至独立的
     * {@code mybatis-plus-jsqlparser} 模块，而本项目 pom 未引入（且 T4 不可改 pom），
     * 故不用 {@code selectPage}，改由 count + LIMIT/OFFSET 手工分页（分页参数已归一化，
     * 不拼接外部输入）。</p>
     */
    private String buildLimitSql(int page, int size) {
        long offset = (long) (page - 1) * size;
        return "LIMIT " + size + " OFFSET " + offset;
    }
}