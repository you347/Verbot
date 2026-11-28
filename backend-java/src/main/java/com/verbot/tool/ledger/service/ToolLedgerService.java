package com.verbot.tool.ledger.service;

import com.verbot.event.service.EventStore;
import com.verbot.tool.ledger.config.ToolLedgerProperties;
import com.verbot.tool.ledger.dto.InternalToolAttemptFinishRequest;
import com.verbot.tool.ledger.dto.InternalToolAttemptStartRequest;
import com.verbot.tool.ledger.dto.InternalToolExecutionCreateRequest;
import com.verbot.tool.ledger.dto.InternalToolExecutionFinishRequest;
import com.verbot.tool.ledger.dto.InternalToolExecutionListData;
import com.verbot.tool.ledger.dto.ToolAttemptView;
import com.verbot.tool.ledger.dto.ToolExecutionView;
import com.verbot.tool.ledger.entity.ToolExecution;
import com.verbot.tool.ledger.entity.ToolExecutionAttempt;
import com.verbot.tool.ledger.mapper.ToolExecutionAttemptMapper;
import com.verbot.tool.ledger.mapper.ToolExecutionMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import tools.jackson.databind.ObjectMapper;

import java.time.Duration;
import java.time.LocalDateTime;
import java.time.temporal.ChronoUnit;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;
import java.util.regex.Pattern;

/**
 * 工具执行账本服务（C3-J · C3-C 契约 / Harness 设计 §7.1-§7.2、§11.2-§11.3）。
 *
 * <p><b>职责</b>：create（幂等键 + 归属从 tasks 解析）、attempt 开始/结束（条件更新、
 * 旧 attempt 不覆盖新 attempt）、execution finish（终态不可逆、unknown 同事务发事件）、
 * 内部查询。所有写方法均 {@code @Transactional}；canonical 事件经
 * {@link EventStore#appendBusinessEvent} 在<b>同一事务</b>写入，失败即整体回滚。</p>
 *
 * <p><b>并发</b>：同一 execution 的写操作先 {@code SELECT ... FOR UPDATE} 行锁串行化，
 * 随后条件 UPDATE；影响行数 0 映射为 409。attempt 唯一性最终由
 * {@code UNIQUE(execution_id, attempt_no)} 兜底。创建幂等性由
 * {@code UNIQUE(idempotency_key)} 兜底，重复键在读回赢家行后按幂等返回。</p>
 *
 * <p><b>隐私</b>：完整参数/命令/结果正文不落本服务；只写 {@code args_hash} 与脱敏
 * {@code args_preview}。事件 payload 只含短字段，不含参数/结果正文。</p>
 */
@Service
public class ToolLedgerService {

    private static final Logger log = LoggerFactory.getLogger(ToolLedgerService.class);

    /** 内部查询默认/上限（C3-C：limit 默认 50、上限 200）。 */
    private static final int DEFAULT_LIST_LIMIT = 50;

    private static final int MAX_LIST_LIMIT = 200;

    /** 策略快照上限（设计 §7.5：最多 3 次 attempt）。 */
    private static final int MAX_ATTEMPT_LIMIT = 3;

    /** 重试事件 delay_ms 契约上限。 */
    private static final int MAX_DELAY_MS = 30000;

    /** execution_id 字符集（UUID 子集；防路径注入/超长）。 */
    private static final Pattern EXECUTION_ID = Pattern.compile("^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$");

    private static final Pattern HEX64 = Pattern.compile("^[0-9a-f]{64}$");

    private final ToolExecutionMapper executionMapper;

    private final ToolExecutionAttemptMapper attemptMapper;

    private final EventStore eventStore;

    private final ToolLedgerProperties properties;

    private final ObjectMapper objectMapper;

    public ToolLedgerService(ToolExecutionMapper executionMapper,
                             ToolExecutionAttemptMapper attemptMapper,
                             EventStore eventStore,
                             ToolLedgerProperties properties,
                             ObjectMapper objectMapper) {
        this.executionMapper = executionMapper;
        this.attemptMapper = attemptMapper;
        this.eventStore = eventStore;
        this.properties = properties;
        this.objectMapper = objectMapper;
    }

