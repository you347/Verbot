package com.verbot.task.service;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.TaskStopPayload;
import com.verbot.callback.entity.Notification;
import com.verbot.callback.mapper.NotificationMapper;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/**
 * 执行超时看门狗：把「卡在 planning/executing/retrying 但长时间没有任何心跳」的任务标记为失败。
 *
 * <p><b>为什么需要它</b>：任务状态由 Python 回调推进。Python 进程重启、任务被强杀、
 * 或图执行到一半抛异常没人收尾时，{@code tasks.status} 会永远停在 executing ——
 * 前端状态栏就会一直显示「执行中 N」，用户既等不到结果也删不掉。这不是显示问题，
 * 是状态机缺了一个出口。</p>
 *
 * <p><b>心跳口径</b>：取 {@code tasks.updated_at}、{@code task_steps} 最近一条的
 * {@code updated_at}、以及「有子任务的父任务」其 active run（{@code pending/running}）
 * 的最近 {@code task_runs.heartbeat_at} 三者的最大值。只看 tasks.updated_at 会误杀长任务
 * （它只在状态变化时更新），而每一步工具调用都会写 task_steps，是真实心跳；
 * 团队父任务没有 task_steps，靠 Python 每 30s 的父 run 心跳续命（R-10J）。
 * 普通单 Agent 任务不含 run 心跳项，口径与改前一致。</p>
 *
 * <p><b>阈值下限</b>：{@code task_steps} 是在<b>工具执行完成之后</b>才写入的
 * （{@code orchestrator._report_task_step} 传的是 done/error），因此长时间无心跳也可能只是
 * 「一个很慢的工具调用或一轮很慢的 LLM」。{@code stale-minutes} 必须大于单步最长耗时；
 * 若将来放开长命令类工具（如 shell_exec 跑大数据量任务），需同步上调阈值。</p>
 *
 * <p><b>为什么不巡检 created</b>：{@code created} 既可能是「已下发、Python 还没回调」，
 * 也可能是「用户建了草稿但没点执行」。后者是合法的静止状态，误杀会把用户没开始的任务变成失败。</p>
 *
 * <p><b>团队父任务（R-10）</b>：父任务存在 {@code parent_task_id} 指向它、且状态未终态
 * （{@code done/error/cancelled} 之外，含排队中的 {@code created}、等待用户的
 * {@code waiting_input}）的子任务时，不参与 15min stale 收口。团队/多 Agent 编排期间
 * 父任务的 {@code tasks.status} 长期停在 executing 且可能没有 task_steps 心跳，
 * 但成员仍在跑。成员<b>全部终态后</b>父任务仍要做汇总，此时不再有非终态子任务，
 * 由父任务自己的 run 心跳（{@code task_runs.heartbeat_at}，R-10J/P）继续兜底；
 * 心跳停止（Python 进程挂掉）后才会按常规阈值收口，不会永不超时。</p>
 *
 * <p><b>waiting_input TTL（R-10）</b>：{@code waiting_input} 是任务状态机里唯一「等人」的挂起态，
 * 用户不回复时图（含 plan 确认与 clarify 追问）会一直挂着，占住 app 内并发资源。超过
 * {@code verbot.task.watchdog.waiting-input-ttl-hours}（默认 24h，避免误杀正常思考）后，
 * 先 best-effort 通知 Python 停止（清理挂起上下文/checkpoint），再把任务条件更新为
 * {@code cancelled} 并写 {@code error_message=waiting_input_ttl_expired} + 一条通知。
 * Python 404/不可用按「已无运行上下文」处理，不阻塞本地收口。</p>
 *
 * <p><b>不做什么</b>：不尝试恢复、不重试、不删数据 —— 只把状态改成一个诚实的结论，
 * 并留一条通知说明原因。要不要重跑由用户决定。</p>
 */
@Component
public class TaskWatchdog {

    private static final Logger log = LoggerFactory.getLogger(TaskWatchdog.class);

