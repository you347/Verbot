package com.verbot.harness.recovery.service;

import com.verbot.harness.recovery.dto.RecoveryCreateResult;
import com.verbot.harness.recovery.entity.TaskRunRecovery;
import com.verbot.harness.recovery.mapper.TaskRunRecoveryMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;

/**
 * 任务运行恢复记录服务（H3-01 · Harness Phase 3）。
 *
 * <p><b>职责边界</b>：只提供恢复记录的「幂等创建 / claim / 状态迁移 / 最小查询统计」。
 * <b>不做</b>恢复执行（不创建 task_runs、不 resume Effect、不写 canonical event），
 * 那是 H3-02/H3-03；事件登记（{@code run_recovery_requested}/{@code run_recovered}）
 * 留给后续卡与主控统一改 {@code EventRegistry}/contracts。</p>
 *
 * <p><b>幂等创建</b>：{@code dedup_key = sha256(task_id|source_run_id|reason)}，不含
 * {@code target_run_id}。同一恢复意图重复提交（即使调用方重新生成目标 run）命中既有行，
 * 返回 {@code created=false} 且不改写既有行；并发创建由唯一键兜底后重读。</p>
 *
 * <p><b>claim 单赢家</b>：{@code UPDATE ... WHERE status='pending'} 条件更新；影响 1 行的
 * 唯一赢家写入 {@code claimed_by/lease_until} 并 {@code attempts+1}。同 owner 在租约有效期内
 * 重复 claim 幂等返回；不同 owner、非 pending、同 owner 但租约过期一律拒绝。</p>
 *
 * <p><b>状态迁移</b>：先按 {@link RecoveryState} 纯函数判定合法性，再用带
 * {@code status + claimed_by + lease_until > now} 的条件 UPDATE 落库；影响 0 行时重读并映射为
 * 精确 reason_code（状态已变/非 owner/租约过期）。终态不可回退；终态重复上报同状态幂等。</p>
 */
@Service
public class TaskRunRecoveryService {

    private static final Logger log = LoggerFactory.getLogger(TaskRunRecoveryService.class);

    /** claim/迁移默认租约秒数。 */
    public static final int DEFAULT_LEASE_SECONDS = 30;

    /** 租约下限（避免 0/负值导致「刚 claim 就过期」）。 */
    public static final int MIN_LEASE_SECONDS = 5;

    /** 租约上限（防止单次 claim 长期占位）。 */
    public static final int MAX_LEASE_SECONDS = 600;

    /**
     * H3-02 唯一允许的恢复策略：保持 waiting_input 悬挂，仅重新挂起 plan/clarify。
     *
     * <p>与 {@code RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG} 同值；H3-01
     * 在此做落库端口白名单，防止非白名单策略被写入 {@code task_run_recoveries.policy}。</p>
     */
    public static final String POLICY_WAITING_INPUT_REHANG = "waiting_input_rehang";

    private static final Set<String> ALLOWED_POLICIES = Set.of(POLICY_WAITING_INPUT_REHANG);

    private static final int DEFAULT_LIST_LIMIT = 20;

    private static final int MAX_LIST_LIMIT = 100;

    private static final int MAX_REASON_CHARS = 64;

    private static final int MAX_ERROR_CHARS = 512;

    private static final Pattern RUN_ID = Pattern.compile(
            "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$");

    private static final Pattern REASON = Pattern.compile("^[A-Za-z0-9_.:-]{1,64}$");

    private static final Pattern WORKER = Pattern.compile("^[A-Za-z0-9_.:-]{1,64}$");

    private static final Pattern HEX64 = Pattern.compile("^[0-9a-fA-F]{64}$");

    private final TaskRunRecoveryMapper mapper;

    public TaskRunRecoveryService(TaskRunRecoveryMapper mapper) {
        this.mapper = mapper;
    }

    // ==================================================================
    // 创建（幂等）
    // ==================================================================

    /**
     * 幂等创建恢复记录（H3-01 既有调用兼容；policy 取 H3-02 默认白名单）。
     *
     * @see #create(long, long, String, String, String, String)
     */
    @Transactional
    public RecoveryCreateResult create(long taskId, long userId, String sourceRunId,
                                       String targetRunId, String reason) {
        return create(taskId, userId, sourceRunId, targetRunId, reason,
                POLICY_WAITING_INPUT_REHANG);
    }

