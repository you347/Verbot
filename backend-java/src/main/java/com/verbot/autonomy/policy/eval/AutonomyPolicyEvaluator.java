package com.verbot.autonomy.policy.eval;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.goal.service.AutonomyGoalStatus;

import org.springframework.stereotype.Component;

import java.time.Instant;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.time.OffsetDateTime;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.Map;
import java.util.Objects;
import java.util.Set;

/**
 * 纯策略评估器（K-S · AA-09）。
 *
 * <p><b>判定顺序</b>：提案事件防御性丢弃 → 事件过期 → 目标归属/状态/过期 → 策略开关 →
 * 自主等级（目标与策略取更严格者）→ 频率（dnd_json.max_per_hour/max_per_day）→
 * 预算/并发（目标预算优先，其次策略预算）→ DND（默认 22:00–08:00，支持跨午夜；
 * payload {@code urgent=true} 可绕过）→ 风险分级（显式 {@code payload.risk}，
 * 缺省按 high 处理）。</p>
 *
 * <p><b>等级语义</b>：L0 不开放（DROP）；L1 一律 PROPOSE；L2 低风险 EXECUTE、其余
 * PROPOSE；L3 低/中风险 EXECUTE、高风险仍 PROPOSE（外部写必须审批）。</p>
 *
 * <p><b>纯函数</b>：不访问数据库、不读系统时钟；DND 默认值只来自
 * {@link AutonomyProperties#getDnd()}。</p>
 */
@Component
public class AutonomyPolicyEvaluator {

    public static final String EVENT_TYPE_PROPOSAL = "proposal";

    public static final String RISK_LOW = "low";

    public static final String RISK_MEDIUM = "medium";

    public static final String RISK_HIGH = "high";

    private static final Set<String> RISK_LEVELS = Set.of(RISK_LOW, RISK_MEDIUM, RISK_HIGH);

    private static final Set<String> ZERO_BUDGET_KEYS = Set.of(
            "tokens", "cost", "minutes", "tool_calls");

    private static final DateTimeFormatter HH_MM = DateTimeFormatter.ofPattern("HH:mm");

    private static final int DEFAULT_LEVEL = 2;

    private static final int LEVEL_BLOCKED = 0;

    private final AutonomyProperties properties;

    public AutonomyPolicyEvaluator(AutonomyProperties properties) {
        this.properties = Objects.requireNonNull(properties, "properties");
    }

