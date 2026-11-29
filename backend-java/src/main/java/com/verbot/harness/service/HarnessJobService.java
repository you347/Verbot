package com.verbot.harness.service;

import com.verbot.event.service.EventStore;
import com.verbot.harness.config.HarnessProperties;
import com.verbot.harness.dto.JobCancelData;
import com.verbot.harness.dto.JobListData;
import com.verbot.harness.dto.JobPublic;
import com.verbot.harness.dto.JobRetryData;
import com.verbot.harness.dto.internal.InternalJob;
import com.verbot.harness.dto.internal.InternalJobClaimData;
import com.verbot.harness.dto.internal.InternalJobCreateData;
import com.verbot.harness.dto.internal.InternalJobHeartbeatData;
import com.verbot.harness.dto.internal.InternalJobListData;
import com.verbot.harness.dto.internal.InternalJobResultData;
import com.verbot.harness.dto.request.InternalJobCancelRequest;
import com.verbot.harness.dto.request.InternalJobClaimRequest;
import com.verbot.harness.dto.request.InternalJobCreateRequest;
import com.verbot.harness.dto.request.InternalJobHeartbeatRequest;
import com.verbot.harness.dto.request.InternalJobResultRequest;
import com.verbot.harness.entity.HarnessJob;
import com.verbot.harness.mapper.HarnessJobMapper;
import com.verbot.harness.metrics.HarnessMetrics;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.FileVisitResult;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.time.Duration;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;
import java.util.regex.Pattern;

/**
 * Harness Job 控制面服务（H3A-J）。
 *
 * <p><b>职责</b>：创建（幂等 + 配额）、人工重试（新 Job + 幂等 + 层数上限）、
 * claim（事务 + 行锁 + 单赢家 + fencing 令牌）、心跳续约、结果上报、
 * 内部/公共取消状态机、租约清扫、Task stop 级联、公共列表/详情。
 * 每次状态迁移与 canonical 事件在<b>同一事务</b>内提交（{@link EventStore#appendBusinessEvent}），
 * 事件失败即整体回滚。</p>
 *
 * <p><b>fencing</b>：claim 生成 64 位 token；heartbeat/result/内部 cancel 都必须带同一 token。
 * 所有写 SQL 是条件 UPDATE（state + fencing_token），旧 worker 迟到写入影响 0 行 → 409
 * {@code STALE_FENCING_TOKEN}；租约清扫置 unknown 时清空 token，旧 worker 从此写不进来。</p>
 *
 * <p><b>不止损的边界</b>：本类不启动/杀死容器、不自动重试；unknown 只由租约清扫
 * 产生且不自动重跑（A6），人工重试仅接受 failed/timed_out。H3B-J 起只清理
 * 「终态 + 保留期已过」Job 的 spool 文件并清空
 * {@code spool_ref}（保留行/事件），不触碰非终态或未到期 Job。</p>
 */
@Service
public class HarnessJobService {

    private static final Logger log = LoggerFactory.getLogger(HarnessJobService.class);

    /** 公共列表默认/上限（契约 §3.2：limit 1..100 默认 20）。 */
    private static final int DEFAULT_LIST_LIMIT = 20;

    private static final int MAX_LIST_LIMIT = 100;

    /** 人工重试链最大层数（契约：retry_depth 0..3）。 */
    private static final int MAX_RETRY_DEPTH = 3;

    /** 内部列表默认/上限（契约：limit 1..100 默认 20；Python 轮询 queued）。 */
    private static final int DEFAULT_INTERNAL_LIMIT = 20;

    private static final int MAX_INTERNAL_LIMIT = 100;

    /** 输出保留小时数下限（0/负值按 1 处理，避免写「立即过期」）。 */
    private static final int MIN_RETENTION_HOURS = 1;

    /** spool 清理每轮最多处理的 Job 数（避免一轮长时间占用调度线程）。 */
    private static final int CLEANUP_BATCH_SIZE = 200;

    /** stop 观测轮询间隔（毫秒）；配合最多 5s 的等待窗口。 */
    private static final long AWAIT_POLL_MILLIS = 200L;

    private static final Pattern HEX64 = Pattern.compile("^[0-9a-f]{64}$");

    private static final Pattern TOOL = Pattern.compile("^[A-Za-z0-9_.:-]{1,64}$");

    private static final Pattern WORKER = Pattern.compile("^[A-Za-z0-9_.:-]{1,64}$");

    private static final SecureRandom RANDOM = new SecureRandom();

    private final HarnessJobMapper mapper;

    private final EventStore eventStore;

    private final HarnessProperties properties;

    private final HarnessSpool spool;

    private final ObjectMapper objectMapper;

    /** H2-02 指标埋点（标签全部固定枚举，不含 job_id/user_id）。 */
    private final HarnessMetrics metrics;

    public HarnessJobService(HarnessJobMapper mapper, EventStore eventStore,
                             HarnessProperties properties, HarnessSpool spool,
                             ObjectMapper objectMapper, HarnessMetrics metrics) {
        this.mapper = mapper;
        this.eventStore = eventStore;
        this.properties = properties;
        this.spool = spool;
        this.objectMapper = objectMapper;
        this.metrics = metrics;
    }

    // ==================================================================
    // 内部：创建
    // ==================================================================

