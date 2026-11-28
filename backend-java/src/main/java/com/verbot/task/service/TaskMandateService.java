package com.verbot.task.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.AgentSkill;
import com.verbot.agent.entity.Skill;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.service.EventStore;
import com.verbot.task.entity.Task;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import tools.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.Collections;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.TreeSet;

/**
 * 任务授权（Mandate）服务（P5/V3）。
 *
 * <p>职责：</p>
 * <ul>
 *   <li><b>签发</b>：任务创建时把「工作区 + 该 Agent 绑定技能」固化为 {@code scope_json}，
 *       并计算 {@code policy_version}；一任务一授权（唯一键 {@code uk_task_mandates_task}）；</li>
 *   <li><b>校验</b>：派发/重试前 {@link #assertActive(Long)}，缺失或已撤销一律 403（40301）；</li>
 *   <li><b>撤销</b>：只写 {@code revoked_at/revoked_by/revoke_reason} + {@code task_events}，
 *       <b>不调用 stop_task 硬停</b>（T0 裁决 T0-3b / M-2）。运行中的 run 由 Python 在安全点
 *       重校验（V3-P 负责）。</li>
 * </ul>
 *
 * <p>不可变规则（{@code AGENT-EXECUTION-SPEC.md} §4.1）：签发后 {@code scope_json} 与
 * {@code policy_version} 不得 UPDATE；本类除撤销三字段外不写 {@code task_mandates}。</p>
 *
 * <p>实现说明：{@code task_mandates} / {@code task_events} 直接用 {@link JdbcTemplate} 读写，
 * 不新增实体/Mapper（V3 白名单不允许改 mapper 包）；技能清单走现有
 * {@link AgentSkillMapper} + {@link SkillMapper}。</p>
 *
 * <p>V2-A2：签发前经 {@link WorkspacePathGuard} 规范化 {@code workspace_path}，scope 存
 * canonical 路径；空白/相对/不存在/链接逃逸/系统根/允许根之外的 workspace 一律拒绝，
 * 且发生在任何 INSERT 之前（不产生半 mandate）。存量不可变 scope 不 UPDATE，改由派发前
 * 复核（{@code TaskServiceImpl.dispatchExecution}）拒绝不一致。</p>
 */
@Service
public class TaskMandateService {

    /** 本次签发的强度：用户直接发起一律 explicit。 */
    private static final String STRENGTH_EXPLICIT = "explicit";

    private static final String STRENGTH_INFERRED = "inferred";

    private static final String POLICY_SALT = "p5-v1";

    private static final String EVENT_CREATED = "created";

    private static final String EVENT_MANDATE_REVOKED = "mandate_revoked";

    private static final String EVENT_MANDATE_REISSUED = "mandate_reissued";

    /** 撤销后任务收敛时写入 {@code tasks.error_message} 的固定文案（P5/R2）。 */
    static final String REVOKED_MESSAGE = "授权已撤销";

    /** {@code task_mandates.origin} 既有枚举（WB-17 不新增枚举值）。 */
    private static final java.util.Set<String> ORIGIN_VALUES =
            java.util.Set.of("user", "voice", "schedule", "agent_message", "retry");

    private final JdbcTemplate jdbcTemplate;

    private final AgentSkillMapper agentSkillMapper;

    private final SkillMapper skillMapper;

    private final ObjectMapper objectMapper;

    /** canonical 事件写入（WB-3b）：与授权业务写入同一事务。 */
    private final EventStore eventStore;

    /** workspace canonical 校验（V2-A2）。 */
    private final WorkspacePathGuard workspacePathGuard;

    @org.springframework.beans.factory.annotation.Autowired
    public TaskMandateService(JdbcTemplate jdbcTemplate,
                              AgentSkillMapper agentSkillMapper,
                              SkillMapper skillMapper,
                              ObjectMapper objectMapper,
                              EventStore eventStore,
                              WorkspacePathGuard workspacePathGuard) {
        this.jdbcTemplate = jdbcTemplate;
        this.agentSkillMapper = agentSkillMapper;
        this.skillMapper = skillMapper;
        this.objectMapper = objectMapper;
        this.eventStore = eventStore;
        this.workspacePathGuard = workspacePathGuard;
    }