    /** waiting_input TTL 超时的固定 error_message（便于审计与去重核对）。 */
    static final String WAITING_INPUT_TTL_EXPIRED = "waiting_input_ttl_expired";

    /** 参与巡检的"进行中"状态。 */
    private static final String ACTIVE_STATUSES = "'planning','executing','retrying'";

    /** 撤销收敛巡检的状态（P5/R2）：只处理 Mandate 已撤销的任务，正常 waiting_input 不受影响。 */
    private static final String REVOKED_STATUSES = "'created','planning','executing','waiting_input','retrying','paused'";

    /**
     * 团队父任务豁免（R-10）：存在未终态子任务时，父任务不参与 15min stale 收口。
     *
     * <p>「active」以非终态定义：除 {@code done/error/cancelled} 外的子任务状态都算团队仍在
     * 调度/执行（含预建但尚未触发的 {@code created} 与等待用户的 {@code waiting_input}）。
     * 子任务全部终态后本豁免失效，父任务改由自己的 run 心跳（{@link #LAST_SEEN_SQL}）兜底，
     * 汇总期间不会因 {@code tasks.updated_at} 陈旧被误杀。</p>
     */
    private static final String ACTIVE_CHILD_FILTER = "NOT EXISTS (SELECT 1 FROM tasks c"
            + " WHERE c.parent_task_id = t.id AND c.is_deleted = 0"
            + "   AND c.status NOT IN ('done','error','cancelled'))";

    /**
     * 「最后心跳」口径（R-10J）：{@code tasks.updated_at}、{@code task_steps} 最新一条、
     * active run（{@code pending/running}）的最新 {@code task_runs.heartbeat_at} 三者取最大。
     * {@code GREATEST} 遇 {@code NULL} 返回 {@code NULL}，故每项 COALESCE 回 {@code t.updated_at}。
     *
     * <p><b>run 心跳只对「有子任务的父任务」生效</b>：团队/编排父任务没有 task_steps，
     * 只能靠 Python 每 30s 的父 run 心跳续命（成员全部终态后的汇总期尤其如此）。
     * 普通单 Agent 任务仍走 {@code tasks.updated_at + task_steps} 原口径，
     * 不因本卡改变既有 stale 语义（硬约束：非团队行为不变）。</p>
     *
     * <p>只算 active run：已收口 run 的迟到心跳不代表任务仍在推进；若 run 已 ended 而任务
     * 仍是 executing，说明回调缺失，应继续按 {@code tasks.updated_at} 收口。</p>
     */
    private static final String LAST_SEEN_SQL =
            "GREATEST(t.updated_at,"
                    + " COALESCE((SELECT MAX(s.updated_at) FROM task_steps s"
                    + "   WHERE s.task_id = t.id), t.updated_at),"
                    + " COALESCE((SELECT MAX(r.heartbeat_at) FROM task_runs r"
                    + "   WHERE r.task_id = t.id AND r.state IN ('pending','running')"
                    + "     AND EXISTS (SELECT 1 FROM tasks c"
                    + "                 WHERE c.parent_task_id = t.id AND c.is_deleted = 0)),"
                    + "   t.updated_at))";

    private final JdbcTemplate jdbcTemplate;

    private final NotificationMapper notificationMapper;

    private final TaskWriteTxService taskWriteTxService;

    /** Python 内部接口：waiting_input TTL 收口前清理挂起上下文/checkpoint（best-effort）。 */
    private final PythonInternalClient pythonInternalClient;

    @Value("${verbot.task.watchdog.enabled:true}")
    private boolean enabled;

    @Value("${verbot.task.watchdog.stale-minutes:15}")
    private int staleMinutes;

    /** 撤销后留给 Python 安全点收尾的宽限期（秒），超期仍未收尾由看门狗收敛。 */
    @Value("${verbot.task.watchdog.revoked-grace-seconds:90}")
    private int revokedGraceSeconds;

