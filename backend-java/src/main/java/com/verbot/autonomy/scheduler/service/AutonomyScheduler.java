package com.verbot.autonomy.scheduler.service;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.goal.entity.AgentGoal;
import com.verbot.autonomy.goal.mapper.AgentGoalMapper;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxAckRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxClaimRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxItem;
import com.verbot.autonomy.inbox.service.AutonomyInboxException;
import com.verbot.autonomy.inbox.service.AutonomyInboxService;
import com.verbot.autonomy.loop.GoalLoopCoordinator;
import com.verbot.autonomy.l3.service.L3RolloutGate;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMessageRequest;
import com.verbot.autonomy.outbox.service.AutonomyOutboxService;
import com.verbot.autonomy.policy.dto.AutonomyPolicyView;
import com.verbot.autonomy.policy.eval.AutonomyPolicyAction;
import com.verbot.autonomy.policy.eval.AutonomyPolicyDecision;
import com.verbot.autonomy.policy.eval.AutonomyPolicyEvaluator;
import com.verbot.autonomy.policy.eval.AutonomyPolicyInput;
import com.verbot.autonomy.policy.service.AutonomyPolicyService;
import com.verbot.autonomy.scheduler.mapper.AutonomySchedulerMapper;
import com.verbot.autonomy.trigger.service.AutonomyTaskLauncher;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import tools.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.LocalDateTime;
import java.util.HashMap;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/**
 * Autonomy Kernel 调度器（K-S · AA-09，第一切片）。
 *
 * <p><b>开关</b>：只有 {@code verbot.autonomy.enabled=true} 且
 * {@code verbot.autonomy.scheduler.enabled=true} 才产生副作用；关闭时 {@code poll()} 直接返回，
 * {@link #runOnce()} 返回 {@link AutonomySchedulerSummary#disabled()}，不访问数据库。</p>
 *
 * <p><b>单轮流程</b>：复用 {@link AutonomyInboxService#listInternal} 取到期 pending →
 * 跳过 {@code event_type=proposal}（留给用户决策）→ {@link AutonomyInboxService#claim}
 * 单赢家租约 → 读目标/策略/用量 → {@link AutonomyPolicyEvaluator} 纯判定 → 落动作 →
 * ack/退回 pending。每条事件独立 try/catch，单条异常不会拖垮整轮。</p>
 *
 * <p><b>动作落地</b>：</p>
 * <ul>
 *   <li>{@code EXECUTE}：{@code verbot.autonomy.execution.enabled=false}（默认）时保持
 *       首切片语义：只入队 {@code agent_outbox}（channel=inbox）通知并 ack done；
 *       开启时经 {@link AutonomyTaskLauncher#launch(AgentGoal)} 创建/复用自主任务，
 *       成功 → ack done + outbox 通知；不可执行/失败 → 降级
 *       同目标唯一的 {@code proposal}（payload 记录 {@code launch_reason}/<code>launch_error</code>）。</li>
 *   <li>{@code PROPOSE}：复用 {@link AutonomyInboxService#createEvent} 生成
 *       {@code event_type=proposal}（同 goal pending 最多 1；已存在则视为幂等成功），ack done。</li>
 *   <li>{@code DROP}：ack dropped（同事务发射 canonical {@code inbox_dropped}）。</li>
 *   <li>{@code DEFER}：条件 UPDATE 清租约、保留 pending 并把 available_at 推到 DND 结束/
 *       频率窗口之后（比 ack failed 更安全：事件不会丢，且重试幂等）。</li>
 * </ul>
 *
 * <p><b>幂等</b>：proposal 去重键由 inbox service 计算（source=scheduler,
 * source_id=inbox:{id}）；EXECUTE 通知直接复用 inbox 行的 {@code dedupe_key} 作为 outbox
 * 去重键；DEFER 只在租约仍有效时生效。重跑/ack 失败后重新领取不会产生重复行。</p>
 *
 * <p><b>边界</b>：预算只强制“并发/零预算”；token/费用/时长/工具次数的正数消耗没有
 * usage ledger 可对账，首切片不计算消耗（见 K-S 报告「真实/模拟边界」）。</p>
 */
