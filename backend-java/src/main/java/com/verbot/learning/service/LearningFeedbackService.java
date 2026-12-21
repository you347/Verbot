package com.verbot.learning.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.callback.entity.GlobalMemory;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.learning.dto.LearningFeedbackData;
import com.verbot.learning.dto.LearningFeedbackItem;
import com.verbot.learning.dto.LearningFeedbackRejectedItem;
import com.verbot.learning.dto.LearningFeedbackRequest;
import com.verbot.learning.entity.MemoryFeedback;
import com.verbot.learning.mapper.MemoryFeedbackMapper;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * 记忆学习反馈回调服务（LA-1 / LA-05）。
 *
 * <p>写权边界：{@code memory_feedback} 与 {@code global_memories} 仅 Java 写；Python 不直连。
 * 公式单一实现：Java 仅校验并应用 Python 传来的 delta（clamp + 计数 + 验证/置信度 +
 * version+1），不重算权重表、不做 90 天衰减（衰减由 Python 规则负责）。</p>
 */
@Service
public class LearningFeedbackService {

    /** §5.1 信号枚举（冻结白名单）。 */
    public static final Set<String> SIGNAL_WHITELIST = Set.of(
            "explicit_positive",
            "explicit_negative",
            "task_verified_success",
            "task_reused_success",
            "task_failed",
            "retry_after_failure",
            "user_correction",
            "user_stop",
            "memory_edited",
            "memory_rejected");

    /** 正向信号（confirm_count+1）；其余非硬排除信号 contradict_count+1。 */
    public static final Set<String> POSITIVE_SIGNALS = Set.of(
            "explicit_positive", "task_verified_success", "task_reused_success");

    public static final Set<String> MEMORY_TYPES = Set.of("agent_memory", "global_memory");

    public static final Set<String> HARD_EXCLUDE_SIGNALS = Set.of("memory_rejected");

    /** 单次 delta 绝对值上限。 */
    public static final BigDecimal MAX_DELTA = new BigDecimal("0.300");

    public static final BigDecimal MIN_UTILITY = new BigDecimal("0.050");

    public static final BigDecimal MAX_UTILITY = new BigDecimal("0.950");

    public static final BigDecimal DEFAULT_UTILITY = new BigDecimal("0.500");

    /** memory_edited 信号权重（§5.1：用户编辑该条记忆 → 原内容不可靠 -0.20）。 */
    public static final BigDecimal MEMORY_EDITED_DELTA = new BigDecimal("-0.200");

    private static final int MAX_ITEMS = 20;

    private final TaskMapper taskMapper;

    private final GlobalMemoryMapper globalMemoryMapper;

    private final MemoryFeedbackMapper memoryFeedbackMapper;

    public LearningFeedbackService(TaskMapper taskMapper,
                                   GlobalMemoryMapper globalMemoryMapper,
                                   MemoryFeedbackMapper memoryFeedbackMapper) {
        this.taskMapper = taskMapper;
        this.globalMemoryMapper = globalMemoryMapper;
        this.memoryFeedbackMapper = memoryFeedbackMapper;
    }

