package com.verbot.task.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.util.List;

/**
 * 排队任务补位扫描器（P5/V5）。
 *
 * <p>每 5 秒扫一次「有 {@code task_events(queued)} 且其后没有更新的
 * {@code task_events(dispatched)}」的 {@code created}（新任务）与 {@code error}（重试）
 * 任务，调用 {@link TaskServiceImpl#dispatchQueuedTask(long)} 补位。</p>
 *
 * <p>不重复派发：{@code dispatchQueuedTask} 会检查 active run / 会话占用，最终由
 * {@code startRun} 的「同一任务只能有一个 active run」兜底；无槽时任务保留 queued，
 * 下一轮再试。单条异常只 WARN，不阻断整轮。</p>
 */
@Component
public class TaskDispatchQueueScanner {

    private static final Logger log = LoggerFactory.getLogger(TaskDispatchQueueScanner.class);

    /**
     * 取每个任务最新一条 queued 事件，并排除其后已有 dispatched 的任务。
     *
     * <p>「其后」按自增主键 id 比较，避免同一秒内 created_at 相同时序不明。</p>
     *
     * <p>包内可见：V5 测试用真实库断言「排队重试（status=error + queued）仍会被选中」。</p>
     */
    static final String SCAN_SQL =
            "SELECT t.id FROM tasks t"
                    + " JOIN task_events q ON q.task_id = t.id AND q.event_type = 'queued'"
                    + " WHERE t.is_deleted = 0"
                    + "   AND t.status IN ('created','error')"
                    + "   AND q.id = (SELECT MAX(q2.id) FROM task_events q2"
                    + "               WHERE q2.task_id = t.id AND q2.event_type = 'queued')"
                    + "   AND NOT EXISTS (SELECT 1 FROM task_events d"
                    + "                   WHERE d.task_id = t.id"
                    + "                     AND d.event_type = 'dispatched'"
                    + "                     AND d.id > q.id)"
                    + " ORDER BY q.id ASC LIMIT 20";

    private final JdbcTemplate jdbcTemplate;

    private final TaskServiceImpl taskService;

    @Value("${verbot.task.dispatch-scanner-enabled:true}")
    private boolean enabled;

    public TaskDispatchQueueScanner(JdbcTemplate jdbcTemplate, TaskServiceImpl taskService) {
        this.jdbcTemplate = jdbcTemplate;
        this.taskService = taskService;
    }

    @Scheduled(fixedDelayString = "${verbot.task.dispatch-scan-interval-ms:5000}")
    public void scan() {
        if (!enabled) {
            return;
        }
        List<Long> taskIds;
        try {
            taskIds = jdbcTemplate.queryForList(SCAN_SQL, Long.class);
        } catch (RuntimeException ex) {
            log.warn("排队任务扫描失败", ex);
            return;
        }
        for (Long taskId : taskIds) {
            try {
                if (taskService.dispatchQueuedTask(taskId)) {
                    log.info("排队任务已补位：task_id={}", taskId);
                }
            } catch (RuntimeException ex) {
                // 单条失败只告警：任务保留 queued，下一轮重试；不阻断本轮其它任务
                log.warn("排队任务补位失败（保持排队）：task_id={}", taskId, ex);
            }
        }
    }
}