    /** 纯函数评估；输入快照完整时不产生任何副作用。 */
    public AutonomyPolicyDecision evaluate(AutonomyPolicyInput input) {
        Objects.requireNonNull(input, "input");
        LocalDateTime now = input.now();
        AutonomyPolicyInput.EventSnapshot event = input.event();

        if (EVENT_TYPE_PROPOSAL.equalsIgnoreCase(event.eventType())) {
            // 防御：调度器在 claim 前已跳过 proposal；如被误传入也绝不重复生成提案
            return AutonomyPolicyDecision.drop("proposal_event",
                    "提案事件等待用户决策，调度器不重复处理");
        }
        if (eventExpired(event.payload(), now)) {
            return AutonomyPolicyDecision.drop("event_expired", "事件已超过有效期");
        }
        if (event.goalId() == null) {
            return AutonomyPolicyDecision.drop("no_goal", "事件未关联目标，不进入自主执行");
        }
        AutonomyPolicyInput.GoalSnapshot goal = input.goal();
        if (goal == null) {
            return AutonomyPolicyDecision.drop("goal_not_found", "目标不存在或不属于该用户");
        }
        AutonomyGoalStatus goalStatus = AutonomyGoalStatus.parse(goal.status());
        if (goalStatus != AutonomyGoalStatus.ACTIVE) {
            return AutonomyPolicyDecision.drop("goal_not_active",
                    "目标状态不是 active（" + goal.status() + "）");
        }
        if (goal.expiresAt() != null && !goal.expiresAt().isAfter(now)) {
            return AutonomyPolicyDecision.drop("goal_expired", "目标已过期");
        }

        AutonomyPolicyInput.PolicySnapshot policy = input.policy();
        if (!policy.enabled()) {
            return AutonomyPolicyDecision.drop("policy_disabled",
                    "自主策略已暂停（pause-all），不执行也不生成提案");
        }
        int goalLevel = parseLevel(goal.autonomyLevel());
        int policyLevel = parseLevel(policy.autonomyLevel());
        if (goalLevel < 0 || policyLevel < 0) {
            return AutonomyPolicyDecision.drop("autonomy_level_invalid",
                    "自主等级非法（仅支持 L0/L1/L2/L3）");
        }
        int level = Math.min(goalLevel, policyLevel);
        if (level == LEVEL_BLOCKED) {
            return AutonomyPolicyDecision.drop("autonomy_level_blocked",
                    "L0 不开放自主执行");
        }

        Map<String, Object> dnd = policy.dnd();
        Map<String, Object> budget = goal.budget() != null ? goal.budget() : policy.budget();
        AutonomyPolicyInput.UsageSnapshot usage = input.usage();

        Integer maxPerHour = positiveInt(dnd == null ? null : dnd.get("max_per_hour"));
        if (maxPerHour != null && usage.processedLastHour() >= maxPerHour) {
            return AutonomyPolicyDecision.defer("frequency_hourly",
                    "近 1 小时自主处理已达上限（" + maxPerHour + "）", now.plusHours(1));
        }
        Integer maxPerDay = positiveInt(dnd == null ? null : dnd.get("max_per_day"));
        if (maxPerDay != null && usage.processedLastDay() >= maxPerDay) {
            return AutonomyPolicyDecision.defer("frequency_daily",
                    "当日自主处理已达上限（" + maxPerDay + "）",
                    now.toLocalDate().plusDays(1).atStartOfDay());
        }
        if (budget != null) {
            Long concurrency = nonNegativeIntegral(budget.get("concurrency"));
            if (concurrency != null && usage.inFlight() >= concurrency) {
                return AutonomyPolicyDecision.defer("budget_concurrency",
                        "并发预算不足（" + concurrency + "）", now.plusMinutes(5));
            }
            for (String key : ZERO_BUDGET_KEYS) {
                if (budget.containsKey(key) && isExhausted(budget.get(key))) {
                    return AutonomyPolicyDecision.defer("budget_exhausted",
                            "预算 " + key + " 已耗尽", now.plusHours(1));
                }
            }
        }

        Map<String, Object> payload = event.payload();
        if (!isUrgent(payload) && inDnd(now, dnd)) {
            return AutonomyPolicyDecision.defer("dnd", "处于免打扰时段", nextDndEnd(now, dnd));
        }

        String risk = riskOf(payload);
        if (level == 1) {
            return AutonomyPolicyDecision.propose("level_l1_requires_approval",
                    "L1 仅允许生成提案，需用户审批", risk);
        }
        if (RISK_LOW.equals(risk)) {
            return AutonomyPolicyDecision.execute("low_risk_auto",
                    "低风险事件，允许自动推进（首切片仅生成通知）", risk);
        }
        if (level >= 3 && RISK_MEDIUM.equals(risk)) {
            return AutonomyPolicyDecision.execute("l3_medium_risk_auto",
                    "L3 中风险事件，允许在预算内自动推进（首切片仅生成通知）", risk);
        }
        return AutonomyPolicyDecision.propose("risk_requires_approval",
                "风险等级需审批（" + risk + "）", risk);
    }

    // ==================================================================
    // 事件过期 / 紧急 / 风险
    // ==================================================================

    /** payload 支持 {@code expires_at}（ISO local/offset/instant 或 epoch millis）。 */
    static boolean eventExpired(Map<String, Object> payload, LocalDateTime now) {
        if (payload == null || !payload.containsKey("expires_at")) {
            return false;
        }
        Object raw = payload.get("expires_at");
        LocalDateTime expiresAt = parseDateTime(raw);
        return expiresAt != null && !expiresAt.isAfter(now);
    }

    static LocalDateTime parseDateTime(Object raw) {
        if (raw instanceof LocalDateTime value) {
            return value;
        }
        if (raw instanceof Number number) {
            return LocalDateTime.ofInstant(Instant.ofEpochMilli(number.longValue()),
                    java.time.ZoneId.systemDefault());
        }
        if (!(raw instanceof String text) || text.isBlank()) {
            return null;
        }
        String value = text.trim();
        try {
            return LocalDateTime.parse(value);
        } catch (DateTimeParseException ignored) {
            // 继续尝试带时区格式
        }
        try {
            return OffsetDateTime.parse(value)
                    .atZoneSameInstant(java.time.ZoneId.systemDefault())
                    .toLocalDateTime();
        } catch (DateTimeParseException ignored) {
            // 继续尝试 instant
        }
        try {
            return LocalDateTime.ofInstant(Instant.parse(value),
                    java.time.ZoneId.systemDefault());
        } catch (DateTimeParseException e) {
            return null;
        }
    }

    static boolean isUrgent(Map<String, Object> payload) {
        if (payload == null) {
            return false;
        }
        Object raw = payload.get("urgent");
        if (Boolean.TRUE.equals(raw)) {
            return true;
        }
        return raw instanceof String text && "true".equalsIgnoreCase(text.trim());
    }