    /**
     * 创建 Job（幂等）。归属从 {@code tasks} 行解析；spool 不可用或总开关关闭 → 503（fail-closed）。
     *
     * <p><b>原子性（M1）</b>：加锁顺序 {@code tasks → users → harness_jobs}。「幂等查询 +
     * queued 配额检查 + 插入 + 事件」全部落在用户行锁内，同一用户的 create/retry 因此串行。
     * 归属先用 {@code selectTaskScopeForUpdate}（当前读）：MySQL 默认 REPEATABLE READ 下
     * 第一次普通 SELECT 会建立快照，若在用户行锁之前建快照，锁内计数与幂等重读仍看不到
     * 并发已提交的 Job；当前读不建立快照，快照落到行锁之后，计数才是「锁内最新」。</p>
     *
     * <p><b>与 retry 的加锁顺序</b>：retry 是 {@code users → harness_jobs(原 Job) → insert}，
     * create 是 {@code tasks → users → harness_jobs(insert)}；两者都先 users 再 harness_jobs，
     * 且没有任何代码路径持有 users 行锁后再去申请 tasks 行锁，故不成环。{@code tasks} 行锁
     * 与 {@code TaskRunService#startRun} 同法，只在短事务内持有（不足一次创建事务的时长）。</p>
     *
     * <p><b>404 语义</b>：只由 {@code tasks} 归属决定（任务不存在/软删 → 404）。用户行锁用
     * {@code lockUserRow}（不过滤 {@code is_deleted}），因此软删用户不会因为「加锁」被改判 404。</p>
     */
    @Transactional
    public InternalJobCreateData create(InternalJobCreateRequest request) {
        requireEnabled();
        if (!spool.isReady()) {
            throw HarnessJobException.unavailable("HARNESS_SPOOL_UNAVAILABLE",
                    "spool 不可用，后台任务暂不可提交（" + spool.unavailableReason() + "）");
        }
        if (request == null || request.taskId() == null) {
            throw HarnessJobException.badRequest("task_id 不能为空");
        }
        String tool = trim(request.tool());
        if (!TOOL.matcher(tool).matches()) {
            throw HarnessJobException.badRequest("tool 非法（1..64 位字母/数字/_ . : -）");
        }
        String idempotencyKey = trim(request.idempotencyKey());
        if (!HEX64.matcher(idempotencyKey).matches()) {
            throw HarnessJobException.badRequest(
                    "idempotency_key 必须为 64 位小写十六进制（sha256）");
        }
        String argsHash = trim(request.argsHash());
        if (!HEX64.matcher(argsHash).matches()) {
            throw HarnessJobException.badRequest("args_hash 必须为 64 位小写十六进制（sha256）");
        }
        String runId = normalizeRunId(request.runId());

        // 归属解析用当前读（FOR UPDATE）：先锁 tasks 行，再锁 users 行。这里刻意不用普通
        // selectTaskScope——REPEATABLE READ 下它会在用户行锁之前建立快照，锁内的 queued 计数
        // 与幂等重读都会漏掉并发已提交的 Job（M1 的 TOCTOU 就还在）。
        Map<String, Object> taskScope = mapper.selectTaskScopeForUpdate(request.taskId());
        if (taskScope == null || taskScope.get("user_id") == null) {
            throw HarnessJobException.notFound();
        }
        Number deleted = (Number) taskScope.get("is_deleted");
        if (deleted != null && deleted.intValue() != 0) {
            throw HarnessJobException.notFound();
        }
        long userId = ((Number) taskScope.get("user_id")).longValue();
        Long agentId = taskScope.get("agent_id") == null
                ? null : ((Number) taskScope.get("agent_id")).longValue();

        // 用户行锁：以下「幂等查询 + queued 配额检查 + 插入 + 事件」处于同一串行化边界。
        // lockUserRow 不过滤 is_deleted：create 的 404 只由 tasks 归属决定，用户软删不因加锁改判。
        if (mapper.lockUserRow(userId) == null) {
            throw HarnessJobException.notFound();
        }

        // 幂等：先读（唯一约束兜底并发插入）；跨任务复用同一幂等键 → 409（防归属串台）
        HarnessJob existing = mapper.selectByIdempotencyKey(idempotencyKey);
        if (existing != null) {
            if (!request.taskId().equals(existing.getTaskId())
                    || !Objects.equals(existing.getUserId(), userId)) {
                throw HarnessJobException.conflict("IDEMPOTENCY_CONFLICT",
                        "idempotency_key 已用于其它任务/用户");
            }
            // H2-03 / L2：幂等命中 → created=false（不再对外宣称「已创建」）
            return toCreateData(existing, false);
        }
        int maxQueued = Math.max(1, properties.getJobs().getMaxQueuedPerUser());
        if (mapper.countQueuedByUser(userId) >= maxQueued) {
            throw HarnessJobException.quota("JOB_LIMIT_EXCEEDED",
                    "该用户排队中的后台任务已达上限（" + maxQueued + "）");
        }

        LocalDateTime now = LocalDateTime.now();
        HarnessJob job = new HarnessJob();
        job.setJobId(UUID.randomUUID().toString());
        job.setIdempotencyKey(idempotencyKey.toLowerCase());
        job.setTaskId(request.taskId());
        job.setRunId(runId);
        job.setRetryDepth(0);
        job.setAgentId(agentId);
        job.setUserId(userId);
        job.setTool(tool);
        job.setArgsHash(argsHash.toLowerCase());
        job.setArgsPreview(truncate(request.argsPreview(), 512, ""));
        job.setState(HarnessJobState.QUEUED);
        job.setAttemptNo(0);
        job.setTimeoutSeconds(clampTimeout(request.timeoutSeconds()));
        job.setTimedOut(false);
        job.setCancelled(false);
        job.setTruncated(false);
        job.setStdoutBytes(0L);
        job.setStderrBytes(0L);
        job.setSpoolRef("");
        job.setCreatedAt(now);
        try {
            mapper.insert(job);
        } catch (DuplicateKeyException ex) {
            HarnessJob winner = mapper.selectByIdempotencyKey(idempotencyKey);
            if (winner == null) {
                throw ex;
            }
            return toCreateData(winner, false);
        }
        appendEvent(job, HarnessJobState.QUEUED, null, null);
        log.info("创建 harness job：job_id={} task_id={} run_id={} tool={} timeout={}s",
                job.getJobId(), job.getTaskId(), job.getRunId(), job.getTool(), job.getTimeoutSeconds());
        return toCreateData(job, true);
    }

    // ==================================================================
    // 内部：列表 / claim / heartbeat / result / cancel
    // ==================================================================

    /** 内部列表（Python 轮询 queued；按 created_at ASC 先到先领，返回完整内部视图）。 */
    @Transactional(readOnly = true)
    public InternalJobListData listInternal(String state, Integer limit) {
        String normalized = trimToNull(state);
        if (normalized != null && !HarnessJobState.isKnown(normalized)) {
            throw HarnessJobException.badRequest("state 非法");
        }
        int lim = limit == null ? DEFAULT_INTERNAL_LIMIT
                : Math.max(1, Math.min(MAX_INTERNAL_LIMIT, limit));
        List<InternalJob> jobs = new ArrayList<>();
        for (HarnessJob job : mapper.selectInternalJobs(normalized, lim)) {
            jobs.add(toInternalJob(job));
        }
        return new InternalJobListData(jobs);
    }

