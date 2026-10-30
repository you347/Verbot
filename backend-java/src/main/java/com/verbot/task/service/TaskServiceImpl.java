package com.verbot.task.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.AgentConfigPayload;
import com.verbot.agent.client.dto.SubtaskDescriptorPayload;
import com.verbot.agent.client.dto.SupervisorTaskPayload;
import com.verbot.agent.client.dto.TaskExecutePayload;
import com.verbot.agent.client.dto.TaskPermissionPayload;
import com.verbot.agent.client.dto.TaskInputPayload;
import com.verbot.agent.client.dto.TaskStopPayload;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.exception.PlanStateConflictException;
import com.verbot.common.util.AesUtils;
import com.verbot.task.dto.Attachment;
import com.verbot.task.dto.StepTag;
import com.verbot.task.dto.TaskPlanStep;
import com.verbot.task.dto.request.TaskPermissionRequest;
import com.verbot.task.dto.request.TaskConfirmRequest;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.dto.request.TaskInputRequest;
import com.verbot.task.dto.request.SubtaskSpec;
import com.verbot.task.dto.request.TaskSuperviseRequest;
import com.verbot.task.dto.request.TaskUpdateRequest;
import com.verbot.task.dto.request.SessionMessageRequest;
import com.verbot.task.dto.response.TaskActionData;
import com.verbot.task.dto.response.TaskCreateData;
import com.verbot.task.dto.response.TaskDetail;
import com.verbot.task.dto.response.SessionMessageData;
import com.verbot.task.dto.response.TaskListItem;
import com.verbot.task.dto.response.TaskPlanStepsData;
import com.verbot.task.dto.response.TaskRetryData;
import com.verbot.task.dto.response.TaskStepData;
import com.verbot.task.dto.response.TaskStopData;
import com.verbot.task.dto.response.TaskSuperviseData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskStep;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import com.verbot.user.entity.UserSetting;
import com.verbot.user.mapper.UserSettingMapper;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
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

    private static final String STATUS_CREATED = "created";

    private static final String STATUS_PLANNING = "planning";

    private static final String STATUS_EXECUTING = "executing";

    private static final String STATUS_WAITING_INPUT = "waiting_input";

    private static final String STATUS_ERROR = "error";

    private static final String STATUS_RETRYING = "retrying";

    private static final String STATUS_CANCELLED = "cancelled";

    private static final Set<String> TERMINAL_STATUSES = Set.of("done", "cancelled", "error");

    /** 还在跑的状态：会话里最新一条处于这些状态时，不允许再发新消息（否则并行两个任务）。 */
    private static final Set<String> RUNNING_STATUSES = Set.of("planning", "executing", "retrying");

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

    /** session_id 上限，与 tasks.session_id VARCHAR(64) 对齐。 */
    private static final int SESSION_ID_MAX_LENGTH = 64;

    /** 会话消息走了「续写已有任务」。 */
    private static final String ACTION_INPUT = "input";

    /** 会话消息走了「用同一会话新开一条任务」。 */
    private static final String ACTION_CREATED = "created";

    private static final String INPUT_TYPE_TEXT = "text";

    private static final String INPUT_TYPE_VOICE = "voice";

    private static final Set<String> INPUT_TYPES = Set.of(INPUT_TYPE_TEXT, INPUT_TYPE_VOICE);

    private static final Set<String> COMMAND_MODES = Set.of("plan", "goal");

    /** 初始占位步骤的步骤类型（P2.7：task_steps.step_type，缺省 action）。 */
    private static final String STEP_TYPE_ACTION = "action";

    private final TaskMapper taskMapper;

    private final TaskStepMapper taskStepMapper;

    private final AgentMapper agentMapper;

    private final ApiKeyMapper apiKeyMapper;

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

    public TaskServiceImpl(TaskMapper taskMapper,
                           TaskStepMapper taskStepMapper,
                           AgentMapper agentMapper,
                           ApiKeyMapper apiKeyMapper,
                           PythonInternalClient pythonInternalClient,
                           AesUtils aesUtils,
                           AgentConfigAssembler agentConfigAssembler,
                           ObjectMapper objectMapper,
                           UserSettingMapper userSettingMapper,
                           JdbcTemplate jdbcTemplate) {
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
    }

    // ---------------------------------------------------------------------
    // 对外接口：从登录态取 userId 后委托给带 userId 的内部实现（便于单测）
    // ---------------------------------------------------------------------

    @Override
    public PageResult<TaskListItem> list(int page, int size, Long agentId, String status) {
        return list(requireLoginUserId(), page, size, agentId, status);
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

    // ---------------------------------------------------------------------
    // 内部实现（显式 userId，便于单元测试；生产由上方方法注入登录态 userId）
    // ---------------------------------------------------------------------

    PageResult<TaskListItem> list(long userId, int page, int size, Long agentId, String status) {
        int p = normalizePage(page);
        int s = normalizeSize(size);
        LambdaQueryWrapper<Task> wrapper = Wrappers.<Task>lambdaQuery()
                .eq(Task::getUserId, userId)
                .eq(Task::getIsDeleted, 0);
        if (agentId != null) {
            wrapper.eq(Task::getAgentId, agentId);
        }
        if (StringUtils.hasText(status)) {
            wrapper.eq(Task::getStatus, status);
        }
        long total = taskMapper.selectCount(wrapper);
        // 置顶优先，其次按创建时间倒序
        wrapper.orderByDesc(Task::getPinned).orderByDesc(Task::getCreatedAt);
        List<TaskListItem> records = taskMapper.selectList(wrapper.last(buildLimitSql(p, s)))
                .stream().map(this::toListItem).toList();
        return PageResult.of(records, total, p, s);
    }

    @Transactional
    TaskCreateData create(long userId, TaskCreateRequest request) {
        String inputType = normalizeInputType(request.getInputType());
        String commandMode = normalizeCommandMode(request.getCommandMode());
        findOwnedAgent(userId, request.getAgentId());
        ensureTaskQuota(userId, request.getAgentId());

        LocalDateTime now = LocalDateTime.now();
        Task task = new Task();
        task.setUserId(userId);
        task.setSessionId(resolveSessionId(userId, request.getSessionId()));
        task.setAgentId(request.getAgentId());
        task.setTitle(deriveTitle(request.getInputText()));
        task.setInputText(request.getInputText());
        task.setInputType(inputType);
        task.setCommandMode(commandMode);
        task.setWorkspacePath(request.getWorkspacePath());
        task.setAttachments(serializeAttachments(request.getAttachments()));
        // 预算：请求显式给了就用请求的，否则取用户设置里的默认值
        Integer budget = request.getTokenBudget() != null
                ? request.getTokenBudget()
                : defaultTokenBudget(userId);
        task.setTokenBudget(budget != null && budget > 0 ? budget : null);
        task.setStatus(STATUS_CREATED);
        task.setRetryCount(0);
        task.setCreatedAt(now);
        task.setUpdatedAt(now);
        taskMapper.insert(task);

        TaskCreateData created = new TaskCreateData(task.getId(), task.getStatus(), now);
        created.setSessionId(task.getSessionId());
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
        findOwnedTask(userId, taskId);
        pythonInternalClient.submitToolPermission(
                taskId, new TaskPermissionPayload(request.getRequestId(), request.getDecision()));
    }

    TaskDetail getDetail(long userId, long taskId) {
        return buildDetail(userId, taskId);
    }

    @Transactional
    TaskActionData execute(long userId, long taskId) {
        Task task = findOwnedTask(userId, taskId);
        if (STATUS_EXECUTING.equals(task.getStatus())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "任务已在执行中");
        }
        dispatchExecution(task, userId);
        return new TaskActionData(taskId, STATUS_EXECUTING, "已下发执行指令");
    }

    /**
     * 计划确认 / 取消。
     *
     * <p><b>必须通知 Python</b>：plan 模式下编排图用 LangGraph {@code interrupt()} 真正挂起，
     * 只改数据库状态不会让它继续跑 —— 任务会永远停在 executing 却没有任何进展。
     * Python 侧的恢复通道是 {@code POST /api/v1/tasks/{task_id}/input}（12.5），
     * 内部用 {@code Command(resume=...)} 在同一 thread 上续跑。</p>
     *
     * <p>取消时调用 stop 让 Python 丢掉挂起的上下文（幂等：404 视为已无上下文）。</p>
     */
    @Transactional
    TaskActionData confirm(long userId, long taskId, TaskConfirmRequest request) {
        findOwnedTask(userId, taskId);
        boolean confirmed = Boolean.TRUE.equals(request.getConfirmed());

        // T32：确认弹窗里改过的计划先按同一套校验/状态约束落库，再续跑。
        // modified_steps 为空时完全保持改动前的行为。
        if (request.getModifiedSteps() != null) {
            if (!confirmed) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "取消计划时不能修改计划步骤");
            }
            updatePlanSteps(userId, taskId, request.getModifiedSteps());
        }

        if (confirmed) {
            // 先恢复图再落库：恢复失败时抛错、事务回滚，任务仍是 waiting_input，用户可重试
            pythonInternalClient.submitTaskInput(taskId, new TaskInputPayload(CONFIRM_MESSAGE, "text"));
        } else {
            try {
                pythonInternalClient.stopTask(taskId, new TaskStopPayload(userId));
            } catch (RuntimeException ex) {
                // 与 stop 一致：Python 可能已无运行上下文（重启后内存态丢失），按已取消处理
                log.warn("取消计划时 Python 侧未找到运行上下文（task_id={}），按已取消处理", taskId, ex);
            }
        }

        String status = confirmed ? STATUS_EXECUTING : STATUS_CANCELLED;
        taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .set(Task::getStatus, status)
                .set(Task::getUpdatedAt, LocalDateTime.now()));
        return new TaskActionData(taskId, status, confirmed ? "已确认执行计划" : "已取消执行计划");
    }

    /**
     * 修改计划步骤（只保存、不触发执行；T32 / L1-P3-2）。
     *
     * <p>与 confirm 的 {@code modified_steps} 共用本方法：同一套归属/状态/格式校验，
     * 整体覆盖 {@code tasks.plan_steps}，order 重排 1..N。</p>
     */
    @Transactional
    TaskPlanStepsData updatePlanSteps(long userId, long taskId, List<TaskPlanStep> steps) {
        Task task = findOwnedTask(userId, taskId);
        if (!PLAN_EDITABLE_STATUSES.contains(task.getStatus())) {
            throw new PlanStateConflictException(
                    "任务不在可编辑计划的状态（当前：" + task.getStatus() + "），计划已锁定");
        }
        List<TaskPlanStep> normalized = normalizePlanSteps(steps);
        String json = writePlanSteps(normalized);
        taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .eq(Task::getIsDeleted, 0)
                .set(Task::getPlanSteps, json)
                .set(Task::getUpdatedAt, LocalDateTime.now()));
        return new TaskPlanStepsData(taskId, normalized);
    }

    /**
     * 校验并规范化计划步骤：非空、描述 1..500 字、工具缺省为 {@code none}，order 重排 1..N。
     */
    private List<TaskPlanStep> normalizePlanSteps(List<TaskPlanStep> steps) {
        if (steps == null || steps.isEmpty()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "计划步骤不能为空");
        }
        List<TaskPlanStep> normalized = new ArrayList<>(steps.size());
        for (int i = 0; i < steps.size(); i++) {
            TaskPlanStep step = steps.get(i);
            if (step == null) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "计划步骤不能为空项");
            }
            String description = step.description() == null ? "" : step.description().trim();
            if (description.isEmpty()) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "步骤描述不能为空");
            }
            if (description.length() > 500) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "步骤描述不能超过 500 字");
            }
            String tool = StringUtils.hasText(step.tool()) ? step.tool().trim() : "none";
            normalized.add(new TaskPlanStep(i + 1, description, tool));
        }
        return normalized;
    }

    private String writePlanSteps(List<TaskPlanStep> steps) {
        try {
            return objectMapper.writeValueAsString(steps);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "计划步骤序列化失败");
        }
    }

    @Transactional
    TaskStopData stop(long userId, long taskId) {
        findOwnedTask(userId, taskId);
        try {
            pythonInternalClient.stopTask(taskId, new TaskStopPayload(userId));
        } catch (RuntimeException ex) {
            // 停止是**幂等**操作：Python 侧可能已无该任务的运行上下文
            // （如服务重启后内存态丢失 → 404），此时仍应把本地状态收口为 cancelled，
            // 否则任务会永久卡在 executing。
            log.warn("停止任务时 Python 侧未找到运行上下文（task_id={}），按已停止处理", taskId, ex);
        }
        LocalDateTime now = LocalDateTime.now();
        taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .set(Task::getStatus, STATUS_CANCELLED)
                .set(Task::getCompletedAt, now)
                .set(Task::getUpdatedAt, now));
        return new TaskStopData(taskId, STATUS_CANCELLED, now, "已下发停止指令");
    }

    @Transactional
    TaskRetryData retry(long userId, long taskId) {
        Task task = findOwnedTask(userId, taskId);
        if (!STATUS_ERROR.equals(task.getStatus())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "仅失败（error）状态的任务可重试");
        }
        int retryCount = (task.getRetryCount() == null ? 0 : task.getRetryCount()) + 1;
        taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .set(Task::getRetryCount, retryCount)
                .set(Task::getStatus, STATUS_RETRYING)
                .set(Task::getErrorMessage, null)
                .set(Task::getUpdatedAt, LocalDateTime.now()));

        task.setRetryCount(retryCount);
        dispatchExecution(task, userId);
        return new TaskRetryData(taskId, STATUS_EXECUTING, retryCount, "已重新下发执行指令");
    }

    @Transactional
    TaskActionData replyInput(long userId, long taskId, TaskInputRequest request) {
        Task task = findOwnedTask(userId, taskId);
        if (!STATUS_WAITING_INPUT.equals(task.getStatus())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "任务当前不在等待输入（waiting_input）状态");
        }
        String inputType = normalizeInputType(request.getInputType());
        pythonInternalClient.submitTaskInput(taskId, new TaskInputPayload(request.getContent(), inputType));
        taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .set(Task::getStatus, STATUS_EXECUTING)
                .set(Task::getUpdatedAt, LocalDateTime.now()));
        return new TaskActionData(taskId, STATUS_EXECUTING, "已提交用户输入");
    }

    @Override
    public SessionMessageData sendMessage(String sessionId, SessionMessageRequest request) {
        return sendMessage(requireLoginUserId(), sessionId, request);
    }

    /**
     * 会话内发消息：同一个聊天区再发一条提示词。
     *
     * <p>分派顺序：能续写就续写，不能续写就新开一条并立即下发。用户只看到「发送」一个动作，
     * 由后端判断这条消息属于哪条任务——前端不需要知道 waiting_input 这类状态机细节。</p>
     *
     * <p>为什么不复用 {@code input} 接口硬怼：{@code replyInput} 只接受 waiting_input
     * （{@code TaskServiceImpl:422}），而一条正常结束的任务是 done，直接调会 40001。</p>
     */
    @Transactional
    SessionMessageData sendMessage(long userId, String sessionId, SessionMessageRequest request) {
        String sid = sessionId == null ? "" : sessionId.trim();
        if (sid.isEmpty() || sid.length() > SESSION_ID_MAX_LENGTH) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "session_id 不能为空且不超过 " + SESSION_ID_MAX_LENGTH + " 个字符");
        }

        Task latest = findLatestInSession(userId, sid);
        if (latest == null) {
            return createInSession(userId, sid, request);
        }

        String status = latest.getStatus();
        if (STATUS_WAITING_INPUT.equals(status)) {
            TaskInputRequest input = new TaskInputRequest();
            input.setContent(request.getContent());
            input.setInputType(request.getInputType());
            try {
                TaskActionData action = replyInput(userId, latest.getId(), input);
                return new SessionMessageData(sid, latest.getId(), action.getStatus(), ACTION_INPUT);
            } catch (BusinessException e) {
                // 库里是 waiting_input，但 Python 那边已经没有挂起的运行时（HTTP 404）：
                // 这条续写永远不可能成功，硬报 500 只会让用户以为消息发不出去。
                // 降级成「同会话新开一条」——用户要的是把这句话执行掉，不是看到状态机真相。
                if (!isPythonNoPendingInput(e)) {
                    throw e;
                }
                log.warn("会话续写失败（Python 无挂起运行时），改为同会话新开：session={} task_id={}",
                        sid, latest.getId());
            }
        }
        if (RUNNING_STATUSES.contains(latest.getStatus())) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "会话里最新一条任务还在执行（" + latest.getStatus() + "），请等它结束或先停止");
        }
        return createInSession(userId, sid, request);
    }

    /**
     * 判断是不是「Python 没有这个任务的挂起会话」。
     *
     * <p>{@code HttpPythonInternalClient} 把所有非成功响应都包成
     * {@code BusinessException(INTERNAL_ERROR, "调用 Python 内部接口失败（HTTP 404）")}，
     * 没有暴露类型化的异常，只能看状态码文本。等它补了异常类型就换成类型判断。</p>
     *
     * <p>为什么不一律降级：Python 整个挂掉（连不上）时，降级只会多建一条同样跑不起来的任务，
     * 这时候该老实报错。</p>
     */
    private boolean isPythonNoPendingInput(BusinessException e) {
        String message = e.getMessage();
        return message != null && message.contains("HTTP 404");
    }

    /**
     * 会话里最新一条任务（子任务不算：拆解出的子任务会继承父会话，它是执行细节，不是会话代表）。
     */
    private Task findLatestInSession(long userId, String sessionId) {
        return taskMapper.selectOne(Wrappers.<Task>lambdaQuery()
                .eq(Task::getUserId, userId)
                .eq(Task::getSessionId, sessionId)
                .eq(Task::getIsDeleted, 0)
                .isNull(Task::getParentTaskId)
                .orderByDesc(Task::getCreatedAt)
                .orderByDesc(Task::getId)
                .last("LIMIT 1"));
    }

    /**
     * 用同一 session_id 新开一条任务并立即下发。
     *
     * <p>必须一起下发：前端只调本接口，若只建不跑，用户发了消息却看不到任何动静。</p>
     */
    private SessionMessageData createInSession(long userId, String sid, SessionMessageRequest request) {
        if (request.getAgentId() == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "新开任务需要 agent_id");
        }
        if (!StringUtils.hasText(request.getCommandMode())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "新开任务需要 command_mode（plan/goal）");
        }
        if (!StringUtils.hasText(request.getWorkspacePath())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "新开任务需要 workspace_path");
        }
        TaskCreateRequest create = new TaskCreateRequest();
        create.setAgentId(request.getAgentId());
        create.setInputText(request.getContent());
        create.setInputType(request.getInputType());
        create.setCommandMode(request.getCommandMode());
        create.setWorkspacePath(request.getWorkspacePath());
        create.setAttachments(request.getAttachments());
        create.setTokenBudget(request.getTokenBudget());
        create.setSessionId(sid);

        TaskCreateData created = create(userId, create);
        execute(userId, created.getTaskId());
        return new SessionMessageData(sid, created.getTaskId(), STATUS_EXECUTING, ACTION_CREATED);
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
     */
    @Transactional
    TaskSuperviseData supervise(long userId, long taskId, TaskSuperviseRequest request) {
        Task parent = findOwnedTask(userId, taskId);
        List<SubtaskSpec> specs = request.getSubtasks();
        if (specs == null || specs.isEmpty()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "subtasks 不能为空");
        }
        String defaultMode = request.getCommandMode() != null
                ? normalizeCommandMode(request.getCommandMode())
                : parent.getCommandMode();

        LocalDateTime now = LocalDateTime.now();
        Map<Long, Agent> agentCache = new LinkedHashMap<>();
        List<Long> createdIds = new ArrayList<>(specs.size());
        List<TaskSuperviseData.SubtaskItem> items = new ArrayList<>(specs.size());

        for (SubtaskSpec spec : specs) {
            Agent agent = resolveSubtaskAgent(userId, spec, agentCache);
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
            child.setWorkspacePath(parent.getWorkspacePath());
            child.setStatus(STATUS_CREATED);
            child.setRetryCount(0);
            child.setParentTaskId(parent.getId());
            child.setCreatedAt(now);
            child.setUpdatedAt(now);
            taskMapper.insert(child);
            createdIds.add(child.getId());
            items.add(new TaskSuperviseData.SubtaskItem(child.getId(), agent.getId(), spec.getDescription()));
        }

        List<SubtaskDescriptorPayload> descriptors = new ArrayList<>(specs.size());
        Map<Long, AgentConfigPayload> configByAgent = new LinkedHashMap<>();
        for (int i = 0; i < specs.size(); i++) {
            SubtaskSpec spec = specs.get(i);
            Agent agent = resolveSubtaskAgent(userId, spec, agentCache);
            SubtaskDescriptorPayload descriptor = new SubtaskDescriptorPayload();
            descriptor.setTaskId(createdIds.get(i));
            descriptor.setAgentId(agent.getId());
            descriptor.setDescription(spec.getDescription());
            descriptor.setParentTaskId(parent.getId());
            descriptor.setWorkspaceId(agent.getWorkspaceId());
            descriptor.setCommandMode(spec.getCommandMode() != null
                    ? normalizeCommandMode(spec.getCommandMode())
                    : defaultMode);
            descriptor.setDependsOn(mapDependsOn(spec.getDependsOn(), createdIds));
            descriptors.add(descriptor);
            if (!configByAgent.containsKey(agent.getId())) {
                ApiKey apiKey = loadOwnedApiKey(userId, agent.getApiKeyId());
                configByAgent.put(agent.getId(),
                        agentConfigAssembler.assemble(agent, apiKey != null ? apiKey.getAlias() : null));
            }
        }

        SupervisorTaskPayload payload = new SupervisorTaskPayload();
        payload.setParentTaskId(parent.getId());
        payload.setUserId(userId);
        payload.setWorkspacePath(parent.getWorkspacePath());
        payload.setCommandMode(defaultMode);
        payload.setSubtasks(descriptors);
        payload.setAgentConfigs(new ArrayList<>(configByAgent.values()));
        payload.setReportStatus(request.getReportStatus() == null ? Boolean.TRUE : request.getReportStatus());

        // 先置 executing 再下发：Python 侧已改为异步返回（立即 executing），
        // 这里若后置更新，一旦下发异常父任务会停留在 created，造成「已派发却显示未开始」。
        taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, parent.getId())
                .eq(Task::getUserId, userId)
                .set(Task::getStatus, STATUS_EXECUTING)
                .set(Task::getStartedAt, parent.getStartedAt() != null ? parent.getStartedAt() : now)
                .set(Task::getUpdatedAt, now));

        try {
            pythonInternalClient.runSupervisor(payload);
        } catch (RuntimeException ex) {
            // 下发失败：父任务回滚为 error，便于用户重试（子任务行保留，状态由回调/重试处理）
            taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                    .eq(Task::getId, parent.getId())
                    .eq(Task::getUserId, userId)
                    .set(Task::getStatus, STATUS_ERROR)
                    .set(Task::getUpdatedAt, LocalDateTime.now()));
            log.error("多 Agent 编排下发失败：parent_task_id={}", parent.getId(), ex);
            throw ex;
        }

        log.info("多 Agent 编排已下发：parent_task_id={} 子任务数={}", parent.getId(), items.size());
        return new TaskSuperviseData(parent.getId(), items, STATUS_EXECUTING);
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
        if (request.getTokenBudget() != null) {
            int budget = request.getTokenBudget();
            if (budget <= 0) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "token 预算必须是正整数");
            }
            if (!isBudgetMutable(task.getStatus())) {
                // 跑着的任务，预算已经随下发请求进了 Python 的图状态，改库只会在下次悄悄生效，
                // 用户却以为这一轮生效了 —— 直接拒掉比静默成功诚实。
                throw new BusinessException(ResultCode.PARAM_INVALID,
                        "任务当前状态（" + task.getStatus() + "）不能改预算，等它结束或先停止后再改");
            }
            update.set(Task::getTokenBudget, budget);
            changed = true;
        }
        if (changed) {
            taskMapper.update(null, update);
        }
        return buildDetail(userId, taskId);
    }

    /** 预算只在「还没下发」或「已经停下」时可改：这两态的下一轮执行会重新读库。 */
    private boolean isBudgetMutable(String status) {
        return STATUS_CREATED.equals(status) || TERMINAL_STATUSES.contains(status);
    }

    /** 软删除：仅置标记，保留任务/步骤/对话数据以便追溯。 */
    @Transactional
    void deleteTask(long userId, long taskId) {
        findOwnedTask(userId, taskId);
        taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .set(Task::getIsDeleted, 1)
                .set(Task::getUpdatedAt, LocalDateTime.now()));
        log.info("任务已软删除：task_id={} user_id={}", taskId, userId);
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

    /** 组装下发请求并调用 Python，随后更新任务状态并写入初始步骤。 */
    private void dispatchExecution(Task task, long userId) {
        Agent agent = findOwnedAgent(userId, task.getAgentId());
        ApiKey apiKey = loadOwnedApiKey(userId, agent.getApiKeyId());
        if (apiKey == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "Agent 绑定的 API Key 不存在或不属于当前用户");
        }
        String plainKey = aesUtils.decrypt(apiKey.getEncryptedKey());
        AgentConfigPayload config = agentConfigAssembler.assemble(agent, apiKey.getAlias());

        TaskExecutePayload payload = new TaskExecutePayload();
        payload.setTaskId(task.getId());
        payload.setAgentId(task.getAgentId());
        payload.setUserId(userId);
        payload.setAgentConfig(config);
        payload.setInputText(task.getInputText());
        payload.setCommandMode(task.getCommandMode());
        payload.setWorkspacePath(task.getWorkspacePath());
        payload.setTokenBudget(task.getTokenBudget());
        pythonInternalClient.executeTask(payload);

        LocalDateTime now = LocalDateTime.now();
        taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, task.getId())
                .eq(Task::getUserId, userId)
                .set(Task::getStatus, STATUS_EXECUTING)
                .set(Task::getStartedAt, task.getStartedAt() != null ? task.getStartedAt() : now)
                .set(Task::getUpdatedAt, now));

        recordInitialStep(task.getId(), now);
    }

    private void recordInitialStep(long taskId, LocalDateTime now) {
        Integer existing = Math.toIntExact(taskStepMapper.selectCount(
                Wrappers.<TaskStep>lambdaQuery().eq(TaskStep::getTaskId, taskId)));
        TaskStep step = new TaskStep();
        step.setTaskId(taskId);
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
     * 单 Agent 活跃任务数上限校验。
     *
     * <p>不计入 Auto 模式子任务（{@code parent_task_id} 非空），且仅统计未终结
     * （非 done/cancelled/error）的父任务，与「8 条」语义（并发上限）一致。</p>
     */
    private void ensureTaskQuota(long userId, Long agentId) {
        LambdaQueryWrapper<Task> wrapper = Wrappers.<Task>lambdaQuery()
                .eq(Task::getUserId, userId)
                .eq(Task::getAgentId, agentId)
                .isNull(Task::getParentTaskId);
        if (!TERMINAL_STATUSES.isEmpty()) {
            wrapper.notIn(Task::getStatus, TERMINAL_STATUSES);
        }
        if (taskMapper.selectCount(wrapper) >= MAX_TASKS_PER_AGENT) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "该 Agent 活跃任务数已达上限（" + MAX_TASKS_PER_AGENT + " 条）");
        }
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
        detail.setStatus(task.getStatus());
        detail.setSessionId(task.getSessionId());
        detail.setWorkspacePath(task.getWorkspacePath());
        detail.setAttachments(parseAttachments(task.getAttachments()));
        detail.setResultSummary(task.getResultSummary());
        detail.setErrorMessage(task.getErrorMessage());
        detail.setRetryCount(task.getRetryCount());
        detail.setPinned(task.getPinned());
        detail.setParentTaskId(task.getParentTaskId());
        detail.setStartedAt(task.getStartedAt());
        detail.setCompletedAt(task.getCompletedAt());
        detail.setSteps(loadSteps(taskId));
        detail.setPlanSteps(parsePlanSteps(task.getPlanSteps()));
        detail.setTokenBudget(task.getTokenBudget());
        detail.setTokensUsed(tokensUsed(taskId));
        detail.setBudgetExceeded(Boolean.TRUE.equals(task.getBudgetExceeded()));
        return detail;
    }

    /** 用户设置里的默认预算（无设置/未配置时返回 null）。 */
    private Integer defaultTokenBudget(long userId) {
        UserSetting setting = userSettingMapper.selectOne(Wrappers.<UserSetting>lambdaQuery()
                .eq(UserSetting::getUserId, userId)
                .last("LIMIT 1"));
        return setting == null ? null : setting.getDefaultTokenBudget();
    }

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

    private TaskStepData toStepData(TaskStep step) {
        TaskStepData data = new TaskStepData();
        data.setId(step.getId());
        data.setStepOrder(step.getStepOrder());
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