    /** waiting_input 等待用户输入的 TTL（小时），超时由看门狗取消；默认 24h 不误杀正常思考。 */
    @Value("${verbot.task.watchdog.waiting-input-ttl-hours:24}")
    private int waitingInputTtlHours;

    /** 可观测指标（可选注入：单测直接 new 时不依赖 Spring 容器）。 */
    @Autowired(required = false)
    private MeterRegistry meterRegistry;

    private final Map<String, Counter> compensationCounters = new ConcurrentHashMap<>();

    public TaskWatchdog(JdbcTemplate jdbcTemplate, NotificationMapper notificationMapper,
                        TaskWriteTxService taskWriteTxService,
                        PythonInternalClient pythonInternalClient) {
        this.jdbcTemplate = jdbcTemplate;
        this.notificationMapper = notificationMapper;
        this.taskWriteTxService = taskWriteTxService;
        this.pythonInternalClient = pythonInternalClient;
    }

    @Scheduled(fixedDelayString = "${verbot.task.watchdog.scan-interval-ms:120000}",
            initialDelayString = "${verbot.task.watchdog.initial-delay-ms:45000}")
    public void sweep() {
        if (!enabled) {
            return;
        }
        // P5/R2：撤销兜底先跑，避免超时扫描异常时连撤销出口一起跳过
        sweepRevoked();
        sweepStaleTasks();
        // R-10：waiting_input TTL 主判定（撤销优先，已撤销任务不会走到这里）
        sweepExpiredWaitingInput();
    }

    private void sweepStaleTasks() {
        int minutes = Math.max(1, staleMinutes);
        List<Map<String, Object>> stuck;
        try {
            stuck = jdbcTemplate.queryForList(
                    "SELECT t.id, t.user_id, t.agent_id, t.title, t.status,"
                            + LAST_SEEN_SQL + " AS last_seen"
                            + " FROM tasks t"
                            + " WHERE t.status IN (" + ACTIVE_STATUSES + ")"
                            // R-10：团队父任务有未终态子任务 → 豁免（由父 run 心跳收口）
                            + "   AND " + ACTIVE_CHILD_FILTER
                            + "   AND " + LAST_SEEN_SQL
                            + "       < DATE_SUB(NOW(), INTERVAL ? MINUTE)"
                            + " LIMIT 50",
                    minutes);
        } catch (RuntimeException e) {
            log.error("看门狗扫描失败", e);
            return;
        }

        for (Map<String, Object> row : stuck) {
            long taskId = ((Number) row.get("id")).longValue();
            long userId = ((Number) row.get("user_id")).longValue();
            Long agentId = row.get("agent_id") == null ? null : ((Number) row.get("agent_id")).longValue();
            String status = String.valueOf(row.get("status"));
            String message = "执行超时：" + minutes + " 分钟没有任何进度更新（运行时可能已重启或进程中断）。"
                    + "已标记为失败，可重试或重新发起。";

            int updated = jdbcTemplate.update(
                    "UPDATE tasks SET status = 'error', error_message = ?, completed_at = NOW(), updated_at = NOW()"
                            + " WHERE id = ? AND status IN (" + ACTIVE_STATUSES + ")",
                    message, taskId);
            if (updated == 0) {
                // 扫描到更新之间任务自己结束了，跳过
                continue;
            }
            // 超时补偿：任务 CAS 置 error 后同步收口 active run（归还并发槽，避免僵尸 run 占槽）
            taskWriteTxService.closeActiveRunsForTask(taskId, "error", "error",
                    "watchdog: stale timeout");
            recordCompensation("stale_timeout", status, "error", taskId);
            log.warn("看门狗标记任务失败：task_id={} 原状态={} 最后心跳={}", taskId, status, row.get("last_seen"));
            notifyUser(userId, agentId, taskId, String.valueOf(row.get("title")), message);
        }
        if (!stuck.isEmpty()) {
            log.info("看门狗本轮处理 {} 个超时任务（阈值 {} 分钟）", stuck.size(), minutes);
        }
    }