    // ==================================================================
    // 创建（幂等键）
    // ==================================================================

    /**
     * 创建逻辑执行（幂等）。
     *
     * <p>同 {@code idempotency_key} 重复调用返回<b>已有行</b>（不覆盖首写字段）；
     * 同键但坐标/args_hash 与首写不一致 → 409 {@code TOOL_LEDGER_CONFLICT}。
     * 归属只从 {@code tasks} 行解析；任务不存在/软删 → 404（不枚举）。</p>
     */
    @Transactional
    public ToolExecutionView create(InternalToolExecutionCreateRequest request) {
        requireEnabled();
        if (request == null) {
            throw ToolLedgerException.badRequest("请求体不能为空");
        }
        Long taskId = request.taskId();
        if (taskId == null) {
            throw ToolLedgerException.badRequest("task_id 不能为空");
        }
        Integer stepOrder = request.stepOrder();
        if (stepOrder == null || stepOrder < 0) {
            throw ToolLedgerException.badRequest("step_order 不能为空且不能为负");
        }
        String toolCallId = requireText(request.toolCallId(), "tool_call_id 不能为空", 64);
        String tool = requireText(request.tool(), "tool 不能为空", 64);
        String idempotencyKey = requireHex64(request.idempotencyKey(), "idempotency_key");
        String argsHash = requireHex64(request.argsHash(), "args_hash");
        String runId = normalizeRunId(request.runId());
        String argsPreview = request.argsPreview() == null
                ? "" : truncate(request.argsPreview(), 512);
        String retryMode = normalizeRetryMode(request.retryMode());
        int maxAttempts = clampMaxAttempts(request.maxAttempts());

        requireReadableTask(taskId);

        // 幂等：先读（唯一约束兜底并发插入）；首写字段为准
        ToolExecution existing = executionMapper.selectByIdempotencyKey(idempotencyKey);
        if (existing != null) {
            return reuse(existing, taskId, runId, stepOrder, toolCallId, tool, argsHash);
        }

        LocalDateTime now = now();
        ToolExecution execution = new ToolExecution();
        execution.setExecutionId(UUID.randomUUID().toString());
        execution.setIdempotencyKey(idempotencyKey);
        execution.setTaskId(taskId);
        execution.setRunId(runId);
        execution.setStepOrder(stepOrder);
        execution.setToolCallId(toolCallId);
        execution.setTool(tool);
        execution.setArgsHash(argsHash);
        execution.setArgsPreview(argsPreview);
        execution.setRetryMode(retryMode);
        execution.setMaxAttempts(maxAttempts);
        execution.setState(ToolLedgerState.PENDING);
        execution.setAttemptCount(0);
        execution.setCreatedAt(now);
        execution.setUpdatedAt(now);
        try {
            executionMapper.insert(execution);
        } catch (DuplicateKeyException ex) {
            ToolExecution winner = executionMapper.selectByIdempotencyKeyForShare(idempotencyKey);
            if (winner == null) {
                throw ex;
            }
            return reuse(winner, taskId, runId, stepOrder, toolCallId, tool, argsHash);
        }
        log.info("创建工具执行：execution_id={} task_id={} tool={} retry_mode={} max_attempts={}",
                execution.getExecutionId(), taskId, tool, retryMode, maxAttempts);
        return toView(execution);
    }

    // ==================================================================
    // attempt 开始
    // ==================================================================

