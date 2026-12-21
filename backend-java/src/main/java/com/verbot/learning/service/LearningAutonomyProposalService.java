package com.verbot.learning.service;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventData;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventRequest;
import com.verbot.autonomy.inbox.service.AutonomyInboxException;
import com.verbot.autonomy.inbox.service.AutonomyInboxService;
import com.verbot.autonomy.policy.dto.AutonomyPolicyView;
import com.verbot.autonomy.policy.service.AutonomyPolicyService;
import com.verbot.learning.dto.CallbackReflectProposalAction;
import com.verbot.learning.dto.CallbackReflectProposalsRequest;
import com.verbot.learning.dto.ReflectProposalsData;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

import java.time.LocalDateTime;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * LA-14：Reflect next_actions → Autonomy Inbox 待审批提案。
 *
 * <p>双重开关：{@code verbot.learning.reflect-autonomy-proposals-enabled}（默认 false）
 * 与 {@code verbot.autonomy.enabled}（默认 false）；任一关闭时零写入并返回 disabled。
 * 受用户 {@code agent_policies} 约束：策略暂停（enabled=false）或自主等级 L0 时不生成提案；
 * 提案默认 risk=high（必须用户审批），payload 带 {@code expires_at}，超时由
 * {@link AutonomyInboxService} 按拒绝处理（pending 定时清理，决策时也会二次校验）。</p>
 */
@Service
public class LearningAutonomyProposalService {

    private static final Logger log = LoggerFactory.getLogger(LearningAutonomyProposalService.class);

    public static final String SOURCE_REFLECT = "reflect";

    private static final int MAX_ACTIONS = 10;
    private static final int MAX_TITLE_CHARS = 80;
    private static final int MAX_DESCRIPTION_CHARS = 200;

    private final TaskMapper taskMapper;
    private final AutonomyPolicyService policyService;
    private final AutonomyInboxService inboxService;
    private final AutonomyProperties autonomyProperties;

    @Value("${verbot.learning.reflect-autonomy-proposals-enabled:${REFLECTION_AUTONOMY_PROPOSALS_ENABLED:false}}")
    private boolean proposalsEnabled = false;

    @Value("${verbot.learning.reflect-proposal-timeout-hours:24}")
    private int proposalTimeoutHours = 24;

    public LearningAutonomyProposalService(TaskMapper taskMapper,
                                           AutonomyPolicyService policyService,
                                           AutonomyInboxService inboxService,
                                           AutonomyProperties autonomyProperties) {
        this.taskMapper = taskMapper;
        this.policyService = policyService;
        this.inboxService = inboxService;
        this.autonomyProperties = autonomyProperties;
    }

    public ReflectProposalsData handleProposals(CallbackReflectProposalsRequest request) {
        if (request == null) {
            throw new IllegalArgumentException("请求体不能为空");
        }
        List<CallbackReflectProposalAction> actions = request.getActions();
        int total = actions == null ? 0 : actions.size();
        if (!proposalsEnabled) {
            return new ReflectProposalsData(0, total, true, "proposals_disabled");
        }
        if (!autonomyProperties.isEnabled()) {
            return new ReflectProposalsData(0, total, true, "autonomy_disabled");
        }
        if (total == 0 || total > MAX_ACTIONS) {
            return new ReflectProposalsData(0, total, false, "invalid_actions_count");
        }
        Long taskId = request.getTaskId();
        Long userId = request.getUserId();
        Long agentId = request.getAgentId();
        if (taskId == null || taskId <= 0 || userId == null || userId <= 0
                || agentId == null || agentId <= 0) {
            return new ReflectProposalsData(0, total, false, "invalid_identity");
        }
        Task task = taskMapper.selectById(taskId);
        if (task == null || (task.getIsDeleted() != null && task.getIsDeleted() != 0)
                || !userId.equals(task.getUserId())
                || (task.getAgentId() != null && !agentId.equals(task.getAgentId()))) {
            return new ReflectProposalsData(0, total, false, "task_forbidden");
        }

        // 受 agent_policies 约束：策略暂停或 L0 不开放自主提案
        AutonomyPolicyView policy = policyService.get(userId);
        if (policy == null || !policy.enabled()) {
            return new ReflectProposalsData(0, total, false, "policy_disabled");
        }
        String level = policy.autonomyLevel() == null
                ? "" : policy.autonomyLevel().trim().toUpperCase(Locale.ROOT);
        if ("L0".equals(level)) {
            return new ReflectProposalsData(0, total, false, "autonomy_level_blocked");
        }

        int timeoutHours = Math.max(1, Math.min(proposalTimeoutHours, 168));
        LocalDateTime expiresAt = LocalDateTime.now().plusHours(timeoutHours);
        String runId = request.getRunId() == null ? "" : request.getRunId().trim();
        int created = 0;
        int skipped = 0;
        for (int index = 0; index < actions.size(); index++) {
            CallbackReflectProposalAction action = actions.get(index);
            String title = limit(trimToNull(action == null ? null : action.getTitle()), MAX_TITLE_CHARS);
            if (title == null) {
                skipped++;
                continue;
            }
            String description = limit(
                    trimToNull(action == null ? null : action.getDescription()), MAX_DESCRIPTION_CHARS);
            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("task_id", taskId);
            if (!runId.isEmpty()) {
                payload.put("run_id", runId);
            }
            payload.put("risk", "high");
            payload.put("reason_code", "reflect_next_action");
            payload.put("summary", title);
            Map<String, Object> actionPayload = new LinkedHashMap<>();
            actionPayload.put("title", title);
            actionPayload.put("description", description == null ? "" : description);
            payload.put("action", actionPayload);
            payload.put("expires_at", expiresAt.toString());

            InternalAutonomyInboxEventRequest event = new InternalAutonomyInboxEventRequest();
            event.setUserId(userId);
            event.setGoalId(null);
            event.setEventType("proposal");
            event.setSource(SOURCE_REFLECT);
            event.setSourceId("reflect:" + taskId + ":" + (runId.isEmpty() ? "no-run" : runId)
                    + ":" + index);
            event.setPayloadJson(payload);
            try {
                InternalAutonomyInboxEventData result = inboxService.createEvent(event);
                if (result != null && result.deduplicated()) {
                    skipped++;
                } else {
                    created++;
                }
            } catch (AutonomyInboxException e) {
                skipped++;
                log.warn("Reflect 提案写入被跳过：task_id={} index={} reason={}",
                        taskId, index, e.getReasonCode());
            }
        }
        log.info("Reflect next_actions 提案处理完成：task_id={} created={} skipped={}",
                taskId, created, skipped);
        return new ReflectProposalsData(created, skipped, false, "ok");
    }

    /** 定时把超时 pending 提案按拒绝处理（仅提案开关与 autonomy 同时开启时运行）。 */
    @Scheduled(fixedDelayString = "${verbot.learning.proposal-expiry-scan-ms:600000}",
            initialDelayString = "${verbot.learning.proposal-expiry-initial-delay-ms:60000}")
    public void sweepExpiredProposals() {
        if (!proposalsEnabled || !autonomyProperties.isEnabled()) {
            return;
        }
        try {
            int expired = inboxService.expireTimedOutProposals(LocalDateTime.now());
            if (expired > 0) {
                log.info("超时提案已按拒绝处理：count={}", expired);
            }
        } catch (RuntimeException e) {
            log.warn("超时提案清理失败：{}", e.getClass().getSimpleName());
        }
    }

    private static String trimToNull(String value) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    private static String limit(String value, int maxChars) {
        if (value == null) {
            return null;
        }
        return value.length() > maxChars ? value.substring(0, maxChars) : value;
    }
}