    /**
     * 领取：事务 + {@code SELECT ... FOR UPDATE}，同一 Job 只有一个赢家。
     *
     * <p>同一 worker 重复 claim 返回已有 token（幂等）；不同 worker → 409；非 queued → 409；
     * 配额超限 → 429。</p>
     */
    @Transactional
    public InternalJobClaimData claim(String jobId, InternalJobClaimRequest request) {
        requireEnabled();
        String workerId = trim(request == null ? null : request.workerId());
        if (!WORKER.matcher(workerId).matches()) {
            throw HarnessJobException.badRequest("worker_id 非法");
        }
        HarnessJob job = mapper.selectForUpdate(jobId);
        if (job == null) {
            throw HarnessJobException.notFound();
        }
        if (HarnessJobState.isClaimable(job.getState())) {
            checkQuota(job);
            LocalDateTime now = LocalDateTime.now();
            LocalDateTime lease = now.plusSeconds(leaseSeconds());
            String token = newFencingToken();
            String spoolRef = HarnessSpool.canonicalRef(job.getUserId(), job.getTaskId(), job.getJobId());
            int rows = mapper.markRunning(jobId, workerId, token, lease, now, spoolRef);
            if (rows == 0) {
                // 行锁下不应发生；保守返回冲突，让调用方重试
                throw HarnessJobException.conflict("JOB_NOT_CLAIMABLE", "Job 已被其它执行者领取");
            }
            job.setState(HarnessJobState.RUNNING);
            job.setWorkerId(workerId);
            job.setFencingToken(token);
            job.setLeaseExpiresAt(lease);
            job.setStartedAt(job.getStartedAt() == null ? now : job.getStartedAt());
            job.setAttemptNo((job.getAttemptNo() == null ? 0 : job.getAttemptNo()) + 1);
            if (job.getSpoolRef() == null || job.getSpoolRef().isBlank()) {
                job.setSpoolRef(spoolRef);
            }
            appendEvent(job, HarnessJobState.RUNNING, null, null);
            // H2-02：claim 即建立心跳基准（首次心跳的偏差以 claim 时刻为起点）。
            metrics.recordHeartbeat(jobId);
            metrics.recordLeaseRemaining(Math.max(0, leaseSeconds()));
            return toClaimData(job);
        }
        if (HarnessJobState.isLeaseHolder(job.getState())) {
            if (workerId.equals(job.getWorkerId()) && job.getFencingToken() != null) {
                // 同一 worker 重复 claim：幂等返回已有 token（不续约、不重复写事件）
                return toClaimData(job);
            }
            throw HarnessJobException.conflict("JOB_NOT_CLAIMABLE",
                    "Job 已被其它执行者领取（state=" + job.getState() + "）");
        }
        if (HarnessJobState.UNKNOWN.equals(job.getState())) {
            throw HarnessJobException.conflict("JOB_UNKNOWN", "Job 状态未知（unknown），不可领取");
        }
        throw HarnessJobException.conflict("JOB_NOT_CLAIMABLE",
                "Job 已结束（state=" + job.getState() + "），不可领取");
    }

    /** 心跳：校验 worker+token，续约并更新容器名/字节数；返回当前 state。 */
    @Transactional
    public InternalJobHeartbeatData heartbeat(String jobId, InternalJobHeartbeatRequest request) {
        HarnessJob job = mapper.selectById(jobId);
        if (job == null) {
            throw HarnessJobException.notFound();
        }
        verifyFencing(job, request == null ? null : request.workerId(),
                request == null ? null : request.fencingToken());
        if (!HarnessJobState.isLeaseHolder(job.getState())) {
            throw HarnessJobException.conflict("JOB_NOT_RUNNING",
                    "Job 不在可心跳状态（state=" + job.getState() + "）");
        }
        LocalDateTime lease = LocalDateTime.now().plusSeconds(leaseSeconds());
        int rows = mapper.renewLease(jobId, request.fencingToken(), lease,
                truncateToNull(request.containerName(), 128),
                nonNegative(request.stdoutBytes()), nonNegative(request.stderrBytes()));
        if (rows == 0) {
            throw HarnessJobException.staleToken();
        }
        // H2-02：心跳间隔偏差（与配置 heartbeat-seconds 比）+ 续约后剩余租约。
        metrics.recordHeartbeat(jobId);
        metrics.recordLeaseRemaining(Math.max(0, leaseSeconds()));
        return new InternalJobHeartbeatData(job.getState(), lease);
    }

    /**
     * 结果上报：token 校验 + 终态幂等 + 终态不可逆。非终态允许转
     * {@code succeeded/failed/timed_out/cancelled/cancel_failed/unknown}，
     * 写 {@code finished_at/output_retention_until}。
     */
    @Transactional
    public InternalJobResultData result(String jobId, InternalJobResultRequest request) {
        HarnessJob job = mapper.selectForUpdate(jobId);
        if (job == null) {
            throw HarnessJobException.notFound();
        }
        verifyFencing(job, request == null ? null : request.workerId(),
                request == null ? null : request.fencingToken());
        String target = trim(request.state()).toLowerCase();
        if (!HarnessJobState.isResultTarget(target)) {
            throw HarnessJobException.badRequest("state 非法（只允许结果目标态）");
        }
        if (HarnessJobState.isTerminal(job.getState())) {
            if (job.getState().equals(target)) {
                // 终态幂等：重复上报同状态，返回已有结果，不重复写事件
                return new InternalJobResultData(jobId, job.getState(), job.getExitCode(),
                        job.getFinishedAt());
            }
            throw HarnessJobException.conflict("JOB_STATE_CONFLICT",
                    "Job 已是终态（state=" + job.getState() + "），不可改为 " + target);
        }
        if (HarnessJobState.UNKNOWN.equals(job.getState())) {
            // 租约清扫已清空 token；理论上前面的 token 校验已拒绝，这里兜底
            throw HarnessJobException.conflict("JOB_UNKNOWN", "Job 状态未知（unknown），拒绝迟到写入");
        }
        String spoolRef = resolveSpoolRef(job, request.spoolRef());
        LocalDateTime now = LocalDateTime.now();
        LocalDateTime retention = now.plusHours(retentionHours());
        boolean timedOut = Boolean.TRUE.equals(request.timedOut())
                || HarnessJobState.TIMED_OUT.equals(target);
        boolean cancelled = Boolean.TRUE.equals(request.cancelled())
                || HarnessJobState.CANCELLED.equals(target);
        int rows = mapper.finalizeWithToken(jobId, request.fencingToken(), target,
                request.exitCode(), timedOut, cancelled, Boolean.TRUE.equals(request.truncated()),
                valueOrZero(request.stdoutBytes()), valueOrZero(request.stderrBytes()), spoolRef,
                truncateToNull(request.errorCode(), 64),
                truncateToNull(request.errorMessage(), 512), now, retention);
        if (rows == 0) {
            throw HarnessJobException.staleToken();
        }
        appendEvent(job, target, request.exitCode(), truncateToNull(request.errorCode(), 64));
        metrics.forgetJob(jobId);
        log.info("harness job 进入终态：job_id={} state={} exit={}", jobId, target, request.exitCode());
        return new InternalJobResultData(jobId, target, request.exitCode(), now);
    }