    /**
     * waiting_input TTL 主判定（R-10）：等待用户输入超过阈值（默认 24h）→ cancelled + 通知。
     *
     * <p>plan 确认与 clarify 追问都落在 {@code waiting_input}，不单独识别（卡面要求同一口径）。
     * 收口顺序：</p>
     * <ol>
     *   <li>先 best-effort 调 Python internal stop，清理挂起上下文/checkpoint；
     *       Python 404 或不可用按「已无上下文」处理，不阻塞本地收口；</li>
     *   <li>再条件更新 {@code waiting_input → cancelled}（状态 + 超时双重 CAS），
     *       写固定 {@code error_message=waiting_input_ttl_expired}；</li>
     *   <li>仅当影响行数为 1 时写一条通知 —— 扫描与更新之间用户已回复时不会重复通知。</li>
     * </ol>
     */
    private void sweepExpiredWaitingInput() {
        int hours = Math.max(1, waitingInputTtlHours);
        List<Map<String, Object>> expired;
        try {
            expired = jdbcTemplate.queryForList(
                    "SELECT t.id, t.user_id, t.agent_id, t.title FROM tasks t"
                            + " WHERE t.status = 'waiting_input'"
                            + "   AND t.is_deleted = 0"
                            + "   AND t.updated_at < DATE_SUB(NOW(), INTERVAL ? HOUR)"
                            + " LIMIT 50",
                    hours);
        } catch (RuntimeException e) {
            log.error("看门狗 waiting_input TTL 扫描失败", e);
            return;
        }
        for (Map<String, Object> row : expired) {
            long taskId = ((Number) row.get("id")).longValue();
            long userId = ((Number) row.get("user_id")).longValue();
            Long agentId = row.get("agent_id") == null ? null : ((Number) row.get("agent_id")).longValue();
            Object title = row.get("title");

            // 1) best-effort：Python 可能已无该任务的挂起上下文（重启/404），按已清理处理
            try {
                pythonInternalClient.stopTask(taskId, new TaskStopPayload(userId));
            } catch (RuntimeException e) {
                log.warn("waiting_input 超时停止 Python 上下文失败（按已无上下文处理）：task_id={}", taskId, e);
            }

            // 2) CAS：扫描后用户刚好回复（updated_at 刷新）时影响行数为 0，不误取消
            String message = "等待用户输入超过 " + hours + " 小时未响应，已自动取消。";
            int updated;
            try {
                updated = jdbcTemplate.update(
                        "UPDATE tasks SET status = 'cancelled', error_message = ?,"
                                + " completed_at = NOW(), updated_at = NOW()"
                                + " WHERE id = ? AND status = 'waiting_input'"
                                + "   AND updated_at < DATE_SUB(NOW(), INTERVAL ? HOUR)",
                        WAITING_INPUT_TTL_EXPIRED, taskId, hours);
            } catch (RuntimeException e) {
                log.warn("waiting_input 超时取消失败：task_id={}", taskId, e);
                continue;
            }
            if (updated == 0) {
                // 并发竞争失败：任务已被推进/已收口，不写通知
                continue;
            }
            // 超时补偿：任务 CAS 置 cancelled 后同步收口 active run（归还并发槽）
            taskWriteTxService.closeActiveRunsForTask(taskId, "cancelled", null,
                    "watchdog: waiting_input_ttl_expired");
            recordCompensation("waiting_input_ttl", "waiting_input", "cancelled", taskId);
            log.warn("看门狗取消 waiting_input 超时任务：task_id={} 阈值={}h", taskId, hours);
            notifyWaitingInputExpired(userId, agentId, taskId,
                    title == null ? null : String.valueOf(title), message);
        }
    }