@Component
public class AutonomyScheduler {

    private static final Logger log = LoggerFactory.getLogger(AutonomyScheduler.class);

    private static final String PROPOSAL_EVENT_TYPE = "proposal";

    private static final String SOURCE_SCHEDULER = "scheduler";

    private static final String OUTBOX_CHANNEL = "inbox";

    private static final String OUTBOX_PRIORITY = "normal";

    private static final int MAX_LIST_LIMIT = 100;

    private static final int MAX_ERROR_CHARS = 512;

    private static final int MAX_TITLE_CHARS = 255;

    private static final int MAX_SUMMARY_CHARS = 200;

    private static final int MAX_PLAN_HASH_CHARS = 128;

    private final AutonomyProperties properties;

    private final AutonomyInboxService inboxService;

    private final AutonomyOutboxService outboxService;

    private final AutonomyPolicyService policyService;

    private final AgentGoalMapper goalMapper;

    private final AutonomySchedulerMapper schedulerMapper;

    private final AutonomyPolicyEvaluator evaluator;

    private final ObjectMapper objectMapper;

    private final AutonomyTaskLauncher taskLauncher;

    @Autowired(required = false)
    private L3RolloutGate l3RolloutGate;

    @Autowired
    private GoalLoopCoordinator goalLoopCoordinator;

    /** 进程内唯一租约持有者标识（多实例时避免冒领同 outcome 的 ack）。 */
    private final String claimedBy = "autonomy-scheduler-" + UUID.randomUUID();

    @Autowired
    public AutonomyScheduler(AutonomyProperties properties,
                             AutonomyInboxService inboxService,
                             AutonomyOutboxService outboxService,
                             AutonomyPolicyService policyService,
                             AgentGoalMapper goalMapper,
                             AutonomySchedulerMapper schedulerMapper,
                             AutonomyPolicyEvaluator evaluator,
                             ObjectMapper objectMapper,
                             AutonomyTaskLauncher taskLauncher) {
        this.properties = properties;
        this.inboxService = inboxService;
        this.outboxService = outboxService;
        this.policyService = policyService;
        this.goalMapper = goalMapper;
        this.schedulerMapper = schedulerMapper;
        this.evaluator = evaluator;
        this.objectMapper = objectMapper;
        this.taskLauncher = taskLauncher;
    }

    /** Spring 定时入口：开关关闭时立即返回（零副作用、零 DB 调用）。 */
    @Scheduled(fixedDelayString = "${verbot.autonomy.scheduler.poll-interval-ms:30000}",
            initialDelayString = "${verbot.autonomy.scheduler.initial-delay-ms:15000}")
    public void poll() {
        if (!isEnabled()) {
            return;
        }
        try {
            AutonomySchedulerSummary summary = runOnce();
            if (summary.scanned() > 0) {
                log.info("autonomy 调度：scanned={} executed={} proposed={} dropped={}"
                                + " deferred={} skipped={} failed={}",
                        summary.scanned(), summary.executed(), summary.proposed(),
                        summary.dropped(), summary.deferred(), summary.skipped(),
                        summary.failed());
            }
        } catch (RuntimeException e) {
            // 轮询异常不能让调度线程死掉
            log.error("autonomy 调度轮询失败", e);
        }
    }

    /** 双开关（enabled && scheduler.enabled）。 */
    public boolean isEnabled() {
        return properties.isEnabled() && properties.getScheduler().isEnabled();
    }

    /**
     * 到期事件 listing（生产：全用户按 available_at 先到先领；测试可覆写为按 user 过滤，
     * 避免共享 verbot_test 的并发用例串扰）。默认 limit 受 claim-limit 配置钳制。
     */
    protected List<InternalAutonomyInboxItem> dueEvents(LocalDateTime now, int limit) {
        return inboxService.listInternal(null, now.toString(), String.valueOf(limit)).events();
    }

