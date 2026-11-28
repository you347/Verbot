package com.verbot.autonomy.policy.service;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.policy.dto.AutonomyPolicyPutRequest;
import com.verbot.autonomy.policy.dto.AutonomyPolicyView;
import com.verbot.autonomy.policy.entity.AgentPolicy;
import com.verbot.autonomy.policy.mapper.AgentPolicyMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * Autonomy 用户策略服务（K-J2 · user scope）。
 *
 * <p><b>单行</b>：{@code uk_agent_policies_scope(user_id, scope_type, scope_id)} 含可空
 * {@code scope_id}，MySQL 不判 NULL（K-C 实测两条 NULL 行可共存）。PUT 在事务内先锁
 * {@code users} 行，再锁定读全部 user 作用域行，保留最小 id 并清理历史重复行。</p>
 *
 * <p><b>默认值</b>：未配置时 GET 返回 id=null/version=0/L2/enabled=true，
 * DND 取 {@code verbot.autonomy.dnd.start/end}（默认 22:00–08:00），预算与工具为 null
 * （按默认策略）。PUT 缺省 autonomy_level=L2、enabled=true；dnd_json 缺 start/end 时
 * 用配置默认值补齐。</p>
 *
 * <p><b>JSON 校验</b>：DTO 已保证三列为对象（additionalProperties 契约允许扩展键）；
 * 服务层校验常用键类型：DND start/end 必须 HH:mm、限流计数为正整数；预算数值非负；
 * 工具白名单数组元素为字符串。契约未定义策略事件，故本服务不发 canonical 事件。</p>
 */
@Service
public class AutonomyPolicyService {

    private static final Logger log = LoggerFactory.getLogger(AutonomyPolicyService.class);

    private static final String SCOPE_USER = "user";

    private static final String DEFAULT_AUTONOMY_LEVEL = "L2";

    private static final Set<String> AUTONOMY_LEVELS = Set.of("L0", "L1", "L2", "L3");

    private static final Pattern HH_MM = Pattern.compile("^([01]\\d|2[0-3]):[0-5]\\d$");

    private static final Set<String> DND_COUNT_KEYS = Set.of("max_per_hour", "max_per_day");

    private static final Set<String> BUDGET_NUMERIC_KEYS = Set.of(
            "tokens", "cost", "minutes", "tool_calls", "concurrency");

    private static final Set<String> TOOL_ARRAY_KEYS = Set.of("tools", "allow", "deny");

    private final AgentPolicyMapper mapper;

    private final AutonomyProperties properties;

    private final ObjectMapper objectMapper;

    public AutonomyPolicyService(AgentPolicyMapper mapper, AutonomyProperties properties,
                                ObjectMapper objectMapper) {
        this.mapper = mapper;
        this.properties = properties;
        this.objectMapper = objectMapper;
    }

    /** 当前用户 user 作用域策略；未配置返回默认策略（不落库）。 */
    @Transactional(readOnly = true)
    public AutonomyPolicyView get(long userId) {
        AgentPolicy row = mapper.selectUserScope(userId);
        if (row == null) {
            return defaultView();
        }
        return toView(row);
    }

