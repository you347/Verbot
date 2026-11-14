package com.verbot.task.service;

import com.verbot.callback.entity.Notification;
import com.verbot.callback.mapper.NotificationMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

/**
 * 执行超时看门狗：把「卡在 planning/executing/retrying 但长时间没有任何心跳」的任务标记为失败。
 *
 * <p><b>为什么需要它</b>：任务状态由 Python 回调推进。Python 进程重启、任务被强杀、
 * 或图执行到一半抛异常没人收尾时，{@code tasks.status} 会永远停在 executing ——
 * 前端状态栏就会一直显示「执行中 N」，用户既等不到结果也删不掉。这不是显示问题，
 * 是状态机缺了一个出口。</p>
 *
 * <p><b>心跳口径</b>：取 {@code tasks.updated_at} 与 {@code task_steps} 最近一条的
 * {@code updated_at} 的较大值。只看 tasks.updated_at 会误杀长任务（它只在状态变化时更新），
 * 而每一步工具调用都会写 task_steps，是真实心跳。</p>
 *
 * <p><b>阈值下限</b>：{@code task_steps} 是在<b>工具执行完成之后</b>才写入的
 * （{@code orchestrator._report_task_step} 传的是 done/error），因此长时间无心跳也可能只是
 * 「一个很慢的工具调用或一轮很慢的 LLM」。{@code stale-minutes} 必须大于单步最长耗时；
 * 若将来放开长命令类工具（如 shell_exec 跑大数据量任务），需同步上调阈值。</p>
 *
 * <p><b>为什么不巡检 created</b>：{@code created} 既可能是「已下发、Python 还没回调」，
 * 也可能是「用户建了草稿但没点执行」。后者是合法的静止状态，误杀会把用户没开始的任务变成失败。</p>
 *
 * <p><b>不做什么</b>：不尝试恢复、不重试、不删数据 —— 只把状态改成一个诚实的结论，
 * 并留一条通知说明原因。要不要重跑由用户决定。</p>
 */
@Component
public class TaskWatchdog {

    private static final Logger log = LoggerFactory.getLogger(TaskWatchdog.class);

    /** 参与巡检的"进行中"状态。 */
    private static final String ACTIVE_STATUSES = "'planning','executing','retrying'";

    /** 撤销收敛巡检的状态（P5/R2）：只处理 Mandate 已撤销的任务，正常 waiting_input 不受影响。 */
    private static final String REVOKED_STATUSES = "'created','planning','executing','waiting_input','retrying'";

    private final JdbcTemplate jdbcTemplate;

    private final NotificationMapper notificationMapper;

    private final TaskWriteTxService taskWriteTxService;

    @Value("${verbot.task.watchdog.enabled:true}")
    private boolean enabled;

    @Value("${verbot.task.watchdog.stale-minutes:15}")
    private int staleMinutes;

    /** 撤销后留给 Python 安全点收尾的宽限期（秒），超期仍未收尾由看门狗收敛。 */
    @Value("${verbot.task.watchdog.revoked-grace-seconds:90}")
    private int revokedGraceSeconds;

    public TaskWatchdog(JdbcTemplate jdbcTemplate, NotificationMapper notificationMapper,
                        TaskWriteTxService taskWriteTxService) {
        this.jdbcTemplate = jdbcTemplate;
        this.notificationMapper = notificationMapper;
        this.taskWriteTxService = taskWriteTxService;
    }

    @Scheduled(fixedDelayString = "${verbot.task.watchdog.scan-interval-ms:120000}",
            initialDelayString = "${verbot.task.watchdog.initial-delay-ms:45000}")
    public void sweep() {
        if (!enabled) {
            return;
        }
        // P5/R2：撤销兜底先跑，避免超时扫描异常时连撤销出口一起跳过
        sweepRevoked();
        int minutes = Math.max(1, staleMinutes);
        List<Map<String, Object>> stuck;
        try {
            stuck = jdbcTemplate.queryForList(
                    "SELECT t.id, t.user_id, t.agent_id, t.title, t.status,"
                            + " GREATEST(t.updated_at, COALESCE((SELECT MAX(s.updated_at)"
                            + "   FROM task_steps s WHERE s.task_id = t.id), t.updated_at)) AS last_seen"
                            + " FROM tasks t"
                            + " WHERE t.status IN (" + ACTIVE_STATUSES + ")"
                            + "   AND GREATEST(t.updated_at, COALESCE((SELECT MAX(s.updated_at)"
                            + "     FROM task_steps s WHERE s.task_id = t.id), t.updated_at))"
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
            log.warn("看门狗标记任务失败：task_id={} 原状态={} 最后心跳={}", taskId, status, row.get("last_seen"));
            notifyUser(userId, agentId, taskId, String.valueOf(row.get("title")), message);
        }
        if (!stuck.isEmpty()) {
            log.info("看门狗本轮处理 {} 个超时任务（阈值 {} 分钟）", stuck.size(), minutes);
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

    private void notifyUser(long userId, Long agentId, long taskId, String title, String message) {
        try {
            LocalDateTime now = LocalDateTime.now();
            Notification notification = new Notification();
            notification.setUserId(userId);
            notification.setAgentId(agentId);
            notification.setTaskId(taskId);
            notification.setType("agent_error");
            notification.setTitle("任务执行超时：" + truncate(title));
            notification.setContent(message);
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
