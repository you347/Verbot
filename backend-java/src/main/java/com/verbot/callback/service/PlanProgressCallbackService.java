package com.verbot.callback.service;

import com.verbot.callback.dto.CallbackTaskPlanProgressRequest;
import com.verbot.callback.dto.CallbackTaskPlanProgressResponse;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.TaskPlanStep;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 计划执行对账回调服务（R-02J2）。
 *
 * <p>端点：{@code POST /api/v1/callback/tasks/{task_id}/plan-progress}（X-Internal-Key）。
 * Python 执行期把「计划 vs 实际」状态批量上报，本服务按
 * {@code (task_id, run_id, step_order)} 幂等 upsert 表 {@code task_plan_steps}。</p>
 *
 * <p><b>边界铁律</b>：只写对账表；不改 {@code tasks} / {@code task_steps} / 任务状态机，
 * 不发事件，不调 Python。R-02J 的详情读路径（{@code TaskServiceImpl.loadPlanProgress}）
 * 直接读本表，因此写入口径必须与读取白名单一致：
 * {@code pending/done/skipped/failed/extra}。</p>
 *
 * <p><b>幂等</b>：
 * <ul>
 *   <li>{@code run_id} 非空：MySQL {@code INSERT ... ON DUPLICATE KEY UPDATE}，唯一键
 *       {@code uk_task_plan_steps_run_order} 兜住重复投递；</li>
 *   <li>{@code run_id} 为 null（legacy）：MySQL 唯一键对 NULL 不判重，改为
 *       {@code UPDATE ... WHERE run_id IS NULL} 命中则就地更新、未命中再 INSERT。
 *       该路径与 R-07 之前的 {@code task_steps.run_id=NULL} 历史行同一语义。</li>
 * </ul>
 * 响应 {@code upserted} 是本次处理的步骤行数（重放同批仍相同），不取 affected rows
 * （{@code ON DUPLICATE KEY UPDATE} 在值未变化时 affected rows 可能为 0）。</p>
 */
@Service
public class PlanProgressCallbackService {

    private static final Logger log = LoggerFactory.getLogger(PlanProgressCallbackService.class);

    /** {@code task_plan_steps.status} 白名单（与 TaskServiceImpl 读路径一致）。 */
    static final Set<String> PLAN_STEP_STATUSES =
            Set.of("pending", "done", "skipped", "failed", "extra");

    /** 单次上报步骤上限（与契约 maxItems 一致，避免一条回调撑爆事务）。 */
    static final int MAX_STEPS = 200;

    /** {@code task_plan_steps.description} 为 VARCHAR(500)。 */
    static final int DESCRIPTION_MAX_CHARS = 500;

    /** {@code task_plan_steps.tool} 为 VARCHAR(50)。 */
    static final int TOOL_MAX_CHARS = 50;

    /** {@code task_plan_steps.run_id} 为 VARCHAR(36)。 */
    static final int RUN_ID_MAX_CHARS = 36;

    /** 非空 run_id：唯一键幂等 upsert。 */
    static final String UPSERT_SQL =
            "INSERT INTO task_plan_steps"
                    + " (task_id, run_id, step_order, description, tool, status, evidence_step_order, updated_at)"
                    + " VALUES (?, ?, ?, ?, ?, ?, ?, NOW())"
                    + " ON DUPLICATE KEY UPDATE"
                    + " description = VALUES(description),"
                    + " tool = VALUES(tool),"
                    + " status = VALUES(status),"
                    + " evidence_step_order = VALUES(evidence_step_order),"
                    + " updated_at = NOW()";

    /** legacy（run_id IS NULL）：先更新（唯一键对 NULL 不判重）。 */
    static final String LEGACY_UPDATE_SQL =
            "UPDATE task_plan_steps"
                    + " SET description = ?, tool = ?, status = ?, evidence_step_order = ?, updated_at = NOW()"
                    + " WHERE task_id = ? AND run_id IS NULL AND step_order = ?";

    /** legacy（run_id IS NULL）：更新 0 行时插入。 */
    static final String LEGACY_INSERT_SQL =
            "INSERT INTO task_plan_steps"
                    + " (task_id, run_id, step_order, description, tool, status, evidence_step_order, updated_at)"
                    + " VALUES (?, NULL, ?, ?, ?, ?, ?, NOW())";

    private final TaskMapper taskMapper;