    /** 内部取消确认：confirmed → cancelled，否则 cancel_failed；必须持有 token。 */
    @Transactional
    public JobCancelData internalCancel(String jobId, InternalJobCancelRequest request) {
        HarnessJob job = mapper.selectForUpdate(jobId);
        if (job == null) {
            throw HarnessJobException.notFound();
        }
        verifyFencing(job, request == null ? null : request.workerId(),
                request == null ? null : request.fencingToken());
        boolean confirmed = Boolean.TRUE.equals(request.confirmed());
        if (HarnessJobState.isTerminal(job.getState())) {
            if (HarnessJobState.CANCELLED.equals(job.getState()) && confirmed) {
                return new JobCancelData(jobId, job.getState(), true);
            }
            if (job.getState().equals(HarnessJobState.internalCancelTarget(confirmed))) {
                return new JobCancelData(jobId, job.getState(), confirmed);
            }
            throw HarnessJobException.conflict("JOB_STATE_CONFLICT",
                    "Job 已是终态（state=" + job.getState() + "）");
        }
        if (HarnessJobState.UNKNOWN.equals(job.getState())) {
            throw HarnessJobException.conflict("JOB_UNKNOWN", "Job 状态未知（unknown），拒绝迟到写入");
        }
        if (!HarnessJobState.CANCEL_REQUESTED.equals(job.getState())) {
            // 契约：只有 cancel_requested 接受取消回报（不能跳过「请求取消」直接终态）
            throw HarnessJobException.conflict("JOB_STATE_CONFLICT",
                    "Job 不在 cancel_requested（state=" + job.getState() + "），拒绝取消回报");
        }
        String target = HarnessJobState.internalCancelTarget(confirmed);
        LocalDateTime now = LocalDateTime.now();
        int rows = mapper.finalizeWithToken(jobId, request.fencingToken(), target,
                job.getExitCode(), Boolean.TRUE.equals(job.getTimedOut()),
                HarnessJobState.CANCELLED.equals(target), Boolean.TRUE.equals(job.getTruncated()),
                valueOrZero(job.getStdoutBytes()), valueOrZero(job.getStderrBytes()),
                job.getSpoolRef() == null ? "" : job.getSpoolRef(),
                HarnessJobState.CANCEL_FAILED.equals(target) ? "cancel_failed" : null,
                truncateToNull(request.errorMessage(), 512), now, now.plusHours(retentionHours()));
        if (rows == 0) {
            throw HarnessJobException.staleToken();
        }
        appendEvent(job, target, job.getExitCode(),
                HarnessJobState.CANCEL_FAILED.equals(target) ? "cancel_failed" : null);
        metrics.forgetJob(jobId);
        return new JobCancelData(jobId, target, confirmed);
    }

    // ==================================================================
    // 公共：列表 / 详情 / 取消
    // ==================================================================

    /** 公共列表：只查当前用户，keyset 分页（cursor=最后一条 job_id）。 */
    @Transactional(readOnly = true)
    public JobListData list(long userId, Long taskId, String state, Integer limit, String cursor) {
        String normalizedState = trimToNull(state);
        if (normalizedState != null && !HarnessJobState.isKnown(normalizedState)) {
            throw HarnessJobException.badRequest("state 非法");
        }
        if (taskId != null) {
            requireReadableTask(userId, taskId);
        }
        int lim = limit == null ? DEFAULT_LIST_LIMIT : Math.max(1, Math.min(MAX_LIST_LIMIT, limit));
        LocalDateTime cursorCreatedAt = null;
        String cursorJobId = null;
        String normalizedCursor = trimToNull(cursor);
        if (normalizedCursor != null) {
            cursorCreatedAt = mapper.selectCursorCreatedAt(userId, normalizedCursor);
            if (cursorCreatedAt == null) {
                throw HarnessJobException.badRequest("cursor 非法");
            }
            cursorJobId = normalizedCursor;
        }
        List<HarnessJob> rows = mapper.selectUserJobs(userId, taskId, normalizedState,
                cursorCreatedAt, cursorJobId, lim + 1);
        boolean hasMore = rows.size() > lim;
        if (hasMore) {
            rows = new ArrayList<>(rows.subList(0, lim));
        }
        List<JobPublic> jobs = rows.stream().map(HarnessJobService::toPublic).toList();
        String nextCursor = hasMore && !jobs.isEmpty()
                ? jobs.get(jobs.size() - 1).jobId() : null;
        return new JobListData(jobs, nextCursor);
    }

    /** 公共详情：不存在/越权/任务软删统一 404；job_id 非 UUID → 400。 */
    @Transactional(readOnly = true)
    public JobPublic detail(long userId, String jobId) {
        return toPublic(requireOwned(userId, jobId));
    }

    /**
     * 公共取消状态机：queued → cancelled（confirmed）；running → cancel_requested（未确认）；
     * unknown → 409 JOB_UNKNOWN；其它终态 → 409（cancelled 幂等 confirmed）。
     */
    @Transactional
    public JobCancelData userCancel(long userId, String jobId) {
        if (!HarnessSpool.isValidJobId(jobId)) {
            throw HarnessJobException.badRequest("job_id 必须是 UUID");
        }
        HarnessJob job = mapper.selectForUpdate(jobId);
        if (job == null || !Objects.equals(job.getUserId(), userId)) {
            throw HarnessJobException.notFound();
        }
        requireReadableTask(userId, job.getTaskId());
        HarnessJobState.CancelAction action = HarnessJobState.userCancelAction(job.getState());
        LocalDateTime now = LocalDateTime.now();
        switch (action) {
            case CANCEL_NOW -> {
                int rows = mapper.cancelQueued(jobId, now, now.plusHours(retentionHours()));
                if (rows == 0) {
                    throw HarnessJobException.conflict("JOB_STATE_CHANGED", "Job 状态已变化，请刷新后重试");
                }
                appendEvent(job, HarnessJobState.CANCELLED, null, null);
                metrics.forgetJob(jobId);
                return new JobCancelData(jobId, HarnessJobState.CANCELLED, true);
            }
            case REQUEST_CANCEL -> {
                int rows = mapper.markCancelRequested(jobId, now);
                if (rows == 0) {
                    throw HarnessJobException.conflict("JOB_STATE_CHANGED", "Job 状态已变化，请刷新后重试");
                }
                appendEvent(job, HarnessJobState.CANCEL_REQUESTED, null, null);
                return new JobCancelData(jobId, HarnessJobState.CANCEL_REQUESTED, false);
            }
            case ALREADY_REQUESTED -> {
                // 已在等待 kill 确认：幂等返回，不重复写事件
                return new JobCancelData(jobId, HarnessJobState.CANCEL_REQUESTED, false);
            }
            case ALREADY_CANCELLED -> {
                return new JobCancelData(jobId, HarnessJobState.CANCELLED, true);
            }
            case REJECT_UNKNOWN -> throw HarnessJobException.conflict("JOB_UNKNOWN",
                    "Job 状态未知（unknown），不能确认取消");
            default -> {
                // 契约：已终态 → 200 原状态幂等返回，confirmed 仅 cancelled 为 true（不假成功）
                return new JobCancelData(jobId, job.getState(), false);
            }
        }
    }

