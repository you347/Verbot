package com.verbot.task.service;

import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;

/**
 * 任务阶段派生（P5/V6，闭合 F5「没有注意力预算」的前端投影面）。
 *
 * <p>阶段是**纯函数派生、不落库**（{@code AGENT-EXECUTION-SPEC.md} §5.2、附录 C）：
 * 输入只有 {@code tasks.status} + {@code task_runs} + 心跳，任何时刻都能重算，不会撒谎。
 * 因此不新增数据库列，也不把阶段写回 {@code tasks}。</p>
 *
 * <p>七条顺序（第一条命中即返回，顺序不得调整）：</p>
 * <ol>
 *   <li>{@code status in (done, cancelled, error)} → {@code ended}</li>
 *   <li>{@code status=waiting_input} 且有未撤销 Mandate → {@code person/answer}</li>
 *   <li>{@code status=retrying} 或（无 running run 且 status in created/planning）→ {@code working/queued}</li>
 *   <li>有 running run 且心跳新鲜 → {@code working}</li>
 *   <li>有 running run 但心跳超时 → {@code person/recovery}</li>
 *   <li>{@code status=executing} 但无 running run → {@code person/recovery}</li>
 *   <li>其他 → {@code idle}</li>
 * </ol>
 *
 * <p>「有 running run」严格只认 {@code task_runs.state='running'}；{@code pending} 的 run 不算
 * running，但在规则 3 之外不改变终态判定。心跳新鲜阈值复用 run 看门狗配置
 * {@code verbot.task.run-watchdog.stale-seconds}（默认 90s），基准为
 * {@code COALESCE(heartbeat_at, started_at, created_at)}。</p>
 *
 * <p>批量派生（列表页）用两次查询取本页任务的 active run 与未撤销 Mandate，避免 N+1；
 * 详情页走单条派生。</p>
 */
@Service
public class TaskStageService {

    public static final String STAGE_ENDED = "ended";

    public static final String STAGE_PERSON_ANSWER = "person/answer";

    /** AA-18：运行中安全暂停，等用户恢复。 */
    public static final String STAGE_PERSON_PAUSED = "person/paused";

    public static final String STAGE_WORKING_QUEUED = "working/queued";

    public static final String STAGE_WORKING = "working";

    public static final String STAGE_PERSON_RECOVERY = "person/recovery";

    public static final String STAGE_IDLE = "idle";

    private static final Set<String> ENDED_STATUSES = Set.of("done", "cancelled", "error");

    private static final Set<String> QUEUED_STATUSES = Set.of("created", "planning");

    private static final String STATUS_WAITING_INPUT = "waiting_input";

    private static final String STATUS_PAUSED = "paused";

    private static final String STATUS_EXECUTING = "executing";

    private static final String STATUS_RETRYING = "retrying";

    private static final String RUN_STATE_RUNNING = "running";

    private final TaskRunService taskRunService;

    private final TaskMandateService taskMandateService;

    private final JdbcTemplate jdbcTemplate;

    @Value("${verbot.task.run-watchdog.stale-seconds:90}")
    private int staleSeconds = 90;

    public TaskStageService(TaskRunService taskRunService,
                            TaskMandateService taskMandateService,
                            JdbcTemplate jdbcTemplate) {
        this.taskRunService = taskRunService;
        this.taskMandateService = taskMandateService;
        this.jdbcTemplate = jdbcTemplate;
    }

    /** 详情页单条派生：自行加载 active run 与 Mandate。 */
    public String derive(Task task) {
        if (task == null) {
            return STAGE_IDLE;
        }
        Long taskId = task.getId();
        TaskRun activeRun = taskId == null ? null : taskRunService.findActiveRun(taskId);
        TaskMandateService.Mandate mandate = taskId == null ? null : taskMandateService.findByTaskId(taskId);
        return derive(task, activeRun, mandate != null && mandate.active());
    }

    /**
     * 纯规则派生（调用方已备好 active run 与 Mandate 有效性）。
     *
     * @param activeRun    {@code pending/running} 的 run；无则 {@code null}
     * @param mandateActive 是否存在**未撤销**的 Mandate
     */
    public String derive(Task task, TaskRun activeRun, boolean mandateActive) {
        if (task == null) {
            return STAGE_IDLE;
        }
        String status = task.getStatus();
        // 1) 终态
        if (status != null && ENDED_STATUSES.contains(status)) {
            return STAGE_ENDED;
        }
        // 2) 等人（仅当仍持有有效授权，撤销后不再显示「待你确认」）
        if (STATUS_WAITING_INPUT.equals(status) && mandateActive) {
            return STAGE_PERSON_ANSWER;
        }
        // AA-18：暂停由用户恢复，不是执行失联；优先级高于 running/heartbeat 判定。
        if (STATUS_PAUSED.equals(status)) {
            return STAGE_PERSON_PAUSED;
        }
        boolean hasRunningRun = activeRun != null && RUN_STATE_RUNNING.equals(activeRun.getState());
        // 3) 排队
        if (STATUS_RETRYING.equals(status)
                || (!hasRunningRun && status != null && QUEUED_STATUSES.contains(status))) {
            return STAGE_WORKING_QUEUED;
        }
        // 4)/5) 有 running run：看心跳
        if (hasRunningRun) {
            return isHeartbeatFresh(activeRun) ? STAGE_WORKING : STAGE_PERSON_RECOVERY;
        }
        // 6) 声称执行中但运行实例已不在
        if (STATUS_EXECUTING.equals(status)) {
            return STAGE_PERSON_RECOVERY;
        }
        // 7) 其他
        return STAGE_IDLE;
    }