    /**
     * 开始一次 attempt：把 execution 推进到 {@code running}。
     *
     * <p>仅允许 {@code pending/retry_wait/failed} → {@code running}；
     * {@code succeeded/unknown} 不可逆 → 409。重复同一 {@code attempt_no} 且已有
     * {@code running} 行时幂等返回已有行（不重置 {@code started_at}）。
     * {@code attempt_no≥2} 时同事务发射 {@code tool_retry_scheduled}。</p>
     */
    @Transactional
    public ToolAttemptView startAttempt(String executionId, InternalToolAttemptStartRequest request) {
        requireEnabled();
        requireExecutionId(executionId);
        if (request == null || request.attemptNo() == null) {
            throw ToolLedgerException.badRequest("attempt_no 不能为空");
        }
        int attemptNo = request.attemptNo();
        if (attemptNo < 1 || attemptNo > MAX_ATTEMPT_LIMIT) {
            throw ToolLedgerException.badRequest("attempt_no 必须在 1.." + MAX_ATTEMPT_LIMIT);
        }
        String requestErrorClass = normalizeErrorClass(request.errorClass());

        ToolExecution execution = executionMapper.selectForUpdate(executionId);
        if (execution == null) {
            throw ToolLedgerException.notFound();
        }
        if (ToolLedgerState.isIrreversible(execution.getState())) {
            throw ToolLedgerException.stateConflict(
                    "execution 已是不可逆终态（state=" + execution.getState() + "），不可开始 attempt");
        }
        ToolExecutionAttempt existing = attemptMapper.selectByNo(executionId, attemptNo);
        if (existing != null) {
            if (ToolLedgerState.RUNNING.equals(existing.getState())) {
                // 重复开始同序号：幂等返回已有 running 行（不重置 started_at、不重复发事件）
                return toView(existing);
            }
            throw ToolLedgerException.attemptStale(
                    "attempt 已进入终态（state=" + existing.getState() + "），不可重新开始");
        }
        if (!ToolLedgerState.isStartable(execution.getState())) {
            throw ToolLedgerException.stateConflict(
                    "execution 状态不允许开始 attempt（state=" + execution.getState() + "）");
        }
        Integer maxNo = attemptMapper.selectMaxAttemptNo(executionId);
        int nextNo = (maxNo == null ? 0 : maxNo) + 1;
        if (attemptNo != nextNo) {
            throw ToolLedgerException.stateConflict(
                    "attempt_no 必须为下一个序号 " + nextNo + "（收到 " + attemptNo + "）");
        }
        int maxAttempts = execution.getMaxAttempts() == null ? 1 : execution.getMaxAttempts();
        if (attemptNo > maxAttempts) {
            throw ToolLedgerException.stateConflict(
                    "attempt_no 超过策略快照 max_attempts=" + maxAttempts);
        }

        LocalDateTime now = now();
        ToolExecutionAttempt attempt = new ToolExecutionAttempt();
        attempt.setAttemptId(UUID.randomUUID().toString());
        attempt.setExecutionId(executionId);
        attempt.setAttemptNo(attemptNo);
        attempt.setState(ToolLedgerState.RUNNING);
        attempt.setWorkerId(truncateToNull(request.workerId(), 64));
        attempt.setFencingToken(truncateToNull(request.fencingToken(), 64));
        attempt.setStartedAt(now);
        try {
            attemptMapper.insert(attempt);
        } catch (DuplicateKeyException ex) {
            // 唯一键兜底并发：重读后同序号 running 幂等返回
            ToolExecutionAttempt winner = attemptMapper.selectByNo(executionId, attemptNo);
            if (winner != null && ToolLedgerState.RUNNING.equals(winner.getState())) {
                return toView(winner);
            }
            throw ToolLedgerException.attemptStale("attempt 已被并发创建");
        }

        int rows = executionMapper.markRunning(executionId, attemptNo, now);
        if (rows == 0) {
            throw ToolLedgerException.stateConflict("execution 状态已被并发改变，请重试");
        }
        execution.setState(ToolLedgerState.RUNNING);
        execution.setAttemptCount(Math.max(
                execution.getAttemptCount() == null ? 0 : execution.getAttemptCount(), attemptNo));
        execution.setFinishedAt(null);
        execution.setUpdatedAt(now);

        log.info("开始工具尝试：execution_id={} attempt_no={} worker={}",
                executionId, attemptNo, attempt.getWorkerId());
        if (attemptNo >= 2) {
            appendRetryScheduled(execution, attemptNo, requestErrorClass,
                    request.delayMs(), now);
        }
        return toView(attempt);
    }

    // ==================================================================
    // attempt 结束
    // ==================================================================