    /**
     * 幂等创建恢复记录（status=pending、attempts=0）。
     *
     * @param taskId      归属任务ID（&gt; 0）
     * @param userId      归属用户ID（tasks.user_id 快照；&gt; 0）
     * @param sourceRunId 被恢复源 run（UUID；task_runs.run_id）
     * @param targetRunId 目标 run（UUID；不得等于 source）
     * @param reason      恢复原因（1..64 位字母/数字/_ . : -；按小写归一）
     * @param policy      恢复策略（H3-02 白名单：仅 {@value #POLICY_WAITING_INPUT_REHANG}）
     * @return 落库行 + {@code created}（false=幂等命中）
     * @throws RecoveryException 入参非法 / 同一 run 对已有不同原因的恢复记录
     */
    @Transactional
    public RecoveryCreateResult create(long taskId, long userId, String sourceRunId,
                                       String targetRunId, String reason, String policy) {
        if (taskId <= 0) {
            throw RecoveryException.badRequest("task_id 必须为正整数");
        }
        if (userId <= 0) {
            throw RecoveryException.badRequest("user_id 必须为正整数");
        }
        String source = normalizeRunId(sourceRunId, "source_run_id");
        String target = normalizeRunId(targetRunId, "target_run_id");
        if (source.equals(target)) {
            throw RecoveryException.badRequest("source_run_id 与 target_run_id 不得相同");
        }
        String normalizedReason = normalizeReason(reason);
        String normalizedPolicy = normalizePolicy(policy);
        String dedupKey = dedupKey(taskId, source, normalizedReason);

        TaskRunRecovery existing = mapper.selectByDedupKey(dedupKey);
        if (existing != null) {
            return reuse(existing, taskId, userId, source, normalizedReason, normalizedPolicy);
        }

        LocalDateTime now = LocalDateTime.now();
        TaskRunRecovery row = new TaskRunRecovery();
        row.setRecoveryId(UUID.randomUUID().toString());
        row.setTaskId(taskId);
        row.setUserId(userId);
        row.setSourceRunId(source);
        row.setTargetRunId(target);
        row.setReason(normalizedReason);
        row.setPolicy(normalizedPolicy);
        row.setStatus(RecoveryState.PENDING);
        row.setDedupKey(dedupKey);
        row.setAttempts(0);
        row.setCreatedAt(now);
        row.setUpdatedAt(now);
        try {
            mapper.insert(row);
        } catch (DuplicateKeyException ex) {
            // 并发创建：dedup_key 唯一键兜底 → 重读命中行；若命中的是 run 对唯一键则明确冲突。
            TaskRunRecovery winner = mapper.selectByDedupKey(dedupKey);
            if (winner != null) {
                return reuse(winner, taskId, userId, source, normalizedReason, normalizedPolicy);
            }
            TaskRunRecovery pair = mapper.selectBySourceAndTarget(source, target);
            if (pair != null) {
                throw RecoveryException.conflict(RecoveryException.RUN_PAIR_CONFLICT,
                        "同一源 run 与目标 run 已存在恢复记录（recovery_id="
                                + pair.getRecoveryId() + "）");
            }
            throw ex;
        }
        log.info("创建恢复记录：recovery_id={} task_id={} source_run_id={} target_run_id={}"
                        + " reason={} policy={}",
                row.getRecoveryId(), taskId, source, target, normalizedReason, normalizedPolicy);
        return new RecoveryCreateResult(row, true);
    }

    /** 幂等命中：校验归属/来源/原因/策略一致后返回既有行（不改写 target_run_id）。 */
    private RecoveryCreateResult reuse(TaskRunRecovery existing, long taskId, long userId,
                                       String source, String reason, String policy) {
        boolean same = Objects.equals(existing.getTaskId(), taskId)
                && Objects.equals(existing.getUserId(), userId)
                && source.equals(existing.getSourceRunId())
                && reason.equals(existing.getReason())
                && policy.equals(existing.getPolicy());
        if (!same) {
            throw RecoveryException.conflict(RecoveryException.DEDUP_CONFLICT,
                    "dedup_key 命中但归属/来源/原因/策略不一致");
        }
        return new RecoveryCreateResult(existing, false);
    }

    // ==================================================================
    // claim / 状态迁移
    // ==================================================================