    /**
     * 撤销兜底扫描（P5/R2）：授权已撤销、超过宽限期仍未收尾的任务收敛为 error。
     *
     * <p>只认 {@code task_mandates.revoked_at}：正常（未撤销）的 waiting_input 不会被误收。
     * 收敛含「收口 active run + 置 error + 写事件」，复用 {@link TaskWriteTxService#convergeRevokedTask}；
     * 授权若已被 retry 重新签发（{@code revoked_at} 复位）则不会命中。</p>
     */
    private void sweepRevoked() {
        int grace = Math.max(1, revokedGraceSeconds);
        List<Map<String, Object>> revoked;
        try {
            revoked = jdbcTemplate.queryForList(
                    "SELECT t.id, t.user_id, t.status FROM tasks t"
                            + " JOIN task_mandates m ON m.task_id = t.id"
                            + " WHERE t.status IN (" + REVOKED_STATUSES + ")"
                            + "   AND m.revoked_at IS NOT NULL"
                            + "   AND m.revoked_at < DATE_SUB(NOW(), INTERVAL ? SECOND)"
                            + " LIMIT 50",
                    grace);
        } catch (RuntimeException e) {
            log.error("看门狗撤销收敛扫描失败", e);
            return;
        }
        for (Map<String, Object> row : revoked) {
            long taskId = ((Number) row.get("id")).longValue();
            long userId = ((Number) row.get("user_id")).longValue();
            try {
                boolean converged = taskWriteTxService.convergeRevokedTask(
                        taskId, userId, TaskMandateService.REVOKED_MESSAGE);
                if (converged) {
                    log.warn("看门狗收敛已撤销任务：task_id={} 原状态={} 宽限={}s",
                            taskId, row.get("status"), grace);
                }
            } catch (RuntimeException e) {
                // 单条失败不影响其它任务
                log.warn("看门狗收敛已撤销任务失败：task_id={}", taskId, e);
            }
        }
    }

    /** 记录一次看门狗超时补偿（结构化日志 + 指标）。 */
    private void recordCompensation(String reason, String fromStatus, String toStatus, long taskId) {
        log.info("task_watchdog_compensation task_id={} reason={} from={} to={}",
                taskId, reason, fromStatus, toStatus);
        if (meterRegistry != null) {
            String key = reason + ":" + fromStatus + "->" + toStatus;
            compensationCounters.computeIfAbsent(key, ignored -> Counter
                    .builder("verbot_task_watchdog_compensations_total")
                    .description("看门狗超时补偿次数")
                    .tags("reason", reason, "from", fromStatus, "to", toStatus)
                    .register(meterRegistry)).increment();
        }
    }

    private void notifyUser(long userId, Long agentId, long taskId, String title, String message) {
        insertNotification(userId, agentId, taskId, "agent_error",
                "任务执行超时：" + truncate(title), message);
    }

    private void notifyWaitingInputExpired(long userId, Long agentId, long taskId, String title,
                                           String message) {
        insertNotification(userId, agentId, taskId, "agent_error",
                "任务等待输入超时已取消：" + truncate(title), message);
    }

    private void insertNotification(long userId, Long agentId, long taskId, String type,
                                    String title, String content) {
        try {
            LocalDateTime now = LocalDateTime.now();
            Notification notification = new Notification();
            notification.setUserId(userId);
            notification.setAgentId(agentId);
            notification.setTaskId(taskId);
            notification.setType(type);
            notification.setTitle(title);
            notification.setContent(content);
            notification.setIsRead(false);
            notification.setCreatedAt(now);
            notification.setUpdatedAt(now);
            notificationMapper.insert(notification);
        } catch (RuntimeException e) {
            // 通知失败不影响状态修正
            log.warn("看门狗通知写入失败：task_id={}", taskId, e);
        }
    }

    private String truncate(String title) {
        if (title == null || title.isBlank()) {
            return "未命名任务";
        }
        return title.length() <= 40 ? title : title.substring(0, 40) + "…";
    }
}