    /** 兼容既有单测的构造器：使用默认（空白配置）边界。 */
    public TaskMandateService(JdbcTemplate jdbcTemplate,
                              AgentSkillMapper agentSkillMapper,
                              SkillMapper skillMapper,
                              ObjectMapper objectMapper,
                              EventStore eventStore) {
        this(jdbcTemplate, agentSkillMapper, skillMapper, objectMapper, eventStore,
                WorkspacePathGuard.defaults());
    }

    /**
     * 授权视图（签发结果 / 查询结果）。
     *
     * @param id            {@code task_mandates.id}
     * @param scope         反序列化后的 {@code scope_json}
     * @param policyVersion 签发时的策略版本
     * @param revokedAt     撤销时间；null = 仍有效
     */
    public record Mandate(Long id, Map<String, Object> scope, String policyVersion, LocalDateTime revokedAt) {

        public boolean active() {
            return revokedAt == null;
        }
    }

    /**
     * 内部只读复核视图（R-12J）：仅暴露 Python 安全点复核所需的最小字段。
     *
     * <p>{@code active = revoked_at IS NULL}、{@code revoked = revoked_at IS NOT NULL}，
     * 二者互补；scope 只投影 {@code workspace_path / allowed_tools}，不含其他 JSON 内容。</p>
     */
    public record MandateStatusView(boolean active, boolean revoked, String policyVersion,
                                    String workspacePath, List<String> allowedTools,
                                    LocalDateTime revokedAt) {
    }

    /**
     * 为任务签发授权（同一事务内由 {@code TaskServiceImpl.create} 调用）。
     *
     * <p>副作用：插入 {@code task_mandates}、回填 {@code tasks.mandate_id}、
     * 写 {@code task_events(created, {"mandate_id":...}, actor='user')}。</p>
     */
    @Transactional
    public Mandate issue(Task task) {
        return insert(task, loadBoundToolCodes(task.getAgentId()), false, true, true);
    }

    /**
     * 以**显式收窄**的工具集签发授权（WB-8 delegate）。
     *
     * <p>与 {@link #issue(Task)} 的唯一区别是工具集不再取该 Agent 的全量绑定技能，而是由
     * 调用方传入「父 mandate ∩ 子 agent 技能 ∩ 派发 allowlist」的交集（D7：只收紧）。
     * 其余语义完全一致：写 {@code task_mandates}、回填 {@code tasks.mandate_id}、
     * 写 {@code created} 事件，与子任务行/子 run 同一事务。</p>
     */
    @Transactional
    public Mandate issueScoped(Task task, List<String> allowedTools) {
        return insert(task, allowedTools, false, true, true);
    }