    /**
     * 领取恢复记录（仅 pending；CAS 单赢家）。
     *
     * @param leaseSeconds 租约秒数（null=默认 30；钳制 [5, 600]）
     * @return 领取后的行（status=claimed、attempts+1）
     * @throws RecoveryException 不存在 / 非 pending / 同 owner 但租约过期 / claim 竞争失败
     */
    @Transactional
    public TaskRunRecovery claim(String recoveryId, String claimedBy, Integer leaseSeconds) {
        String id = normalizeRecoveryId(recoveryId);
        String holder = normalizeWorker(claimedBy);
        int lease = clampLeaseSeconds(leaseSeconds);
        LocalDateTime now = LocalDateTime.now();

        int updated = mapper.markClaimed(id, holder, now.plusSeconds(lease), now);
        if (updated == 1) {
            TaskRunRecovery claimed = mapper.selectByRecoveryId(id);
            if (claimed != null) {
                log.info("claim 恢复记录：recovery_id={} claimed_by={} attempts={} lease={}s",
                        id, holder, claimed.getAttempts(), lease);
                return claimed;
            }
            throw RecoveryException.notFound();
        }

        TaskRunRecovery current = mapper.selectByRecoveryId(id);
        if (current == null) {
            throw RecoveryException.notFound();
        }
        if (RecoveryState.isClaimable(current.getStatus())) {
            // 行仍是 pending 却 CAS 失败 = 并发竞争（理论上只会在重读间隙被抢走）。
            throw RecoveryException.conflict(RecoveryException.CLAIM_LOST,
                    "恢复记录已被并发领取，请重读后重试");
        }
        if (RecoveryState.CLAIMED.equals(current.getStatus())
                && holder.equals(current.getClaimedBy())
                && current.getLeaseUntil() != null && current.getLeaseUntil().isAfter(now)) {
            // 同 owner 在租约内重复 claim：幂等返回，不重复 attempts。
            return current;
        }
        throw RecoveryException.conflict(RecoveryException.NOT_CLAIMABLE,
                "恢复记录当前状态不可 claim（status=" + RecoveryState.describe(current.getStatus())
                        + "）");
    }

    /** 状态迁移（默认不带错误摘要）。 */
    @Transactional
    public TaskRunRecovery transition(String recoveryId, String targetStatus, String claimedBy) {
        return transition(recoveryId, targetStatus, claimedBy, null);
    }

    /**
     * 状态迁移（CAS）：仅 owner 且租约有效时可迁移；终态不可回退。
     *
     * <p>{@code pending → claimed} 只能走 {@link #claim}；{@code failed} 必须带
     * {@code lastError}；{@code succeeded/failed/cancelled} 为终态，进入时清空租约。
     * 终态重复上报同状态幂等返回（不算回退）。</p>
     *
     * @param lastError 失败/旁路错误摘要（≤512；超长截断；禁止正文/密钥）
     */
    @Transactional
    public TaskRunRecovery transition(String recoveryId, String targetStatus, String claimedBy,
                                      String lastError) {
        String id = normalizeRecoveryId(recoveryId);
        String target = normalizeTargetStatus(targetStatus);
        String error = truncateToNull(lastError, MAX_ERROR_CHARS);

        TaskRunRecovery current = mapper.selectByRecoveryId(id);
        if (current == null) {
            throw RecoveryException.notFound();
        }
        String from = current.getStatus();

        // pending 尚未 claim，没有 owner/租约：按状态机允许直接旁路。
        if (RecoveryState.PENDING.equals(from)
                && (RecoveryState.FAILED.equals(target)
                || RecoveryState.CANCELLED.equals(target))) {
            if (RecoveryState.FAILED.equals(target) && error == null) {
                throw RecoveryException.badRequest("迁移到 failed 必须提供 last_error");
            }
            LocalDateTime pendingNow = LocalDateTime.now();
            int rows = mapper.abandonPending(id, target, error, pendingNow);
            if (rows == 1) {
                TaskRunRecovery stored = mapper.selectByRecoveryId(id);
                if (stored == null) {
                    throw RecoveryException.notFound();
                }
                log.info("恢复记录 pending 旁路：recovery_id={} pending → {}", id, target);
                return stored;
            }
            throw RecoveryException.conflict(RecoveryException.STATE_CONFLICT,
                    "恢复记录已被并发 claim/取消，请重读后重试");
        }

        String holder = normalizeWorker(claimedBy);
        if (Objects.equals(from, target)) {
            if (RecoveryState.isTerminal(target)) {
                // 终态重复上报同状态：幂等 no-op（不是回退）。
                return current;
            }
            throw RecoveryException.conflict(RecoveryException.ILLEGAL_TRANSITION,
                    "状态未变化（status=" + RecoveryState.describe(from) + "）");
        }
        if (!RecoveryState.canTransition(from, target)) {
            throw RecoveryException.conflict(RecoveryException.ILLEGAL_TRANSITION,
                    "非法状态迁移：" + RecoveryState.describe(from) + " → "
                            + RecoveryState.describe(target));
        }
        if (RecoveryState.FAILED.equals(target) && error == null) {
            throw RecoveryException.badRequest("迁移到 failed 必须提供 last_error");
        }
        if (!holder.equals(current.getClaimedBy())) {
            throw RecoveryException.conflict(RecoveryException.NOT_OWNER,
                    "非 claim 持有者不得迁移（claimed_by="
                            + RecoveryState.describe(current.getClaimedBy()) + "）");
        }
        LocalDateTime now = LocalDateTime.now();
        if (current.getLeaseUntil() == null || !current.getLeaseUntil().isAfter(now)) {
            throw RecoveryException.conflict(RecoveryException.LEASE_EXPIRED,
                    "租约已过期，请重新 claim 后再迁移");
        }

        boolean terminal = RecoveryState.isTerminal(target);
        LocalDateTime renewedLease = terminal ? null
                : now.plusSeconds(DEFAULT_LEASE_SECONDS);
        int updated = mapper.transition(id, from, target, holder, terminal, renewedLease, error, now);
        if (updated == 1) {
            TaskRunRecovery stored = mapper.selectByRecoveryId(id);
            if (stored == null) {
                throw RecoveryException.notFound();
            }
            log.info("迁移恢复记录：recovery_id={} {} → {} by={}",
                    id, from, target, holder);
            return stored;
        }
        throw mapTransitionConflict(id, from, holder, now);
    }