    /**
     * 执行一轮调度（同步、可测试）。关闭时返回 disabled 摘要且不访问任何依赖。
     */
    public AutonomySchedulerSummary runOnce() {
        if (!isEnabled()) {
            return AutonomySchedulerSummary.disabledSummary();
        }
        LocalDateTime now = LocalDateTime.now();
        int limit = Math.min(MAX_LIST_LIMIT, Math.max(1, properties.getInbox().getClaimLimit()));
        List<InternalAutonomyInboxItem> due = dueEvents(now, limit);

        int scanned = due.size();
        int skipped = 0;
        int executed = 0;
        int proposed = 0;
        int dropped = 0;
        int deferred = 0;
        int failed = 0;
        Map<Long, AutonomyPolicyView> policyCache = new HashMap<>();

        for (InternalAutonomyInboxItem event : due) {
            if (PROPOSAL_EVENT_TYPE.equalsIgnoreCase(event.eventType())) {
                // 提案由用户决策；调度器绝不重复处理/生成
                skipped++;
                continue;
            }
            InternalAutonomyInboxItem claimed;
            try {
                claimed = claim(event.id());
            } catch (AutonomyInboxException e) {
                log.info("autonomy claim 跳过：inbox_id={} reason={}",
                        event.id(), e.getReasonCode());
                skipped++;
                continue;
            } catch (RuntimeException e) {
                log.error("autonomy claim 异常：inbox_id={}", event.id(), e);
                skipped++;
                continue;
            }
            try {
                ProcessedAction action = process(claimed, now, policyCache);
                switch (action) {
                    case EXECUTED -> executed++;
                    case PROPOSED -> proposed++;
                    case DROPPED -> dropped++;
                    case DEFERRED -> deferred++;
                    case SKIPPED -> skipped++;
                }
            } catch (RuntimeException e) {
                failed++;
                log.error("autonomy 事件处理失败：inbox_id={} event_type={} user_id={}",
                        claimed.id(), claimed.eventType(), claimed.userId(), e);
                ackQuietly(claimed, "failed", errorSummary(e));
            }
        }

        return new AutonomySchedulerSummary(false, scanned, skipped, executed, proposed,
                dropped, deferred, failed);
    }

    // ==================================================================
    // 单事件处理
    // ==================================================================

    private ProcessedAction process(InternalAutonomyInboxItem event, LocalDateTime now,
                                    Map<Long, AutonomyPolicyView> policyCache) {
        AgentGoal goal = event.goalId() == null
                ? null : goalMapper.selectOwned(event.goalId(), event.userId());
        if (properties.getLoop().isEnabled() && "task_done".equals(event.eventType())
                && goalLoopCoordinator != null) {
            GoalLoopCoordinator.Decision loop = goalLoopCoordinator.reflect(event, goal, now);
            if (loop.action() == GoalLoopCoordinator.Action.CONTINUE) {
                ack(event, "done", null);
                return ProcessedAction.EXECUTED;
            }
            if (loop.action() == GoalLoopCoordinator.Action.DROP) {
                ack(event, "dropped", null);
                return ProcessedAction.DROPPED;
            }
            AutonomyPolicyDecision downgrade = AutonomyPolicyDecision.propose(
                    "loop_" + loop.reason(),
                    "目标循环未自动推进（" + loop.reason() + "），转人工提案",
                    "medium");
            createProposal(event, goal, downgrade);
            ack(event, "done", null);
            return ProcessedAction.PROPOSED;
        }
        AutonomyPolicyView policy = policyCache.computeIfAbsent(event.userId(),
                policyService::get);
        long processedLastHour = schedulerMapper.countDoneSince(event.userId(),
                now.minusHours(1));
        long processedLastDay = schedulerMapper.countDoneSince(event.userId(),
                now.toLocalDate().atStartOfDay());
        long inFlight = schedulerMapper.countInFlight(event.userId(), event.id());

        AutonomyPolicyInput input = new AutonomyPolicyInput(
                now,
                new AutonomyPolicyInput.EventSnapshot(event.goalId(), event.eventType(),
                        event.payloadJson()),
                goal == null ? null : new AutonomyPolicyInput.GoalSnapshot(
                        goal.getId(), goal.getStatus(), goal.getAutonomyLevel(),
                        parseJson(goal.getBudgetJson()), goal.getExpiresAt()),
                new AutonomyPolicyInput.PolicySnapshot(policy.enabled(),
                        policy.autonomyLevel(), policy.budgetJson(), policy.dndJson()),
                new AutonomyPolicyInput.UsageSnapshot(processedLastHour, processedLastDay,
                        inFlight));
        AutonomyPolicyDecision decision = evaluator.evaluate(input);

        if (decision.action() == AutonomyPolicyAction.EXECUTE) {
            return execute(event, goal, decision);
        }
        if (decision.action() == AutonomyPolicyAction.PROPOSE) {
            createProposal(event, goal, decision);
            ack(event, "done", null);
            log.info("autonomy PROPOSE：inbox_id={} user_id={} goal_id={} risk={} reason={}",
                    event.id(), event.userId(), event.goalId(), decision.risk(),
                    decision.reasonCode());
            return ProcessedAction.PROPOSED;
        }
        if (decision.action() == AutonomyPolicyAction.DROP) {
            ack(event, "dropped", null);
            log.info("autonomy DROP：inbox_id={} user_id={} goal_id={} event_type={}"
                            + " reason={}",
                    event.id(), event.userId(), event.goalId(), event.eventType(),
                    decision.reasonCode());
            return ProcessedAction.DROPPED;
        }
        return defer(event, decision, now);
    }