    private final JdbcTemplate jdbcTemplate;

    private final ObjectMapper objectMapper;

    public PlanProgressCallbackService(TaskMapper taskMapper,
                                       JdbcTemplate jdbcTemplate,
                                       ObjectMapper objectMapper) {
        this.taskMapper = taskMapper;
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
    }

    /**
     * 幂等 upsert 一批计划执行对账状态。
     *
     * @param taskId  任务 ID（路径参数，必须存在）
     * @param request 对账上报体
     * @return {@code {task_id, run_id, upserted}}
     * @throws BusinessException 参数/状态/order 非法或任务不存在（40001）
     */
    @Transactional
    public CallbackTaskPlanProgressResponse upsertPlanProgress(Long taskId,
                                                               CallbackTaskPlanProgressRequest request) {
        if (taskId == null) {
            throw invalid("task_id 不能为空");
        }
        if (request == null || request.getSteps() == null) {
            throw invalid("请求体不能为空");
        }
        if (request.getSteps().size() > MAX_STEPS) {
            throw invalid("steps 最多 " + MAX_STEPS + " 条");
        }
        Task task = taskMapper.selectById(taskId);
        if (task == null) {
            throw invalid("任务不存在（task_id=" + taskId + "）");
        }
        String runId = normalizeRunId(request.getRunId());
        List<CallbackTaskPlanProgressRequest.Step> steps = request.getSteps();
        if (steps.isEmpty()) {
            return new CallbackTaskPlanProgressResponse(taskId, runId, 0);
        }

        // 仅在确有缺省描述/工具时才解析 tasks.plan_steps（失败按无计划处理，不伪造）
        Map<Integer, TaskPlanStep> planIndex = needsPlanFallback(steps) ? loadPlanIndex(task) : Map.of();
        // 先整批校验/归一化，再写库：任何一条非法都不产生半批写入（不依赖事务代理也能自洽）
        Set<Integer> seenOrders = new HashSet<>();
        List<Row> rows = new ArrayList<>(steps.size());
        for (CallbackTaskPlanProgressRequest.Step step : steps) {
            if (step == null) {
                throw invalid("step 不能为空项");
            }
            Integer order = step.getOrder();
            if (order == null || order < 1) {
                throw invalid("order 必须为不小于 1 的整数");
            }
            if (!seenOrders.add(order)) {
                throw invalid("同一请求内 order 不得重复：" + order);
            }
            String status = normalizeStatus(step.getStatus());
            Integer evidenceStepOrder = step.getEvidenceStepOrder();
            if (evidenceStepOrder != null && evidenceStepOrder < 1) {
                throw invalid("evidence_step_order 必须为不小于 1 的整数");
            }
            TaskPlanStep planStep = planIndex.get(order);
            rows.add(new Row(order,
                    resolveDescription(step.getDescription(), planStep),
                    resolveTool(step.getTool(), planStep),
                    status,
                    evidenceStepOrder));
        }

        int upserted = 0;
        for (Row row : rows) {
            upsertOne(taskId, runId, row);
            upserted++;
        }
        log.info("回调落库 task_plan_steps: task_id={} run_id={} upserted={}",
                taskId, runId, upserted);
        return new CallbackTaskPlanProgressResponse(taskId, runId, upserted);
    }

    /** 单行 upsert：非空 run_id 走唯一键 upsert；legacy 先更新、未命中再插入。 */
    private void upsertOne(Long taskId, String runId, Row row) {
        if (runId != null) {
            jdbcTemplate.update(UPSERT_SQL, taskId, runId, row.order(), row.description(),
                    row.tool(), row.status(), row.evidenceStepOrder());
            return;
        }
        int updated = jdbcTemplate.update(LEGACY_UPDATE_SQL, row.description(), row.tool(),
                row.status(), row.evidenceStepOrder(), taskId, row.order());
        if (updated > 0) {
            return;
        }
        jdbcTemplate.update(LEGACY_INSERT_SQL, taskId, row.order(), row.description(),
                row.tool(), row.status(), row.evidenceStepOrder());
    }

    /** 校验/回退后的单行待写数据。 */
    private record Row(int order, String description, String tool, String status,
                       Integer evidenceStepOrder) {
    }