    /**
     * 回写 attempt 终态（succeeded/failed/unknown）。
     *
     * <p>重复相同终态幂等 200；写入其它终态或已被新 attempt 取代 → 409
     * {@code TOOL_ATTEMPT_STALE}。本端点不直接写 execution 终态；attempt failed 且
     * 策略快照仍可重试时只把 execution 推进到非终态 {@code retry_wait}。</p>
     */
    @Transactional
    public ToolAttemptView finishAttempt(String executionId, int attemptNo,
                                         InternalToolAttemptFinishRequest request) {
        requireEnabled();
        requireExecutionId(executionId);
        if (attemptNo < 1) {
            throw ToolLedgerException.badRequest("attempt_no 必须 >= 1");
        }
        if (request == null) {
            throw ToolLedgerException.badRequest("请求体不能为空");
        }
        String target = trimToNull(request.state());
        if (!ToolLedgerState.isAttemptTerminal(target)) {
            throw ToolLedgerException.badRequest(
                    "state 非法（attempt 只接受 succeeded/failed/unknown）");
        }
        String errorClass = normalizeErrorClass(request.errorClass());

        ToolExecution execution = executionMapper.selectForUpdate(executionId);
        if (execution == null) {
            throw ToolLedgerException.notFound();
        }
        ToolExecutionAttempt attempt = attemptMapper.selectByNo(executionId, attemptNo);
        if (attempt == null) {
            throw ToolLedgerException.attemptNotFound();
        }
        if (ToolLedgerState.isAttemptTerminal(attempt.getState())) {
            if (target.equals(attempt.getState())) {
                // 重复相同终态：幂等返回已有行（不重复写、不改时间/耗时）
                return toView(attempt);
            }
            throw ToolLedgerException.attemptStale(
                    "attempt 已是终态 " + attempt.getState() + "，拒绝改写为 " + target);
        }
        Integer maxNo = attemptMapper.selectMaxAttemptNo(executionId);
        if (maxNo != null && maxNo > attemptNo) {
            throw ToolLedgerException.attemptStale(
                    "attempt 已被更新的 attempt 取代（latest=" + maxNo + "）");
        }

        LocalDateTime now = now();
        Integer durationMs = resolveDurationMs(attempt.getStartedAt(), now, request.durationMs());
        int rows = attemptMapper.finishRunning(attempt.getAttemptId(), target, now, durationMs,
                errorClass, truncateToNull(request.resultRef(), 255));
        if (rows == 0) {
            ToolExecutionAttempt current = attemptMapper.selectByNo(executionId, attemptNo);
            if (current != null && ToolLedgerState.isAttemptTerminal(current.getState())
                    && target.equals(current.getState())) {
                return toView(current);
            }
            throw ToolLedgerException.attemptStale("attempt 已被并发回写，请刷新后重试");
        }
        attempt.setState(target);
        attempt.setFinishedAt(now);
        attempt.setDurationMs(durationMs);
        attempt.setErrorClass(errorClass);
        attempt.setResultRef(truncateToNull(request.resultRef(), 255));

        if (ToolLedgerState.FAILED.equals(target)
                && ToolLedgerState.retryAvailable(execution.getRetryMode(), attemptNo,
                execution.getMaxAttempts() == null ? 1 : execution.getMaxAttempts())) {
            int retryRows = executionMapper.markRetryWait(executionId, now);
            if (retryRows > 0) {
                execution.setState(ToolLedgerState.RETRY_WAIT);
                execution.setUpdatedAt(now);
            }
        }
        log.info("工具尝试进入终态：execution_id={} attempt_no={} state={} duration_ms={}",
                executionId, attemptNo, target, durationMs);
        return toView(attempt);
    }

    // ==================================================================
    // execution 结束
    // ==================================================================