    /**
     * EXECUTE 落地（K2-TRIGGER）：
     * <ul>
     *   <li>{@code execution.enabled=false}（默认）：保持首切片语义，只入队通知并 ack done；</li>
     *   <li>{@code execution.enabled=true}：调用 {@link AutonomyTaskLauncher}。成功（新建或复用
     *       进行中任务）→ ack done + outbox 通知；不可执行/失败 → 降级为同 goal 唯一的
     *       proposal（payload 记录 {@code launch_reason}/<code>launch_error</code>），ack done。</li>
     * </ul>
     * 降级不会把原事件 ack failed：事件已被消费，重试由 proposal 决策驱动，避免重复提案。
     */
    private ProcessedAction execute(InternalAutonomyInboxItem event, AgentGoal goal,
                                    AutonomyPolicyDecision decision) {
        if (!properties.getExecution().isEnabled()) {
            enqueueExecuteNotice(event, goal, decision);
            ack(event, "done", null);
            log.info("autonomy EXECUTE（execution 关闭，仅通知）：inbox_id={} user_id={}"
                            + " goal_id={} risk={} reason={}",
                    event.id(), event.userId(), event.goalId(), decision.risk(),
                    decision.reasonCode());
            return ProcessedAction.EXECUTED;
        }

        AutonomyTaskLauncher.LaunchResult launch;
        boolean l3Medium = "l3_medium_risk_auto".equals(decision.reasonCode());
        if (properties.getExecution().isShadow()) {
            // 零 token 影子：只评估/记录，不调用 launcher，绝不创建任务。
            if (l3Medium && l3RolloutGate != null) {
                l3RolloutGate.evaluate(event.userId(), event.goalId(), decision, event.payloadJson());
            }
            AutonomyPolicyDecision shadow = AutonomyPolicyDecision.propose(
                    "execution_shadow",
                    "全局影子模式：只记录本可执行，不创建自主任务",
                    decision.risk());
            createProposal(event, goal, shadow);
            ack(event, "done", null);
            log.info("autonomy 全局影子：inbox_id={} user_id={} goal_id={} risk={} reason={}",
                    event.id(), event.userId(), event.goalId(), decision.risk(),
                    decision.reasonCode());
            return ProcessedAction.PROPOSED;
        }
        if (l3RolloutGate != null) {
            L3RolloutGate.Decision rollout = l3RolloutGate.evaluate(
                    event.userId(), event.goalId(), decision, event.payloadJson());
            if (!rollout.allowed()) {
                AutonomyPolicyDecision downgrade = AutonomyPolicyDecision.propose(
                        rollout.reasonCode(),
                        "L3 灰度未放行（" + rollout.reasonCode() + "），降级为提案",
                        decision.risk());
                createProposal(event, goal, downgrade);
                ack(event, "done", null);
                log.info("autonomy L3 灰度拦截：inbox_id={} user_id={} goal_id={} reason={}",
                        event.id(), event.userId(), event.goalId(), rollout.reasonCode());
                return ProcessedAction.PROPOSED;
            }
        }
        try {
            launch = taskLauncher.launch(goal);
        } catch (RuntimeException e) {
            // 启动器只收敛 TaskService 异常；这里兜底 mapper 等意外，仍走 PROPOSE 降级
            launch = AutonomyTaskLauncher.LaunchResult.failed(
                    AutonomyTaskLauncher.REASON_LAUNCH_FAILED, errorSummary(e));
        }
        if (launch.launched()) {
            if (l3Medium && l3RolloutGate != null) {
                l3RolloutGate.recordLaunchSuccess();
            }
            enqueueTaskExecutedNotice(event, goal, launch);
            ack(event, "done", null);
            log.info("autonomy EXECUTE（自主任务）：inbox_id={} user_id={} goal_id={}"
                            + " task_id={} launch_reason={}",
                    event.id(), event.userId(), event.goalId(), launch.taskId(),
                    launch.reasonCode());
            return ProcessedAction.EXECUTED;
        }

        AutonomyPolicyDecision downgrade = AutonomyPolicyDecision.propose(
                "execution_" + launch.reasonCode(),
                "自主任务未执行（" + launch.reasonCode() + "），降级为提案",
                decision.risk());
        if (l3Medium && l3RolloutGate != null
                && AutonomyTaskLauncher.REASON_LAUNCH_FAILED.equals(launch.reasonCode())) {
            l3RolloutGate.recordLaunchFailure();
        }
        Map<String, Object> extra = new LinkedHashMap<>();
        extra.put("launch_reason", launch.reasonCode());
        if (launch.taskId() != null) {
            extra.put("task_id", launch.taskId());
        }
        if (launch.error() != null) {
            extra.put("launch_error", truncate(launch.error(), MAX_ERROR_CHARS));
        }
        createProposal(event, goal, downgrade, extra);
        ack(event, "done", null);
        log.info("autonomy EXECUTE 降级 PROPOSE：inbox_id={} user_id={} goal_id={}"
                        + " launch_reason={} launch_error={}",
                event.id(), event.userId(), event.goalId(), launch.reasonCode(),
                launch.error());
        return ProcessedAction.PROPOSED;
    }