    /**
     * 列表页批量派生：两次查询取本页任务的 active run 与未撤销 Mandate，再逐条套用同一规则。
     *
     * @return {@code task_id -> stage}；空列表返回空 Map
     */
    public Map<Long, String> deriveBatch(List<Task> tasks) {
        if (tasks == null || tasks.isEmpty()) {
            return Map.of();
        }
        List<Long> taskIds = tasks.stream()
                .filter(Objects::nonNull)
                .map(Task::getId)
                .filter(Objects::nonNull)
                .distinct()
                .toList();
        if (taskIds.isEmpty()) {
            return Map.of();
        }
        Map<Long, TaskRun> activeRuns = loadActiveRuns(taskIds);
        Set<Long> activeMandateTaskIds = loadActiveMandateTaskIds(taskIds);

        Map<Long, String> stages = new LinkedHashMap<>();
        for (Task task : tasks) {
            if (task == null || task.getId() == null) {
                continue;
            }
            stages.put(task.getId(), derive(task, activeRuns.get(task.getId()),
                    activeMandateTaskIds.contains(task.getId())));
        }
        return stages;
    }

    /** 心跳新鲜度：{@code COALESCE(heartbeat_at, started_at, created_at)} ≥ now - staleSeconds。 */
    public boolean isHeartbeatFresh(TaskRun run) {
        if (run == null) {
            return false;
        }
        LocalDateTime basis = run.getHeartbeatAt() != null
                ? run.getHeartbeatAt()
                : (run.getStartedAt() != null ? run.getStartedAt() : run.getCreatedAt());
        if (basis == null) {
            return false;
        }
        LocalDateTime cutoff = LocalDateTime.now().minusSeconds(Math.max(1, staleSeconds));
        return !basis.isBefore(cutoff);
    }

    private Map<Long, TaskRun> loadActiveRuns(List<Long> taskIds) {
        String placeholders = String.join(",", Collections.nCopies(taskIds.size(), "?"));
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT task_id, run_id, state, attempt_no, started_at, heartbeat_at, created_at"
                        + " FROM task_runs"
                        + " WHERE task_id IN (" + placeholders + ")"
                        + "   AND state IN ('pending','running')"
                        + " ORDER BY task_id, attempt_no DESC",
                taskIds.toArray());
        Map<Long, TaskRun> runs = new HashMap<>();
        for (Map<String, Object> row : rows) {
            Long taskId = ((Number) row.get("task_id")).longValue();
            // 每个 task 只取 attempt_no 最大的那条（SQL 已按 DESC 排序）
            if (runs.containsKey(taskId)) {
                continue;
            }
            TaskRun run = new TaskRun();
            run.setTaskId(taskId);
            run.setRunId(row.get("run_id") == null ? null : String.valueOf(row.get("run_id")));
            run.setState(row.get("state") == null ? null : String.valueOf(row.get("state")));
            Object attempt = row.get("attempt_no");
            run.setAttemptNo(attempt == null ? null : ((Number) attempt).intValue());
            run.setStartedAt(toLocalDateTime(row.get("started_at")));
            run.setHeartbeatAt(toLocalDateTime(row.get("heartbeat_at")));
            run.setCreatedAt(toLocalDateTime(row.get("created_at")));
            runs.put(taskId, run);
        }
        return runs;
    }

    private Set<Long> loadActiveMandateTaskIds(List<Long> taskIds) {
        String placeholders = String.join(",", Collections.nCopies(taskIds.size(), "?"));
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT task_id FROM task_mandates"
                        + " WHERE task_id IN (" + placeholders + ")"
                        + "   AND revoked_at IS NULL",
                taskIds.toArray());
        Set<Long> ids = new HashSet<>();
        for (Map<String, Object> row : rows) {
            Object taskId = row.get("task_id");
            if (taskId != null) {
                ids.add(((Number) taskId).longValue());
            }
        }
        return ids;
    }

    private LocalDateTime toLocalDateTime(Object value) {
        if (value == null) {
            return null;
        }
        if (value instanceof LocalDateTime dateTime) {
            return dateTime;
        }
        if (value instanceof Timestamp timestamp) {
            return timestamp.toLocalDateTime();
        }
        return null;
    }
}