    /**
     * 新建或整体替换 user 作用域策略（单行）。
     *
     * <p>{@code version≥1} 时乐观锁校验，不一致 409 {@code AUTONOMY_VERSION_CONFLICT}；
     * {@code version=0/缺省} 不校验。并发 PUT 由用户行锁串行化。</p>
     */
    @Transactional
    public AutonomyPolicyView put(long userId, AutonomyPolicyPutRequest request) {
        if (request == null) {
            throw AutonomyPolicyException.badRequest("请求体不能为空");
        }
        int requestedVersion = request.getVersion() == null ? 0 : request.getVersion();
        if (requestedVersion < 0) {
            throw AutonomyPolicyException.badRequest("version 必须 ≥ 0");
        }
        String level = request.getAutonomyLevel() == null || request.getAutonomyLevel().isBlank()
                ? DEFAULT_AUTONOMY_LEVEL : parseAutonomyLevel(request.getAutonomyLevel());
        boolean enabled = request.getEnabled() == null || request.getEnabled();
        String allowedToolsJson = serialize(validateTools(request.getAllowedToolsJson()));
        String budgetJson = serialize(validateBudget(request.getBudgetJson()));
        String dndJson = serialize(normalizeDnd(request.getDndJson()));

        // 单行保证：锁用户行 → 锁定读全部 user scope 行 → 清重复 → 更新/插入
        mapper.lockUser(userId);
        List<AgentPolicy> rows = mapper.selectUserScopesForUpdate(userId);
        LocalDateTime now = LocalDateTime.now();

        if (rows.isEmpty()) {
            if (requestedVersion >= 1) {
                throw AutonomyPolicyException.versionConflict();
            }
            AgentPolicy policy = new AgentPolicy();
            policy.setUserId(userId);
            policy.setScopeType(SCOPE_USER);
            policy.setScopeId(null);
            policy.setAutonomyLevel(level);
            policy.setAllowedToolsJson(allowedToolsJson);
            policy.setBudgetJson(budgetJson);
            policy.setDndJson(dndJson);
            policy.setEnabled(enabled);
            policy.setVersion(1);
            policy.setCreatedAt(now);
            policy.setUpdatedAt(now);
            mapper.insert(policy);
            log.info("创建 autonomy 策略：policy_id={} user_id={} level={} enabled={}",
                    policy.getId(), userId, level, enabled);
            return toView(mapper.selectUserScope(userId));
        }

        AgentPolicy current = rows.get(0);
        if (requestedVersion >= 1
                && !Integer.valueOf(requestedVersion).equals(current.getVersion())) {
            throw AutonomyPolicyException.versionConflict();
        }
        if (rows.size() > 1) {
            int removed = mapper.deleteUserScopesExcept(userId, current.getId());
            log.warn("清理重复 user 作用域策略：user_id={} keep_id={} removed={}",
                    userId, current.getId(), removed);
        }
        int expectedVersion = current.getVersion() == null ? 0 : current.getVersion();
        int updated = mapper.updateUserScope(current.getId(), userId, expectedVersion, level,
                allowedToolsJson, budgetJson, dndJson, enabled);
        if (updated == 0) {
            throw AutonomyPolicyException.versionConflict();
        }
        AgentPolicy stored = mapper.selectUserScope(userId);
        log.info("更新 autonomy 策略：policy_id={} user_id={} version={} level={} enabled={}",
                stored.getId(), userId, stored.getVersion(), level, enabled);
        return toView(stored);
    }

    // ==================================================================
    // 校验 / 默认值 / 视图
    // ==================================================================

    private String parseAutonomyLevel(String raw) {
        String normalized = raw.trim().toUpperCase(Locale.ROOT);
        if (!AUTONOMY_LEVELS.contains(normalized)) {
            throw AutonomyPolicyException.badRequest("autonomy_level 非法（L0/L1/L2/L3）");
        }
        return normalized;
    }

    /**
     * DND 校验/默认值：start/end 缺省取 {@code verbot.autonomy.dnd.*}；
     * 出现时必须 HH:mm；max_per_hour/max_per_day 出现时必须为正整数。
     */
    private Map<String, Object> normalizeDnd(Map<String, Object> input) {
        if (input == null) {
            return null;
        }
        Map<String, Object> dnd = new LinkedHashMap<>(input);
        String start = stringOrNull(input.get("start"));
        String end = stringOrNull(input.get("end"));
        if (start == null) {
            start = properties.getDnd().getStart();
        }
        if (end == null) {
            end = properties.getDnd().getEnd();
        }
        if (start == null || !HH_MM.matcher(start.trim()).matches()) {
            throw AutonomyPolicyException.badRequest("dnd_json.start 必须为 HH:mm");
        }
        if (end == null || !HH_MM.matcher(end.trim()).matches()) {
            throw AutonomyPolicyException.badRequest("dnd_json.end 必须为 HH:mm");
        }
        dnd.put("start", start.trim());
        dnd.put("end", end.trim());
        for (String key : DND_COUNT_KEYS) {
            if (dnd.containsKey(key)) {
                Object value = dnd.get(key);
                if (!(value instanceof Number number) || !isPositiveIntegral(number)) {
                    throw AutonomyPolicyException.badRequest(
                            "dnd_json." + key + " 必须为正整数");
                }
            }
        }
        return dnd;
    }