    private ProcessedAction defer(InternalAutonomyInboxItem event,
                                  AutonomyPolicyDecision decision, LocalDateTime now) {
        LocalDateTime availableAt = decision.deferUntil() != null
                ? decision.deferUntil() : now.plusHours(1);
        String note = truncate("deferred:" + decision.reasonCode(), MAX_ERROR_CHARS);
        int rows = schedulerMapper.releaseForDefer(event.id(), claimedBy, availableAt,
                note, now);
        if (rows == 0) {
            log.warn("autonomy DEFER 释放租约失败（租约已丢失）：inbox_id={} reason={}",
                    event.id(), decision.reasonCode());
            return ProcessedAction.SKIPPED;
        }
        log.info("autonomy DEFER：inbox_id={} user_id={} reason={} until={}",
                event.id(), event.userId(), decision.reasonCode(), availableAt);
        return ProcessedAction.DEFERRED;
    }

    // ==================================================================
    // claim / ack / 提案 / 通知
    // ==================================================================

    private InternalAutonomyInboxItem claim(long id) {
        InternalAutonomyInboxClaimRequest request = new InternalAutonomyInboxClaimRequest();
        request.setClaimedBy(claimedBy);
        request.setLeaseSeconds(Math.min(600,
                Math.max(1, properties.getInbox().getLeaseSeconds())));
        return inboxService.claim(String.valueOf(id), request);
    }

    private void ack(InternalAutonomyInboxItem event, String outcome, String lastError) {
        InternalAutonomyInboxAckRequest request = new InternalAutonomyInboxAckRequest();
        request.setClaimedBy(claimedBy);
        request.setOutcome(outcome);
        request.setLastError(lastError);
        inboxService.ack(String.valueOf(event.id()), request);
    }

