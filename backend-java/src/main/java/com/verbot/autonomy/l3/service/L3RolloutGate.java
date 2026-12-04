package com.verbot.autonomy.l3.service;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.policy.eval.AutonomyPolicyDecision;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * AA-19：L3 中风险自主执行的灰度闸门（默认关闭）。
 *
 * <p>只拦 evaluator 已判定为 {@code l3_medium_risk_auto} 的 EXECUTE；L2 低风险与
 * 高风险审批路径不变。用户/目标白名单非空时必须命中；工具白名单非空时 payload
 * 携带的工具必须全部命中。任一不满足则调用方降级 PROPOSE，不执行。</p>
 */
@Component
public class L3RolloutGate {

    private static final Logger log = LoggerFactory.getLogger(L3RolloutGate.class);

    public static final String REASON_NOT_L3 = "not_l3_medium";
    public static final String REASON_DISABLED = "l3_rollout_disabled";
    public static final String REASON_USER = "l3_user_not_allowed";
    public static final String REASON_GOAL = "l3_goal_not_allowed";
    public static final String REASON_TOOL = "l3_tool_not_allowed";
    public static final String REASON_AUTO_ROLLBACK = "l3_auto_rollback";
    public static final String REASON_SHADOW = "l3_shadow";

    /** 跨重启的自动回滚标记；删除该键才允许重新评估 L3。 */
    public static final String ROLLBACK_KEY = "verbot:autonomy:l3:rollback";

    private static final long REDIS_CHECK_INTERVAL_MS = 5_000L;

    private final AutonomyProperties properties;

    private final AtomicInteger consecutiveLaunchFailures = new AtomicInteger();

    private volatile boolean autoRollback = false;

    @Autowired(required = false)
    private MeterRegistry meterRegistry;

    @Autowired(required = false)
    private StringRedisTemplate redisTemplate;

    private volatile long lastRedisCheckMs = 0L;

    private volatile Counter allowedCounter;

    private volatile Counter blockedCounter;

    private volatile Counter launchFailedCounter;

    private volatile Counter launchSucceededCounter;

    private volatile Counter autoRollbackCounter;

    public L3RolloutGate(AutonomyProperties properties) {
        this.properties = properties;
    }

    public record Decision(boolean allowed, String reasonCode) {
        static Decision allow(String reason) {
            return new Decision(true, reason);
        }

        static Decision deny(String reason) {
            return new Decision(false, reason);
        }
    }

    public Decision evaluate(long userId, Long goalId, AutonomyPolicyDecision decision,
                             Map<String, Object> payload) {
        if (decision == null || !"l3_medium_risk_auto".equals(decision.reasonCode())) {
            return Decision.allow(REASON_NOT_L3);
        }
        AutonomyProperties.L3 l3 = properties.getL3();
        if (l3 == null || !l3.isEnabled()) {
            return blocked(REASON_DISABLED);
        }
        refreshAutoRollback();
        if (autoRollback) {
            return blocked(REASON_AUTO_ROLLBACK);
        }
        if (!l3.getAllowedUsers().isEmpty() && !l3.getAllowedUsers().contains(userId)) {
            return blocked(REASON_USER);
        }
        if (goalId != null && !l3.getAllowedGoals().isEmpty()
                && !l3.getAllowedGoals().contains(goalId)) {
            return blocked(REASON_GOAL);
        }
        List<String> allowedTools = l3.getAllowedTools();
        if (!allowedTools.isEmpty()) {
            List<String> eventTools = extractTools(payload);
            if (eventTools.stream().anyMatch(tool -> !allowedTools.contains(tool))) {
                return blocked(REASON_TOOL);
            }
        }
        if (l3.isShadow()) {
            shadowAllowed();
            return Decision.deny(REASON_SHADOW);
        }
        return allowed();
    }

    /** 一次 L3 自主任务启动成功：清零连续失败计数。 */
    public void recordLaunchSuccess() {
        consecutiveLaunchFailures.set(0);
        Counter counter = launchSucceededCounter();
        if (counter != null) {
            counter.increment();
        }
    }

    /** 一次 L3 自主任务启动失败：达到阈值即自动回滚（本进程内关闭 L3）。 */
    public void recordLaunchFailure() {
        int failures = consecutiveLaunchFailures.incrementAndGet();
        Counter counter = launchFailedCounter();
        if (counter != null) {
            counter.increment();
        }
        int threshold = properties.getL3() == null
                ? 0 : properties.getL3().getMaxConsecutiveLaunchFailures();
        if (threshold > 0 && failures >= threshold) {
            triggerAutoRollback("launch_failures=" + failures + ";threshold=" + threshold);
        }
    }