    /**
     * 人工重试：仅 failed/timed_out 可创建新 queued Job，原 Job 不变。
     *
     * <p>用户行锁串行化同一用户的 queued 配额检查，原 Job 行锁与幂等键唯一约束保证并发
     * 重复请求只返回首次创建的新 Job；Job 与 {@code job_retry_requested} 同事务提交。</p>
     *
     * <p><b>M4 双保险</b>：幂等键是 {@code sha256(user_id|original_job_id)}，同一原 Job 的并发
     * 请求本就会撞同一个键；数据库另有 {@code uk_harness_jobs_retry_of}（retry_of_job_id 唯一）
     * 兜住「同一原 Job 的第二条直接 retry」这种跨键/跨路径插入。撞唯一键后先按键回读，
     * 再按来源回读，命中同一条链就返回同一 Job，否则保留原异常/409。</p>
     */
    @Transactional
    public JobRetryData retry(long userId, String originalJobId) {
        if (!HarnessSpool.isValidJobId(originalJobId)) {
            throw HarnessJobException.badRequest("job_id 必须是 UUID");
        }
        requireEnabled();
        if (!spool.isReady()) {
            throw HarnessJobException.unavailable("HARNESS_SPOOL_UNAVAILABLE",
                    "spool 不可用，后台任务暂不可提交（" + spool.unavailableReason() + "）");
        }
        if (mapper.lockActiveUser(userId) == null) {
            throw HarnessJobException.notFound();
        }
        HarnessJob original = mapper.selectForUpdate(originalJobId);
        if (original == null || !Objects.equals(original.getUserId(), userId)) {
            throw HarnessJobException.notFound();
        }
        requireReadableTask(userId, original.getTaskId());
        String originalId = original.getJobId();
        String idempotencyKey = retryIdempotencyKey(userId, originalId);
        HarnessJob existing = mapper.selectByIdempotencyKey(idempotencyKey);
        if (existing != null) {
            return retryData(userId, original, existing);
        }
        if (!HarnessJobState.isRetryable(original.getState())) {
            metrics.recordRetryRejected(HarnessMetrics.REASON_NOT_RETRYABLE);
            throw HarnessJobException.conflict("JOB_NOT_RETRYABLE",
                    "Job 状态不可重试（state=" + original.getState() + "）");
        }
        int currentDepth = original.getRetryDepth() == null ? 0 : original.getRetryDepth();
        if (currentDepth < 0 || currentDepth >= MAX_RETRY_DEPTH) {
            metrics.recordRetryRejected(HarnessMetrics.REASON_DEPTH_EXCEEDED);
            throw HarnessJobException.conflict("JOB_RETRY_LIMIT",
                    "Job 人工重试层数已达上限（" + MAX_RETRY_DEPTH + "）");
        }
        int maxQueued = Math.max(1, properties.getJobs().getMaxQueuedPerUser());
        if (mapper.countQueuedByUser(userId) >= maxQueued) {
            metrics.recordRetryRejected(HarnessMetrics.REASON_QUOTA);
            throw HarnessJobException.quota("JOB_LIMIT_EXCEEDED",
                    "该用户排队中的后台任务已达上限（" + maxQueued + "）");
        }

        int retryDepth = currentDepth + 1;
        LocalDateTime now = LocalDateTime.now();
        HarnessJob retry = new HarnessJob();
        retry.setJobId(UUID.randomUUID().toString());
        retry.setIdempotencyKey(idempotencyKey);
        retry.setTaskId(original.getTaskId());
        retry.setRunId(original.getRunId());
        retry.setRetryOfJobId(originalId);
        retry.setRetryDepth(retryDepth);
        retry.setAgentId(original.getAgentId());
        retry.setUserId(original.getUserId());
        retry.setTool(original.getTool());
        retry.setArgsHash(original.getArgsHash());
        retry.setArgsPreview(original.getArgsPreview());
        retry.setState(HarnessJobState.QUEUED);
        retry.setAttemptNo(0);
        // H2-03 / L4：重试必须按**当前** max-timeout-seconds 重新钳制。
        // 原实现直接复制原 Job 的 timeout，配置收紧后重试仍以旧上限运行（等于绕过新上限）；
        // 反向（上限放宽）也重算，保持「新建 Job 一律走同一钳制函数」的唯一口径。
        retry.setTimeoutSeconds(clampTimeout(original.getTimeoutSeconds()));
        retry.setTimedOut(false);
        retry.setCancelled(false);
        retry.setTruncated(false);
        retry.setStdoutBytes(0L);
        retry.setStderrBytes(0L);
        retry.setSpoolRef("");
        retry.setCreatedAt(now);
        try {
            mapper.insert(retry);
        } catch (DuplicateKeyException ex) {
            // 幂等键或 uk_harness_jobs_retry_of 撞车：回读已存在的直接 retry。
            // 命中且与原 Job 同链（同任务/用户/层数）→ 幂等返回同一 Job；否则保留冲突。
            HarnessJob winner = mapper.selectByIdempotencyKey(idempotencyKey);
            if (winner == null) {
                winner = mapper.selectByRetryOfJobId(originalId);
            }
            if (winner == null) {
                throw ex;
            }
            return retryData(userId, original, winner);
        }
        appendRetryEvent(retry, now);
        metrics.recordRetryCreated(retryDepth);
        log.info("人工重试创建 harness job：original_job_id={} job_id={} retry_depth={}",
                originalId, retry.getJobId(), retryDepth);
        return retryData(userId, original, retry);
    }

    /** 公共输出前置校验：归属 + 任务未软删；返回 Job（内部字段不外泄）。 */
    @Transactional(readOnly = true)
    public HarnessJob requireOwned(long userId, String jobId) {
        if (!HarnessSpool.isValidJobId(jobId)) {
            throw HarnessJobException.badRequest("job_id 必须是 UUID");
        }
        HarnessJob job = mapper.selectById(jobId);
        if (job == null || !Objects.equals(job.getUserId(), userId)) {
            throw HarnessJobException.notFound();
        }
        requireReadableTask(userId, job.getTaskId());
        return job;
    }

    // ==================================================================
    // 系统：Task stop 级联 / 租约清扫
    // ==================================================================

    /**
     * Task stop 级联（A5）：该 run 下 queued → cancelled、running → cancel_requested。
     *
     * <p>只写状态与事件，不等 Python 确认、不阻塞 Task 收口；3B 再收紧为「确认后才收口」。
     * 已 cancel_requested 的不重复写事件。</p>
     *
     * @return 实际迁移的 Job 数
     */
    @Transactional
    public int cancelByRun(String runId) {
        String normalized = trimToNull(runId);
        if (normalized == null) {
            return 0;
        }
        int changed = 0;
        LocalDateTime now = LocalDateTime.now();
        for (String jobId : mapper.selectCancelableJobIdsByRun(normalized)) {
            HarnessJob job = mapper.selectForUpdate(jobId);
            if (job == null) {
                continue;
            }
            if (HarnessJobState.QUEUED.equals(job.getState())) {
                if (mapper.cancelQueued(jobId, now, now.plusHours(retentionHours())) > 0) {
                    appendEvent(job, HarnessJobState.CANCELLED, null, null);
                    changed++;
                }
            } else if (HarnessJobState.RUNNING.equals(job.getState())) {
                if (mapper.markCancelRequested(jobId, now) > 0) {
                    appendEvent(job, HarnessJobState.CANCEL_REQUESTED, null, null);
                    changed++;
                }
            }
        }
        if (changed > 0) {
            log.info("Task stop 级联：run_id={} 迁移 {} 个 Job（3A 不阻塞 Task 收口）", normalized, changed);
        }
        return changed;
    }