    private void ackQuietly(InternalAutonomyInboxItem event, String outcome, String lastError) {
        try {
            ack(event, outcome, lastError);
        } catch (RuntimeException e) {
            // ack 失败不抛出：租约过期后事件会被重新领取，下一轮幂等重试
            log.warn("autonomy ack 失败（等待租约重领）：inbox_id={} outcome={} reason={}",
                    event.id(), outcome, e.getMessage());
        }
    }

    /**
     * 生成提案：复用 inbox service 的去重与“同 goal pending 最多 1”事务保护；
     * 已存在 pending 提案时按幂等成功处理（该事件 ack done，不重复提案）。
     */
    private void createProposal(InternalAutonomyInboxItem event, AgentGoal goal,
                                AutonomyPolicyDecision decision) {
        createProposal(event, goal, decision, null);
    }

    /**
     * 生成提案（可附加执行降级原因）。复用 inbox service 的去重与“同 goal pending 最多 1”
     * 事务保护；已存在 pending 提案时按幂等成功处理（该事件 ack done，不重复提案）。
     */
    private void createProposal(InternalAutonomyInboxItem event, AgentGoal goal,
                                AutonomyPolicyDecision decision,
                                Map<String, Object> extraPayload) {
        InternalAutonomyInboxEventRequest request = new InternalAutonomyInboxEventRequest();
        request.setUserId(event.userId());
        request.setGoalId(event.goalId());
        request.setEventType(PROPOSAL_EVENT_TYPE);
        request.setSource(SOURCE_SCHEDULER);
        request.setSourceId("inbox:" + event.id());

        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("goal_id", event.goalId());
        payload.put("inbox_id", event.id());
        payload.put("event_type", event.eventType());
        payload.put("risk", decision.risk());
        payload.put("reason_code", decision.reasonCode());
        payload.put("summary", proposalSummary(event, goal));
        Object planHash = event.payloadJson() == null
                ? null : event.payloadJson().get("plan_hash");
        if (planHash instanceof String text && !text.isBlank()) {
            payload.put("plan_hash", truncate(text.trim(), MAX_PLAN_HASH_CHARS));
        }
        Object taskId = event.payloadJson() == null
                ? null : event.payloadJson().get("task_id");
        if (taskId instanceof Number number && number.longValue() > 0) {
            payload.put("task_id", number.longValue());
        }
        if (extraPayload != null) {
            payload.putAll(extraPayload);
        }
        request.setPayloadJson(payload);

        try {
            inboxService.createEvent(request);
        } catch (AutonomyInboxException e) {
            if ("AUTONOMY_INBOX_PROPOSAL_PENDING".equals(e.getReasonCode())) {
                log.info("同目标已有 pending 提案，按幂等处理：inbox_id={} goal_id={}",
                        event.id(), event.goalId());
                return;
            }
            throw e;
        }
    }

    /**
     * EXECUTE 的第一切片落地：只投递 outbox 通知（channel=inbox），不创建任务/外部写。
     * 去重键直接复用 inbox 行的 dedupe_key，重复处理不会产生第二条通知。
     */
    private void enqueueExecuteNotice(InternalAutonomyInboxItem event, AgentGoal goal,
                                      AutonomyPolicyDecision decision) {
        InternalAutonomyOutboxMessageRequest request = new InternalAutonomyOutboxMessageRequest();
        request.setUserId(event.userId());
        request.setChannel(OUTBOX_CHANNEL);
        request.setPriority(OUTBOX_PRIORITY);
        request.setTitle(executeNoticeTitle(event, goal));
        request.setBody("事件 #" + event.id() + "（" + event.eventType()
                + "）已通过策略评估（" + decision.reasonCode()
                + "）。首切片不直接创建任务或执行外部写入，仅生成通知；"
                + "请在 Autonomy Center 查看。");
        request.setDedupeKey(event.dedupeKey() != null
                ? event.dedupeKey()
                : sha256Hex("scheduler|execute|" + event.id() + "|" + event.userId()));
        request.setExpiresAt(goal == null ? null : goal.getExpiresAt());
        Object taskId = event.payloadJson() == null
                ? null : event.payloadJson().get("task_id");
        if (taskId instanceof Number number && number.longValue() > 0) {
            request.setRelatedTaskId(number.longValue());
        }
        outboxService.createMessage(request);
    }