    /** run_id 归一化：空白 → null（legacy）；超长拒绝（不截断冒充另一轮 run）。 */
    private String normalizeRunId(String runId) {
        if (!StringUtils.hasText(runId)) {
            return null;
        }
        String trimmed = runId.trim();
        if (trimmed.length() > RUN_ID_MAX_CHARS) {
            throw invalid("run_id 最长 " + RUN_ID_MAX_CHARS + " 字符");
        }
        return trimmed;
    }

    /** status 白名单归一化（trim 后必须命中，否则 40001）。 */
    private String normalizeStatus(String status) {
        if (!StringUtils.hasText(status)) {
            throw invalid("status 不能为空");
        }
        String normalized = status.trim();
        if (!PLAN_STEP_STATUSES.contains(normalized)) {
            throw invalid("status 取值非法：" + normalized
                    + "（允许 pending/done/skipped/failed/extra）");
        }
        return normalized;
    }

    /** 请求中是否存在缺省（空）描述或工具，决定是否需要读 tasks.plan_steps。 */
    private static boolean needsPlanFallback(List<CallbackTaskPlanProgressRequest.Step> steps) {
        for (CallbackTaskPlanProgressRequest.Step step : steps) {
            if (step != null && (!StringUtils.hasText(step.getDescription())
                    || !StringUtils.hasText(step.getTool()))) {
                return true;
            }
        }
        return false;
    }

    /**
     * 解析 {@code tasks.plan_steps} 为 order → 计划步骤索引。
     *
     * <p>解析失败按无计划处理（WARN），返回空 Map —— 不伪造描述/工具。</p>
     */
    private Map<Integer, TaskPlanStep> loadPlanIndex(Task task) {
        if (!StringUtils.hasText(task.getPlanSteps())) {
            return Map.of();
        }
        try {
            TaskPlanStep[] array = objectMapper.readValue(task.getPlanSteps(), TaskPlanStep[].class);
            Map<Integer, TaskPlanStep> index = new HashMap<>();
            for (int i = 0; i < array.length; i++) {
                TaskPlanStep planStep = array[i];
                if (planStep == null) {
                    continue;
                }
                Integer order = planStep.order() == null ? i + 1 : planStep.order();
                index.putIfAbsent(order, planStep);
            }
            return index;
        } catch (RuntimeException e) {
            log.warn("任务计划步骤反序列化失败，对账描述/工具按空值回退：task_id={}", task.getId());
            return Map.of();
        }
    }

    /**
     * 描述回退：请求值 → {@code tasks.plan_steps} 同 order 的值 → 空串。
     *
     * <p>请求值显式超长 → 40001；计划回退值超长时按列宽截断并 WARN（计划本身由其他
     * 入口约束，不能因一条历史脏计划让对账永远失败）。</p>
     */
    private String resolveDescription(String requested, TaskPlanStep planStep) {
        if (StringUtils.hasText(requested)) {
            String trimmed = requested.trim();
            if (trimmed.length() > DESCRIPTION_MAX_CHARS) {
                throw invalid("description 最长 " + DESCRIPTION_MAX_CHARS + " 字符");
            }
            return trimmed;
        }
        if (planStep != null && StringUtils.hasText(planStep.description())) {
            return clamp(planStep.description().trim(), DESCRIPTION_MAX_CHARS, "plan_steps.description");
        }
        return "";
    }

    /** 工具回退：请求值 → {@code tasks.plan_steps} 同 order 的值 → 空串。 */
    private String resolveTool(String requested, TaskPlanStep planStep) {
        if (StringUtils.hasText(requested)) {
            String trimmed = requested.trim();
            if (trimmed.length() > TOOL_MAX_CHARS) {
                throw invalid("tool 最长 " + TOOL_MAX_CHARS + " 字符");
            }
            return trimmed;
        }
        if (planStep != null && StringUtils.hasText(planStep.tool())) {
            return clamp(planStep.tool().trim(), TOOL_MAX_CHARS, "plan_steps.tool");
        }
        return "";
    }

    /** 按列宽截断历史回退值（不用于请求值；请求值超长已拒绝）。 */
    private static String clamp(String value, int maxChars, String source) {
        if (value.length() <= maxChars) {
            return value;
        }
        log.warn("{} 超长（{} > {}），按列宽截断后落对账表", source, value.length(), maxChars);
        return value.substring(0, maxChars);
    }

    private static BusinessException invalid(String message) {
        return new BusinessException(ResultCode.PARAM_INVALID, "计划对账回调参数非法：" + message);
    }
}