    /** 在线评估/人工急停复用：触发自动回滚并持久化（幂等）。 */
    public void triggerAutoRollback(String detail) {
        if (autoRollback) {
            return;
        }
        autoRollback = true;
        Counter rollback = autoRollbackCounter();
        if (rollback != null) {
            rollback.increment();
        }
        persistRollback(detail);
        log.error("L3 自动回滚：{}，关闭 L3 自主执行", detail);
    }

    public boolean isAutoRollback() {
        refreshAutoRollback();
        return autoRollback;
    }

    /** 读取持久化回滚标记（每 5s 最多查一次 Redis；不可用时不阻断进程内判断）。 */
    private void refreshAutoRollback() {
        if (autoRollback || redisTemplate == null) {
            return;
        }
        long now = System.currentTimeMillis();
        if (now - lastRedisCheckMs < REDIS_CHECK_INTERVAL_MS) {
            return;
        }
        lastRedisCheckMs = now;
        try {
            if (Boolean.TRUE.equals(redisTemplate.hasKey(ROLLBACK_KEY))) {
                autoRollback = true;
                log.warn("检测到持久化 L3 自动回滚标记，保持 L3 关闭：key={}", ROLLBACK_KEY);
            }
        } catch (RuntimeException e) {
            log.warn("读取 L3 回滚标记失败（按进程内状态继续）：{}", e.getClass().getSimpleName());
        }
    }

    private void persistRollback(String detail) {
        if (redisTemplate == null) {
            return;
        }
        try {
            redisTemplate.opsForValue().set(ROLLBACK_KEY, detail);
        } catch (RuntimeException e) {
            log.warn("写入 L3 回滚标记失败（进程内仍已回滚）：{}", e.getClass().getSimpleName());
        }
    }

    private Decision allowed() {
        Counter counter = allowedCounter();
        if (counter != null) {
            counter.increment();
        }
        return Decision.allow("l3_rollout_allowed");
    }

    private void shadowAllowed() {
        MeterRegistry registry = meterRegistry;
        if (registry == null) {
            return;
        }
        Counter.builder("verbot_autonomy.l3.decisions")
                .tag("outcome", "shadow_allowed").register(registry).increment();
    }

    private Decision blocked(String reason) {
        Counter counter = blockedCounter();
        if (counter != null) {
            counter.increment();
        }
        return Decision.deny(reason);
    }

    private void ensureMetrics() {
        MeterRegistry registry = meterRegistry;
        if (registry == null || allowedCounter != null) {
            return;
        }
        allowedCounter = Counter.builder("verbot_autonomy.l3.decisions")
                .tag("outcome", "allowed").register(registry);
        blockedCounter = Counter.builder("verbot_autonomy.l3.decisions")
                .tag("outcome", "blocked").register(registry);
        launchFailedCounter = Counter.builder("verbot_autonomy.l3.launches")
                .tag("outcome", "failed").register(registry);
        launchSucceededCounter = Counter.builder("verbot_autonomy.l3.launches")
                .tag("outcome", "succeeded").register(registry);
        autoRollbackCounter = Counter.builder("verbot_autonomy.l3.auto_rollback").register(registry);
        Gauge.builder("verbot_autonomy.l3.auto_rollback.active",
                        this, gate -> gate.isAutoRollback() ? 1 : 0)
                .register(registry);
    }

    private Counter allowedCounter() {
        ensureMetrics();
        return allowedCounter;
    }

    private Counter blockedCounter() {
        ensureMetrics();
        return blockedCounter;
    }

    private Counter launchFailedCounter() {
        ensureMetrics();
        return launchFailedCounter;
    }

    private Counter launchSucceededCounter() {
        ensureMetrics();
        return launchSucceededCounter;
    }

    private Counter autoRollbackCounter() {
        ensureMetrics();
        return autoRollbackCounter;
    }

    /** payload 里的工具名（支持 tool/tool_name/tools/tool_names；无工具时返回空）。 */
    static List<String> extractTools(Map<String, Object> payload) {
        List<String> tools = new ArrayList<>();
        if (payload == null) {
            return tools;
        }
        for (String key : List.of("tool", "tool_name")) {
            Object value = payload.get(key);
            if (value instanceof String text && StringUtils.hasText(text)) {
                tools.add(text.trim());
            }
        }
        for (String key : List.of("tools", "tool_names")) {
            Object value = payload.get(key);
            if (value instanceof Collection<?> items) {
                for (Object item : items) {
                    if (item instanceof String text && StringUtils.hasText(text)) {
                        tools.add(text.trim());
                    }
                }
            } else if (value instanceof String text && StringUtils.hasText(text)) {
                for (String part : text.split(",")) {
                    if (StringUtils.hasText(part)) {
                        tools.add(part.trim());
                    }
                }
            }
        }
        return tools;
    }
}