    /** CAS 影响 0 行后的精确诊断（重读一次，不掩盖并发变化）。 */
    private RecoveryException mapTransitionConflict(String recoveryId, String expectedStatus,
                                                    String holder, LocalDateTime now) {
        TaskRunRecovery latest = mapper.selectByRecoveryId(recoveryId);
        if (latest == null) {
            return RecoveryException.notFound();
        }
        if (!Objects.equals(latest.getStatus(), expectedStatus)) {
            return RecoveryException.conflict(RecoveryException.STATE_CONFLICT,
                    "状态已被并发修改（expected=" + RecoveryState.describe(expectedStatus)
                            + " actual=" + RecoveryState.describe(latest.getStatus()) + "）");
        }
        if (!holder.equals(latest.getClaimedBy())) {
            return RecoveryException.conflict(RecoveryException.NOT_OWNER,
                    "非 claim 持有者不得迁移");
        }
        if (latest.getLeaseUntil() == null || !latest.getLeaseUntil().isAfter(now)) {
            return RecoveryException.conflict(RecoveryException.LEASE_EXPIRED,
                    "租约已过期，请重新 claim 后再迁移");
        }
        return RecoveryException.conflict(RecoveryException.STATE_CONFLICT,
                "恢复记录状态迁移被拒绝（并发写入）");
    }

    // ==================================================================
    // 查询 / 统计（最小集）
    // ==================================================================

    /** 按恢复记录ID读取；不存在 404 语义（{@link RecoveryException#notFound()}）。 */
    @Transactional(readOnly = true)
    public TaskRunRecovery get(String recoveryId) {
        TaskRunRecovery row = mapper.selectByRecoveryId(normalizeRecoveryId(recoveryId));
        if (row == null) {
            throw RecoveryException.notFound();
        }
        return row;
    }

    /** 按幂等键读取；无则 {@code null}（幂等查询不抛错）。 */
    @Transactional(readOnly = true)
    public TaskRunRecovery findByDedupKey(String dedupKey) {
        String key = trimToNull(dedupKey);
        if (key == null || !HEX64.matcher(key).matches()) {
            throw RecoveryException.badRequest("dedup_key 必须为 64 位十六进制");
        }
        return mapper.selectByDedupKey(key.toLowerCase(Locale.ROOT));
    }

    /** 某源 run 的在途恢复（非终态）；无则 {@code null}。 */
    @Transactional(readOnly = true)
    public TaskRunRecovery findActiveBySourceRunId(String sourceRunId) {
        return mapper.selectActiveBySourceRunId(normalizeRunId(sourceRunId, "source_run_id"));
    }

    /** 任务维度恢复记录（归属校验：task_id + user_id；limit 1..100 默认 20）。 */
    @Transactional(readOnly = true)
    public List<TaskRunRecovery> listByTask(long taskId, long userId, Integer limit) {
        if (taskId <= 0 || userId <= 0) {
            throw RecoveryException.badRequest("task_id/user_id 必须为正整数");
        }
        int lim = limit == null ? DEFAULT_LIST_LIMIT
                : Math.max(1, Math.min(MAX_LIST_LIMIT, limit));
        return new ArrayList<>(mapper.selectByTask(taskId, userId, lim));
    }