    /**
     * 逻辑执行终态收敛（终态幂等 + 不可逆）。
     *
     * <p>同一终态重复上报幂等 200；与已落库终态（含 failed）不同 → 409
     * {@code TOOL_EXECUTION_STATE_CONFLICT}。{@code state=unknown} 时同事务发射
     * {@code tool_execution_unknown}（critical，payload=execution_id/tool/error_code）。</p>
     */
    @Transactional
    public ToolExecutionView finishExecution(String executionId,
                                             InternalToolExecutionFinishRequest request) {
        requireEnabled();
        requireExecutionId(executionId);
        if (request == null) {
            throw ToolLedgerException.badRequest("请求体不能为空");
        }
        String target = trimToNull(request.state());
        if (!ToolLedgerState.isFinishTarget(target)) {
            throw ToolLedgerException.badRequest(
                    "state 非法（execution 只接受 succeeded/failed/unknown）");
        }
        String errorClass = normalizeErrorClass(request.errorClass());
        String errorCode = truncateToNull(request.errorCode(), 64);
        String errorMessage = truncateToNull(request.errorMessage(), 512);

        ToolExecution execution = executionMapper.selectForUpdate(executionId);
        if (execution == null) {
            throw ToolLedgerException.notFound();
        }
        if (target.equals(execution.getState())) {
            // 终态幂等：不重复写事件
            return toView(execution);
        }
        if (ToolLedgerState.isFinishLocked(execution.getState())) {
            throw ToolLedgerException.stateConflict(
                    "execution 已落库终态（state=" + execution.getState() + "），不可改为 " + target);
        }

        int actualAttempts = attemptMapper.countByExecution(executionId);
        int hintAttempts = request.attemptCount() == null ? 0 : Math.max(0, request.attemptCount());
        int attemptCount = Math.max(Math.max(
                execution.getAttemptCount() == null ? 0 : execution.getAttemptCount(),
                actualAttempts), hintAttempts);
        String fromState = execution.getState();
        LocalDateTime now = now();
        int rows = executionMapper.finish(executionId, fromState, target, attemptCount,
                truncateToNull(request.resultRef(), 255), errorClass, errorCode, errorMessage, now);
        if (rows == 0) {
            throw ToolLedgerException.stateConflict("execution 状态已被并发改变，请刷新后重试");
        }
        execution.setState(target);
        execution.setAttemptCount(attemptCount);
        execution.setResultRef(truncateToNull(request.resultRef(), 255));
        execution.setErrorClass(errorClass);
        execution.setErrorCode(errorCode);
        execution.setErrorMessage(errorMessage);
        execution.setFinishedAt(now);
        execution.setUpdatedAt(now);

        if (ToolLedgerState.UNKNOWN.equals(target)) {
            appendUnknown(execution, errorCode);
        }
        log.info("工具执行收敛：execution_id={} from={} state={} attempts={}",
                executionId, fromState, target, attemptCount);
        return toView(execution);
    }

    // ==================================================================
    // 查询
    // ==================================================================

    /** 内部查询：task_id/state 过滤；created_at ASC, execution_id ASC；limit 1..200（默认 50）。 */
    @Transactional(readOnly = true)
    public InternalToolExecutionListData list(Long taskId, String state, Integer limit) {
        requireEnabled();
        String normalizedState = trimToNull(state);
        if (normalizedState != null && !ToolLedgerState.isExecutionState(normalizedState)) {
            throw ToolLedgerException.badRequest("state 非法");
        }
        int lim = limit == null ? DEFAULT_LIST_LIMIT : limit;
        if (lim < 1 || lim > MAX_LIST_LIMIT) {
            throw ToolLedgerException.badRequest("limit 必须在 1.." + MAX_LIST_LIMIT);
        }
        if (taskId != null) {
            requireReadableTask(taskId);
        }
        List<ToolExecutionView> executions = executionMapper
                .selectInternal(taskId, normalizedState, lim)
                .stream().map(ToolLedgerService::toView).toList();
        return new InternalToolExecutionListData(executions);
    }

    // ==================================================================
    // 内部辅助
    // ==================================================================

    private void requireEnabled() {
        if (!properties.isEnabled()) {
            throw ToolLedgerException.disabled();
        }
    }

    private void requireReadableTask(long taskId) {
        Map<String, Object> scope = executionMapper.selectTaskScope(taskId);
        if (scope == null || scope.get("user_id") == null) {
            throw ToolLedgerException.notFound();
        }
        Number deleted = (Number) scope.get("is_deleted");
        if (deleted != null && deleted.intValue() != 0) {
            throw ToolLedgerException.notFound();
        }
    }