    /**
     * 等待某 run 下的 Job 全部进入终态（H3B-J stop 观测）。
     *
     * <p>使用配置 {@code verbot.harness.jobs.stop-wait-seconds}（默认 5s）。</p>
     *
     * @return true=无 Job 或全部已终态；false=超时/中断（不声称安全停止）
     */
    public boolean awaitRunTerminal(String runId) {
        return awaitRunTerminal(runId,
                Duration.ofSeconds(Math.max(0, properties.getJobs().getStopWaitSeconds())));
    }

    /**
     * 等待某 run 下的 Job 全部进入终态；轮询间隔 200ms。
     *
     * <p><b>口径</b>：{@code queued/running/cancel_requested/unknown} 都算「未确认」——
     * unknown 不是终态，不能据此声称后台任务已安全结束。超时返回 false，由调用方决定
     * 如何留痕（Task stop 只写 {@code stop_error}，不改 Task 状态机）。</p>
     *
     * @param timeout 最长等待；null/负值按 0 处理（只做一次检查）
     */
    public boolean awaitRunTerminal(String runId, Duration timeout) {
        String normalized = trimToNull(runId);
        if (normalized == null) {
            return true;
        }
        long timeoutMillis = timeout == null ? 0L : Math.max(0L, timeout.toMillis());
        long deadline = System.nanoTime() + timeoutMillis * 1_000_000L;
        while (true) {
            if (mapper.countNonTerminalByRun(normalized) == 0L) {
                return true;
            }
            long remainingMillis = (deadline - System.nanoTime()) / 1_000_000L;
            if (remainingMillis <= 0L) {
                log.info("stop 观测超时：run_id={} 仍有非终态 Job（最多等待 {}ms）",
                        normalized, timeoutMillis);
                return false;
            }
            try {
                Thread.sleep(Math.min(AWAIT_POLL_MILLIS, remainingMillis));
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                log.warn("stop 观测被中断：run_id={}（按未确认处理）", normalized);
                return false;
            }
        }
    }

    /**
     * spool 到期清理（H3B-J）：终态 + {@code output_retention_until < now} + {@code spool_ref}
     * 非空的 Job，删除 {@code {root}/{user_id}/{task_id}/{job_id}/} 下文件后清空 {@code spool_ref}。
     *
     * <p><b>边界</b>：只删 Job 目录内容，不删 Job 行/事件；路径严格由 id 构造并与
     * canonical ref 等值校验，越界/非标准 ref 直接跳过。删除失败只记日志并保留
     * {@code spool_ref}，下轮重试；单条失败不影响其它 Job。</p>
     *
     * @return 本轮成功清空 spool_ref 的 Job 数
     */
    public int cleanupExpiredSpools() {
        if (!properties.getOutput().isCleanupEnabled()) {
            return 0;
        }
        if (!spool.isReady()) {
            log.debug("spool 不可用，跳过本轮到期清理");
            return 0;
        }
        LocalDateTime now = LocalDateTime.now();
        List<HarnessJob> candidates = mapper.selectSpoolCleanupCandidates(now, CLEANUP_BATCH_SIZE);
        int cleaned = 0;
        for (HarnessJob job : candidates) {
            try {
                // 防御性复核：SQL 已筛选，仍不允许非终态/未到期/空 ref 被处理
                if (!HarnessJobState.isTerminal(job.getState())
                        || job.getOutputRetentionUntil() == null
                        || !job.getOutputRetentionUntil().isBefore(now)) {
                    continue;
                }
                String spoolRef = job.getSpoolRef();
                if (spoolRef == null || spoolRef.isBlank()) {
                    continue;
                }
                if (job.getUserId() == null || job.getTaskId() == null
                        || !HarnessSpool.isValidJobId(job.getJobId())
                        || !HarnessSpool.isCanonicalRef(spoolRef, job.getUserId(),
                                job.getTaskId(), job.getJobId())) {
                    log.warn("spool 清理跳过（spool_ref 非标准形态）：job_id={} spool_ref={}",
                            job.getJobId(), spoolRef);
                    continue;
                }
                if (!deleteJobSpoolDir(job)) {
                    // 删除失败：保留 spool_ref，下轮重试
                    metrics.recordSpoolCleanup(false);
                    continue;
                }
                int rows = mapper.clearSpoolRef(job.getJobId(), spoolRef);
                if (rows > 0) {
                    cleaned++;
                    metrics.recordSpoolCleanup(true);
                } else {
                    log.info("spool 已删除但 spool_ref 已被并发修改：job_id={}", job.getJobId());
                }
            } catch (RuntimeException e) {
                metrics.recordSpoolCleanup(false);
                log.warn("spool 清理单条失败（保留 spool_ref，下轮重试）：job_id={}",
                        job.getJobId(), e);
            }
        }
        if (cleaned > 0) {
            log.info("spool 到期清理：本轮清空 {} 个 Job 的 spool_ref（文件已删除，行保留）", cleaned);
        }
        return cleaned;
    }

    /**
     * 删除 Job 目录内容；目录不存在视为已清理（幂等）。
     *
     * <p>路径只按 {@code {root}/{user_id}/{task_id}/{job_id}} 构造，并要求解析后仍位于
     * spool 根之下；不跟随符号链接（walkFileTree 默认），避免越界删除。</p>
     *
     * @return true=目录已删除/不存在；false=路径非法或删除失败（保留 spool_ref）
     */
    private boolean deleteJobSpoolDir(HarnessJob job) {
        Path root = spool.root().toAbsolutePath().normalize();
        Path dir;
        try {
            dir = spool.jobDir(job.getUserId(), job.getTaskId(), job.getJobId())
                    .toAbsolutePath().normalize();
        } catch (RuntimeException e) {
            log.warn("spool 清理跳过（路径构造失败）：job_id={} user_id={} task_id={}",
                    job.getJobId(), job.getUserId(), job.getTaskId());
            return false;
        }
        if (dir.equals(root) || !dir.startsWith(root)) {
            log.error("spool 清理拒绝越界路径：job_id={} resolved={}（保留 spool_ref）",
                    job.getJobId(), dir);
            return false;
        }
        if (!Files.exists(dir, LinkOption.NOFOLLOW_LINKS)) {
            return true;
        }
        if (!Files.isDirectory(dir, LinkOption.NOFOLLOW_LINKS)) {
            log.error("spool 清理拒绝非目录 Job 路径：job_id={} path={}（保留 spool_ref）",
                    job.getJobId(), dir);
            return false;
        }
        try {
            Files.walkFileTree(dir, new SimpleFileVisitor<>() {
                @Override
                public FileVisitResult visitFile(Path file, BasicFileAttributes attrs)
                        throws IOException {
                    Files.deleteIfExists(file);
                    return FileVisitResult.CONTINUE;
                }

                @Override
                public FileVisitResult postVisitDirectory(Path directory, IOException exc)
                        throws IOException {
                    if (exc != null) {
                        throw exc;
                    }
                    Files.deleteIfExists(directory);
                    return FileVisitResult.CONTINUE;
                }
            });
            return true;
        } catch (IOException e) {
            log.warn("spool 清理删除失败（保留 spool_ref，下轮重试）：job_id={} path={}",
                    job.getJobId(), dir, e);
            return false;
        }
    }

