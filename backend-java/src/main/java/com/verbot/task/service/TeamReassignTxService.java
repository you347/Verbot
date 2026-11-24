package com.verbot.task.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.response.TeamReassignData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 团队改派事务边界（WB-17 Stage C2）。
 *
 * <p>为什么独立 Bean：{@code @Transactional} 只在代理调用时生效。父行锁、幂等复查、
 * 终态/预算复查、新子任务 + run + mandate 必须在<b>同一事务</b>提交，任一步失败整体回滚；
 * 校验拒绝时零落库。</p>
 *
 * <p>零 schema/枚举：不改表、不加列、不新增任务状态/事件类型/WS。改派引用写既有
 * {@code task_mandates.origin_ref}（{@code reassign:<replaced_run_id>:<new_run_id>:<fp16>}，
 * {@code origin='user'} 为既有枚举值），既是审计引用也是重放幂等键。</p>
 *
 * <p>行为：</p>
 * <ul>
 *   <li>同一 {@code (parent, replaced_run_id, 请求指纹)} 重放返回首次结果（{@code replayed=true}），
 *       不重复建；同一 replaced run 的不同请求 → 409 {@code reassign_conflict}（不静默换人）；</li>
 *   <li>旧 run/任务**保留**（不取消、不删除、不自动停止/重试）；</li>
 *   <li>新 run 只建为 {@code pending}，**不自动启动执行**（启动走既有通道/后续卡）。</li>
 * </ul>
 */
@Service
public class TeamReassignTxService {

    private static final Logger log = LoggerFactory.getLogger(TeamReassignTxService.class);

    static final String ORIGIN_USER = "user";

    static final String ORIGIN_REF_PREFIX = "reassign:";

    private static final Set<String> TERMINAL_STATUSES = Set.of("done", "error", "cancelled");

    private static final String STATUS_DONE = "done";

    private static final String RUN_ENDED = "ended";

    private final TaskMapper taskMapper;

    private final TaskRunService taskRunService;

    private final TaskMandateService taskMandateService;

    private final JdbcTemplate jdbcTemplate;

    public TeamReassignTxService(TaskMapper taskMapper,
                                 TaskRunService taskRunService,
                                 TaskMandateService taskMandateService,
                                 JdbcTemplate jdbcTemplate) {
        this.taskMapper = taskMapper;
        this.taskRunService = taskRunService;
        this.taskMandateService = taskMandateService;
        this.jdbcTemplate = jdbcTemplate;
    }

    /**
     * 同一改派请求的只读重放查询（事务外，供 service 在终态/预算复查前判定幂等）。
     *
     * @return 命中同一指纹时返回首次结果（{@code replayed=true}）；无记录返回 {@code null}
     * @throws TeamPlanRejectedException 同一 replaced run 已有不同请求（409）
     */
    public TeamReassignData findReplay(long parentTaskId, String replacedRunId, String fingerprint) {
        if (replacedRunId == null || replacedRunId.isBlank()) {
            return null;
        }
        ReplayRow row = queryReplay(parentTaskId, replacedRunId);
        if (row == null) {
            return null;
        }
        String shortFp = shortFingerprint(fingerprint);
        if (!shortFp.equals(row.fingerprint())) {
            throw conflict();
        }
        // 只读重放查询拿不到请求上下文；可空字段由调用方按本次请求回填
        return row.toData(parentTaskId, null, replacedRunId, null, null, null, null, List.of());
    }