    private ToolExecutionView reuse(ToolExecution existing, long taskId, String runId,
                                    int stepOrder, String toolCallId, String tool, String argsHash) {
        boolean same = Objects.equals(existing.getTaskId(), taskId)
                && Objects.equals(existing.getRunId(), runId)
                && Objects.equals(existing.getStepOrder(), stepOrder)
                && Objects.equals(existing.getToolCallId(), toolCallId)
                && Objects.equals(existing.getTool(), tool)
                && Objects.equals(existing.getArgsHash(), argsHash);
        if (!same) {
            throw ToolLedgerException.ledgerConflict(
                    "idempotency_key 已用于不同的调用坐标/args_hash");
        }
        return toView(existing);
    }

    /** 同事务发射 {@code tool_retry_scheduled}（attempt_no≥2；payload 只含短字段）。 */
    private void appendRetryScheduled(ToolExecution execution, int attemptNo,
                                      String requestErrorClass, Integer requestDelayMs,
                                      LocalDateTime now) {
        ToolExecutionAttempt previous = attemptMapper.selectByNo(
                execution.getExecutionId(), attemptNo - 1);
        String errorClass = firstNonBlank(requestErrorClass,
                previous == null ? null : previous.getErrorClass(), "RetryableTransient");
        int delayMs = requestDelayMs == null
                ? computeDelayMs(previous, now) : clampDelay(requestDelayMs);
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("execution_id", execution.getExecutionId());
        payload.put("tool", execution.getTool());
        payload.put("attempt_no", attemptNo);
        payload.put("error_class", errorClass);
        payload.put("delay_ms", delayMs);
        appendEvent(execution, "tool_retry_scheduled",
                "tool_execution:" + execution.getExecutionId() + ":retry_scheduled:" + attemptNo,
                payload);
    }