    /**
     * 租约清扫（A6）：running/cancel_requested 且租约过期 → unknown，清 worker/token/租约，
     * 写 {@code job_unknown}；不自动重跑。单条失败只记日志，不影响本轮其它 Job。
     *
     * @return 本轮置 unknown 的 Job 数
     */
    @Transactional
    public int sweepExpiredLeases() {
        LocalDateTime now = LocalDateTime.now();
        int swept = 0;
        for (String jobId : mapper.selectExpiredJobIds(now)) {
            try {
                HarnessJob job = mapper.selectForUpdate(jobId);
                if (job == null || !HarnessJobState.isLeaseHolder(job.getState())) {
                    continue;
                }
                String fromState = job.getState();
                String lostWorker = job.getWorkerId();
                int rows = mapper.markUnknownIfExpired(jobId, fromState, now);
                if (rows == 0) {
                    // SELECT 之后被心跳续约或已被其它路径收口
                    continue;
                }
                job.setState(HarnessJobState.UNKNOWN);
                job.setWorkerId(null);
                job.setFencingToken(null);
                job.setLeaseExpiresAt(null);
                appendEvent(job, HarnessJobState.UNKNOWN, null, null);
                metrics.recordLeaseExpired(fromState);
                metrics.forgetJob(jobId);
                log.warn("harness job 租约过期置 unknown：job_id={} from_state={} worker={}",
                        jobId, fromState, lostWorker);
                swept++;
            } catch (RuntimeException e) {
                log.warn("租约清扫单条失败，跳过：job_id={}", jobId, e);
            }
        }
        return swept;
    }

    // ==================================================================
    // 内部辅助
    // ==================================================================

    private void requireEnabled() {
        if (!properties.getJobs().isEnabled()) {
            throw HarnessJobException.unavailable("HARNESS_JOBS_DISABLED",
                    "后台任务未启用（verbot.harness.jobs.enabled=false）");
        }
    }

    private void checkQuota(HarnessJob job) {
        int maxGlobal = Math.max(1, properties.getJobs().getMaxConcurrent());
        if (mapper.countActiveRunning() >= maxGlobal) {
            throw HarnessJobException.quota("JOB_LIMIT_EXCEEDED",
                    "全局后台任务并发已达上限（" + maxGlobal + "）");
        }
        int maxPerUser = Math.max(1, properties.getJobs().getMaxConcurrentPerUser());
        if (mapper.countActiveRunningByUser(job.getUserId()) >= maxPerUser) {
            throw HarnessJobException.quota("JOB_LIMIT_EXCEEDED",
                    "该用户后台任务并发已达上限（" + maxPerUser + "）");
        }
        if (job.getRunId() != null) {
            int maxPerRun = Math.max(1, properties.getJobs().getMaxConcurrentPerRun());
            if (mapper.countActiveRunningByRun(job.getRunId()) >= maxPerRun) {
                throw HarnessJobException.quota("JOB_LIMIT_EXCEEDED",
                        "该 run 的后台任务并发已达上限（" + maxPerRun + "）");
            }
        }
    }

    /** fencing 校验：token、worker 任一不匹配 → 409 STALE_FENCING_TOKEN（含已被清扫）。 */
    private void verifyFencing(HarnessJob job, String workerId, String fencingToken) {
        String expectedToken = job.getFencingToken();
        String expectedWorker = job.getWorkerId();
        if (expectedToken == null || expectedWorker == null
                || !expectedToken.equals(trim(fencingToken))
                || !expectedWorker.equals(trim(workerId))) {
            throw HarnessJobException.staleToken();
        }
    }

    private String resolveSpoolRef(HarnessJob job, String provided) {
        String current = job.getSpoolRef() == null ? "" : job.getSpoolRef();
        String proposed = trimToNull(provided);
        if (proposed == null) {
            return current.isBlank()
                    ? HarnessSpool.canonicalRef(job.getUserId(), job.getTaskId(), job.getJobId())
                    : current;
        }
        if (!HarnessSpool.isCanonicalRef(proposed, job.getUserId(), job.getTaskId(), job.getJobId())) {
            throw HarnessJobException.badRequest(
                    "spool_ref 非法（只接受 {user_id}/{task_id}/{job_id} 形态）");
        }
        return HarnessSpool.canonicalRef(job.getUserId(), job.getTaskId(), job.getJobId());
    }

    private void requireReadableTask(long userId, Long taskId) {
        if (taskId == null) {
            throw HarnessJobException.notFound();
        }
        Map<String, Object> scope = mapper.selectTaskScope(taskId);
        if (scope == null || scope.get("user_id") == null) {
            throw HarnessJobException.notFound();
        }
        Number deleted = (Number) scope.get("is_deleted");
        Number owner = (Number) scope.get("user_id");
        if ((deleted != null && deleted.intValue() != 0) || owner.longValue() != userId) {
            throw HarnessJobException.notFound();
        }
    }

    /** 同事务写 canonical 事件（payload 只含 job_id/state/tool/exit_code?/error_code?）。 */
    private void appendEvent(HarnessJob job, String state, Integer exitCode, String errorCode) {
        String eventType = HarnessJobState.eventName(state);
        if (eventType == null || job.getTaskId() == null) {
            return;
        }
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("job_id", job.getJobId());
        payload.put("state", state);
        if (job.getTool() != null) {
            payload.put("tool", job.getTool());
        }
        Integer effectiveExit = exitCode == null ? job.getExitCode() : exitCode;
        if (effectiveExit != null) {
            payload.put("exit_code", effectiveExit);
        }
        String effectiveError = errorCode == null ? job.getErrorCode() : errorCode;
        if (effectiveError != null) {
            payload.put("error_code", effectiveError);
        }
        String payloadJson;
        try {
            payloadJson = objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            payloadJson = "{\"job_id\":\"" + job.getJobId() + "\",\"state\":\"" + state + "\"}";
        }
        eventStore.appendBusinessEvent(new EventStore.BusinessEvent(
                job.getTaskId(), job.getRunId(), eventType, payloadJson, "java", null,
                HarnessJobState.semanticKey(job.getJobId(), state), LocalDateTime.now()));
    }

