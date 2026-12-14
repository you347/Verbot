package com.verbot.callback.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.dto.CallbackConversationRequest;
import com.verbot.callback.dto.CallbackMemoryRequest;
import com.verbot.callback.dto.CallbackMessageRequest;
import com.verbot.callback.dto.CallbackNotificationRequest;
import com.verbot.callback.dto.CallbackOutputRequest;
import com.verbot.callback.dto.CallbackReportRequest;
import com.verbot.callback.dto.CallbackRunHeartbeatRequest;
import com.verbot.callback.dto.CallbackTaskPlanRequest;
import com.verbot.callback.dto.CallbackTaskStatusRequest;
import com.verbot.callback.dto.CallbackTaskStepRequest;
import com.verbot.callback.dto.CallbackToolResultReadData;
import com.verbot.callback.dto.CallbackToolResultRequest;
import com.verbot.callback.dto.CallbackUsageRequest;
import com.verbot.callback.dedup.CallbackDedupStore;
import com.verbot.callback.entity.AgentMessage;
import com.verbot.callback.entity.ConversationLog;
import com.verbot.callback.entity.GlobalMemory;
import com.verbot.callback.entity.LlmUsage;
import com.verbot.callback.entity.Notification;
import com.verbot.callback.entity.Output;
import com.verbot.callback.entity.ToolResultEvent;
import com.verbot.callback.entity.WorkReport;
import com.verbot.callback.mapper.AgentMessageMapper;
import com.verbot.callback.mapper.ConversationLogMapper;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.callback.mapper.LlmUsageMapper;
import com.verbot.callback.mapper.NotificationMapper;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.callback.mapper.ToolResultEventMapper;
import com.verbot.callback.mapper.WorkReportMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.service.EventStore;
import com.verbot.session.entity.Session;
import com.verbot.session.mapper.SessionMapper;
import com.verbot.task.dto.TaskPlanStep;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.entity.TaskStep;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;
import com.verbot.task.service.PlanHashSupport;
import com.verbot.task.service.TaskRunService;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import tools.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.LocalDateTime;
import java.util.Collection;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Python -> Java 回调服务实现。
 *
 * <p>用途：把回调落库到 {@code tasks} / {@code task_steps} / {@code conversation_logs} /
 * {@code outputs} / {@code notifications} / {@code global_memories}（P1 六入口）
 * 以及 {@code agent_messages} / {@code work_reports} / {@code llm_usage}（M1 新增三入口）
 * 与 {@code tool_result_events}（P6/A1 工具结果账本）—— 业务表只有 Java 能写。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第十五节（tag: callback）；
 * 字段与列映射见 {@code database/schema.sql}（§8.3~§8.5 为 M1 增量）。</p>
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>状态/步骤枚举以 schema.sql 注释枚举为准，契约外取值一律拒绝，不写脏值；</li>
 *   <li>{@code user_id}/{@code agent_id} 以 DB 归属为真源（P5/R8，Backlog B7）：
 *       按 {@code task_id} 反查 {@code tasks}（无任务时按 {@code agent_id} 反查 {@code agents}），
 *       回调体中的身份只做一致性断言，不再直接采信；核验不出归属一律拒绝。</li>
 *   <li>{@code task_steps} 按 {@code (task_id, run_id, step_order)} 做存在性判断，重复回调走更新，
 *       避免重复插入（R-07：run 维度唯一键；空 run_id 的 legacy 回调按 NULL 归组）；</li>
 *   <li>M1 三入口均支持按 {@code request_id} 幂等（重复投递只落库一次）；</li>
 *   <li>任务状态回调带守卫（P5/B3）：软删除任务拒绝推进、终态不可逆、带 {@code run_id}
 *       必须命中该任务 active run、无 {@code run_id} 的旧协议只允许白名单内迁移；
 *       被拒绝的回调只追加 {@code task_events(report_rejected)}，且不消耗 {@code request_id}；</li>
 *   <li>{@code global_memories.source} 固定 {@code ai_extracted}；
 *       {@code agent_memories} 写入归 Python，本模块不提供其写接口（ADR D4/R4）；</li>
 *   <li>错误码仅复用冻结码表：落库/契约校验失败复用 {@code INTERNAL_ERROR(50001)}，
 *       不新增码值。</li>
 * </ul>
 */
@Service
@Transactional
public class CallbackServiceImpl implements CallbackService {

    private static final Logger log = LoggerFactory.getLogger(CallbackServiceImpl.class);

    /** tasks 表允许通过回调设置的状态（schema.sql：created/planning/executing/waiting_input/done/error/retrying/cancelled）。 */
    private static final Set<String> TASK_STATUSES = Set.of(
            "planning", "executing", "waiting_input", "paused", "done", "error", "retrying", "cancelled");

    /** task_steps 表允许的步骤状态（schema.sql：pending/executing/done/error/skipped）。 */
    private static final Set<String> STEP_STATUSES = Set.of(
            "pending", "executing", "done", "error", "skipped");

    /** task_steps 表允许的步骤类型（schema.sql / java-api.yaml#CallbackTaskStepRequest：P2.7）。 */
    private static final Set<String> STEP_TYPES = Set.of(
            "search", "action", "subaction", "deadend", "running", "finish");

    /** 步骤类型缺省值（P2.7：契约 step_type 缺省时按 action 落库）。 */
    private static final String STEP_TYPE_DEFAULT = "action";

    /** 任务终态（进入后不再变更）：状态守卫、收口未闭合步骤与兜底 completed_at 共用。 */
    private static final Set<String> TERMINAL_TASK_STATUSES = Set.of("done", "error", "cancelled");

    /**
     * 无 {@code run_id} 的旧协议允许的非终态迁移（P5/B3）：当前状态 → 合法后继。
     *
     * <p>同状态重报视为幂等更新（继续刷新摘要等字段）；任意非终态均可收口到终态。
     * 反向迁移（如 executing → planning）是乱序回调，一律拒绝。</p>
     */
    private static final Map<String, Set<String>> LEGACY_NON_TERMINAL_TRANSITIONS = Map.of(
            "created", Set.of("planning", "executing", "waiting_input", "retrying", "paused"),
            "planning", Set.of("planning", "executing", "waiting_input", "retrying", "paused"),
            "executing", Set.of("executing", "waiting_input", "retrying", "paused"),
            "waiting_input", Set.of("waiting_input", "executing", "retrying"),
            "retrying", Set.of("retrying", "planning", "executing", "waiting_input", "paused"),
            "paused", Set.of("paused", "executing", "waiting_input", "retrying"));

    /** 被拒绝回调的审计事件类型（P5/B3；{@code task_events} 只追加）。 */
    private static final String EVENT_REPORT_REJECTED = "report_rejected";

    /** {@code task_events.run_id} 为 CHAR(36)：超长 run_id 不截断冒充，列上留 NULL。 */
    private static final int RUN_ID_MAX_LENGTH = 36;

    /** 未闭合步骤状态（进入终态时一并收口）。 */
    private static final Set<String> OPEN_STEP_STATUSES = Set.of("pending", "executing");

    /** 非终态回调状态：run 进入 running（P5/V2）。 */
    private static final Set<String> RUNNING_REPORT_STATUSES = Set.of(
            "planning", "executing", "retrying", "waiting_input", "paused");

    /** 终态任务映射到的步骤收口状态：error→error，cancelled→skipped，其余→done。 */
    private static String terminalStepStatus(String taskStatus) {
        return switch (taskStatus) {
            case "error" -> "error";
            case "cancelled" -> "skipped";
            default -> "done";
        };
    }

    /** agent_messages 表允许的通信状态（schema.sql §8.3 列注释）。 */
    private static final Set<String> MESSAGE_STATUSES = Set.of(
            "pending", "approved", "rejected", "forwarded", "answered", "timeout", "error");

    /** agent_messages 默认状态。 */
    private static final String MESSAGE_STATUS_DEFAULT = "pending";

    /** 全局记忆来源：AI 抽取。 */
    private static final String MEMORY_SOURCE_AI_EXTRACTED = "ai_extracted";

    /** 全局记忆审核状态：AI 抽取默认待审核（R-09；人工添加走 MemoryService 默认 approved）。 */
    private static final String MEMORY_REVIEW_PENDING = "pending";

    /** {@code llm_usage.cache_report_status} 允许值（R-07；缺省/非法不伪造，缺省落 NULL）。 */
    private static final Set<String> CACHE_REPORT_STATUSES = Set.of(
            "reported", "not_reported", "unsupported");

    /**
     * {@code tool_result_events.status} 允许值（P6/A1）。
     *
     * <p>只有真正执行过工具的结果才入账：参数校验失败、人工拒绝授权这两条「未执行」路径
     * 的内容本来就没产生，入空行只会稀释账本。</p>
     */
    private static final Set<String> TOOL_RESULT_STATUSES = Set.of("done", "error");

    /** {@code tool_result_events.tool} 为 VARCHAR(64)。 */
    private static final int TOOL_LEDGER_TOOL_MAX_CHARS = 64;

    /** {@code tool_result_events.tool_call_id} 为 VARCHAR(64)。 */
    private static final int TOOL_LEDGER_CALL_ID_MAX_CHARS = 64;

    /** {@code tool_result_events.message} 为 VARCHAR(512)（摘要副本，正文不受此限）。 */
    private static final int TOOL_LEDGER_MESSAGE_MAX_CHARS = 512;

    /** 入账正文上限默认值（字符）：与 {@code verbot.tool-ledger.max-chars} 的缺省一致。 */
    static final int TOOL_LEDGER_MAX_CHARS_DEFAULT = 200000;

    /** 账本读取单次切片上限（CLC-R1 / R1-B；契约 1～12000）。 */
    static final int TOOL_RESULT_READ_MAX_CHARS_LIMIT = 12000;