    /** 同事务发射 {@code tool_execution_unknown}（每个 execution 至多一条，semantic_key 去重）。 */
    private void appendUnknown(ToolExecution execution, String errorCode) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("execution_id", execution.getExecutionId());
        payload.put("tool", execution.getTool());
        payload.put("error_code", errorCode == null ? "outcome_unknown" : errorCode);
        appendEvent(execution, "tool_execution_unknown",
                "tool_execution:" + execution.getExecutionId() + ":unknown", payload);
    }

    private void appendEvent(ToolExecution execution, String eventType, String semanticKey,
                             Map<String, Object> payload) {
        String payloadJson;
        try {
            payloadJson = objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw new IllegalStateException("工具账本事件 payload 序列化失败：" + eventType, e);
        }
        eventStore.appendBusinessEvent(new EventStore.BusinessEvent(
                execution.getTaskId(), execution.getRunId(), eventType, payloadJson, "java",
                null, semanticKey, now()));
    }

    /**
     * 统一时钟：截断到毫秒，与 MySQL {@code DATETIME(3)} 精度一致。
     *
     * <p>若不截断，Java 纳秒值写入后会被 MySQL 四舍五入到毫秒，导致「幂等返回的
     * 内存对象」与「再次读库的行」时间不等——测试与客户端解析都会出现假漂移。</p>
     */
    private static LocalDateTime now() {
        return LocalDateTime.now().truncatedTo(ChronoUnit.MILLIS);
    }

    private static int computeDelayMs(ToolExecutionAttempt previous, LocalDateTime now) {
        if (previous == null) {
            return 0;
        }
        LocalDateTime base = previous.getFinishedAt() != null
                ? previous.getFinishedAt() : previous.getStartedAt();
        if (base == null) {
            return 0;
        }
        long millis = Duration.between(base, now).toMillis();
        return (int) Math.max(0L, Math.min(MAX_DELAY_MS, millis));
    }

    private static int clampDelay(int value) {
        return Math.max(0, Math.min(MAX_DELAY_MS, value));
    }

    private static Integer resolveDurationMs(LocalDateTime startedAt, LocalDateTime finishedAt,
                                             Integer hinted) {
        if (startedAt != null) {
            long millis = Duration.between(startedAt, finishedAt).toMillis();
            return (int) Math.max(0L, Math.min(Integer.MAX_VALUE, millis));
        }
        return hinted == null ? null : Math.max(0, hinted);
    }

    private static String requireText(String value, String message, int max) {
        if (value == null || value.isBlank()) {
            throw ToolLedgerException.badRequest(message);
        }
        String trimmed = value.trim();
        if (trimmed.length() > max) {
            throw ToolLedgerException.badRequest(message + "（长度不能超过 " + max + "）");
        }
        return trimmed;
    }

    private static String requireHex64(String value, String field) {
        String trimmed = value == null ? "" : value.trim().toLowerCase();
        if (!HEX64.matcher(trimmed).matches()) {
            throw ToolLedgerException.badRequest(field + " 必须为 64 位小写十六进制（sha256）");
        }
        return trimmed;
    }

    private static void requireExecutionId(String executionId) {
        String value = executionId == null ? "" : executionId.trim();
        if (!EXECUTION_ID.matcher(value).matches()) {
            throw ToolLedgerException.badRequest("execution_id 非法");
        }
    }

    private static String normalizeRunId(String runId) {
        String trimmed = trimToNull(runId);
        if (trimmed == null) {
            return null;
        }
        return trimmed.length() <= 64 ? trimmed : trimmed.substring(0, 64);
    }

    private static String normalizeRetryMode(String retryMode) {
        String mode = retryMode == null ? "never" : retryMode.trim().toLowerCase();
        if (mode.isEmpty()) {
            mode = "never";
        }
        if (!ToolLedgerState.isRetryMode(mode)) {
            throw ToolLedgerException.badRequest("retry_mode 非法（只允许 never/transient/idempotent）");
        }
        return mode;
    }

    private static int clampMaxAttempts(Integer maxAttempts) {
        if (maxAttempts == null) {
            return 1;
        }
        return Math.max(1, Math.min(MAX_ATTEMPT_LIMIT, maxAttempts));
    }

    /** 错误分类可选；提供时必须为设计 §7.4 的四个枚举之一（400）。 */
    private static String normalizeErrorClass(String errorClass) {
        String value = trimToNull(errorClass);
        if (value == null) {
            return null;
        }
        if (!ToolLedgerState.isErrorClass(value)) {
            throw ToolLedgerException.badRequest(
                    "error_class 非法（RetryableTransient/NonRetryable/OutcomeUnknown/"
                            + "SideEffectCommitted）");
        }
        return value;
    }

    private static String firstNonBlank(String... values) {
        for (String value : values) {
            if (value != null && !value.isBlank()) {
                return value;
            }
        }
        return null;
    }

    private static String trimToNull(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        return value.trim();
    }

    private static String truncateToNull(String value, int max) {
        if (value == null || value.isBlank()) {
            return null;
        }
        String trimmed = value.strip();
        return trimmed.length() <= max ? trimmed : trimmed.substring(0, max);
    }

    private static String truncate(String value, int max) {
        return value.length() <= max ? value : value.substring(0, max);
    }

    private static ToolExecutionView toView(ToolExecution execution) {
        return new ToolExecutionView(
                execution.getExecutionId(),
                execution.getIdempotencyKey(),
                execution.getTaskId(),
                execution.getRunId(),
                execution.getStepOrder(),
                execution.getToolCallId(),
                execution.getTool(),
                execution.getArgsHash(),
                execution.getArgsPreview() == null ? "" : execution.getArgsPreview(),
                execution.getRetryMode(),
                execution.getMaxAttempts(),
                execution.getState(),
                execution.getAttemptCount(),
                execution.getResultRef(),
                execution.getErrorClass(),
                execution.getErrorCode(),
                execution.getErrorMessage(),
                execution.getCreatedAt(),
                execution.getUpdatedAt(),
                execution.getFinishedAt());
    }

    private static ToolAttemptView toView(ToolExecutionAttempt attempt) {
        return new ToolAttemptView(
                attempt.getAttemptId(),
                attempt.getExecutionId(),
                attempt.getAttemptNo(),
                attempt.getState(),
                attempt.getWorkerId(),
                attempt.getFencingToken(),
                attempt.getStartedAt(),
                attempt.getFinishedAt(),
                attempt.getDurationMs(),
                attempt.getErrorClass(),
                attempt.getResultRef());
    }
}