    /** 全状态计数（缺失状态补 0，顺序与 {@link RecoveryState#all()} 一致）。 */
    @Transactional(readOnly = true)
    public Map<String, Long> countByStatus() {
        Map<String, Long> result = new LinkedHashMap<>();
        for (String status : RecoveryState.all()) {
            result.put(status, 0L);
        }
        for (Map<String, Object> row : mapper.countByStatus()) {
            Object status = row.get("status");
            Object count = row.get("cnt");
            if (status instanceof String name && RecoveryState.isKnown(name)
                    && count instanceof Number number) {
                result.put(name, number.longValue());
            }
        }
        return result;
    }

    // ==================================================================
    // 归一化 / 校验
    // ==================================================================

    /**
     * 幂等键：{@code sha256("task_run_recovery|" + taskId + "|" + sourceRunId + "|" + reason)}。
     *
     * <p>不含 {@code target_run_id}：同一恢复意图的重复提交（重新生成目标 run）必须命中同一行。
     * 公开为 static 便于测试与调用方预计算。</p>
     */
    public static String dedupKey(long taskId, String sourceRunId, String reason) {
        String canonical = "task_run_recovery|" + taskId + "|" + sourceRunId + "|" + reason;
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(
                    digest.digest(canonical.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 不可用", e);
        }
    }

    private static String normalizeRecoveryId(String recoveryId) {
        String value = trimToNull(recoveryId);
        if (value == null || !RUN_ID.matcher(value).matches()) {
            throw RecoveryException.badRequest("recovery_id 必须为 UUID");
        }
        return value.toLowerCase(Locale.ROOT);
    }

    private static String normalizeRunId(String runId, String field) {
        String value = trimToNull(runId);
        if (value == null || !RUN_ID.matcher(value).matches()) {
            throw RecoveryException.badRequest(field + " 必须为 UUID（task_runs.run_id）");
        }
        return value.toLowerCase(Locale.ROOT);
    }

    private static String normalizePolicy(String policy) {
        String value = trimToNull(policy);
        if (value == null) {
            throw RecoveryException.badRequest(
                    "policy 不能为空（H3-02 白名单：" + POLICY_WAITING_INPUT_REHANG + "）");
        }
        String normalized = value.toLowerCase(Locale.ROOT);
        if (!ALLOWED_POLICIES.contains(normalized)) {
            throw RecoveryException.badRequest(
                    "policy 不在 H3-02 白名单（仅 " + POLICY_WAITING_INPUT_REHANG + "）");
        }
        return normalized;
    }

    private static String normalizeReason(String reason) {
        String value = trimToNull(reason);
        if (value == null || value.length() > MAX_REASON_CHARS || !REASON.matcher(value).matches()) {
            throw RecoveryException.badRequest(
                    "reason 非法（1..64 位字母/数字/_ . : -）");
        }
        return value.toLowerCase(Locale.ROOT);
    }

    private static String normalizeTargetStatus(String targetStatus) {
        String value = trimToNull(targetStatus);
        if (value == null || !RecoveryState.isKnown(value)) {
            throw RecoveryException.badRequest("target_status 非法");
        }
        if (RecoveryState.CLAIMED.equals(value)) {
            throw RecoveryException.conflict(RecoveryException.ILLEGAL_TRANSITION,
                    "pending → claimed 只能通过 claim() 完成");
        }
        return value;
    }

    private static String normalizeWorker(String claimedBy) {
        String value = trimToNull(claimedBy);
        if (value == null || !WORKER.matcher(value).matches()) {
            throw RecoveryException.badRequest("claimed_by 非法（1..64 位字母/数字/_ . : -）");
        }
        return value;
    }

    private static int clampLeaseSeconds(Integer leaseSeconds) {
        if (leaseSeconds == null) {
            return DEFAULT_LEASE_SECONDS;
        }
        return Math.max(MIN_LEASE_SECONDS, Math.min(MAX_LEASE_SECONDS, leaseSeconds));
    }

    private static String truncateToNull(String value, int max) {
        String trimmed = trimToNull(value);
        if (trimmed == null) {
            return null;
        }
        return trimmed.length() <= max ? trimmed : trimmed.substring(0, max);
    }

    private static String trimToNull(String value) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }
}