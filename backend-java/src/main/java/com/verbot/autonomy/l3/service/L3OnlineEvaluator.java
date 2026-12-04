package com.verbot.autonomy.l3.service;

import com.verbot.autonomy.goal.config.AutonomyProperties;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.util.Map;

/**
 * AA-20 第二切片：近窗口 L3 自主运行的质量/时延/成本在线评估。
 *
 * <p>数据只取结构化列：{@code task_runs}（ended_reason/started_at/ended_at）与
 * {@code llm_usage}（input/output tokens）；样本不足不动作。任一指标越界即复用
 * {@link L3RolloutGate#triggerAutoRollback(String)}，写 Redis 标记并触发告警。</p>
 */
@Component
public class L3OnlineEvaluator {

    private static final Logger log = LoggerFactory.getLogger(L3OnlineEvaluator.class);

    private static final String QUERY = """
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN r.ended_reason = 'completed' THEN 1 ELSE 0 END) AS success,
                   COALESCE(AVG(TIMESTAMPDIFF(SECOND, r.started_at, r.ended_at)), 0) AS avg_seconds,
                   COALESCE(AVG(COALESCE(u.input_tokens, 0) + COALESCE(u.output_tokens, 0)), 0)
                       AS avg_tokens
              FROM task_runs r
              JOIN tasks t ON t.id = r.task_id
              LEFT JOIN (SELECT run_id,
                                SUM(COALESCE(input_tokens, 0)) AS input_tokens,
                                SUM(COALESCE(output_tokens, 0)) AS output_tokens
                           FROM llm_usage
                          GROUP BY run_id) u ON u.run_id = r.run_id
             WHERE r.trigger_type = 'autonomy'
               AND r.autonomy_level = 'L3'
               AND r.ended_at >= DATE_SUB(NOW(), INTERVAL ? MINUTE)
            """;

    private final JdbcTemplate jdbcTemplate;

    private final AutonomyProperties properties;

    private final L3RolloutGate gate;

    public L3OnlineEvaluator(JdbcTemplate jdbcTemplate, AutonomyProperties properties,
                             L3RolloutGate gate) {
        this.jdbcTemplate = jdbcTemplate;
        this.properties = properties;
        this.gate = gate;
    }

    @Scheduled(fixedDelayString = "${verbot.autonomy.l3.online-eval.scan-interval-ms:300000}")
    public void scheduledScan() {
        try {
            runOnce();
        } catch (RuntimeException e) {
            log.warn("L3 在线评估失败（不影响调度）：{}", e.getClass().getSimpleName());
        }
    }

    /** 同步评估一次；返回是否触发自动回滚（测试/手动调用）。 */
    public boolean runOnce() {
        AutonomyProperties.L3 l3 = properties.getL3();
        AutonomyProperties.L3.OnlineEval cfg = l3 == null ? null : l3.getOnlineEval();
        if (!properties.isEnabled() || l3 == null || !l3.isEnabled()
                || cfg == null || !cfg.isEnabled() || gate.isAutoRollback()) {
            return false;
        }
        Map<String, Object> row = jdbcTemplate.queryForMap(QUERY, cfg.getWindowMinutes());
        long total = number(row.get("total"));
        if (total < Math.max(1, cfg.getMinSamples())) {
            return false;
        }
        long success = number(row.get("success"));
        double failureRate = 1.0 - ((double) success / total);
        double avgSeconds = decimal(row.get("avg_seconds"));
        double avgTokens = decimal(row.get("avg_tokens"));
        log.info("L3 在线评估：total={} failureRate={} avgSeconds={} avgTokens={}",
                total, String.format("%.3f", failureRate),
                String.format("%.1f", avgSeconds), String.format("%.0f", avgTokens));
        if (failureRate > cfg.getMaxFailureRate()) {
            gate.triggerAutoRollback("quality_failure_rate=" + String.format("%.3f", failureRate)
                    + ";samples=" + total);
            return true;
        }
        if (avgSeconds > cfg.getMaxAvgLatencySeconds()) {
            gate.triggerAutoRollback("latency_avg_seconds=" + String.format("%.1f", avgSeconds)
                    + ";samples=" + total);
            return true;
        }
        if (avgTokens > cfg.getMaxAvgTokens()) {
            gate.triggerAutoRollback("cost_avg_tokens=" + String.format("%.0f", avgTokens)
                    + ";samples=" + total);
            return true;
        }
        return false;
    }

    private static long number(Object value) {
        return value instanceof Number n ? n.longValue() : 0L;
    }

    private static double decimal(Object value) {
        return value instanceof Number n ? n.doubleValue() : 0.0;
    }
}