    /**
     * 以显式收窄工具集 + 来源引用签发授权（WB-17 团队改派，additive）。
     *
     * <p>与 {@link #issueScoped(Task, List)} 的唯一区别：{@code task_mandates.origin}
     * 与 {@code origin_ref} 由调用方显式给出（沿用既有枚举值，不新增枚举）。
     * WB-17 用 {@code origin=user}、{@code origin_ref=reassign:<replaced_run_id>:<new_run_id>:<fp16>}
     * 记录「被替换 run → 新 run」的审计引用，并作为同一改派请求的重放幂等键；
     * 既有 insert SQL 与 issue/issueScoped 行为完全不变。</p>
     *
     * @param task         新子任务（已插入 tasks 行）
     * @param allowedTools 收窄后的有效工具集（父 mandate ∩ 原成员 mandate ∩ 新 Agent 技能）
     * @param origin       {@code task_mandates.origin}（仅允许既有枚举值）
     * @param originRef    来源引用（≤128 字符）
     */
    @Transactional
    public Mandate issueScopedWithOrigin(Task task, List<String> allowedTools,
                                         String origin, String originRef) {
        if (origin == null || origin.isBlank() || origin.length() > 32
                || !ORIGIN_VALUES.contains(origin)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "授权来源非法");
        }
        if (originRef != null && originRef.length() > 128) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "授权来源引用超长");
        }
        if (task == null || task.getId() == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "任务不存在，无法签发授权");
        }
        List<String> tools = normalizeTools(allowedTools);
        ensureNoWildcardForInferred(STRENGTH_EXPLICIT, tools);
        // V2-A2：先校验/规范化 workspace，再写任何行（失败不产生半 mandate）。
        Map<String, Object> scope = buildScope(
                workspacePathGuard.normalizeWorkspace(task.getWorkspacePath()), tools);
        String scopeJson = toJson(scope);
        String policyVersion = policyVersion(scopeJson, tools);
        jdbcTemplate.update(
                "INSERT INTO task_mandates"
                        + " (task_id, user_id, agent_id, strength, origin, origin_ref,"
                        + " scope_json, policy_version)"
                        + " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                task.getId(), task.getUserId(), task.getAgentId(),
                STRENGTH_EXPLICIT, origin, originRef, scopeJson, policyVersion);
        Long mandateId = jdbcTemplate.queryForObject(
                "SELECT id FROM task_mandates WHERE task_id = ?", Long.class, task.getId());
        backfillTaskColumn(task.getId(), mandateId);
        writeEvent(task.getId(), EVENT_CREATED, Map.of("mandate_id", mandateId));
        return new Mandate(mandateId, scope, policyVersion, null);
    }

    /**
     * 存量补发：已有授权直接回填 {@code tasks.mandate_id}；否则按给定工具集签发（不写 created 事件）。
     *
     * <p>{@code INSERT IGNORE} 依赖唯一键实现幂等，重复执行不会产生第二行。</p>
     */
    @Transactional
    public Mandate ensureIssued(Task task, List<String> allowedTools) {
        Mandate existing = findByTaskId(task.getId());
        if (existing != null) {
            backfillTaskColumn(task.getId(), existing.id());
            return existing;
        }
        // 存量补发是「旧任务」路径：不在补发时改写/拒绝既有 workspace，原样写入 scope；
        // 派发前 dispatchExecution 会做 canonical 复核并拒绝不可用工作区（V2-A2）。
        return insert(task, allowedTools, true, false, false);
    }

    /** 该 Agent 绑定的、仍启用且 {@code skill_code} 非空的技能编码（去重排序）。 */
    public List<String> loadBoundToolCodes(Long agentId) {
        if (agentId == null) {
            return List.of();
        }
        List<AgentSkill> links = agentSkillMapper.selectList(Wrappers.<AgentSkill>lambdaQuery()
                .eq(AgentSkill::getAgentId, agentId));
        if (links == null || links.isEmpty()) {
            return List.of();
        }
        List<Long> skillIds = links.stream()
                .map(AgentSkill::getSkillId)
                .filter(id -> id != null)
                .distinct()
                .toList();
        if (skillIds.isEmpty()) {
            return List.of();
        }
        List<Skill> skills = skillMapper.selectBatchIds(skillIds);
        if (skills == null || skills.isEmpty()) {
            return List.of();
        }
        TreeSet<String> codes = new TreeSet<>();
        for (Skill skill : skills) {
            if (skill == null || !Boolean.TRUE.equals(skill.getIsActive())) {
                continue;
            }
            if (StringUtils.hasText(skill.getSkillCode())) {
                codes.add(skill.getSkillCode().trim());
            }
        }
        return List.copyOf(codes);
    }

    /** 按任务读取授权；不存在返回 {@code null}。 */
    public Mandate findByTaskId(Long taskId) {
        if (taskId == null) {
            return null;
        }
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT id, scope_json, policy_version, revoked_at"
                        + " FROM task_mandates WHERE task_id = ? LIMIT 1",
                taskId);
        if (rows == null || rows.isEmpty()) {
            return null;
        }
        Map<String, Object> row = rows.get(0);
        return new Mandate(
                ((Number) row.get("id")).longValue(),
                parseScope(row.get("scope_json")),
                row.get("policy_version") == null ? null : String.valueOf(row.get("policy_version")),
                toLocalDateTime(row.get("revoked_at")));
    }

    /** 批量读取 {@code task_id -> mandate_id}（列表页用，避免 N+1）。 */
    public Map<Long, Long> findMandateIds(List<Long> taskIds) {
        if (taskIds == null || taskIds.isEmpty()) {
            return Map.of();
        }
        String placeholders = String.join(",", Collections.nCopies(taskIds.size(), "?"));
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT task_id, id FROM task_mandates WHERE task_id IN (" + placeholders + ")",
                taskIds.toArray());
        Map<Long, Long> result = new LinkedHashMap<>();
        for (Map<String, Object> row : rows) {
            result.put(((Number) row.get("task_id")).longValue(), ((Number) row.get("id")).longValue());
        }
        return result;
    }

    /**
     * 内部只读复核（R-12J）：按 {@code (task_id, mandate_id)} 读授权状态。
     *
     * <p>校验任务存在（未软删）且 mandate 属于该任务；任一不满足统一返回 404，
     * 不区分「任务不存在 / 授权不存在 / 跨任务」（不枚举）。只读：不写库、不写事件，
     * 且 scope 只投影 {@code workspace_path / allowed_tools}，不返回其余 JSON 内容或密钥。</p>
     *
     * @throws BusinessException 404（{@link ResultCode#NOT_FOUND}）
     */
    public MandateStatusView findStatus(long taskId, long mandateId) {
        if (taskId <= 0 || mandateId <= 0) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT m.id, m.scope_json, m.policy_version, m.revoked_at"
                        + " FROM task_mandates m JOIN tasks t ON t.id = m.task_id"
                        + " WHERE m.id = ? AND m.task_id = ? AND t.is_deleted = 0"
                        + " LIMIT 1",
                mandateId, taskId);
        if (rows == null || rows.isEmpty()) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        Map<String, Object> row = rows.get(0);
        Map<String, Object> scope = parseScope(row.get("scope_json"));
        LocalDateTime revokedAt = toLocalDateTime(row.get("revoked_at"));
        Object workspace = scope.get("workspace_path");
        Object tools = scope.get("allowed_tools");
        List<String> allowedTools = tools instanceof List<?> list
                ? list.stream().filter(Objects::nonNull).map(String::valueOf).toList()
                : List.of();
        return new MandateStatusView(
                revokedAt == null,
                revokedAt != null,
                row.get("policy_version") == null ? null : String.valueOf(row.get("policy_version")),
                workspace == null ? null : String.valueOf(workspace),
                allowedTools,
                revokedAt);
    }

    /**
     * 断言任务授权仍有效。
     *
     * @return 有效授权（便于派发时直接放进 payload）
     * @throws BusinessException 无授权或已撤销：{@link ResultCode#FORBIDDEN}（40301）
     */
    public Mandate assertActive(Long taskId) {
        Mandate mandate = findByTaskId(taskId);
        if (mandate == null || !mandate.active()) {
            throw new BusinessException(ResultCode.FORBIDDEN, "任务未授权或授权已撤销");
        }
        return mandate;
    }

    /**
     * 撤销授权（仅任务所有者）。
     *
     * <p>幂等：已撤销时原样返回首次 {@code revoked_at}，不再写事件。
     * 无任务/无授权返回 404；非本人任务返回 404（不泄露存在性）。</p>
     */
    @Transactional
    public LocalDateTime revoke(long userId, long taskId, String reason) {
        Long owned = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM tasks WHERE id = ? AND user_id = ? AND is_deleted = 0",
                Long.class, taskId, userId);
        if (owned == null || owned == 0) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        Mandate existing = findByTaskId(taskId);
        if (existing == null) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        if (existing.revokedAt() != null) {
            return existing.revokedAt();
        }
        String trimmedReason = StringUtils.hasText(reason) ? reason.trim() : null;
        int rows = jdbcTemplate.update(
                "UPDATE task_mandates SET revoked_at = NOW(), revoked_by = ?, revoke_reason = ?"
                        + " WHERE task_id = ? AND revoked_at IS NULL",
                userId, trimmedReason, taskId);
        if (rows == 0) {
            // 并发撤销：以先写入者为准，保持幂等
            Mandate after = findByTaskId(taskId);
            return after == null ? null : after.revokedAt();
        }
        writeEvent(taskId, EVENT_MANDATE_REVOKED, Map.of("reason", trimmedReason == null ? "" : trimmedReason));
        return jdbcTemplate.queryForObject(
                "SELECT revoked_at FROM task_mandates WHERE task_id = ?", LocalDateTime.class, taskId);
    }

    /**
     * 撤销后的显式重试：重新激活原授权（清空撤销三字段），{@code scope_json}/{@code policy_version} 不变。
     *
     * <p>一任务一授权（唯一键 {@code uk_task_mandates_task}），因此「重新签发」表现为撤销字段复位，
     * 不新插入行、不改范围与策略版本。无授权仍按 403 拒绝（与 {@link #assertActive(Long)} 一致），
     * 非本人任务 404（不泄露存在性）。已有有效授权时为幂等空操作。</p>
     */
    @Transactional
    public Mandate reissue(long userId, long taskId) {
        Long owned = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM tasks WHERE id = ? AND user_id = ? AND is_deleted = 0",
                Long.class, taskId, userId);
        if (owned == null || owned == 0) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        Mandate existing = findByTaskId(taskId);
        if (existing == null) {
            throw new BusinessException(ResultCode.FORBIDDEN, "任务未授权或授权已撤销");
        }
        if (!existing.active()) {
            int rows = jdbcTemplate.update(
                    "UPDATE task_mandates SET revoked_at = NULL, revoked_by = NULL, revoke_reason = NULL"
                            + " WHERE task_id = ? AND revoked_at IS NOT NULL",
                    taskId);
            if (rows > 0) {
                writeEvent(taskId, EVENT_MANDATE_REISSUED, Map.of("mandate_id", existing.id()));
            }
        }
        return new Mandate(existing.id(), existing.scope(), existing.policyVersion(), null);
    }

    /** {@code inferred} 授权不得使用通配工具（§4.1）；本次默认 explicit，规则先落为校验。 */
    static void ensureNoWildcardForInferred(String strength, List<String> allowedTools) {
        if (STRENGTH_INFERRED.equals(strength) && allowedTools != null && allowedTools.contains("*")) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "inferred 授权不得使用通配工具");
        }
    }

    // ---------------------------------------------------------------------
    // 内部实现
    // ---------------------------------------------------------------------

    private Mandate insert(Task task, List<String> allowedTools, boolean ignoreDuplicate,
                           boolean writeCreatedEvent, boolean validateWorkspace) {
        if (task == null || task.getId() == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "任务不存在，无法签发授权");
        }
        List<String> tools = normalizeTools(allowedTools);
        ensureNoWildcardForInferred(STRENGTH_EXPLICIT, tools);
        // V2-A2：新任务签发时 canonical workspace 进 scope，非法 workspace 在 INSERT 前失败；
        // 存量补发（ensureIssued）保持原值，由派发前复核拒绝。
        String workspace = validateWorkspace
                ? workspacePathGuard.normalizeWorkspace(task.getWorkspacePath())
                : task.getWorkspacePath();
        Map<String, Object> scope = buildScope(workspace, tools);
        String scopeJson = toJson(scope);
        String policyVersion = policyVersion(scopeJson, tools);
        String origin = "voice".equalsIgnoreCase(task.getInputType()) ? "voice" : "user";

        String sql = (ignoreDuplicate ? "INSERT IGNORE INTO" : "INSERT INTO") + " task_mandates"
                + " (task_id, user_id, agent_id, strength, origin, origin_ref, scope_json, policy_version)"
                + " VALUES (?, ?, ?, ?, ?, NULL, ?, ?)";
        jdbcTemplate.update(sql,
                task.getId(), task.getUserId(), task.getAgentId(),
                STRENGTH_EXPLICIT, origin, scopeJson, policyVersion);

        Long mandateId = jdbcTemplate.queryForObject(
                "SELECT id FROM task_mandates WHERE task_id = ?", Long.class, task.getId());
        backfillTaskColumn(task.getId(), mandateId);
        if (writeCreatedEvent) {
            writeEvent(task.getId(), EVENT_CREATED, Map.of("mandate_id", mandateId));
        }
        return new Mandate(mandateId, scope, policyVersion, null);
    }

    private void backfillTaskColumn(Long taskId, Long mandateId) {
        if (taskId == null || mandateId == null) {
            return;
        }
        jdbcTemplate.update("UPDATE tasks SET mandate_id = ? WHERE id = ?", mandateId, taskId);
    }

    /** @param workspacePath 必须已是 canonical 路径（调用方先过 {@link WorkspacePathGuard}） */
    private Map<String, Object> buildScope(String workspacePath, List<String> tools) {
        Map<String, Object> scope = new LinkedHashMap<>();
        scope.put("workspace_path", workspacePath);
        scope.put("allowed_tools", tools);
        scope.put("write_outputs", Boolean.TRUE);
        return scope;
    }

    /** {@code sha256(scope_json + "|" + 排序工具串 + "|p5-v1")} 的小写十六进制。 */
    static String policyVersion(String scopeJson, List<String> sortedTools) {
        String message = scopeJson + "|" + String.join(",", sortedTools) + "|" + POLICY_SALT;
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(digest.digest(message.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "策略版本计算失败");
        }
    }

    private static List<String> normalizeTools(List<String> allowedTools) {
        if (allowedTools == null || allowedTools.isEmpty()) {
            return List.of();
        }
        TreeSet<String> normalized = new TreeSet<>();
        for (String tool : allowedTools) {
            if (StringUtils.hasText(tool)) {
                normalized.add(tool.trim());
            }
        }
        return List.copyOf(normalized);
    }

    /** 写 {@code task_events}（P5/R2：撤销收敛事件也由本方法写入，故包内可见）。 */
    void writeEvent(Long taskId, String eventType, Map<String, Object> payload) {
        // 只有 created 有稳定的一次性语义键；mandate_* 可随撤销/重签重复发生，
        // 不生成 event_id（避免把第二次事件误当重复吸收），但 envelope/seq 照写。
        String semanticKey = EVENT_CREATED.equals(eventType)
                ? "task:" + taskId + ":created"
                : null;
        eventStore.appendBusinessEvent(new EventStore.BusinessEvent(
                taskId, null, eventType, toJson(payload), "user", null, semanticKey,
                LocalDateTime.now()));
    }

    @SuppressWarnings("unchecked")
    private Map<String, Object> parseScope(Object raw) {
        if (raw == null) {
            return Map.of();
        }
        try {
            return objectMapper.readValue(String.valueOf(raw), Map.class);
        } catch (RuntimeException e) {
            return Map.of();
        }
    }

    private String toJson(Object value) {
        try {
            return objectMapper.writeValueAsString(value);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "授权范围序列化失败");
        }
    }

    private static LocalDateTime toLocalDateTime(Object value) {
        if (value == null) {
            return null;
        }
        if (value instanceof LocalDateTime localDateTime) {
            return localDateTime;
        }
        if (value instanceof Timestamp timestamp) {
            return timestamp.toLocalDateTime();
        }
        return null;
    }
}