    /** 契约固定幂等键：sha256(job-retry|user_id|original_job_id)，UTF-8 无分隔歧义。 */
    private static String retryIdempotencyKey(long userId, String originalJobId) {
        String input = "job-retry|" + userId + "|" + originalJobId;
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(input.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(digest);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 摘要不可用", e);
        }
    }

    /** 同事务写人工重试事件；payload 仅含契约要求的三个短字段。 */
    private void appendRetryEvent(HarnessJob retry, LocalDateTime occurredAt) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("job_id", retry.getJobId());
        payload.put("retry_of_job_id", retry.getRetryOfJobId());
        payload.put("retry_depth", retry.getRetryDepth());
        final String payloadJson;
        try {
            payloadJson = objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw new IllegalStateException("job_retry_requested 事件序列化失败", e);
        }
        eventStore.appendBusinessEvent(new EventStore.BusinessEvent(
                retry.getTaskId(), retry.getRunId(), "job_retry_requested", payloadJson,
                "java", null, "job:" + retry.getJobId() + ":retry_requested", occurredAt));
    }

    private static JobRetryData retryData(long userId, HarnessJob original, HarnessJob retry) {
        int expectedDepth = (original.getRetryDepth() == null ? 0 : original.getRetryDepth()) + 1;
        if (!Objects.equals(retry.getUserId(), userId)
                || !Objects.equals(retry.getTaskId(), original.getTaskId())
                || !Objects.equals(retry.getRetryOfJobId(), original.getJobId())
                || !Objects.equals(retry.getRetryDepth(), expectedDepth)) {
            throw HarnessJobException.conflict("IDEMPOTENCY_CONFLICT",
                    "retry 幂等键已用于其它 Job");
        }
        return new JobRetryData(toPublic(retry), original.getJobId(), retry.getRetryDepth());
    }

    private int clampTimeout(Integer requested) {
        int max = Math.max(1, properties.getJobs().getMaxTimeoutSeconds());
        int fallback = Math.max(1, Math.min(max, properties.getJobs().getDefaultTimeoutSeconds()));
        if (requested == null || requested <= 0) {
            return fallback;
        }
        return Math.min(max, Math.max(1, requested));
    }

    private int leaseSeconds() {
        return Math.max(5, properties.getJobs().getLeaseSeconds());
    }

    private int retentionHours() {
        return Math.max(MIN_RETENTION_HOURS, properties.getOutput().getRetentionHours());
    }

    private static String newFencingToken() {
        byte[] bytes = new byte[32];
        RANDOM.nextBytes(bytes);
        return HexFormat.of().formatHex(bytes);
    }

    private static long valueOrZero(Long value) {
        return value == null ? 0L : Math.max(0L, value);
    }

    private static Long nonNegative(Long value) {
        return value == null ? null : Math.max(0L, value);
    }

    private static String trim(String value) {
        return value == null ? "" : value.trim();
    }

    private static String trimToNull(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        return value.trim();
    }

    private static String normalizeRunId(String runId) {
        String trimmed = trimToNull(runId);
        if (trimmed == null) {
            return null;
        }
        return trimmed.length() <= 64 ? trimmed : trimmed.substring(0, 64);
    }

    private static String truncate(String value, int max, String fallback) {
        if (value == null) {
            return fallback;
        }
        String trimmed = value;
        return trimmed.length() <= max ? trimmed : trimmed.substring(0, max);
    }

    private static String truncateToNull(String value, int max) {
        if (value == null || value.isBlank()) {
            return null;
        }
        String trimmed = value.strip();
        return trimmed.length() <= max ? trimmed : trimmed.substring(0, max);
    }

    private static int retryDepth(HarnessJob job) {
        return job.getRetryDepth() == null ? 0 : job.getRetryDepth();
    }

    private static InternalJobCreateData toCreateData(HarnessJob job, boolean created) {
        return new InternalJobCreateData(job.getJobId(), job.getState(), job.getUserId(),
                job.getTaskId(), job.getRunId(), job.getTimeoutSeconds(), created);
    }

    private static InternalJobClaimData toClaimData(HarnessJob job) {
        return new InternalJobClaimData(job.getJobId(), job.getState(), job.getTaskId(),
                job.getRunId(), job.getRetryOfJobId(), retryDepth(job), job.getUserId(),
                job.getTool(), job.getArgsHash(), job.getArgsPreview(), job.getTimeoutSeconds(),
                job.getSpoolRef() == null ? "" : job.getSpoolRef(),
                job.getWorkerId(), job.getFencingToken(), job.getLeaseExpiresAt(),
                job.getAttemptNo());
    }

    private static JobPublic toPublic(HarnessJob job) {
        return new JobPublic(job.getJobId(), job.getTaskId(), job.getRunId(),
                job.getRetryOfJobId(), retryDepth(job), job.getAgentId(),
                job.getTool(), job.getState(), job.getAttemptNo(), job.getTimeoutSeconds(),
                job.getExitCode(), Boolean.TRUE.equals(job.getTimedOut()),
                Boolean.TRUE.equals(job.getCancelled()), Boolean.TRUE.equals(job.getTruncated()),
                valueOrZero(job.getStdoutBytes()), valueOrZero(job.getStderrBytes()),
                job.getErrorCode(), job.getErrorMessage(), job.getCancelRequestedAt(),
                job.getCreatedAt(), job.getStartedAt(), job.getFinishedAt(),
                job.getOutputRetentionUntil());
    }

    private static InternalJob toInternalJob(HarnessJob job) {
        return new InternalJob(job.getJobId(), job.getIdempotencyKey(), job.getTaskId(),
                job.getRunId(), job.getRetryOfJobId(), retryDepth(job), job.getAgentId(),
                job.getUserId(), job.getTool(), job.getArgsHash(), job.getArgsPreview(),
                job.getState(), job.getAttemptNo(),
                job.getTimeoutSeconds(), job.getContainerName(), job.getWorkerId(),
                job.getFencingToken(), job.getLeaseExpiresAt(), job.getExitCode(),
                Boolean.TRUE.equals(job.getTimedOut()), Boolean.TRUE.equals(job.getCancelled()),
                Boolean.TRUE.equals(job.getTruncated()), valueOrZero(job.getStdoutBytes()),
                valueOrZero(job.getStderrBytes()), job.getSpoolRef() == null ? "" : job.getSpoolRef(),
                job.getErrorCode(), job.getErrorMessage(), job.getCancelRequestedAt(),
                job.getCreatedAt(), job.getStartedAt(), job.getFinishedAt(),
                job.getOutputRetentionUntil());
    }
}