    /** 预算校验：常用数值键出现时必须为非负数（additionalProperties 允许扩展键）。 */
    private Map<String, Object> validateBudget(Map<String, Object> input) {
        if (input == null) {
            return null;
        }
        Map<String, Object> budget = new LinkedHashMap<>(input);
        for (String key : BUDGET_NUMERIC_KEYS) {
            if (budget.containsKey(key)) {
                Object value = budget.get(key);
                if (!(value instanceof Number number) || number.doubleValue() < 0) {
                    throw AutonomyPolicyException.badRequest(
                            "budget_json." + key + " 必须为非负数");
                }
            }
        }
        return budget;
    }

    /** 工具白名单校验：tools/allow/deny 出现时必须为字符串数组。 */
    private Map<String, Object> validateTools(Map<String, Object> input) {
        if (input == null) {
            return null;
        }
        Map<String, Object> tools = new LinkedHashMap<>(input);
        for (String key : TOOL_ARRAY_KEYS) {
            if (!tools.containsKey(key)) {
                continue;
            }
            Object value = tools.get(key);
            if (!(value instanceof List<?> list)) {
                throw AutonomyPolicyException.badRequest(
                        "allowed_tools_json." + key + " 必须为字符串数组");
            }
            List<String> normalized = new ArrayList<>();
            for (Object item : list) {
                if (!(item instanceof String text)) {
                    throw AutonomyPolicyException.badRequest(
                            "allowed_tools_json." + key + " 必须为字符串数组");
                }
                normalized.add(text);
            }
            tools.put(key, normalized);
        }
        return tools;
    }

    private static boolean isPositiveIntegral(Number number) {
        double value = number.doubleValue();
        return value > 0 && value == Math.rint(value);
    }

    private static String stringOrNull(Object value) {
        return value instanceof String text && !text.isBlank() ? text : null;
    }

    private String serialize(Map<String, Object> value) {
        if (value == null) {
            return null;
        }
        try {
            return objectMapper.writeValueAsString(value);
        } catch (RuntimeException e) {
            throw AutonomyPolicyException.badRequest("策略 JSON 序列化失败");
        }
    }

    @SuppressWarnings("unchecked")
    private Map<String, Object> parseJson(String json) {
        if (json == null || json.isBlank()) {
            return null;
        }
        try {
            Object value = objectMapper.readValue(json, Map.class);
            return value instanceof Map<?, ?> map ? (Map<String, Object>) map : null;
        } catch (RuntimeException e) {
            return null;
        }
    }

    private AutonomyPolicyView defaultView() {
        return new AutonomyPolicyView(
                null,
                SCOPE_USER,
                null,
                DEFAULT_AUTONOMY_LEVEL,
                null,
                null,
                defaultDnd(),
                true,
                0,
                null,
                null);
    }

    private Map<String, Object> defaultDnd() {
        Map<String, Object> dnd = new LinkedHashMap<>();
        dnd.put("start", properties.getDnd().getStart());
        dnd.put("end", properties.getDnd().getEnd());
        return dnd;
    }

    private AutonomyPolicyView toView(AgentPolicy row) {
        Map<String, Object> dnd = parseJson(row.getDndJson());
        if (dnd == null || dnd.isEmpty()) {
            dnd = defaultDnd();
        }
        return new AutonomyPolicyView(
                row.getId(),
                row.getScopeType(),
                row.getScopeId(),
                row.getAutonomyLevel(),
                parseJson(row.getAllowedToolsJson()),
                parseJson(row.getBudgetJson()),
                dnd,
                row.getEnabled() == null || row.getEnabled(),
                row.getVersion(),
                row.getCreatedAt(),
                row.getUpdatedAt());
    }
}