    /**
     * EXECUTE（execution 开启且任务已创建/复用）：投递 outbox 通知并关联任务。
     * 去重键直接复用 inbox 行的 dedupe_key，重复处理不会产生第二条通知。
     */
    private void enqueueTaskExecutedNotice(InternalAutonomyInboxItem event, AgentGoal goal,
                                           AutonomyTaskLauncher.LaunchResult launch) {
        InternalAutonomyOutboxMessageRequest request = new InternalAutonomyOutboxMessageRequest();
        request.setUserId(event.userId());
        request.setChannel(OUTBOX_CHANNEL);
        request.setPriority(OUTBOX_PRIORITY);
        String goalTitle = goal == null ? null : trimToNull(goal.getTitle());
        String title = goalTitle != null
                ? "目标「" + goalTitle + "」已自动创建任务"
                : "自主事件已自动创建任务";
        request.setTitle(truncate(title, MAX_TITLE_CHARS));
        request.setBody("事件 #" + event.id() + "（" + event.eventType()
                + "）已通过策略评估，自主任务 #" + launch.taskId()
                + " 已创建（" + launch.reasonCode() + "）；请在任务列表查看进度。");
        request.setDedupeKey(event.dedupeKey() != null
                ? event.dedupeKey()
                : sha256Hex("scheduler|execute|" + event.id() + "|" + event.userId()));
        request.setExpiresAt(goal == null ? null : goal.getExpiresAt());
        request.setRelatedTaskId(launch.taskId());
        outboxService.createMessage(request);
    }

    private String executeNoticeTitle(InternalAutonomyInboxItem event, AgentGoal goal) {
        String goalTitle = goal == null ? null : trimToNull(goal.getTitle());
        String title = goalTitle != null
                ? "目标「" + goalTitle + "」有可自动执行事件"
                : "自主事件可自动执行：" + event.eventType();
        return truncate(title, MAX_TITLE_CHARS);
    }

    private String proposalSummary(InternalAutonomyInboxItem event, AgentGoal goal) {
        Object raw = event.payloadJson() == null ? null : event.payloadJson().get("summary");
        if (raw instanceof String text && !text.isBlank()) {
            return truncate(text.trim(), MAX_SUMMARY_CHARS);
        }
        String goalTitle = goal == null ? null : trimToNull(goal.getTitle());
        if (goalTitle != null) {
            return truncate("目标「" + goalTitle + "」事件 " + event.eventType(),
                    MAX_SUMMARY_CHARS);
        }
        return truncate("事件 " + event.eventType(), MAX_SUMMARY_CHARS);
    }

    // ==================================================================
    // 工具
    // ==================================================================

    private Map<String, Object> parseJson(String json) {
        if (json == null || json.isBlank()) {
            return null;
        }
        try {
            Object value = objectMapper.readValue(json, Map.class);
            return value instanceof Map<?, ?> map ? castMap(map) : null;
        } catch (RuntimeException e) {
            return null;
        }
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> castMap(Map<?, ?> map) {
        return (Map<String, Object>) map;
    }

    private static String errorSummary(Throwable error) {
        String message = error.getClass().getSimpleName();
        if (error.getMessage() != null && !error.getMessage().isBlank()) {
            message = message + ": " + error.getMessage().replaceAll("\\s+", " ").trim();
        }
        return truncate(message, MAX_ERROR_CHARS);
    }

    private static String trimToNull(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        return value.trim();
    }

    private static String truncate(String value, int maxChars) {
        if (value == null) {
            return null;
        }
        return value.length() <= maxChars ? value : value.substring(0, maxChars);
    }

    private static String sha256Hex(String input) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(
                    digest.digest(input.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 摘要不可用", e);
        }
    }

    private enum ProcessedAction {
        EXECUTED,
        PROPOSED,
        DROPPED,
        DEFERRED,
        SKIPPED
    }
}