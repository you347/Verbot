package com.verbot.task.service;

import com.verbot.task.entity.Task;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * 存量任务授权补发（P5/V3；P5/B6 增加状态过滤）。
 *
 * <p>启动时扫描 {@code tasks.mandate_id IS NULL AND is_deleted = 0 AND 非终态} 的任务，逐条补发 Mandate：</p>
 * <ol>
 *   <li>{@code allowed_tools} 优先取该任务 {@code task_steps.tool_used} 的去重集合；</li>
 *   <li>集合为空时回退该 Agent 当前绑定且启用的技能编码（{@link TaskMandateService#loadBoundToolCodes}）；</li>
 *   <li>写入依赖唯一键 {@code uk_task_mandates_task} + {@code INSERT IGNORE} 幂等，
 *       已存在的授权只回填 {@code tasks.mandate_id}，不覆盖原 scope/policy。</li>
 * </ol>
 *
 * <p>状态口径：只补发未结束任务（{@code created/planning/executing/waiting_input/retrying}）；
 * 终态 {@code done/error/cancelled} 的历史任务不再签发无意义授权。单条补发处再次校验状态与
 * {@code mandate_id}，避免扫描后任务被并发收口时仍写入（P5/B6）。</p>
 *
 * <p>边界：逐条 try/catch，单条失败只记 warn，不阻断启动；不修改 {@code tasks.status}、
 * 不写运行态数据。</p>
 */
@Component
public class TaskMandateBackfillRunner implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TaskMandateBackfillRunner.class);

    /** 终态：不补发授权（P5/B6）。 */
    private static final String TERMINAL_STATUS_FILTER = "'done','cancelled','error'";

    private final TaskMandateService taskMandateService;

    private final JdbcTemplate jdbcTemplate;

    public TaskMandateBackfillRunner(TaskMandateService taskMandateService, JdbcTemplate jdbcTemplate) {
        this.taskMandateService = taskMandateService;
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(ApplicationArguments args) {
        List<Long> taskIds = jdbcTemplate.queryForList(
                "SELECT id FROM tasks WHERE mandate_id IS NULL AND is_deleted = 0"
                        + " AND status NOT IN (" + TERMINAL_STATUS_FILTER + ")",
                Long.class);
        if (taskIds == null || taskIds.isEmpty()) {
            return;
        }
        int filled = 0;
        int failed = 0;
        for (Long taskId : taskIds) {
            try {
                if (backfillTask(taskId)) {
                    filled++;
                }
            } catch (RuntimeException e) {
                failed++;
                log.warn("补发任务授权失败：task_id={}", taskId, e);
            }
        }
        log.info("任务授权存量补发完成：候选 {} 条，补发 {} 条，失败 {} 条", taskIds.size(), filled, failed);
    }

    /**
     * 为单个任务补发授权。
     *
     * <p>P5/B6：二次校验 {@code is_deleted=0}、{@code mandate_id IS NULL} 与非终态——
     * 扫描后任务若已被收口/删除，不再补发。</p>
     *
     * @return {@code true}=本次写入/回填了授权；{@code false}=任务已不存在、已删除、已终态或已有 mandate_id
     */
    public boolean backfillTask(long taskId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT id, user_id, agent_id, input_type, workspace_path FROM tasks"
                        + " WHERE id = ? AND mandate_id IS NULL AND is_deleted = 0"
                        + " AND status NOT IN (" + TERMINAL_STATUS_FILTER + ")",
                taskId);
        if (rows == null || rows.isEmpty()) {
            return false;
        }
        Map<String, Object> row = rows.get(0);
        Task task = new Task();
        task.setId(((Number) row.get("id")).longValue());
        task.setUserId(((Number) row.get("user_id")).longValue());
        task.setAgentId(((Number) row.get("agent_id")).longValue());
        task.setInputType(row.get("input_type") == null ? null : String.valueOf(row.get("input_type")));
        task.setWorkspacePath(row.get("workspace_path") == null ? null : String.valueOf(row.get("workspace_path")));

        List<String> tools = jdbcTemplate.queryForList(
                "SELECT DISTINCT tool_used FROM task_steps"
                        + " WHERE task_id = ? AND tool_used IS NOT NULL AND tool_used <> ''",
                String.class, taskId);
        if (tools == null || tools.isEmpty()) {
            tools = taskMandateService.loadBoundToolCodes(task.getAgentId());
        }
        return taskMandateService.ensureIssued(task, tools) != null;
    }
}