    /**
     * 一次事务创建改派的新子任务 + run + 收窄 mandate；旧 run/任务保留。
     *
     * @throws TeamPlanRejectedException parent_state_invalid/member_state_invalid/
     *                                   member_run_active/run_not_current/
     *                                   budget_exhausted/reassign_conflict（409）
     * @throws BusinessException         被替换成员/run 已不可见（404）
     */
    @Transactional
    public TeamReassignData prepare(TeamReassignPrepared prepared) {
        Task parent = prepared.parent();
        if (parent == null || parent.getId() == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "父任务不存在");
        }
        // 1) 锁父任务行：幂等复查、状态/预算复查、插入串行化
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT id, parent_task_id, is_deleted, user_id, token_budget, status"
                        + " FROM tasks WHERE id = ? FOR UPDATE",
                parent.getId());
        if (rows.isEmpty()) {
            throw new BusinessException(ResultCode.NOT_FOUND, "父任务不存在");
        }
        Map<String, Object> parentRow = rows.get(0);
        Object deleted = parentRow.get("is_deleted");
        if (deleted instanceof Number number && number.intValue() != 0) {
            throw new BusinessException(ResultCode.NOT_FOUND, "父任务已删除");
        }
        Object owner = parentRow.get("user_id");
        if (owner instanceof Number number && number.longValue() != prepared.userId()) {
            throw new BusinessException(ResultCode.NOT_FOUND, "父任务不属于当前用户");
        }
        if (parentRow.get("parent_task_id") != null) {
            throw new TeamPlanRejectedException("parent_not_top_level",
                    "仅顶层任务支持团队改派", 400);
        }

        // 2) 幂等：同一 (parent, replaced_run, 指纹) 重放返回首次结果；不同请求 409
        String shortFp = shortFingerprint(prepared.fingerprint());
        ReplayRow replay = queryReplay(parent.getId(), prepared.replacedRunId());
        if (replay != null) {
            if (!shortFp.equals(replay.fingerprint())) {
                throw conflict();
            }
            log.info("团队改派重放：parent_id={} replaced_run={} new_task={}",
                    parent.getId(), prepared.replacedRunId(), replay.newTaskId());
            return replay.toData(parent.getId(), prepared.replacedTask().getId(),
                    prepared.replacedRunId(), prepared.agentId(), prepared.budget(),
                    prepared.critical(), prepared.permissionMode(), prepared.allowedTools());
        }

        // 3) 父任务终态禁止改派（重放已在上面返回，不受此后状态变化影响）
        String parentStatus = parentRow.get("status") == null
                ? null : String.valueOf(parentRow.get("status"));
        if (TERMINAL_STATUSES.contains(parentStatus)) {
            throw new TeamPlanRejectedException("parent_state_invalid",
                    "父任务已结束（" + parentStatus + "），不能改派", 409);
        }

        // 4) 被替换成员仍属于该父、未软删、非 done（旧行保留，但已完成成员不提供改派）
        Task replaced = prepared.replacedTask();
        List<Map<String, Object>> replacedRows = jdbcTemplate.queryForList(
                "SELECT parent_task_id, is_deleted, status FROM tasks WHERE id = ?",
                replaced.getId());
        if (replacedRows.isEmpty()) {
            throw new BusinessException(ResultCode.NOT_FOUND, "被替换成员不存在");
        }
        Map<String, Object> replacedRow = replacedRows.get(0);
        Object replacedDeleted = replacedRow.get("is_deleted");
        if (replacedDeleted instanceof Number number && number.intValue() != 0) {
            throw new BusinessException(ResultCode.NOT_FOUND, "被替换成员已删除");
        }
        Object replacedParent = replacedRow.get("parent_task_id");
        if (!(replacedParent instanceof Number number)
                || number.longValue() != parent.getId()) {
            throw new BusinessException(ResultCode.NOT_FOUND, "被替换成员不属于该父任务");
        }
        String replacedStatus = replacedRow.get("status") == null
                ? null : String.valueOf(replacedRow.get("status"));
        if (STATUS_DONE.equals(replacedStatus)) {
            throw new TeamPlanRejectedException("member_state_invalid",
                    "被替换成员已完成（done），无需改派", 409);
        }

        // 5) 被替换 run 必须仍匹配该成员、为最新 attempt 且已结束（不自动停止/重试）
        TaskRun run = taskRunService.findByRunIdAndTaskId(prepared.replacedRunId(), replaced.getId());
        if (run == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "被替换 run 不属于该成员");
        }
        Integer maxAttempt = jdbcTemplate.queryForObject(
                "SELECT COALESCE(MAX(attempt_no), 0) FROM task_runs WHERE task_id = ?",
                Integer.class, replaced.getId());
        if (run.getAttemptNo() == null || maxAttempt == null
                || run.getAttemptNo().intValue() != maxAttempt.intValue()) {
            throw new TeamPlanRejectedException("run_not_current",
                    "被替换 run 不是该成员的最新 attempt，请刷新后重试", 409);
        }
        if (!RUN_ENDED.equals(run.getState())) {
            throw new TeamPlanRejectedException("member_run_active",
                    "被替换成员的 run 仍在运行（" + run.getState()
                            + "）；请先显式停止该成员，本接口不自动停止/重试", 409);
        }

        // 6) 预算复查（持父行锁）：父剩余 = token_budget − 父已用 − 已分配子预算；旧预算不回收
        Object rawBudget = parentRow.get("token_budget");
        Long parentBudget = rawBudget == null ? null : ((Number) rawBudget).longValue();
        if (parentBudget != null) {
            long consumed = consumedTokens(parent.getId());
            long allocated = allocatedChildTokens(parent.getId());
            long remaining = Math.max(0L, parentBudget - consumed - allocated);
            Integer requested = prepared.budget();
            if (remaining <= 0L || requested == null || requested.longValue() > remaining) {
                throw new TeamPlanRejectedException("budget_exhausted",
                        "改派预算 " + (requested == null ? "未指定" : requested)
                                + " 超过父任务剩余预算 " + remaining
                                + "（旧成员预算不回收）", 409);
            }
        }

        // 7) 同一事务：新子任务 + 新 run + 收窄 mandate（origin_ref 引用被替换 run）
        Task child = new Task();
        child.setUserId(prepared.userId());
        child.setSessionId(parent.getSessionId());
        child.setAgentId(prepared.agentId());
        child.setTitle(deriveTitle(prepared.childInput()));
        child.setInputText(prepared.childInput());
        child.setInputType("text");
        child.setCommandMode("goal");
        child.setWorkspacePath(parent.getWorkspacePath());
        child.setTokenBudget(prepared.budget());
        child.setStatus("created");
        child.setRetryCount(0);
        child.setParentTaskId(parent.getId());
        child.setCreatedAt(LocalDateTime.now());
        child.setUpdatedAt(LocalDateTime.now());
        taskMapper.insert(child);

        String runId = taskRunService.startRun(child).getRunId();
        String originRef = ORIGIN_REF_PREFIX + prepared.replacedRunId() + ":" + runId + ":"
                + shortFp;
        taskMandateService.issueScopedWithOrigin(child, prepared.allowedTools(),
                ORIGIN_USER, originRef);

        log.info("团队改派完成：parent_id={} replaced_task={} replaced_run={}"
                        + " new_task={} new_run={} agent_id={} budget={} critical={} tools={}",
                parent.getId(), replaced.getId(), prepared.replacedRunId(),
                child.getId(), runId, prepared.agentId(), prepared.budget(),
                prepared.critical(), prepared.allowedTools().size());
        return new TeamReassignData(parent.getId(), child.getId(), runId,
                replaced.getId(), prepared.replacedRunId(), prepared.agentId(),
                prepared.budget(), prepared.critical(), prepared.permissionMode(),
                prepared.allowedTools(), false);
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    /** 同一 replaced run 的既有改派记录（取最新一条）；无则 null。 */
    private ReplayRow queryReplay(long parentTaskId, String replacedRunId) {
        if (replacedRunId == null || replacedRunId.isBlank()) {
            return null;
        }
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT m.origin_ref, t.id AS task_id FROM task_mandates m"
                        + " JOIN tasks t ON t.id = m.task_id"
                        + " WHERE t.parent_task_id = ? AND t.is_deleted = 0"
                        + "   AND m.origin_ref LIKE ?"
                        + " ORDER BY m.id DESC LIMIT 5",
                parentTaskId, ORIGIN_REF_PREFIX + replacedRunId + ":%");
        for (Map<String, Object> row : rows) {
            String originRef = row.get("origin_ref") == null
                    ? null : String.valueOf(row.get("origin_ref"));
            ReplayRow parsed = parseOriginRef(originRef);
            if (parsed != null) {
                return new ReplayRow(((Number) row.get("task_id")).longValue(),
                        parsed.newRunId(), parsed.fingerprint());
            }
        }
        return null;
    }

    /** 解析 {@code reassign:<replaced_run>:<new_run>:<fp16>}；非本前缀/形状异常返回 null。 */
    private static ReplayRow parseOriginRef(String originRef) {
        if (originRef == null || !originRef.startsWith(ORIGIN_REF_PREFIX)) {
            return null;
        }
        String[] parts = originRef.split(":", 4);
        if (parts.length != 4 || parts[2].isBlank() || parts[3].isBlank()) {
            return null;
        }
        return new ReplayRow(null, parts[2], parts[3]);
    }

    private long consumedTokens(long taskId) {
        Long sum = jdbcTemplate.queryForObject(
                "SELECT COALESCE(SUM(input_tokens + output_tokens), 0) FROM llm_usage WHERE task_id = ?",
                Long.class, taskId);
        return sum == null ? 0L : sum;
    }

    private long allocatedChildTokens(long parentTaskId) {
        Long sum = jdbcTemplate.queryForObject(
                "SELECT COALESCE(SUM(token_budget), 0) FROM tasks WHERE parent_task_id = ? AND is_deleted = 0",
                Long.class, parentTaskId);
        return sum == null ? 0L : sum;
    }

    private static TeamPlanRejectedException conflict() {
        return new TeamPlanRejectedException("reassign_conflict",
                "同一被替换 run 已有改派记录且请求不同，不能静默换人", 409);
    }

    /** 指纹短码（16 hex）：origin_ref 长度可控且足够防碰撞。 */
    static String shortFingerprint(String fingerprint) {
        if (fingerprint == null || fingerprint.isBlank()) {
            return "unknown";
        }
        return fingerprint.length() > 16 ? fingerprint.substring(0, 16) : fingerprint;
    }

    /** 新子任务标题：与 Stage B/团队确认同口径（200 字符截断，不报错）。 */
    private static String deriveTitle(String inputText) {
        String trimmed = inputText == null ? "改派成员任务" : inputText.strip();
        if (trimmed.isEmpty()) {
            trimmed = "改派成员任务";
        }
        return trimmed.length() > 200 ? trimmed.substring(0, 200) : trimmed;
    }

    /**
     * 重放记录。
     *
     * @param newTaskId  改派创建的新子任务 ID（优先取 origin_ref 对应任务行 ID）
     * @param newRunId   改派创建的新 run ID（origin_ref 第二段）
     * @param fingerprint 请求指纹短码（origin_ref 第三段）
     */
    private record ReplayRow(Long newTaskId, String newRunId, String fingerprint) {

        TeamReassignData toData(long parentTaskId, Long replacedTaskId, String replacedRunId,
                                Long agentId, Integer budget, Boolean critical,
                                String permissionMode, List<String> allowedTools) {
            return new TeamReassignData(parentTaskId, newTaskId, newRunId,
                    replacedTaskId, replacedRunId, agentId, budget, critical,
                    permissionMode, allowedTools, true);
        }
    }
}