    /** 账本读取单次切片缺省值（契约缺省 8000）。 */
    static final int TOOL_RESULT_READ_MAX_CHARS_DEFAULT = 8000;

    /** 审计日志写入 {@code system_logs} 时使用的 module 值（P2/T22；仅审计，不再作为判重依据）。 */
    private static final String IDEMPOTENCY_MODULE = "callback";

    private final TaskMapper taskMapper;

    /** Agent 归属：回调身份核验的兜底真源（P5/R8，Backlog B7）。 */
    private final AgentMapper agentMapper;

    private final TaskStepMapper taskStepMapper;

    private final ConversationLogMapper conversationLogMapper;

    private final OutputMapper outputMapper;

    /** 产出版本快照：登记时复制一份，供后续版本对比。 */
    private final com.verbot.output.service.OutputSnapshotStore outputSnapshotStore;

    private final NotificationMapper notificationMapper;

    private final GlobalMemoryMapper globalMemoryMapper;

    private final AgentMessageMapper agentMessageMapper;

    private final WorkReportMapper workReportMapper;

    private final LlmUsageMapper llmUsageMapper;

    /** 会话表：assistant 消息落库时回填 {@code session_id} 并联动会话计数（P4.5 §5.1）。 */
    private final SessionMapper sessionMapper;

    private final ObjectMapper objectMapper;

    /** 重复投递审计直接写 {@code system_logs}（P2/T22；判重已改由 callback_dedup 唯一键承担）。 */
    private final JdbcTemplate jdbcTemplate;

    /** 回调幂等 claim：写入 callback_dedup，唯一键冲突即重复投递（P5/V1）。 */
    private final CallbackDedupStore callbackDedupStore;

    /** 运行态真源（P5/V2）：run_id 绑定、心跳与终态收口。 */
    private final TaskRunService taskRunService;

    /** 工具结果账本（P6/A1）：只追加写入 {@code tool_result_events}。 */
    private final ToolResultEventMapper toolResultEventMapper;

    /** canonical 事件写入（WB-3b）：与业务回调同一事务；事件失败 → 整体回滚（关键事件 fail-closed）。 */
    private final EventStore eventStore;

    /** 工作区/产出根边界（V2-A2）：输出登记前复核。 */
    private final com.verbot.task.service.WorkspacePathGuard workspacePathGuard;

    /**
     * 入账正文上限（字符，P6/A1）：超出部分不入库并置 {@code ledger_truncated=1}，
     * {@code char_count} 仍记原文总长——水位可见，不静默丢。
     *
     * <p>{@code <=0} 表示不限（沿用 reaper 的「非正数即关闭」口径）；字段初始化值是脱离 Spring
     * 容器构造（单测直接 {@code new}）时的兜底，容器内会被 {@code @Value} 覆盖。</p>
     */
    @Value("${verbot.tool-ledger.max-chars:" + TOOL_LEDGER_MAX_CHARS_DEFAULT + "}")
    private int toolLedgerMaxChars = TOOL_LEDGER_MAX_CHARS_DEFAULT;

    @org.springframework.beans.factory.annotation.Autowired
    public CallbackServiceImpl(TaskMapper taskMapper,
                               AgentMapper agentMapper,
                               TaskStepMapper taskStepMapper,
                               ConversationLogMapper conversationLogMapper,
                               OutputMapper outputMapper,
                               NotificationMapper notificationMapper,
                               GlobalMemoryMapper globalMemoryMapper,
                               AgentMessageMapper agentMessageMapper,
                               WorkReportMapper workReportMapper,
                               LlmUsageMapper llmUsageMapper,
                               SessionMapper sessionMapper,
                               ObjectMapper objectMapper,
                               JdbcTemplate jdbcTemplate,
                               com.verbot.output.service.OutputSnapshotStore outputSnapshotStore,
                               CallbackDedupStore callbackDedupStore,
                               TaskRunService taskRunService,
                               ToolResultEventMapper toolResultEventMapper,
                               EventStore eventStore,
                               com.verbot.task.service.WorkspacePathGuard workspacePathGuard) {
        this.taskMapper = taskMapper;
        this.agentMapper = agentMapper;
        this.taskStepMapper = taskStepMapper;
        this.conversationLogMapper = conversationLogMapper;
        this.outputMapper = outputMapper;
        this.notificationMapper = notificationMapper;
        this.globalMemoryMapper = globalMemoryMapper;
        this.agentMessageMapper = agentMessageMapper;
        this.workReportMapper = workReportMapper;
        this.llmUsageMapper = llmUsageMapper;
        this.sessionMapper = sessionMapper;
        this.objectMapper = objectMapper;
        this.jdbcTemplate = jdbcTemplate;
        this.outputSnapshotStore = outputSnapshotStore;
        this.callbackDedupStore = callbackDedupStore;
        this.taskRunService = taskRunService;
        this.toolResultEventMapper = toolResultEventMapper;
        this.eventStore = eventStore;
        this.workspacePathGuard = workspacePathGuard;
    }

    /** 兼容既有单测的构造器：使用默认（空白配置）边界。 */
    public CallbackServiceImpl(TaskMapper taskMapper,
                               AgentMapper agentMapper,
                               TaskStepMapper taskStepMapper,
                               ConversationLogMapper conversationLogMapper,
                               OutputMapper outputMapper,
                               NotificationMapper notificationMapper,
                               GlobalMemoryMapper globalMemoryMapper,
                               AgentMessageMapper agentMessageMapper,
                               WorkReportMapper workReportMapper,
                               LlmUsageMapper llmUsageMapper,
                               SessionMapper sessionMapper,
                               ObjectMapper objectMapper,
                               JdbcTemplate jdbcTemplate,
                               com.verbot.output.service.OutputSnapshotStore outputSnapshotStore,
                               CallbackDedupStore callbackDedupStore,
                               TaskRunService taskRunService,
                               ToolResultEventMapper toolResultEventMapper,
                               EventStore eventStore) {
        this(taskMapper, agentMapper, taskStepMapper, conversationLogMapper, outputMapper,
                notificationMapper, globalMemoryMapper, agentMessageMapper, workReportMapper,
                llmUsageMapper, sessionMapper, objectMapper, jdbcTemplate, outputSnapshotStore,
                callbackDedupStore, taskRunService, toolResultEventMapper, eventStore,
                com.verbot.task.service.WorkspacePathGuard.defaults());
    }

    // ---------------------------------------------------------------------
    // 1) 任务状态 -> tasks
    // ---------------------------------------------------------------------

    @Override
    public void callbackTaskPlan(Long taskId, CallbackTaskPlanRequest request) {
        requireTaskId(taskId);
        if (request == null || request.getSteps() == null) {
            throw invalid("请求体不能为空");
        }
        requireTaskExists(taskId);
        if (!claim(request.getRequestId(), "task_plan", taskId)) {
            return;
        }

        // 空列表视为"没有计划"：存 null，前端据此不显示计划区。
        // R-02：先按唯一口径规范化（order 1..N / tool 缺省 none / 描述 trim），
        // 保证回调 hash 与 Java 编辑/确认的 hash 来自同一份 JSON。
        List<TaskPlanStep> canonicalSteps;
        if (request.getSteps().isEmpty()) {
            canonicalSteps = List.of();
        } else {
            try {
                canonicalSteps = PlanHashSupport.canonicalSteps(request.getSteps());
            } catch (IllegalArgumentException e) {
                throw invalid("计划步骤不合法：" + e.getMessage());
            }
        }
        String json = null;
        if (!canonicalSteps.isEmpty()) {
            try {
                json = objectMapper.writeValueAsString(canonicalSteps);
            } catch (RuntimeException e) {
                throw invalid("计划步骤序列化失败");
            }
        }

        // R-02：计划 hash 与版本同源更新 —— hash 由 Java 按**落库 JSON** 重算，
        // version 在 SQL 内原子 +1（不读改写，避免并发生成互相覆盖）。
        String planHash = json == null ? PlanHashSupport.EMPTY_PLAN_HASH
                : PlanHashSupport.sha256Hex(json);
        if (json != null && StringUtils.hasText(request.getPlanHash())
                && !PlanHashSupport.sameHash(planHash, request.getPlanHash())) {
            log.warn("回调计划 hash 与 Java 重算不一致（以 Java 为准）：task_id={}", taskId);
        }
        var planUpdate = Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .set(Task::getPlanSteps, json)
                // 空计划：清空 hash（避免 hash 指向已不存在的旧计划）
                .set(Task::getPlanHash, json == null ? null : planHash)
                .set(Task::getUpdatedAt, LocalDateTime.now())
                .setSql("plan_version = COALESCE(plan_version, 0) + 1");
        taskMapper.update(null, planUpdate);
        log.info("回调落库任务计划：task_id={} steps={}", taskId, request.getSteps().size());
        if (request.getSteps() != null) {
            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("step_count", request.getSteps().size());
            payload.put("plan_hash", planHash);
            appendEvent(taskId, null, "plan_requested",
                    "plan:" + taskId + ":" + planHash + ":requested",
                    request.getRequestId(), payload);
        }
    }