    /** 显式 {@code payload.risk}（low/medium/high）；缺省/非法按 high 处理（fail-closed）。 */
    static String riskOf(Map<String, Object> payload) {
        if (payload == null) {
            return RISK_HIGH;
        }
        Object raw = payload.get("risk");
        if (raw instanceof String text) {
            String normalized = text.trim().toLowerCase(java.util.Locale.ROOT);
            if (RISK_LEVELS.contains(normalized)) {
                return normalized;
            }
        }
        return RISK_HIGH;
    }

    // ==================================================================
    // DND（支持跨午夜）
    // ==================================================================

    /** 是否处于 DND；start==end 视为不启用；非法配置回退到 {@code verbot.autonomy.dnd.*}。 */
    boolean inDnd(LocalDateTime now, Map<String, Object> dnd) {
        DndWindow window = DndWindow.parse(dnd, defaultStart(), defaultEnd());
        if (window == null) {
            return false;
        }
        LocalTime time = now.toLocalTime();
        if (window.start().isBefore(window.end())) {
            return !time.isBefore(window.start()) && time.isBefore(window.end());
        }
        return !time.isBefore(window.start()) || time.isBefore(window.end());
    }

    /** DND 的下一个结束时间（此时已确认 now 在窗口内）。 */
    LocalDateTime nextDndEnd(LocalDateTime now, Map<String, Object> dnd) {
        DndWindow window = DndWindow.parse(dnd, defaultStart(), defaultEnd());
        if (window == null) {
            return now.plusHours(1);
        }
        LocalTime time = now.toLocalTime();
        if (window.start().isBefore(window.end())) {
            return now.toLocalDate().atTime(window.end());
        }
        if (!time.isBefore(window.start())) {
            return now.toLocalDate().plusDays(1).atTime(window.end());
        }
        return now.toLocalDate().atTime(window.end());
    }

    private String defaultStart() {
        return properties.getDnd().getStart();
    }

    private String defaultEnd() {
        return properties.getDnd().getEnd();
    }

    /** DND 窗口值对象（HH:mm）；start==end 返回 null 表示不启用。 */
    record DndWindow(LocalTime start, LocalTime end) {

        static DndWindow parse(Map<String, Object> dnd, String defaultStart,
                               String defaultEnd) {
            String startRaw = stringValue(dnd == null ? null : dnd.get("start"));
            String endRaw = stringValue(dnd == null ? null : dnd.get("end"));
            LocalTime start = parseTimeOrDefault(startRaw, defaultStart);
            LocalTime end = parseTimeOrDefault(endRaw, defaultEnd);
            if (start == null || end == null || start.equals(end)) {
                return null;
            }
            return new DndWindow(start, end);
        }

        private static LocalTime parseTimeOrDefault(String raw, String fallback) {
            LocalTime parsed = parseTime(raw);
            if (parsed != null) {
                return parsed;
            }
            return parseTime(fallback);
        }

        private static LocalTime parseTime(String raw) {
            if (raw == null || raw.isBlank()) {
                return null;
            }
            try {
                return LocalTime.parse(raw.trim(), HH_MM);
            } catch (DateTimeParseException e) {
                return null;
            }
        }
    }

    // ==================================================================
    // 等级 / 数值解析
    // ==================================================================

    /** L0..L3 → 0..3；null/空串按默认 L2；非法返回 -1。 */
    static int parseLevel(String raw) {
        if (raw == null || raw.isBlank()) {
            return DEFAULT_LEVEL;
        }
        return switch (raw.trim().toUpperCase(java.util.Locale.ROOT)) {
            case "L0" -> 0;
            case "L1" -> 1;
            case "L2" -> 2;
            case "L3" -> 3;
            default -> -1;
        };
    }

    private static Integer positiveInt(Object raw) {
        if (!(raw instanceof Number number)) {
            return null;
        }
        double value = number.doubleValue();
        if (value <= 0 || value != Math.rint(value)) {
            return null;
        }
        return (int) value;
    }

    private static Long nonNegativeIntegral(Object raw) {
        if (!(raw instanceof Number number)) {
            return null;
        }
        double value = number.doubleValue();
        if (value < 0 || value != Math.rint(value)) {
            return null;
        }
        return (long) value;
    }

    private static boolean isExhausted(Object raw) {
        return raw instanceof Number number && number.doubleValue() <= 0;
    }

    private static String stringValue(Object raw) {
        return raw instanceof String text && !text.isBlank() ? text : null;
    }
}