    /**
     * 处理一批记忆反馈：校验归属/状态/delta，写审计账本并更新共享记忆效用。
     *
     * <p>幂等：同一 {@code (task_id, memory_type, memory_id, signal)} 命中唯一键时直接跳过，
     * 不重复应用 delta。</p>
     */
    @Transactional
    public LearningFeedbackData handleFeedback(LearningFeedbackRequest request) {
        if (request == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请求体不能为空");
        }
        Long taskId = request.getTaskId();
        if (taskId == null || taskId <= 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "task_id 非法");
        }
        String signal = normalize(request.getSignal());
        if (!SIGNAL_WHITELIST.contains(signal)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "signal 不在枚举白名单内");
        }
        String runId = request.getRunId() == null ? null : request.getRunId().trim();
        if (runId != null && runId.length() > 36) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "run_id 超过 36 字符");
        }
        List<LearningFeedbackItem> items = request.getItems();
        if (items == null || items.isEmpty() || items.size() > MAX_ITEMS) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "items 数量必须在 1-" + MAX_ITEMS + " 之间");
        }

        Task task = taskMapper.selectById(taskId);
        if (task == null || (task.getIsDeleted() != null && task.getIsDeleted() != 0)) {
            throw new BusinessException(ResultCode.NOT_FOUND, "任务不存在");
        }
        // 越权 agent/task 拒绝：请求声明的 agent 必须与任务归属一致
        if (request.getAgentId() != null && task.getAgentId() != null
                && !request.getAgentId().equals(task.getAgentId())) {
            throw new BusinessException(ResultCode.FORBIDDEN, "Agent 与任务归属不一致");
        }
        Long userId = task.getUserId();
        if (userId == null || userId <= 0) {
            throw new BusinessException(ResultCode.NOT_FOUND, "任务归属用户不存在");
        }
        Long agentId = request.getAgentId() != null ? request.getAgentId() : task.getAgentId();

        int applied = 0;
        List<LearningFeedbackRejectedItem> rejected = new ArrayList<>();
        for (LearningFeedbackItem item : items) {
            Outcome outcome = applyItem(userId, taskId, runId, agentId, signal, item);
            if (outcome.applied()) {
                applied++;
            } else if (outcome.reasonCode() != null) {
                rejected.add(new LearningFeedbackRejectedItem(
                        item == null ? 0L : item.getMemoryId(), outcome.reasonCode()));
            }
        }
        return new LearningFeedbackData(applied, rejected);
    }

    private Outcome applyItem(Long userId, Long taskId, String runId, Long agentId,
                              String signal, LearningFeedbackItem item) {
        if (item == null || item.getMemoryId() == null || item.getMemoryId() <= 0) {
            return Outcome.reject("INVALID_MEMORY_ID");
        }
        long memoryId = item.getMemoryId();
        String memoryType = normalize(item.getMemoryType());
        if (!MEMORY_TYPES.contains(memoryType)) {
            return Outcome.reject("INVALID_MEMORY_TYPE");
        }
        if (!"global_memory".equals(memoryType)) {
            // 私有记忆由 Python 直写；Java 回调只落地共享记忆（LA-05）
            return Outcome.reject("UNSUPPORTED_MEMORY_TYPE");
        }
        BigDecimal delta = item.getDelta();
        if (delta == null || delta.abs().compareTo(MAX_DELTA) > 0) {
            return Outcome.reject("DELTA_OUT_OF_RANGE");
        }

        // 事务内加行锁，避免读改写竞争；仅按 id 取，归属不符按 NOT_FOUND 不泄露存在性
        GlobalMemory memory = globalMemoryMapper.selectOne(Wrappers.<GlobalMemory>lambdaQuery()
                .eq(GlobalMemory::getId, memoryId)
                .last("LIMIT 1 FOR UPDATE"));
        if (memory == null || memory.getUserId() == null || !userId.equals(memory.getUserId())) {
            return Outcome.reject("NOT_FOUND");
        }
        if (Boolean.TRUE.equals(memory.getIsDeleted())) {
            return Outcome.reject("DELETED");
        }
        String reviewStatus = StringUtils.hasText(memory.getReviewStatus())
                ? memory.getReviewStatus().trim().toLowerCase(Locale.ROOT)
                : "approved";
        if (!"approved".equals(reviewStatus)) {
            return Outcome.reject("NOT_APPROVED");
        }

        AppliedUtility computed = computeApplied(memory, signal, delta);
        LocalDateTime now = LocalDateTime.now();
        MemoryFeedback ledger = new MemoryFeedback();
        ledger.setUserId(userId);
        ledger.setTaskId(taskId);
        ledger.setRunId(StringUtils.hasText(runId) ? runId : null);
        ledger.setAgentId(agentId);
        ledger.setMemoryType(memoryType);
        ledger.setMemoryId(memoryId);
        ledger.setSignal(signal);
        ledger.setDelta(delta.setScale(3, RoundingMode.HALF_UP));
        ledger.setUtilityAfter(computed.utility());
        ledger.setCreatedAt(now);
        int inserted = memoryFeedbackMapper.insertIgnore(ledger);
        if (inserted == 0) {
            // 幂等命中：已存在同任务同记忆同信号，不重复应用（也不计入 rejected）
            return Outcome.duplicate();
        }

        int currentVersion = memory.getVersion() == null ? 1 : memory.getVersion();
        int currentUseCount = memory.getUseCount() == null ? 0 : memory.getUseCount();
        int updated = globalMemoryMapper.update(null, Wrappers.<GlobalMemory>lambdaUpdate()
                .eq(GlobalMemory::getId, memoryId)
                .eq(GlobalMemory::getUserId, userId)
                .eq(GlobalMemory::getVersion, currentVersion)
                .eq(GlobalMemory::getIsDeleted, false)
                .set(GlobalMemory::getUtilityScore, computed.utility())
                .set(GlobalMemory::getUseCount, currentUseCount + 1)
                .set(GlobalMemory::getLastUsedAt, now)
                .set(GlobalMemory::getConfirmCount, computed.confirmCount())
                .set(GlobalMemory::getContradictCount, computed.contradictCount())
                .set(GlobalMemory::getVerified, computed.verified())
                .set(GlobalMemory::getConfidence, computed.confidence())
                .set(GlobalMemory::getVersion, currentVersion + 1));
        if (updated == 0) {
            // 极端并发：事务回滚（含刚插入的账本行），由调用方按幂等重试
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "共享记忆并发更新冲突");
        }
        return Outcome.appliedOutcome();
    }

    /** 应用后状态快照（与 Python learning_rules.apply_feedback 的 clamp 口径一致）。 */
    public record AppliedUtility(BigDecimal utility, int confirmCount, int contradictCount,
                                 boolean verified, String confidence) {
    }

    /**
     * 用户编辑共享记忆时本地的 {@code memory_edited} 信号应用（§5.1）。
     *
     * <p>编辑入口在 Java 侧、无 task 上下文；调用方需先受
     * {@code verbot.learning.feedback-enabled} 总开关保护（默认关闭时零行为变化）。</p>
     */
    public static AppliedUtility applyMemoryEdited(GlobalMemory memory) {
        return computeApplied(memory, "memory_edited", MEMORY_EDITED_DELTA);
    }

    static AppliedUtility computeApplied(GlobalMemory memory, String signal, BigDecimal delta) {
        BigDecimal base = memory.getUtilityScore() == null
                ? DEFAULT_UTILITY : memory.getUtilityScore();
        BigDecimal utility = clampUtility(base.add(delta == null ? BigDecimal.ZERO : delta));
        int confirm = memory.getConfirmCount() == null ? 0 : memory.getConfirmCount();
        int contradict = memory.getContradictCount() == null ? 0 : memory.getContradictCount();
        if (POSITIVE_SIGNALS.contains(signal)) {
            confirm++;
        } else if (!HARD_EXCLUDE_SIGNALS.contains(signal)) {
            contradict++;
        }
        boolean verified = confirm >= 2 && confirm > contradict;
        String confidence = confidenceAfter(memory.getConfidence(), contradict);
        return new AppliedUtility(utility, confirm, contradict, verified, confidence);
    }

    static BigDecimal clampUtility(BigDecimal value) {
        BigDecimal current = value == null ? DEFAULT_UTILITY : value;
        if (current.compareTo(MIN_UTILITY) < 0) {
            current = MIN_UTILITY;
        } else if (current.compareTo(MAX_UTILITY) > 0) {
            current = MAX_UTILITY;
        }
        return current.setScale(3, RoundingMode.HALF_UP);
    }

    static String normalizeConfidence(String value) {
        String text = normalize(value);
        if ("high".equals(text) || "medium".equals(text) || "low".equals(text)) {
            return text;
        }
        return "medium";
    }

    static String confidenceAfter(String currentConfidence, int contradictCount) {
        String base = normalizeConfidence(currentConfidence);
        if (contradictCount >= 2) {
            return "low";
        }
        if (contradictCount >= 1) {
            if ("high".equals(base)) {
                return "medium";
            }
            return "low";
        }
        return base;
    }

    private static String normalize(String value) {
        return value == null ? "" : value.trim();
    }

    private record Outcome(boolean applied, String reasonCode) {
        static Outcome appliedOutcome() {
            return new Outcome(true, null);
        }

        static Outcome reject(String reasonCode) {
            return new Outcome(false, reasonCode);
        }

        static Outcome duplicate() {
            return new Outcome(false, null);
        }
    }
}
