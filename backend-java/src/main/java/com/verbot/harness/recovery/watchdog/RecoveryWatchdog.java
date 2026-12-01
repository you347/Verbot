package com.verbot.harness.recovery.watchdog;

import com.verbot.harness.recovery.execution.RecoveryExecutionException;
import com.verbot.harness.recovery.execution.RecoveryExecutionService;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * 恢复自动扫描看门狗（H3-02 可选自动触发，默认关闭）。
 *
 * <p><b>候选口径</b>：{@code tasks.status=waiting_input}、未软删、{@code updated_at} 已过
 * 宽限期，且该任务最新一条 {@code task_runs} 为 {@code ended}。正常等待用户输入时最新 run
 * 不应是 ended；命中即视为疑似异常中断，交由执行层按完整资格判定复核（这里只做粗筛，
 * 不替代 {@code RecoveryEligibilityService}）。</p>
 *
 * <p><b>默认关闭</b>：{@code verbot.harness.recovery.watchdog.enabled=false} 时不注册本 Bean；
 * 打开后每轮最多 {@code max-candidates} 个，单个失败只记日志不中断本轮。</p>
 */
@Component
@ConditionalOnProperty(name = "verbot.harness.recovery.watchdog.enabled", havingValue = "true")
public class RecoveryWatchdog {

    private static final Logger log = LoggerFactory.getLogger(RecoveryWatchdog.class);

    private static final String CANDIDATE_SQL =
            "SELECT t.id AS task_id, r.run_id AS source_run_id"
                    + " FROM tasks t"
                    + " JOIN task_runs r ON r.task_id = t.id"
                    + " WHERE t.status = 'waiting_input'"
                    + " AND (t.is_deleted = 0 OR t.is_deleted IS NULL)"
                    + " AND r.state = 'ended'"
                    + " AND r.id = (SELECT MAX(r2.id) FROM task_runs r2 WHERE r2.task_id = t.id)"
                    + " AND (t.updated_at IS NULL OR t.updated_at <= ?)"
                    + " ORDER BY t.id"
                    + " LIMIT ?";

    private final JdbcTemplate jdbcTemplate;

    private final RecoveryExecutionService executionService;

    @Value("${verbot.harness.recovery.watchdog.grace-seconds:30}")
    private int graceSeconds;

    @Value("${verbot.harness.recovery.watchdog.max-candidates:20}")
    private int maxCandidates;

    public RecoveryWatchdog(JdbcTemplate jdbcTemplate,
                            RecoveryExecutionService executionService) {
        this.jdbcTemplate = jdbcTemplate;
        this.executionService = executionService;
    }

    @Scheduled(fixedDelayString = "${verbot.harness.recovery.watchdog.scan-interval-ms:60000}",
            initialDelayString = "${verbot.harness.recovery.watchdog.initial-delay-ms:60000}")
    public void sweep() {
        LocalDateTime cutoff = LocalDateTime.now().minusSeconds(Math.max(0, graceSeconds));
        List<Candidate> candidates;
        try {
            candidates = findCandidates(cutoff, Math.max(1, maxCandidates));
        } catch (RuntimeException e) {
            log.error("恢复看门狗候选查询失败", e);
            return;
        }
        int recovered = 0;
        for (Candidate candidate : candidates) {
            if (candidate == null || candidate.taskId() <= 0
                    || candidate.sourceRunId() == null || candidate.sourceRunId().isBlank()) {
                continue;
            }
            try {
                executionService.execute(candidate.taskId(), candidate.sourceRunId());
                recovered++;
                log.info("恢复看门狗触发成功：task_id={} source_run_id={}",
                        candidate.taskId(), candidate.sourceRunId());
            } catch (RecoveryExecutionException e) {
                // 资格拒绝是常态（例如用户正在正常等待）：只记 debug，避免刷屏。
                log.debug("恢复看门狗跳过：task_id={} source_run_id={} reason={}",
                        candidate.taskId(), candidate.sourceRunId(), e.getReasonCode());
            } catch (RuntimeException e) {
                log.warn("恢复看门狗执行失败：task_id={} source_run_id={} error={}",
                        candidate.taskId(), candidate.sourceRunId(),
                        e.getClass().getSimpleName());
            }
        }
        if (recovered > 0) {
            log.info("恢复看门狗本轮触发恢复 {} 个（候选 {} 个）", recovered, candidates.size());
        }
    }

    /** 候选查询（独立方法便于单测替换，不替代完整资格判定）。 */
    protected List<Candidate> findCandidates(LocalDateTime cutoff, int limit) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                CANDIDATE_SQL, Timestamp.valueOf(cutoff), limit);
        List<Candidate> candidates = new ArrayList<>(rows.size());
        for (Map<String, Object> row : rows) {
            long id = asLong(first(row, "task_id"));
            Object runId = first(row, "source_run_id");
            String run = runId == null ? null : runId.toString().trim();
            candidates.add(new Candidate(id, run));
        }
        return candidates;
    }

    private static long asLong(Object value) {
        if (value instanceof Number number) {
            return number.longValue();
        }
        if (value instanceof String text && !text.isBlank()) {
            try {
                return Long.parseLong(text.trim());
            } catch (NumberFormatException ignored) {
                return -1L;
            }
        }
        return -1L;
    }

    private static Object first(Map<String, Object> row, String column) {
        if (row.containsKey(column)) {
            return row.get(column);
        }
        for (Map.Entry<String, Object> entry : row.entrySet()) {
            if (entry.getKey() != null && entry.getKey().equalsIgnoreCase(column)) {
                return entry.getValue();
            }
        }
        return null;
    }

    /** 候选（task + 最新 ended run）。 */
    protected record Candidate(long taskId, String sourceRunId) {
    }
}