    @Override
    public void callbackTaskStatus(Long taskId, CallbackTaskStatusRequest request) {
        requireTaskId(taskId);
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        String status = normalizeStatus(request.getStatus(), TASK_STATUSES, "任务状态");

        Task task = taskMapper.selectById(taskId);
        if (task == null) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "回调目标任务不存在（task_id=" + taskId + "）");
        }
        String runId = StringUtils.hasText(request.getRunId()) ? request.getRunId().trim() : null;
        String currentStatus = task.getStatus();

        // P5/B3：守卫全部前置于 claim —— 被拒绝的回调不消耗 request_id（与 R8 顺序一致）
        if (Integer.valueOf(1).equals(task.getIsDeleted())) {
            // R9 软删除后 Python 仍可能迟到回调；已删除任务不得被状态回调复活
            rejectTaskStatusCallback(taskId, runId, "task_deleted", currentStatus, status);
            return;
        }
        if (TERMINAL_TASK_STATUSES.contains(currentStatus)) {
            if (currentStatus.equals(status)) {
                // 同一终态的重复投递是幂等重放（非乱序），消费幂等键后不再写业务表
                claim(request.getRequestId(), "task_status", taskId);
                return;
            }
            // 终态不可逆：非终态回调与终态互换（如 cancelled 后 done）一律拒绝
            rejectTaskStatusCallback(taskId, runId, "terminal_state", currentStatus, status);
            return;
        }
        if (runId != null) {
            // P5/V2 协议：run_id 必须命中该任务的 active run，否则视为乱序/跨任务，拒绝推进
            TaskRun run = taskRunService.findByRunIdAndTaskId(runId, taskId);
            if (run == null) {
                rejectTaskStatusCallback(taskId, runId, "run_not_found", currentStatus, status);
                return;
            }
            if (!isActiveRun(run)) {
                rejectTaskStatusCallback(taskId, runId, "run_not_active", currentStatus, status);
                return;
            }
        } else if (!isLegacyTransitionAllowed(currentStatus, status)) {
            // 旧协议（无 run_id）无法绑定运行实例：只允许「非终态 → 合法后继」白名单
            rejectTaskStatusCallback(taskId, runId, "illegal_transition", currentStatus, status);
            return;
        }

        if (!claim(request.getRequestId(), "task_status", taskId)) {
            return;
        }

        LocalDateTime now = LocalDateTime.now();
        // 条件更新：is_deleted=0 且状态仍是校验时读到的值，并发终态迁移不会被覆盖
        LambdaUpdateWrapper<Task> update = Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getIsDeleted, 0)
                .eq(Task::getStatus, currentStatus)
                .set(Task::getStatus, status)
                .set(Task::getUpdatedAt, now);
        if (request.getResultSummary() != null) {
            update.set(Task::getResultSummary, request.getResultSummary());
        }
        if (request.getErrorMessage() != null) {
            update.set(Task::getErrorMessage, request.getErrorMessage());
        }
        if (request.getRetryCount() != null) {
            update.set(Task::getRetryCount, request.getRetryCount());
        }
        if (request.getStartedAt() != null) {
            update.set(Task::getStartedAt, request.getStartedAt());
        }
        if (request.getBudgetExceeded() != null) {
            // 独立列而不是从摘要文案推断：改文案不该改变状态语义
            update.set(Task::getBudgetExceeded, request.getBudgetExceeded());
        }
        if (request.getCompletedAt() != null) {
            update.set(Task::getCompletedAt, request.getCompletedAt());
        } else if (TERMINAL_TASK_STATUSES.contains(status)) {
            // 兜底：进入终态但 Python 未回传 completed_at 时，以回调到达时刻补齐，
            // 避免 tasks.completed_at 在 done/error/cancelled 后仍为 NULL。
            update.set(Task::getCompletedAt, now);
        }

        int rows = taskMapper.update(null, update);
        if (rows < 1) {
            // 校验后仍被并发改动（终态/软删除）：本次不推进，只留审计事件
            Task latest = taskMapper.selectById(taskId);
            if (latest == null) {
                throw new BusinessException(ResultCode.INTERNAL_ERROR,
                        "回调任务状态落库失败：任务已不存在（task_id=" + taskId + "）");
            }
            String reason = Integer.valueOf(1).equals(latest.getIsDeleted())
                    ? "task_deleted" : "concurrent_state_change";
            rejectTaskStatusCallback(taskId, runId, reason, latest.getStatus(), status);
            return;
        }
        log.info("回调落库 tasks: task_id={} status={}", taskId, status);

        // run 投影放在 tasks 写入之后：任务未推进时不得先收口/推进 run
        if (runId != null) {
            applyRunStatus(runId, request, status, now);
        }

        // 终态收口：任务已结束，把仍处于 pending/executing 的步骤一并关闭。
        // 背景（冒烟发现）：Java 在 execute 时建了占位步骤「任务已下发执行 / executing」，
        // 而纯对话任务不跑工具循环 → Python 不回调 steps → 该步骤会永远卡在 executing。
        if (TERMINAL_TASK_STATUSES.contains(status)) {
            int closed = taskStepMapper.update(null, Wrappers.<TaskStep>lambdaUpdate()
                    .eq(TaskStep::getTaskId, taskId)
                    .in(TaskStep::getStatus, OPEN_STEP_STATUSES)
                    .set(TaskStep::getStatus, terminalStepStatus(status))
                    .set(TaskStep::getCompletedAt, now)
                    .set(TaskStep::getUpdatedAt, now));
            if (closed > 0) {
                log.info("终态收口 task_steps: task_id={} 关闭 {} 个未闭合步骤 -> {}",
                        taskId, closed, terminalStepStatus(status));
            }
        }

        // WB-3b：reported 是“状态变化”的唯一事件（AG-6 §2.3 映射）。
        // - 有 run 的非终态：TaskRunService.recordReport 已写（按 request_id 幂等）；
        // - 有 run 的终态：markEnded 只写 run_ended，这里补一条 reported 作为状态变化证据；
        // - 无 run 的旧协议：recordReport 不参与，这里统一补。
        if (runId == null || TERMINAL_TASK_STATUSES.contains(status)) {
            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("status", status);
            payload.put("from_status", currentStatus);
            if (runId != null) {
                payload.put("run_id", runId);
            }
            String requestId = request.getRequestId();
            appendEvent(taskId, runId, "reported",
                    requestId == null ? null : "callback:task_status:" + requestId,
                    requestId, payload);
        }
    }

    // ---------------------------------------------------------------------
    // 1.1) run 心跳（P5/V2，T0-2a）
    // ---------------------------------------------------------------------

    @Override
    public void heartbeatRun(Long taskId, String runId, CallbackRunHeartbeatRequest request) {
        requireTaskId(taskId);
        if (!StringUtils.hasText(runId)) {
            throw invalid("run_id 不能为空");
        }
        LocalDateTime at = request == null ? null : request.getHeartbeatAt();
        String host = request == null ? null : request.getHost();
        // P5/R4：heartbeat_at 以服务端 NOW() 落库；客户端 at 只随日志保留，不参与失联判定
        if (!taskRunService.heartbeat(taskId, runId, at, host)) {
            // 契约只列了 200，未列 404（契约缺口已上报）；不得静默 200
            throw new BusinessException(ResultCode.NOT_FOUND,
                    "运行不存在（task_id=" + taskId + "，run_id=" + runId + "）");
        }
        log.debug("回调 run 心跳：task_id={} run_id={} at={} host={}", taskId, runId, at, host);
    }

    /**
     * 把已通过守卫的状态回调投影到 {@code task_runs}（P5/V2）。
     *
     * <p>调用前 {@link #callbackTaskStatus} 已校验 {@code runId} 属于该任务且处于
     * {@code pending/running}（P5/B3），并以 {@code tasks} 条件更新成功为前提；
     * 这里不再重复判断归属。</p>
     */
    private void applyRunStatus(String runId, CallbackTaskStatusRequest request,
                                String status, LocalDateTime now) {
        String summary = request.getResultSummary() != null
                ? request.getResultSummary() : request.getErrorMessage();
        if (RUNNING_REPORT_STATUSES.contains(status)) {
            LocalDateTime startedAt = request.getStartedAt() == null ? now : request.getStartedAt();
            taskRunService.markRunning(runId, startedAt);
            taskRunService.recordReport(runId, status, summary, request.getRequestId());
            return;
        }
        String endedReason = switch (status) {
            case "done" -> "completed";
            case "cancelled" -> "cancelled";
            default -> "error";
        };
        taskRunService.markEnded(runId, endedReason, status, summary);
    }

    /** run 是否为该任务当前可推进的 active run（{@code pending/running}）。 */
    private static boolean isActiveRun(TaskRun run) {
        return TaskRunService.STATE_PENDING.equals(run.getState())
                || TaskRunService.STATE_RUNNING.equals(run.getState());
    }

    /** 旧协议迁移白名单（P5/B3）：任意非终态可收口到终态，其余按状态表前进。 */
    private static boolean isLegacyTransitionAllowed(String current, String next) {
        if (TERMINAL_TASK_STATUSES.contains(next)) {
            return !TERMINAL_TASK_STATUSES.contains(current);
        }
        Set<String> allowed = LEGACY_NON_TERMINAL_TRANSITIONS.get(current);
        return allowed != null && allowed.contains(next);
    }

    /**
     * 记录一次被拒绝的任务状态回调（P5/B3）：只追加 {@code task_events}，不改任何业务表。
     *
     * <p>拒绝原因：{@code task_deleted} / {@code terminal_state} / {@code run_not_found} /
     * {@code run_not_active} / {@code illegal_transition} / {@code concurrent_state_change}。</p>
     */
    private void rejectTaskStatusCallback(Long taskId, String runId, String reason,
                                          String currentStatus, String requestedStatus) {
        String eventRunId = runId != null && runId.length() <= RUN_ID_MAX_LENGTH ? runId : null;
        String payload = "{\"reason\":\"" + reason + "\",\"current_status\":" + jsonText(currentStatus)
                + ",\"requested_status\":\"" + requestedStatus + "\"}";
        // WB-3b：保留既有 event_type 字符串与“每次拒绝一行”的审计语义；
        // 该事件可重复发生（同一 request_id 的重试会再次被拒），不生成 event_id。
        eventStore.appendBusinessEvent(new EventStore.BusinessEvent(
                taskId, eventRunId, EVENT_REPORT_REJECTED, payload, "system",
                null, null, LocalDateTime.now()));
        log.warn("任务状态回调被拒绝：task_id={} run_id={} reason={} current={} requested={}",
                taskId, runId, reason, currentStatus, requestedStatus);
    }

    /**
     * 业务回调同事务落 canonical 事件（WB-3b）。
     *
     * <p>职责边界：payload 只放引用/长度/哈希/枚举（正文留在 conversation_logs /
     * tool_result_events / outputs）；{@code event_type} 为 canonical-events.yaml
     * 登记字符串；事件写入失败会让整个回调事务回滚（关键事件 fail-closed）。</p>
     */
    private void appendEvent(Long taskId, String runId, String eventType, String semanticKey,
                             String correlationId, Map<String, Object> payload) {
        eventStore.appendBusinessEvent(new EventStore.BusinessEvent(
                taskId, runId, eventType, toJson(payload), "java", correlationId,
                semanticKey, LocalDateTime.now()));
    }

    /** payload 值转 JSON 字符串：状态来自 DB/枚举，仍做最小转义避免写出坏 JSON。 */
    private static String jsonText(String value) {
        if (value == null) {
            return "null";
        }
        return "\"" + value.replace("\\", "\\\\").replace("\"", "\\\"") + "\"";
    }

    // ---------------------------------------------------------------------
    // 2) 任务步骤 -> task_steps（幂等：按 task_id + run_id + step_order）
    // ---------------------------------------------------------------------

    @Override
    public void callbackTaskStep(Long taskId, CallbackTaskStepRequest request) {
        requireTaskId(taskId);
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        Integer stepOrder = request.getStepOrder();
        if (stepOrder == null || stepOrder < 1) {
            throw invalid("step_order 必须为不小于 1 的整数");
        }
        String status = normalizeStatus(request.getStatus(), STEP_STATUSES, "步骤状态");
        String stepType = resolveStepType(request.getStepType());
        requireTaskExists(taskId);
        if (!claim(request.getRequestId(), "task_step", taskId)) {
            return;
        }

        LocalDateTime now = LocalDateTime.now();
        String inputParamsJson = toJson(request.getInputParams());
        String tagsJson = toJson(request.getTags());
        // R-07：步骤行落 run 维度；空 run_id 是 legacy 兼容路径（WARN 后落 NULL，不伪造）。
        String runId = normalizeStepRunId(request.getRunId(), taskId);

        LambdaQueryWrapper<TaskStep> existingQuery = Wrappers.<TaskStep>lambdaQuery()
                .eq(TaskStep::getTaskId, taskId)
                .eq(TaskStep::getStepOrder, stepOrder);
        if (runId == null) {
            existingQuery.isNull(TaskStep::getRunId);
        } else {
            existingQuery.eq(TaskStep::getRunId, runId);
        }
        TaskStep existing = taskStepMapper.selectOne(existingQuery.last("LIMIT 1"));

        if (existing != null) {
            existing.setParentStepId(request.getParentStepId());
            existing.setDescription(request.getDescription());
            existing.setStepType(stepType);
            existing.setToolUsed(request.getToolUsed());
            existing.setInputParams(inputParamsJson);
            existing.setOutputResult(request.getOutputResult());
            existing.setTags(tagsJson);
            existing.setStatus(status);
            existing.setDurationMs(request.getDurationMs());
            existing.setStartedAt(request.getStartedAt());
            existing.setCompletedAt(request.getCompletedAt());
            existing.setUpdatedAt(now);
            taskStepMapper.updateById(existing);
            log.info("回调落库 task_steps(更新): task_id={} run_id={} step_order={} status={}",
                    taskId, runId, stepOrder, status);
        } else {
            TaskStep step = new TaskStep();
            step.setTaskId(taskId);
            step.setRunId(runId);
            step.setParentStepId(request.getParentStepId());
            step.setStepOrder(stepOrder);
            step.setDescription(request.getDescription());
            step.setStepType(stepType);
            step.setToolUsed(request.getToolUsed());
            step.setInputParams(inputParamsJson);
            step.setOutputResult(request.getOutputResult());
            step.setTags(tagsJson);
            step.setStatus(status);
            step.setDurationMs(request.getDurationMs());
            step.setStartedAt(request.getStartedAt());
            step.setCompletedAt(request.getCompletedAt());
            step.setCreatedAt(now);
            step.setUpdatedAt(now);
            taskStepMapper.insert(step);
            log.info("回调落库 task_steps(新增): task_id={} run_id={} step_order={} status={}",
                    taskId, runId, stepOrder, status);
        }

        // WB-3b：步骤事件与步骤行同事务；started/finished 由本次回调状态决定。
        String stepEventType = OPEN_STEP_STATUSES.contains(status)
                ? "task_step_started" : "task_step_finished";
        Map<String, Object> stepPayload = new LinkedHashMap<>();
        stepPayload.put("step_order", stepOrder);
        stepPayload.put("status", status);
        stepPayload.put("step_type", stepType);
        if (StringUtils.hasText(request.getToolUsed())) {
            stepPayload.put("tool", request.getToolUsed());
        }
        if (request.getDurationMs() != null) {
            stepPayload.put("duration_ms", request.getDurationMs());
        }
        appendEvent(taskId, runId, stepEventType,
                request.getRequestId() == null ? null : "callback:task_step:" + request.getRequestId(),
                request.getRequestId(), stepPayload);
    }

    /**
     * 步骤 run_id 归一化（R-07）：去空白；空/超长不截断冒充，按 {@code null} 落库并 WARN。
     *
     * <p>为空的只可能是旧版 Python（legacy）或未接 run 的回调；此时唯一键对 NULL 不判重，
     * 行为与本卡之前一致（按 task_id+step_order 更新）。新协议应始终带 run_id。</p>
     */
    private String normalizeStepRunId(String runId, Long taskId) {
        if (!StringUtils.hasText(runId)) {
            log.warn("任务步骤回调缺少 run_id，按 legacy 落 NULL（task_id={}）", taskId);
            return null;
        }
        String trimmed = runId.strip();
        if (trimmed.length() > RUN_ID_MAX_LENGTH) {
            log.warn("任务步骤回调 run_id 超长（>{}），按 NULL 落库: task_id={} run_id_chars={}",
                    RUN_ID_MAX_LENGTH, taskId, trimmed.length());
            return null;
        }
        return trimmed;
    }

    // ---------------------------------------------------------------------
    // 3) 对话日志 -> conversation_logs
    // ---------------------------------------------------------------------

    @Override
    public void callbackConversation(CallbackConversationRequest request) {
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        // P5/R8：先核验归属再 claim，避免伪造请求消耗 request_id 导致合法重试被幂等吞掉
        Owner owner = resolveOwner(request.getUserId(), request.getAgentId(), request.getTaskId(), true);
        if (!claim(request.getRequestId(), "conversations", request.getTaskId())) {
            return;
        }
        LocalDateTime now = LocalDateTime.now();
        String sessionId = resolveSessionId(request);
        ConversationLog conversationLog = new ConversationLog();
        conversationLog.setUserId(owner.userId());
        conversationLog.setAgentId(owner.agentId());
        conversationLog.setTaskId(request.getTaskId());
        conversationLog.setSessionId(sessionId);
        conversationLog.setRole(request.getRole());
        conversationLog.setContent(request.getContent());
        conversationLog.setTokenCount(request.getTokenCount());
        conversationLog.setMetadata(toJson(request.getMetadata()));
        conversationLog.setCreatedAt(now);
        conversationLog.setUpdatedAt(now);
        conversationLogMapper.insert(conversationLog);
        touchSessionAfterMessage(sessionId, owner.userId(), now);
        log.info("回调落库 conversation_logs: user_id={} agent_id={} role={} session_id={}",
                owner.userId(), owner.agentId(), request.getRole(), sessionId);

        // WB-3b：消息事件与消息行同事务；事件只引用 message_id/长度/哈希（不存正文）。
        // user 角色在本回调里只可能是 steer 注入的 user 消息（普通 user 消息由 Java 发送路径写）。
        boolean userRole = "user".equals(request.getRole());
        if (request.getTaskId() != null && conversationLog.getId() != null
                && (userRole || "assistant".equals(request.getRole()))) {
            String content = request.getContent() == null ? "" : request.getContent();
            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("message_id", conversationLog.getId());
            payload.put("session_id", sessionId);
            payload.put("content_chars", content.length());
            payload.put("content_sha256", sha256Hex(content));
            payload.put("content_origin", userRole ? "callback_steered" : "callback_conversation");
            if (request.getMetadata() != null) {
                payload.put("metadata_keys", request.getMetadata().keySet());
            }
            String semanticKey = request.getRequestId() != null
                    ? "callback:conversations:" + request.getRequestId()
                    : "message:" + (userRole ? "user" : "assistant") + ":"
                    + request.getTaskId() + ":" + conversationLog.getId();
            appendEvent(request.getTaskId(), null,
                    userRole ? "message_user_submitted" : "message_assistant_committed",
                    semanticKey, request.getRequestId(), payload);
        }
    }

    /** 回调体未带 session_id 时按 {@code task_id} 反查（P4.5 §5.1）。 */
    private String resolveSessionId(CallbackConversationRequest request) {
        if (StringUtils.hasText(request.getSessionId())) {
            return request.getSessionId().trim();
        }
        if (request.getTaskId() == null) {
            return null;
        }
        Task task = taskMapper.selectById(request.getTaskId());
        return task == null ? null : task.getSessionId();
    }

    /** 消息落库后刷新会话汇总：{@code message_count+1} 与 {@code last_message_at}。 */
    private void touchSessionAfterMessage(String sessionId, Long userId, LocalDateTime now) {
        if (!StringUtils.hasText(sessionId) || userId == null) {
            return;
        }
        sessionMapper.update(null, Wrappers.<Session>lambdaUpdate()
                .eq(Session::getSessionId, sessionId)
                .eq(Session::getUserId, userId)
                .eq(Session::getIsDeleted, 0)
                .setSql("message_count = message_count + 1")
                .set(Session::getLastMessageAt, now)
                .set(Session::getUpdatedAt, now));
    }

    // ---------------------------------------------------------------------
    // 4) 产出文件 -> outputs
    // ---------------------------------------------------------------------

    @Override
    public void callbackOutput(CallbackOutputRequest request) {
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        // D1-2 lineage：run_id 非空时必须属于该 task（非法 400，不落行、不消耗幂等键）；
        // 旧 writer 不传三字段时保持 NULL（未知来源，不伪造）。
        String runId = StringUtils.hasText(request.getRunId()) ? request.getRunId().trim() : null;
        if (runId != null && taskRunService.findByRunIdAndTaskId(runId, request.getTaskId()) == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "run_id 不属于该任务（task_id=" + request.getTaskId() + "，run_id=" + runId + "）");
        }
        Integer stepOrder = request.getStepOrder();
        if (stepOrder != null && stepOrder < 1) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "step_order 必须为不小于 1 的整数");
        }
        String sourceTool = StringUtils.hasText(request.getSourceTool())
                ? request.getSourceTool().trim() : null;
        if (sourceTool != null && sourceTool.length() > 64) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "source_tool 超长（最大 64 字符）");
        }
        // V2-A2：task 归属与文件根校验都在 claim/INSERT/快照之前；失败不消耗幂等键。
        Task outputTask = request.getTaskId() == null ? null : taskMapper.selectById(request.getTaskId());
        if (request.getTaskId() != null
                && (outputTask == null || (outputTask.getIsDeleted() != null && outputTask.getIsDeleted() == 1))) {
            throw new BusinessException(ResultCode.NOT_FOUND, "产出绑定的任务不存在或已删除");
        }
        if (outputTask != null
                && ((request.getUserId() != null
                        && !java.util.Objects.equals(request.getUserId(), outputTask.getUserId()))
                    || (request.getAgentId() != null
                        && !java.util.Objects.equals(request.getAgentId(), outputTask.getAgentId())))) {
            // 产出登记属于写入入口：归属不一致按 404 拒绝（不泄露任务是否存在），不消耗幂等键。
            throw new BusinessException(ResultCode.NOT_FOUND, "产出绑定的任务归属不一致");
        }
        Owner owner = resolveOwner(request.getUserId(), request.getAgentId(), request.getTaskId(), true);
        if (outputTask != null && (!java.util.Objects.equals(owner.userId(), outputTask.getUserId())
                || !java.util.Objects.equals(owner.agentId(), outputTask.getAgentId()))) {
            throw new BusinessException(ResultCode.NOT_FOUND, "产出绑定的任务归属不一致");
        }
        String canonicalFilePath = workspacePathGuard.normalizeRegisteredOutput(
                request.getFilePath(), outputTask == null ? null : outputTask.getWorkspacePath());
        if (!claim(request.getRequestId(), "outputs", request.getTaskId())) {
            return;
        }
        LocalDateTime now = LocalDateTime.now();
        Output output = new Output();
        output.setUserId(owner.userId());
        output.setAgentId(owner.agentId());
        output.setTaskId(request.getTaskId());
        output.setFileName(request.getFileName());
        output.setFileType(request.getFileType());
        output.setFilePath(request.getFilePath());
        output.setFileSize(request.getFileSize());
        output.setRunId(runId);
        output.setStepOrder(stepOrder);
        output.setSourceTool(sourceTool);
        output.setIsDeleted(false);
        output.setCreatedAt(now);
        output.setUpdatedAt(now);
        outputMapper.insert(output);
        // 立刻快照：Agent 可能马上改写同一路径，晚一步就只剩"当前内容"了
        if (output.getId() != null) {
            outputSnapshotStore.save(output.getId(), canonicalFilePath);
        }
        log.info("回调落库 outputs: user_id={} file_name={} run_id={} step_order={} source_tool={}",
                owner.userId(), request.getFileName(), runId, stepOrder, sourceTool);

        // WB-3b：产物事件与 outputs 行同事务；只存元数据引用，不存文件正文。
        // D1-2：payload additive 引用 run/step/tool（空值不写键，旧事件语义不变）。
        if (request.getTaskId() != null && output.getId() != null) {
            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("output_id", output.getId());
            payload.put("file_name", request.getFileName());
            payload.put("file_type", request.getFileType());
            payload.put("file_size", request.getFileSize());
            if (runId != null) {
                payload.put("run_id", runId);
            }
            if (stepOrder != null) {
                payload.put("step_order", stepOrder);
            }
            if (sourceTool != null) {
                payload.put("source_tool", sourceTool);
            }
            appendEvent(request.getTaskId(), null, "artifact_created",
                    "artifact:" + output.getId(), request.getRequestId(), payload);
        }
    }

    // ---------------------------------------------------------------------
    // 5) 通知 -> notifications
    // ---------------------------------------------------------------------

    @Override
    public void callbackNotification(CallbackNotificationRequest request) {
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        Owner owner = resolveOwner(request.getUserId(), request.getAgentId(), request.getTaskId(), true);
        if (!claim(request.getRequestId(), "notifications", request.getTaskId())) {
            return;
        }
        LocalDateTime now = LocalDateTime.now();
        Notification notification = new Notification();
        notification.setUserId(owner.userId());
        notification.setType(request.getType());
        notification.setTitle(request.getTitle());
        notification.setContent(request.getContent());
        notification.setAgentId(owner.agentId());
        notification.setTaskId(request.getTaskId());
        notification.setIsRead(false);
        notification.setCreatedAt(now);
        notification.setUpdatedAt(now);
        notificationMapper.insert(notification);
        log.info("回调落库 notifications: user_id={} type={}", owner.userId(), request.getType());

        // WB-3b：通知事件与 notifications 行同事务（非关键事件；失败不影响业务可用性由
        // 调用方决定，本卡与业务同事务 = 证据不缺）。
        if (request.getTaskId() != null && notification.getId() != null) {
            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("notification_id", notification.getId());
            payload.put("notification_type", request.getType());
            payload.put("title_chars", request.getTitle() == null ? 0 : request.getTitle().length());
            appendEvent(request.getTaskId(), null, "notification_sent",
                    "notification:" + notification.getId(), request.getRequestId(), payload);
        }
    }

    // ---------------------------------------------------------------------
    // 6) 全局记忆 -> global_memories（source 固定 ai_extracted）
    // ---------------------------------------------------------------------

    @Override
    public Long callbackMemory(CallbackMemoryRequest request) {
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        // P5/R8：全局记忆没有 task 上下文，按 agent_id 反查 agents.user_id 核验归属
        Owner owner = resolveOwner(request.getUserId(), request.getAgentId(), null, true);
        if (!claim(request.getRequestId(), "memories", null)) {
            return findExistingMemoryId(request, owner.userId());
        }
        LocalDateTime now = LocalDateTime.now();
        GlobalMemory memory = new GlobalMemory();
        memory.setUserId(owner.userId());
        memory.setCategory(request.getCategory());
        memory.setContent(request.getContent());
        memory.setSource(MEMORY_SOURCE_AI_EXTRACTED);
        // R-09：AI 抽取的记忆必须经用户审核才能出现在普通列表 / 语义召回。
        memory.setReviewStatus(MEMORY_REVIEW_PENDING);
        memory.setApprovedBy(null);
        memory.setApprovedAt(null);
        memory.setIsDeleted(false);
        memory.setCreatedAt(now);
        memory.setUpdatedAt(now);
        globalMemoryMapper.insert(memory);
        log.info("回调落库 global_memories: id={} user_id={} category={}",
                memory.getId(), owner.userId(), request.getCategory());
        // 回传 id 供 Python 建向量索引（memory_vectors.source_id 为 NOT NULL）。
        // MyBatis-Plus 的 IdType.AUTO 会在 insert 后把自增主键回填到实体上。
        return memory.getId();
    }

    /**
     * 幂等命中时回查首次落库的记录 id。
     *
     * <p>幂等账本（{@code callback_dedup}）只存 {@code request_id} 标记、不存业务 id，
     * 故按「同 user_id + category + content 且未软删」回查最新一条。全局记忆由 LLM 抽取，
     * 同一 request_id 的内容必然一致，故该回查在重试场景下是可靠的；查不到则返回 null。</p>
     */
    private Long findExistingMemoryId(CallbackMemoryRequest request, Long userId) {
        GlobalMemory existing = globalMemoryMapper.selectOne(
                Wrappers.<GlobalMemory>lambdaQuery()
                        .eq(GlobalMemory::getUserId, userId)
                        .eq(GlobalMemory::getCategory, request.getCategory())
                        .eq(GlobalMemory::getContent, request.getContent())
                        .eq(GlobalMemory::getIsDeleted, false)
                        .orderByDesc(GlobalMemory::getId)
                        .last("LIMIT 1"));
        return existing == null ? null : existing.getId();
    }

    // ---------------------------------------------------------------------
    // 7) 通信审计消息 -> agent_messages（M1-D，按 request_id 幂等）
    // ---------------------------------------------------------------------

    @Override
    public void callbackMessage(CallbackMessageRequest request) {
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        if (request.getSenderAgentId() == null) {
            throw invalid("sender_agent_id 不能为空（agent_messages.sender_agent_id 为 NOT NULL）");
        }
        if (!claim(request.getRequestId(), "messages", request.getTaskId())) {
            return;
        }
        LocalDateTime now = LocalDateTime.now();
        AgentMessage message = new AgentMessage();
        message.setWorkspaceId(request.getWorkspaceId());
        message.setSenderAgentId(request.getSenderAgentId());
        message.setRecipientAgentId(request.getRecipientAgentId());
        message.setMessageType(request.getMessageType());
        message.setTaskId(request.getTaskId());
        message.setRequestId(request.getRequestId());
        message.setDedupKey(request.getDedupKey());
        message.setPurpose(request.getPurpose());
        message.setInfoScope(toJson(request.getInfoScope()));
        message.setBody(toJson(request.getBody()));
        message.setStatus(resolveMessageStatus(request.getStatus()));
        message.setPriority(request.getPriority() == null ? 0 : request.getPriority());
        message.setTokenBudget(request.getTokenBudget());
        message.setCreatedAt(now);
        message.setUpdatedAt(now);
        agentMessageMapper.insert(message);
        log.info("回调落库 agent_messages: sender={} recipient={} type={} status={}",
                request.getSenderAgentId(), request.getRecipientAgentId(),
                request.getMessageType(), message.getStatus());
    }

    // ---------------------------------------------------------------------
    // 8) 结构化工作报告 -> work_reports（M1-F，按 request_id 幂等）
    // ---------------------------------------------------------------------

    @Override
    public void callbackReport(CallbackReportRequest request) {
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        if (request.getAgentId() == null || request.getTaskId() == null) {
            throw invalid("agent_id 与 task_id 不能为空（工作报告必填）");
        }
        if (!StringUtils.hasText(request.getStatus())) {
            throw invalid("status 不能为空（工作报告必填）");
        }
        if (!StringUtils.hasText(request.getSummary())) {
            throw invalid("summary 不能为空（工作报告必填）");
        }
        if (!claim(request.getRequestId(), "reports", request.getTaskId())) {
            return;
        }
        LocalDateTime now = LocalDateTime.now();
        WorkReport report = new WorkReport();
        report.setWorkspaceId(request.getWorkspaceId());
        report.setAgentId(request.getAgentId());
        report.setTaskId(request.getTaskId());
        report.setStatus(request.getStatus());
        report.setSummary(request.getSummary());
        report.setDeliverables(toJson(request.getDeliverables()));
        report.setConclusions(toJson(request.getConclusions()));
        report.setEvidence(toJson(request.getEvidence()));
        report.setOpenIssues(toJson(request.getOpenIssues()));
        report.setBlockers(request.getBlockers());
        report.setFollowUps(request.getFollowUps());
        report.setInfoUpdatedAt(request.getInfoUpdatedAt());
        report.setCreatedAt(now);
        report.setUpdatedAt(now);
        workReportMapper.insert(report);
        log.info("回调落库 work_reports: agent_id={} task_id={} status={}",
                request.getAgentId(), request.getTaskId(), request.getStatus());
    }

    // ---------------------------------------------------------------------
    // 9) 成本统计 -> llm_usage（M1-G，按 request_id 幂等）
    // ---------------------------------------------------------------------

    @Override
    public void callbackUsage(CallbackUsageRequest request) {
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        if (!StringUtils.hasText(request.getModelName())) {
            throw invalid("model_name 不能为空（成本统计必填）");
        }
        // P5/R8：用量可以没有归属（系统级调用），但一旦声明了身份就必须能核验
        boolean hasIdentity = request.getTaskId() != null
                || request.getAgentId() != null || request.getUserId() != null;
        Owner owner = hasIdentity
                ? resolveOwner(request.getUserId(), request.getAgentId(), request.getTaskId(), false)
                : new Owner(null, null);
        if (!claim(request.getRequestId(), "usage", request.getTaskId())) {
            return;
        }
        LocalDateTime now = LocalDateTime.now();
        LlmUsage usage = new LlmUsage();
        usage.setWorkspaceId(request.getWorkspaceId());
        usage.setUserId(owner.userId());
        usage.setAgentId(owner.agentId());
        usage.setTaskId(request.getTaskId());
        usage.setRunId(normalizeUsageRunId(request.getRunId(), request.getTaskId()));
        usage.setPrefixHash(normalizePrefixHash(request.getPrefixHash(), request.getTaskId()));
        usage.setModelName(request.getModelName());
        usage.setInputTokens(request.getInputTokens());
        usage.setOutputTokens(request.getOutputTokens());
        usage.setLlmCalls(request.getLlmCalls() == null ? 0 : request.getLlmCalls());
        usage.setCommRequests(request.getCommRequests() == null ? 0 : request.getCommRequests());
        // 旧口径列保留（NOT NULL DEFAULT 0）：缺省仍写 0，与历史行为一致，不回填、不混用
        usage.setCacheHits(request.getCacheHits() == null ? 0 : request.getCacheHits());
        // R-07 新口径：未知保持 NULL（not_reported），禁止写 0
        usage.setCachedInputTokens(request.getCachedInputTokens());
        usage.setCacheCreationInputTokens(request.getCacheCreationInputTokens());
        usage.setCacheReportStatus(normalizeCacheReportStatus(request.getCacheReportStatus()));
        usage.setToolCacheHits(request.getToolCacheHits());
        usage.setWaitMs(request.getWaitMs());
        usage.setDurationMs(request.getDurationMs());
        usage.setSuccess(request.getSuccess() == null || request.getSuccess());
        // 保守默认：缺省视为估算值，绝不把「未知」当成「实测」（M1-G 已知陷阱①）。
        usage.setIsEstimated(request.getIsEstimated() == null || request.getIsEstimated());
        usage.setFailReason(request.getFailReason());
        usage.setCreatedAt(now);
        usage.setUpdatedAt(now);
        llmUsageMapper.insert(usage);
        log.info("回调落库 llm_usage: model={} in={} out={} run_id={} cached_in={} cache_status={} estimated={}",
                request.getModelName(), request.getInputTokens(), request.getOutputTokens(),
                usage.getRunId(), usage.getCachedInputTokens(), usage.getCacheReportStatus(),
                usage.getIsEstimated());

        // WB-3b：成本聚合事件（非关键）；无 task 的系统级用量不进 canonical（D2）。
        if (request.getTaskId() != null) {
            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("input_tokens", request.getInputTokens());
            payload.put("output_tokens", request.getOutputTokens());
            payload.put("llm_calls", usage.getLlmCalls());
            payload.put("is_estimated", usage.getIsEstimated());
            payload.put("duration_ms", request.getDurationMs());
            payload.put("model_name", request.getModelName());
            appendEvent(request.getTaskId(), null, "cost_summarized",
                    request.getRequestId() == null ? null
                            : "cost:" + request.getTaskId() + ":" + request.getRequestId(),
                    request.getRequestId(), payload);
        }
    }

    /**
     * 用量 run_id 归一化（R-07）：去空白；空/超长不截断冒充，按 {@code null} 落库并 WARN。
     *
     * <p>{@code llm_usage.run_id} 是 VARCHAR(36)，且不参与唯一键，超长没有结构风险；
     * 但截断会伪造出一个不存在的 run 归属，所以宁可留 NULL。</p>
     */
    private String normalizeUsageRunId(String runId, Long taskId) {
        if (!StringUtils.hasText(runId)) {
            return null;
        }
        String trimmed = runId.strip();
        if (trimmed.length() > RUN_ID_MAX_LENGTH) {
            log.warn("用量回调 run_id 超长（>{}），按 NULL 落库: task_id={} run_id_chars={}",
                    RUN_ID_MAX_LENGTH, taskId, trimmed.length());
            return null;
        }
        return trimmed;
    }

    /** 前缀哈希只接受 64 位小写 hex；非法值按 null 落库，不把脏值当 A/B 证据。 */
    private String normalizePrefixHash(String prefixHash, Long taskId) {
        if (!StringUtils.hasText(prefixHash)) {
            return null;
        }
        String normalized = prefixHash.strip().toLowerCase(java.util.Locale.ROOT);
        if (!normalized.matches("[0-9a-f]{64}")) {
            log.warn("用量回调 prefix_hash 非法（非 64 位 hex），按 NULL 落库: task_id={}", taskId);
            return null;
        }
        return normalized;
    }

    /**
     * 缓存上报状态归一化（R-07）：缺省保持 NULL（未知）；非法值直接拒绝，不写脏值。
     *
     * <p>不在此处根据 token 是否为空反推 {@code reported/not_reported}：
     * 「有数就是 reported」是猜测，缺失时 Python 必须显式上报 not_reported。</p>
     */
    private String normalizeCacheReportStatus(String status) {
        if (!StringUtils.hasText(status)) {
            return null;
        }
        String normalized = status.strip();
        if (!CACHE_REPORT_STATUSES.contains(normalized)) {
            throw invalid("cache_report_status 取值非法：" + normalized
                    + "（仅支持 reported/not_reported/unsupported）");
        }
        return normalized;
    }

    // ---------------------------------------------------------------------
    // 10) 工具结果账本 -> tool_result_events（P6/A1，只追加）
    // ---------------------------------------------------------------------

    /**
     * 回调工具结果原文入账（P6/A1）。
     *
     * <p>语义：Python 每执行完一个工具，把【折叠前的完整正文】上报一次，Java 追加一行。
     * 本方法只写 {@code tool_result_events}，不改 {@code tasks} / {@code task_steps}，
     * 也不推进任何状态——账本是审计旁路，与状态机解耦。</p>
     *
     * <p>与 P6/C1 的关系：C1 的上下文折叠只作用于「喂给模型的那一份」，被折掉的中段
     * 不可逆丢弃。CLC 的负债闭环要求「压缩即可偿还」，偿还的前提是原文另有归属，本表即该归属。
     * 返回值就是归属坐标：Python 把它写进折叠脚注，人/模型据此可查回原文。</p>
     *
     * <p>幂等（两道互补防线）：先按 {@code request_id} 走 {@code callback_dedup}，拦住同一逻辑
     * 回调的重试投递；再靠唯一键 {@code (task_id, run_id, step_order, tool_call_id)} 兜住并发/
     * 跨进程重复。四列全部 NOT NULL，且必须四列一起看：{@code step_order} 每次 run（含续跑同一
     * run）都从 1 重新计数，同一轮 LLM 还可并行发多个 tool_calls——少任一维都会把后续正文
     * 当重复而静默丢弃，而「静默丢行」正是账本最不能接受的失效。</p>
     *
     * <p>不静默丢：{@code run_id} 超长、定长列超长、正文超入账上限都只在落库值上体现并 WARN，
     * {@code char_count} 始终记原文总长、{@code ledger_truncated} 标记被截断的行。</p>
     */
    @Override
    public Long callbackToolResult(Long taskId, CallbackToolResultRequest request) {
        requireTaskId(taskId);
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        Integer stepOrder = request.getStepOrder();
        if (stepOrder == null || stepOrder < 1) {
            throw invalid("step_order 必须为不小于 1 的整数");
        }
        String status = normalizeStatus(request.getStatus(), TOOL_RESULT_STATUSES, "工具结果状态");
        if (!StringUtils.hasText(request.getTool())) {
            throw invalid("tool 不能为空");
        }
        if (!StringUtils.hasText(request.getToolCallId())) {
            // 唯一键第四维，缺它就无法区分同一 step_order 下的并行/重放调用。
            throw invalid("tool_call_id 不能为空");
        }
        requireTaskExists(taskId);

        String runId = normalizeLedgerRunId(request.getRunId(), taskId);
        String tool = capVarchar("tool_result_events.tool", request.getTool().strip(), TOOL_LEDGER_TOOL_MAX_CHARS);
        String toolCallId = capVarchar("tool_result_events.tool_call_id", request.getToolCallId().strip(),
                TOOL_LEDGER_CALL_ID_MAX_CHARS);
        String message = capVarchar("tool_result_events.message", request.getMessage(),
                TOOL_LEDGER_MESSAGE_MAX_CHARS);

        // request_id 命中即重复投递：不再新增行，但要把已有行的 id 如实话回去（脚注要引用它）。
        if (!claim(request.getRequestId(), "tool_result", taskId)) {
            Long existing = findLedgerId(taskId, runId, stepOrder, toolCallId);
            log.info("工具结果回调重复投递（request_id 命中）: task_id={} run_id={} step_order={} "
                            + "tool_call_id={} 已有行={}",
                    taskId, runId, stepOrder, toolCallId, existing);
            return existing;
        }

        String content = request.getContent();
        int receivedChars = content == null ? 0 : content.length();
        // char_count 记「截断前的原文总长」：客户端声明值偏小或缺省时，按实收长度兜底。
        Integer declared = request.getCharCount();
        int charCount = declared == null || declared < receivedChars ? receivedChars : declared;
        boolean ledgerTruncated = false;
        if (toolLedgerMaxChars > 0 && receivedChars > toolLedgerMaxChars) {
            content = truncateAtCharBoundary(content, toolLedgerMaxChars);
            ledgerTruncated = true;
        }

        ToolResultEvent event = new ToolResultEvent();
        event.setTaskId(taskId);
        event.setRunId(runId);
        event.setStepOrder(stepOrder);
        event.setTool(tool);
        event.setToolCallId(toolCallId);
        event.setStatus(status);
        event.setMessage(message);
        event.setContent(content);
        event.setCharCount(charCount);
        event.setLedgerTruncated(ledgerTruncated ? 1 : 0);
        event.setSourceTruncated(Boolean.TRUE.equals(request.getSourceTruncated()) ? 1 : 0);
        // sha256 由服务端按最终入库正文计算：读回即可自校验，不采信客户端值。
        event.setSha256(sha256Hex(content));
        event.setDurationMs(request.getDurationMs());
        event.setCreatedAt(LocalDateTime.now());
        try {
            toolResultEventMapper.insert(event);
        } catch (DuplicateKeyException e) {
            // 同一 (task_id, run_id, step_order, tool_call_id) 已有行：账本只保留首份原文。
            Long existing = findLedgerId(taskId, runId, stepOrder, toolCallId);
            log.info("工具结果已入账，忽略重复投递: task_id={} run_id={} step_order={} tool={} 已有行={}",
                    taskId, runId, stepOrder, tool, existing);
            return existing;
        }
        log.info("回调入账 tool_result_events: id={} task_id={} run_id={} step_order={} tool={} status={} "
                        + "chars={} ledger_truncated={} source_truncated={} sha256={}",
                event.getId(), taskId, runId, stepOrder, tool, status, charCount, ledgerTruncated,
                event.getSourceTruncated(), event.getSha256());

        // WB-3b：工具结果事件与账本行同事务；事件只引用 ledger_id/长度/哈希，不复制正文。
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("ledger_id", event.getId());
        payload.put("step_order", stepOrder);
        payload.put("tool", tool);
        payload.put("tool_call_id", toolCallId);
        payload.put("status", status);
        payload.put("content_chars", charCount);
        payload.put("content_sha256", event.getSha256());
        payload.put("ledger_truncated", ledgerTruncated);
        payload.put("source_truncated", event.getSourceTruncated() == 1);
        if (request.getDurationMs() != null) {
            payload.put("duration_ms", request.getDurationMs());
        }
        appendEvent(taskId, runId == null || runId.isEmpty() ? null : runId,
                "tool_result_recorded",
                "tool_result:" + taskId + ":" + runId + ":" + stepOrder + ":" + toolCallId,
                request.getRequestId(), payload);
        return event.getId();
    }

    // ---------------------------------------------------------------------
    // 10.1) 工具结果账本读取（CLC-R1 / R1-B，只读）
    // ---------------------------------------------------------------------

    /**
     * 读取账本片段（只读）。
     *
     * <p>安全边界：先校验任务归属（{@code tasks.id=task_id AND tasks.user_id=user_id}），
     * 再以 {@code (id=result_id AND task_id=task_id)} 查行；任一不满足统一 404，
     * 不泄露其他用户/任务的行是否存在。查询不改任何表，也不写事件。</p>
     *
     * <p>返回的 {@code content_slice} 按 UTF-16 字符边界截取（中文不会乱码）；
     * 若切点落在代理对中间则调整边界，保证不劈开 emoji 且分页可推进。
     * {@code total_chars} 是落库 {@code content} 的长度，账本行本身被入账上限截断时
     * {@code ledger_truncated=true}——不把前缀冒充全文。</p>
     */
    @Override
    public CallbackToolResultReadData readToolResult(Long taskId, Long userId, Long resultId,
                                                     Integer offset, Integer maxChars) {
        if (taskId == null || taskId <= 0) {
            throw invalidParam("task_id 必须为正整数");
        }
        if (userId == null || userId <= 0) {
            throw invalidParam("user_id 必须为正整数");
        }
        if (resultId == null || resultId <= 0) {
            throw invalidParam("result_id 必须为正整数");
        }
        int requestedOffset = offset == null ? 0 : offset;
        if (requestedOffset < 0) {
            throw invalidParam("offset 不能为负");
        }
        int limit = maxChars == null ? TOOL_RESULT_READ_MAX_CHARS_DEFAULT : maxChars;
        if (limit < 1 || limit > TOOL_RESULT_READ_MAX_CHARS_LIMIT) {
            throw invalidParam("max_chars 必须介于 1 与 " + TOOL_RESULT_READ_MAX_CHARS_LIMIT + " 之间");
        }

        Task task = taskMapper.selectById(taskId);
        if (task == null || Integer.valueOf(1).equals(task.getIsDeleted())
                || !userId.equals(task.getUserId())) {
            // 四种情况（任务不存在/软删/不属于该用户/行不属于该任务）统一 404，不枚举
            throw new BusinessException(ResultCode.NOT_FOUND, "工具结果账本不存在");
        }

        ToolResultEvent row = toolResultEventMapper.selectOne(
                Wrappers.<ToolResultEvent>lambdaQuery()
                        .eq(ToolResultEvent::getId, resultId)
                        .eq(ToolResultEvent::getTaskId, taskId)
                        .last("LIMIT 1"));
        if (row == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "工具结果账本不存在");
        }

        String content = row.getContent() == null ? "" : row.getContent();
        int totalChars = content.length();
        int[] bounds = sliceBounds(content, requestedOffset, limit);
        int actualOffset = bounds[0];
        int end = bounds[1];
        String slice = content.substring(actualOffset, end);
        boolean hasMore = end < totalChars;

        log.info("读取工具结果账本：task_id={} result_id={} offset={} max_chars={} "
                        + "slice_chars={} total_chars={} has_more={} ledger_truncated={}",
                taskId, resultId, actualOffset, limit, slice.length(), totalChars, hasMore,
                Integer.valueOf(1).equals(row.getLedgerTruncated()));

        return new CallbackToolResultReadData(
                row.getId(),
                row.getTaskId(),
                row.getRunId() == null ? "" : row.getRunId(),
                row.getStepOrder(),
                row.getTool(),
                row.getToolCallId(),
                row.getStatus(),
                slice,
                actualOffset,
                hasMore ? end : null,
                totalChars,
                hasMore,
                content.isEmpty() ? null : sha256Hex(content),
                Integer.valueOf(1).equals(row.getLedgerTruncated()),
                Integer.valueOf(1).equals(row.getSourceTruncated()),
                row.getCreatedAt());
    }

    /**
     * 计算切片边界（UTF-16 字符下标），避免把代理对劈开。
     *
     * <p>起始落点若在低位代理上，前退一位补全代理对；结束落点若在高位代理上，
     * 能退则退一位（留到下一页），退不了则进位一位（``max_chars=1`` 时仍要能推进，
     * 否则分页会死循环）。</p>
     *
     * @return {@code [start, end]}（均为左闭右开边界）
     */
    static int[] sliceBounds(String content, int offset, int maxChars) {
        int total = content == null ? 0 : content.length();
        int start = Math.min(Math.max(offset, 0), total);
        if (start > 0 && start < total
                && Character.isLowSurrogate(content.charAt(start))
                && Character.isHighSurrogate(content.charAt(start - 1))) {
            start--;
        }
        int end = Math.min(total, start + maxChars);
        if (end < total && end > start && Character.isHighSurrogate(content.charAt(end - 1))) {
            if (end - 1 > start) {
                end--;
            } else {
                end++;
            }
        }
        return new int[] {start, end};
    }

    /** 参数非法：HTTP 400 + 冻结码 40001（与写路径的 50001 口径区分）。 */
    private BusinessException invalidParam(String message) {
        return new BusinessException(ResultCode.PARAM_INVALID, "账本读取参数校验失败：" + message);
    }

    /** 按唯一键回查已入账行的 id（重复投递时给 Python 一个可引用的坐标）；查不到返回 {@code null}。 */
    private Long findLedgerId(Long taskId, String runId, Integer stepOrder, String toolCallId) {
        ToolResultEvent existing = toolResultEventMapper.selectOne(Wrappers.<ToolResultEvent>lambdaQuery()
                .eq(ToolResultEvent::getTaskId, taskId)
                .eq(ToolResultEvent::getRunId, runId)
                .eq(ToolResultEvent::getStepOrder, stepOrder)
                .eq(ToolResultEvent::getToolCallId, toolCallId)
                .last("LIMIT 1"));
        return existing == null ? null : existing.getId();
    }

    /**
     * 账本 {@code run_id} 兜底：空白按空串入账，超过 CHAR(36) 不截断冒充、同样按空串并 WARN。
     *
     * <p>用空串而不是 NULL：本列参与唯一键，MySQL 唯一索引对 NULL 不判重，留 NULL 会让
     * 结构性判重整条失效。空串少掉的只是「与 task_runs 的关联」，不影响账本自身的唯一性。</p>
     */
    private String normalizeLedgerRunId(String runId, Long taskId) {
        if (!StringUtils.hasText(runId)) {
            return "";
        }
        String trimmed = runId.strip();
        if (trimmed.length() > RUN_ID_MAX_LENGTH) {
            log.warn("工具结果入账 run_id 超长（>{}），该维度按空串入账: task_id={} run_id_chars={}",
                    RUN_ID_MAX_LENGTH, taskId, trimmed.length());
            return "";
        }
        return trimmed;
    }

    /** 定长 VARCHAR 列兜底：超长按字符边界截断并 WARN，不让整条回调因单个非关键列失败。 */
    private String capVarchar(String column, String value, int maxChars) {
        if (value == null || value.length() <= maxChars) {
            return value;
        }
        log.warn("回调字段超长已截断: column={} max_chars={} actual_chars={}", column, maxChars, value.length());
        return truncateAtCharBoundary(value, maxChars);
    }

    /**
     * 按字符数截断，切点若落在代理对中间则前退 1，避免留下孤立代理项（utf8mb4 无法编码）。
     *
     * <p>按字符而非字节截断：列宽（MEDIUMTEXT 16MB / VARCHAR 512）在正常取值下不会是瓶颈，
     * 而「上限」的业务语义是「多少字的正文还看得回来」。</p>
     */
    static String truncateAtCharBoundary(String value, int maxChars) {
        if (value == null || value.length() <= maxChars) {
            return value;
        }
        int cut = maxChars;
        if (Character.isHighSurrogate(value.charAt(cut - 1))) {
            cut--;
        }
        return value.substring(0, cut);
    }

    /** 服务端计算入库正文的 sha256（十六进制小写）；{@code null} 正文返回 {@code null}。 */
    static String sha256Hex(String value) {
        if (value == null) {
            return null;
        }
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(digest.digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 摘要不可用", e);
        }
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    private void requireTaskId(Long taskId) {
        if (taskId == null) {
            throw invalid("task_id 不能为空");
        }
    }

    private void requireTaskExists(Long taskId) {
        Task task = taskMapper.selectById(taskId);
        if (task == null) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "回调目标任务不存在（task_id=" + taskId + "）");
        }
    }

    /**
     * 以 DB 归属为真源解析回调身份（P5/R8，Backlog B7）。
     *
     * <p>真源优先级：{@code tasks.user_id/agent_id}（按 {@code task_id} 反查）→
     * {@code agents.user_id}（按 {@code agent_id} 反查）。回调体中的身份只做一致性断言：
     * 与真源不一致直接拒绝（复用 50001），缺失时用真源回填，消除「改 body.user_id 即越权」。</p>
     *
     * @param required 是否必须核验出用户归属（用户身份写入类回调为 true；系统级用量可放宽）
     */
    private Owner resolveOwner(Long declaredUserId, Long declaredAgentId, Long taskId, boolean required) {
        Task task = taskId == null ? null : taskMapper.selectById(taskId);
        Long userId = task == null ? null : task.getUserId();
        Long agentId = task == null ? null : task.getAgentId();

        if (declaredAgentId != null) {
            Agent agent = agentMapper.selectById(declaredAgentId);
            if (agent != null) {
                if (userId == null) {
                    userId = agent.getUserId();
                } else if (agent.getUserId() != null && !userId.equals(agent.getUserId())) {
                    log.warn("回调身份核验失败（Agent 不属于该任务用户）：task_id={} declared_agent_id={}",
                            taskId, declaredAgentId);
                    throw invalid("agent_id 不属于任务归属用户（task_id=" + taskId + "）");
                }
                if (agentId == null) {
                    agentId = agent.getId();
                }
            }
        }
        if (declaredUserId != null && !declaredUserId.equals(userId)) {
            log.warn("回调身份核验失败（user_id 与归属不一致）：declared_user_id={} authoritative_user_id={} "
                            + "task_id={} agent_id={}",
                    declaredUserId, userId, taskId, declaredAgentId);
            throw invalid("user_id 与任务/Agent 归属不一致（task_id=" + taskId
                    + "，agent_id=" + declaredAgentId + "）");
        }
        if (declaredAgentId != null && agentId != null && !declaredAgentId.equals(agentId)) {
            log.warn("回调身份核验失败（agent_id 与任务归属不一致）：declared_agent_id={} "
                    + "authoritative_agent_id={} task_id={}",
                    declaredAgentId, agentId, taskId);
            throw invalid("agent_id 与任务归属不一致（task_id=" + taskId + "）");
        }
        if (userId == null) {
            if (required) {
                throw invalid("缺少可核验的归属（task_id/agent_id 均无法定位用户），拒绝按请求体身份落库");
            }
            return new Owner(null, agentId != null ? agentId : declaredAgentId);
        }
        return new Owner(userId, agentId != null ? agentId : declaredAgentId);
    }

    /** 回调身份：DB 归属为真源解析出的 {@code user_id}/{@code agent_id}。 */
    private record Owner(Long userId, Long agentId) {
    }

    private String normalizeStatus(String status, Set<String> allowed, String label) {
        if (!StringUtils.hasText(status)) {
            throw invalid(label + "不能为空");
        }
        String normalized = status.strip();
        if (!allowed.contains(normalized)) {
            throw invalid(label + "取值非法：" + normalized);
        }
        return normalized;
    }

    private String resolveMessageStatus(String status) {
        if (!StringUtils.hasText(status)) {
            return MESSAGE_STATUS_DEFAULT;
        }
        return normalizeStatus(status, MESSAGE_STATUSES, "通信状态");
    }

    /** 解析步骤类型：缺省回落 {@code action}，非法取值抛参数校验失败（不写脏值）。 */
    private String resolveStepType(String stepType) {
        if (!StringUtils.hasText(stepType)) {
            return STEP_TYPE_DEFAULT;
        }
        return normalizeStatus(stepType, STEP_TYPES, "步骤类型");
    }

    /**
     * 认领一次回调（P5/V1）：写入 {@code callback_dedup}，与业务写入处于同一事务。
     *
     * <p>重复投递时 {@link CallbackDedupStore#claim} 返回 {@code false}，这里额外写一条
     * WARN 级 {@code system_logs} 作为审计（历史 INFO 标记不删，但不再参与判重）。
     * {@code request_id} 为空时保持旧行为（直接处理），由 Store 记录 {@code no_request_id} 日志。</p>
     */
    private boolean claim(String requestId, String op, Long taskId) {
        if (callbackDedupStore.claim(op, requestId, taskId)) {
            return true;
        }
        writeSystemLog("WARN",
                "回调重复投递已忽略（callback_dedup 命中）：op=" + op + " request_id=" + requestId);
        return false;
    }

    /** 写一条 {@code system_logs}（{@code user_id} 留空，{@code created_at/updated_at} 用默认值）。 */
    private void writeSystemLog(String level, String message) {
        jdbcTemplate.update(
                "INSERT INTO system_logs (level, module, message) VALUES (?, ?, ?)",
                level, IDEMPOTENCY_MODULE, message);
    }

    private String toJson(Object value) {
        if (value == null) {
            return null;
        }
        if (value instanceof Map<?, ?> map && map.isEmpty()) {
            return null;
        }
        if (value instanceof Collection<?> collection && collection.isEmpty()) {
            return null;
        }
        try {
            return objectMapper.writeValueAsString(value);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "回调参数序列化失败");
        }
    }

    private BusinessException invalid(String message) {
        return new BusinessException(ResultCode.INTERNAL_ERROR, "回调落库参数校验失败：" + message);
    }
}