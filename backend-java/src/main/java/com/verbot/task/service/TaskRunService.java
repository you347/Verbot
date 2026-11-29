package com.verbot.task.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.service.EventStore;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskRunMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/**
 * 任务运行实例服务（P5/V2，闭合 F2「运行态有两套真源」）。
 *
 * <p>职责：把 {@code task_runs} 作为运行态唯一真源。Python 不直接写本表，只通过回调
 * （{@code callbackTaskStatus} 携带 {@code run_id}）与心跳端点上报，由本服务落库。</p>
 *
 * <p>一致性：同一 {@code task_id} 最多一个 {@code pending/running} 的 active run。
 * {@link #startRun(Task)} 在事务内先 {@code SELECT ... FOR UPDATE} 锁 {@code tasks} 行，
 * 再检查 active run 与 {@code attempt_no}，避免并发派发产生两个 active run。</p>
 *
 * <p>边界：本服务主要写 {@code task_runs} 与 {@code task_events}，不参与常规的状态投影
 * （归 TaskServiceImpl / V6）；唯一例外是 {@link #sweepStaleRuns(int)}：失联 run 收口后，
 * 若任务已无任何 {@code pending/running} run 且仍为 {@code executing}，把它收敛为
 * {@code error}，使其进入已有的人工出口（retry）。事件写入用 {@link JdbcTemplate} +
 * JSON 字符串，避免引入 JSON TypeHandler。</p>
 */
@Service
public class TaskRunService {

    private static final Logger log = LoggerFactory.getLogger(TaskRunService.class);

    public static final String STATE_PENDING = "pending";

    public static final String STATE_RUNNING = "running";

    public static final String STATE_ENDED = "ended";

    private static final String ENDED_REASON_RESTARTED = "restarted";

    /** 单轮失联扫描最多处理的 run 数（P5/R4：避免积压时一轮扫描过长、持锁过久）。 */
    private static final int MAX_SWEEP_BATCH = 200;

    private static final String EVENT_DISPATCHED = "dispatched";

    private static final String EVENT_RUN_STARTED = "run_started";

    private static final String EVENT_REPORTED = "reported";

    private static final String EVENT_RUN_ENDED = "run_ended";

    private static final String EVENT_QUEUED = "queued";

    private final TaskRunMapper taskRunMapper;

    private final JdbcTemplate jdbcTemplate;

    /** 派发并发槽（P5/V5）：run 进入终态时归还。 */
    private final TaskDispatchLimiter taskDispatchLimiter;

    /** canonical 事件写入（WB-3b）：与 run 业务写入同一事务，事件失败即整体回滚。 */
    private final EventStore eventStore;

    public TaskRunService(TaskRunMapper taskRunMapper, JdbcTemplate jdbcTemplate,
                          TaskDispatchLimiter taskDispatchLimiter, EventStore eventStore) {
        this.taskRunMapper = taskRunMapper;
        this.jdbcTemplate = jdbcTemplate;
        this.taskDispatchLimiter = taskDispatchLimiter;
        this.eventStore = eventStore;
    }

    /**
     * 为一次派发创建 run（{@code state='pending'}）。
     *
     * <p>事务内先锁 {@code tasks} 行再检查 active run：同一任务的并发派发被串行化；
     * 已存在 {@code pending/running} 的 run 时抛出业务异常（由调用方拒绝重复派发）。</p>
     *
     * @return 新建的 run（含 {@code runId}）
     */
    @Transactional
    public TaskRun startRun(Task task) {
        if (task == null || task.getId() == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "任务不存在，无法创建运行实例");
        }
        Long taskId = task.getId();
        // 锁任务行：把「查 active run + 取 MAX(attempt_no) + 插入」串行化
        jdbcTemplate.queryForList("SELECT id FROM tasks WHERE id = ? FOR UPDATE", Long.class, taskId);

        TaskRun active = findActiveRun(taskId);
        if (active != null) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "任务已有进行中的运行（run_id=" + active.getRunId() + "），请勿重复派发");
        }

        Long maxAttempt = jdbcTemplate.queryForObject(
                "SELECT COALESCE(MAX(attempt_no), 0) FROM task_runs WHERE task_id = ?",
                Long.class, taskId);
        int attemptNo = (maxAttempt == null ? 0 : maxAttempt.intValue()) + 1;

        LocalDateTime now = LocalDateTime.now();
        TaskRun run = new TaskRun();
        run.setRunId(UUID.randomUUID().toString());
        run.setTaskId(taskId);
        run.setAttemptNo(attemptNo);
        run.setState(STATE_PENDING);
        run.setCreatedAt(now);
        run.setUpdatedAt(now);
        taskRunMapper.insert(run);
        applyAutonomyTrace(task, run);

        writeEvent(taskId, run.getRunId(), EVENT_DISPATCHED,
                "{\"attempt_no\":" + attemptNo + "}", "system");
        log.info("创建 task_run：task_id={} run_id={} attempt_no={}", taskId, run.getRunId(), attemptNo);
        return run;
    }

    /**
     * 团队父任务 run（R-10J）：确保父任务存在可承载心跳的 active run，已存在则复用。
     *
     * <p><b>为什么</b>：团队执行只调度既有成员 run，父任务本身不走普通派发；但看门狗按
     * run 心跳判定失联（{@code task_runs.heartbeat_at}）。没有 run 行时 Python 的父任务
     * 心跳无处落库，成员全部终态后的汇总期会被 {@code tasks.updated_at} 误判超时。</p>
     *
     * <p><b>不占并发槽</b>：本方法<b>不</b>调用 {@link TaskDispatchLimiter#tryAcquire}；
     * {@link TaskDispatchLimiter#rebuildFromActiveRuns()} 也排除「有子任务的父任务」，
     * 重启后不会给团队父任务回填槽位（团队只调度成员，父任务按设计不占槽）。</p>
     *
     * <p><b>幂等</b>：重复/并发启动团队执行复用同一 active run，不新增 attempt。</p>
     */
    @Transactional
    public TaskRun ensureTeamParentRun(Task parent) {
        if (parent == null || parent.getId() == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "任务不存在，无法创建团队父 run");
        }
        // 先锁任务行再读 active run：REPEATABLE READ 下普通 SELECT 可能读不到并发事务
        // 刚提交的 run（首次读建立的快照早于对方提交），导致重复插入 attempt=1 冲突。
        // 当前读（FOR UPDATE）后建立的快照一定能看到对方的 run。
        jdbcTemplate.queryForList("SELECT id FROM tasks WHERE id = ? FOR UPDATE", Long.class,
                parent.getId());
        TaskRun active = findActiveRun(parent.getId());
        if (active != null) {
            return active;
        }
        try {
            return startRun(parent);
        } catch (BusinessException | DuplicateKeyException ex) {
            // 并发启动（双击/重试）时另一请求已建 run：复用，不把幂等冲突升级为失败
            TaskRun concurrent = findActiveRun(parent.getId());
            if (concurrent != null) {
                return concurrent;
            }
            throw ex;
        }
    }

    /**
     * 自主任务来源继承：优先目标当前任务绑定，其次同任务历史 run。
     * 无槽排队时首次 startRun 也能写入 goal_id，重试不依赖 launcher 再次回填。
     */
    private void applyAutonomyTrace(Task task, TaskRun run) {
        if (task.getUserId() == null) {
            return;
        }
        Long goalId;
        String triggerType;
        String autonomyLevel;
        List<Map<String, Object>> bound = jdbcTemplate.queryForList(
                "SELECT id AS goal_id, autonomy_level FROM agent_goals"
                        + " WHERE current_task_id = ? AND user_id = ? LIMIT 1",
                task.getId(), task.getUserId());
        if (!bound.isEmpty()) {
            goalId = asLong(bound.get(0).get("goal_id"));
            triggerType = "autonomy";
            autonomyLevel = asText(bound.get(0).get("autonomy_level"));
        } else {
            List<Map<String, Object>> previous = jdbcTemplate.queryForList(
                    "SELECT goal_id, trigger_type, autonomy_level FROM task_runs"
                            + " WHERE task_id = ? AND goal_id IS NOT NULL"
                            + " ORDER BY attempt_no DESC, id DESC LIMIT 1",
                    task.getId());
            if (previous.isEmpty()) {
                return;
            }
            goalId = asLong(previous.get(0).get("goal_id"));
            triggerType = asText(previous.get(0).get("trigger_type"));
            autonomyLevel = asText(previous.get(0).get("autonomy_level"));
        }
        if (goalId == null) {
            return;
        }
        run.setGoalId(goalId);
        run.setTriggerType(triggerType);
        run.setAutonomyLevel(autonomyLevel);
        jdbcTemplate.update(
                "UPDATE task_runs SET goal_id = ?, trigger_type = ?, autonomy_level = ?,"
                        + " updated_at = NOW() WHERE run_id = ?",
                goalId, triggerType, autonomyLevel, run.getRunId());
    }

    private static Long asLong(Object value) {
        if (value instanceof Number number) {
            return number.longValue();
        }
        if (value instanceof String text && StringUtils.hasText(text)) {
            try {
                return Long.parseLong(text.trim());
            } catch (NumberFormatException ignored) {
                return null;
            }
        }
        return null;
    }

    private static String asText(Object value) {
        if (value == null) {
            return null;
        }
        String text = value.toString().trim();
        return text.isEmpty() ? null : text;
    }

    /** run 进入 running：补 {@code started_at}，首次进入时写 {@code task_events(run_started)}。 */
    @Transactional
    public void markRunning(String runId, LocalDateTime at) {
        if (!StringUtils.hasText(runId)) {
            return;
        }
        TaskRun run = findRun(runId);
        if (run == null) {
            log.warn("markRunning 未找到 run：run_id={}", runId);
            return;
        }
        LocalDateTime ts = at == null ? LocalDateTime.now() : at;
        int rows = jdbcTemplate.update(
                "UPDATE task_runs SET state = 'running',"
                        + " started_at = COALESCE(started_at, ?), updated_at = NOW()"
                        + " WHERE run_id = ? AND state IN ('pending','running')",
                ts, runId);
        if (rows > 0 && !STATE_RUNNING.equals(run.getState())) {
            writeEvent(run.getTaskId(), runId, EVENT_RUN_STARTED, "{\"state\":\"running\"}", "python");
        }
    }

    /**
     * run 收口为 {@code ended}。
     *
     * @param endedReason   completed/error/cancelled/restarted/revoked
     * @param reportStatus  run 的最后一次报告状态（可为空）
     * @param summary       结果/错误摘要（可为空）
     */
    @Transactional
    public void markEnded(String runId, String endedReason, String reportStatus, String summary) {
        if (!StringUtils.hasText(runId)) {
            return;
        }
        TaskRun run = findRun(runId);
        if (run == null) {
            log.warn("markEnded 未找到 run：run_id={}", runId);
            return;
        }
        int rows = jdbcTemplate.update(
                "UPDATE task_runs SET state = 'ended', ended_reason = ?,"
                        + " ended_at = COALESCE(ended_at, NOW()),"
                        + " report_status = COALESCE(?, report_status),"
                        + " report_summary = COALESCE(?, report_summary),"
                        + " report_at = NOW(), updated_at = NOW()"
                        + " WHERE run_id = ? AND state <> 'ended'",
                endedReason, reportStatus, summary, runId);
        if (rows > 0) {
            writeEvent(run.getTaskId(), runId, EVENT_RUN_ENDED,
                    "{\"ended_reason\":\"" + endedReason + "\"}", "python");
            // P5/V5：run 真正进入终态才归还并发槽（幂等，未知 taskId 为 no-op）
            taskDispatchLimiter.release(run.getTaskId());
        }
    }

    /**
     * 记录一次「无槽排队」（P5/V5）。
     *
     * <p>{@code task_events(queued)} 是排队的唯一真源：定时扫描器据此找补位对象，
     * payload 区分新任务（{@code {"reason":"no_slot"}}）与重试排队（{@code {"retry":true}}）。</p>
     */
    @Transactional
    public void recordQueued(Long taskId, String payload) {
        if (taskId == null) {
            return;
        }
        writeEvent(taskId, null, EVENT_QUEUED, payload, "system");
    }

    /** 记录 run 的最近一次状态报告（{@code report_*}），并写 {@code task_events(reported)}。 */
    @Transactional
    public void recordReport(String runId, String reportStatus, String summary) {
        recordReport(runId, reportStatus, summary, null);
    }

    /**
     * 记录 run 的最近一次状态报告（带回调 {@code request_id}）。
     *
     * <p>{@code request_id} 参与 canonical 事件幂等键（{@code callback:task_status:{request_id}}）：
     * 同一次回调重试只记一次；新的 request_id 是一次新的报告（历史保留）。</p>
     */
    @Transactional
    public void recordReport(String runId, String reportStatus, String summary, String requestId) {
        if (!StringUtils.hasText(runId)) {
            return;
        }
        TaskRun run = findRun(runId);
        if (run == null) {
            log.warn("recordReport 未找到 run：run_id={}", runId);
            return;
        }
        int rows = jdbcTemplate.update(
                "UPDATE task_runs SET report_status = ?, report_summary = ?,"
                        + " report_at = NOW(), updated_at = NOW() WHERE run_id = ?",
                reportStatus, summary, runId);
        if (rows > 0) {
            writeEvent(run.getTaskId(), runId, EVENT_REPORTED,
                    "{\"status\":\"" + reportStatus + "\"}", "python", requestId);
        }
    }

    /**
     * 心跳：更新 {@code heartbeat_at}/{@code host}；run 仍为 {@code pending} 时置 running 并补
     * {@code started_at}，同时写一条 {@code task_events(run_started)}。
     *
     * <p>之所以在这里补 {@code run_started}：Python 可能先发心跳、后发首个 {@code task_status}
     * 回调；心跳把 state 改成 running 后，{@link #markRunning(String, LocalDateTime)} 看到旧
     * state 已是 running 便不再写事件，会导致该 run 永远没有 run_started。两个方法都以
     * 「旧 state」为判断依据，正常时序下不会重复写。</p>
     *
     * <p><b>时钟（P5/R4）</b>：{@code heartbeat_at}/{@code started_at} 一律取服务端
     * {@code NOW()}，客户端上报的 {@code at} 只用于日志与偏差排查、不参与失联判定。
     * 此前直接落库客户端时间，跨机器时钟偏差会误杀活 run（客户端慢）或放过死 run（客户端快）。</p>
     *
     * @param at 客户端上报的心跳时间，可为 {@code null}；仅记录，不落库
     * @return {@code true}=run 存在且心跳已接受（含「已结束的 run 收到迟到心跳」）；
     *         {@code false}=run 不存在（调用方据此返回 404）
     */
    @Transactional
    public boolean heartbeat(Long taskId, String runId, LocalDateTime at, String host) {
        if (taskId == null || !StringUtils.hasText(runId)) {
            return false;
        }
        String trimmedRunId = runId.trim();
        TaskRun run = findByRunIdAndTaskId(trimmedRunId, taskId);
        boolean wasPending = run != null && STATE_PENDING.equals(run.getState());
        // 注意：MySQL 单表 UPDATE 的 SET 从左到右求值，started_at 必须在 state 之前引用 state
        int rows = jdbcTemplate.update(
                "UPDATE task_runs SET"
                        + " started_at = CASE WHEN state = 'pending' THEN COALESCE(started_at, NOW()) ELSE started_at END,"
                        + " state = CASE WHEN state = 'pending' THEN 'running' ELSE state END,"
                        + " heartbeat_at = NOW(), host = COALESCE(?, host), updated_at = NOW()"
                        + " WHERE run_id = ? AND task_id = ? AND state IN ('pending','running')",
                host, trimmedRunId, taskId);
        if (rows > 0) {
            if (wasPending) {
                writeEvent(taskId, trimmedRunId, EVENT_RUN_STARTED,
                        "{\"state\":\"running\"}", "python");
            }
            if (at != null) {
                log.debug("心跳按服务端时钟落库：task_id={} run_id={} client_at={}",
                        taskId, trimmedRunId, at);
            }
            return true;
        }
        Integer exists = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM task_runs WHERE run_id = ? AND task_id = ?",
                Integer.class, trimmedRunId, taskId);
        if (exists != null && exists > 0) {
            // run 已结束：心跳迟到，保持幂等（契约未定义 409，返回 200 但不复活 run）
            log.info("run 已结束，忽略迟到心跳：task_id={} run_id={}", taskId, trimmedRunId);
            return true;
        }
        return false;
    }

    /**
     * 回填自主任务追溯字段（K2-TRIGGER，additive）：只写最近一次 run 的
     * {@code goal_id/trigger_type/autonomy_level}，<b>不改状态机</b>、不动 state/heartbeat 等列。
     *
     * <p>自主任务可能因并发槽用尽而只建任务、不建 run：此时 UPDATE 影响 0 行，属正常 no-op。
     * 追溯信息缺失不影响任务执行，由调用方 best-effort 记录日志。</p>
     *
     * @return 受影响行数（1=已回填；0=该任务尚无 run）
     */
    @Transactional
    public int annotateLatestRun(Long taskId, Long goalId, String triggerType,
                                 String autonomyLevel) {
        if (taskId == null || goalId == null) {
            return 0;
        }
        return jdbcTemplate.update(
                "UPDATE task_runs SET goal_id = ?, trigger_type = ?, autonomy_level = ?,"
                        + " updated_at = NOW() WHERE task_id = ?"
                        + " ORDER BY attempt_no DESC, id DESC LIMIT 1",
                goalId, triggerType, autonomyLevel, taskId);
    }

    /** 当前 active run（{@code pending/running}）；无则 {@code null}。 */
    public TaskRun findActiveRun(Long taskId) {
        if (taskId == null) {
            return null;
        }
        return taskRunMapper.selectOne(Wrappers.<TaskRun>lambdaQuery()
                .eq(TaskRun::getTaskId, taskId)
                .in(TaskRun::getState, STATE_PENDING, STATE_RUNNING)
                .orderByDesc(TaskRun::getAttemptNo)
                .last("LIMIT 1"));
    }

    /** 按 run_id + task_id 精确查找（回调校验归属用）。 */
    public TaskRun findByRunIdAndTaskId(String runId, Long taskId) {
        if (!StringUtils.hasText(runId) || taskId == null) {
            return null;
        }
        return taskRunMapper.selectOne(Wrappers.<TaskRun>lambdaQuery()
                .eq(TaskRun::getRunId, runId.trim())
                .eq(TaskRun::getTaskId, taskId)
                .last("LIMIT 1"));
    }

    /**
     * 失联扫描：收口两类 run，均置 {@code ended/restarted} 并写
     * {@code task_events(run_ended, {"ended_reason":"restarted","from_state":"..."})}：
     * <ul>
     *   <li>{@code state='running'} 且 {@code COALESCE(heartbeat_at, started_at, created_at)}
     *       早于阈值（心跳为 NULL 时用 started_at/created_at 兜底，避免「首次心跳前被杀」
     *       的 run 因 SQL NULL 比较永不命中）；</li>
     *   <li>{@code state='pending'} 且 {@code COALESCE(heartbeat_at, started_at, created_at)}
     *       早于阈值（正常为 created_at）。</li>
     * </ul>
     *
     * <p><b>偏差说明（对规格「只扫 running」的安全扩展）</b>：{@code startRun} 提交后、
     * 状态更新/首次心跳前进程崩溃会留下 pending run；{@code findActiveRun} 把 pending 视为
     * active，若不清扫会永久拒绝 execute/retry。故本方法把「超时的 pending」也视为失联。
     * 已在 V2-J 验收记录中标注为偏差。</p>
     *
     * <p><b>任务收敛（D3）</b>：每条 run 成功收口并归还并发槽后，若该任务已没有其它
     * {@code pending/running} 的 run，且 {@code tasks.status='executing'}，则把任务置为
     * {@code error}，使其可走 {@code POST /api/v1/tasks/{id}/retry} 的人工出口。
     * 只收敛 {@code executing}；{@code waiting_input}/{@code cancelled}/{@code error} 等
     * 状态一律不覆盖，仍有 active run 的任务也不动。</p>
     *
     * <p><b>子任务排队豁免（D4）</b>：supervisor 在下发时即为每个子任务预建 {@code pending}
     * run，而子任务按批次串行执行，排队可能远超 90s。只要其父任务仍有 {@code pending/running}
     * 的 run（说明父编排进程仍在心跳），该子任务的 pending run 就视为「等待调度」而非失联，
     * 本轮跳过；父 run 被收口后，子任务 run 才会在后续扫描轮次中按常规判定。</p>
     *
     * <p><b>TOCTOU 与时钟（P5/R4）</b>：阈值在<b>扫描开始时</b>取一次服务端 {@code NOW()}
     * （与心跳落库同一时钟源），SELECT 与收口 UPDATE 共用；UPDATE 自身再带一次时间条件，
     * 因此「SELECT 之后、UPDATE 之前到达的心跳」会让 UPDATE 命中 0 行，run 保持存活。
     * 单轮最多处理 {@value #MAX_SWEEP_BATCH} 条，且逐条 try/catch——单条失败只记日志，
     * 不回滚整轮、不中断后续收口。</p>
     *
     * @return 本轮收口的 run 数
     */
    @Transactional
    public int sweepStaleRuns(int staleSeconds) {
        int seconds = Math.max(1, staleSeconds);
        // 服务端时钟阈值：整个扫描轮次固定不变（UPDATE 内不再重新计算 NOW()）
        Timestamp cutoff = jdbcTemplate.queryForObject(
                "SELECT DATE_SUB(NOW(), INTERVAL ? SECOND)",
                (rs, rowNum) -> rs.getTimestamp(1), seconds);
        List<Map<String, Object>> stale = jdbcTemplate.queryForList(
                "SELECT run_id, task_id, state FROM task_runs"
                        + " WHERE state IN ('running','pending')"
                        + "   AND COALESCE(heartbeat_at, started_at, created_at) < ?"
                        + " ORDER BY created_at ASC"
                        + " LIMIT " + MAX_SWEEP_BATCH,
                cutoff);
        int swept = 0;
        for (Map<String, Object> row : stale) {
            String runId = String.valueOf(row.get("run_id"));
            long taskId = ((Number) row.get("task_id")).longValue();
            String fromState = String.valueOf(row.get("state"));
            // P5/D4：排队中的子任务 pending run 由父 run 的存活状态兜底，不按 created_at 判失联
            if (STATE_PENDING.equals(fromState) && hasActiveParentRun(taskId)) {
                log.debug("子任务 run 仍在父任务调度中，跳过收口：task_id={} run_id={}", taskId, runId);
                continue;
            }
            try {
                int updated = jdbcTemplate.update(
                        "UPDATE task_runs SET state = 'ended', ended_reason = ?,"
                                + " ended_at = NOW(), updated_at = NOW()"
                                + " WHERE run_id = ? AND state = ?"
                                + "   AND COALESCE(heartbeat_at, started_at, created_at) < ?",
                        ENDED_REASON_RESTARTED, runId, fromState, cutoff);
                if (updated < 1) {
                    log.debug("run 在扫描后已收到心跳或已收口，本轮跳过：task_id={} run_id={}",
                            taskId, runId);
                    continue;
                }
                // P5/V5：先归还并发槽再写事件——事件写失败也不留下槽位泄漏
                taskDispatchLimiter.release(taskId);
                writeEvent(taskId, runId, EVENT_RUN_ENDED,
                        "{\"ended_reason\":\"" + ENDED_REASON_RESTARTED
                                + "\",\"from_state\":\"" + fromState + "\"}", "system");
                log.warn("失联 run 已收口：task_id={} run_id={} from_state={} 阈值={}s",
                        taskId, runId, fromState, seconds);
                convergeTaskAfterRunSwept(taskId, runId);
                swept++;
            } catch (RuntimeException ex) {
                // 单条失败不影响本轮其它 run 的收口，也未回滚已成功收口的记录
                log.warn("收口失联 run 失败，跳过：task_id={} run_id={}", taskId, runId, ex);
            }
        }
        return swept;
    }

    /**
     * 失联 run 收口后收敛任务（D3）：无任何 active run 且仍为 {@code executing} 时置 {@code error}。
     *
     * <p>只覆盖 {@code executing}：{@code waiting_input} 等状态由人工/回调推进，不得被扫描器改写；
     * 若还有其它 active run（并发派发遗留），保持原状。</p>
     */
    private void convergeTaskAfterRunSwept(long taskId, String runId) {
        Integer active = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM task_runs WHERE task_id = ? AND state IN ('pending','running')",
                Integer.class, taskId);
        if (active == null || active > 0) {
            return;
        }
        int rows = jdbcTemplate.update(
                "UPDATE tasks SET status = 'error', updated_at = NOW()"
                        + " WHERE id = ? AND status = 'executing'",
                taskId);
        if (rows > 0) {
            log.warn("任务收敛为 error：task_id={} run_id={} 原因=run 失联且无其它 active run",
                    taskId, runId);
        }
    }

    /**
     * 子任务是否仍在父任务调度中（D4）：父任务存在 {@code pending/running} 的 run 即为是。
     *
     * <p>用于给「排队中的子任务 pending run」豁免 {@link #sweepStaleRuns(int)} 的 90s 判定：
     * supervisor 下发时预建子任务 run，子任务按批次串行执行，排队时长可远超阈值。
     * 父 run 一旦被收口（Python 失联），子任务 run 自然失去豁免，在后续扫描轮次中按常规收口。</p>
     */
    private boolean hasActiveParentRun(long taskId) {
        Integer count = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM task_runs pr"
                        + " JOIN tasks c ON c.parent_task_id = pr.task_id"
                        + " WHERE c.id = ? AND pr.state IN ('pending','running')",
                Integer.class, taskId);
        return count != null && count > 0;
    }

    private TaskRun findRun(String runId) {
        return taskRunMapper.selectOne(Wrappers.<TaskRun>lambdaQuery()
                .eq(TaskRun::getRunId, runId.trim())
                .last("LIMIT 1"));
    }

    /**
     * 追加一条 {@code task_events}（只追加，不修改）。
     *
     * <p>WB-3b：改为经 {@link EventStore} 写 canonical envelope（event_id/stream_id/
     * stream_seq/session/user/agent/correlation/schema_version/occurred_at），
     * <b>event_type 字符串保持不变</b>，且与 run 业务写入同一事务（事件失败 → 整体回滚）。</p>
     */
    private void writeEvent(Long taskId, String runId, String eventType, String payload, String actor) {
        writeEvent(taskId, runId, eventType, payload, actor, null);
    }

    /**
     * 写事件（带 correlation_id）。
     *
     * <p>幂等键只在有稳定 occurrence 键时生成：{@code dispatched/run_started/run_ended}
     * 按 run 唯一；{@code reported} 按回调 request_id（否则不生成，避免同 run 同状态
     * 的多次报告被误吸）；{@code queued} 可重复发生，不生成 event_id（幂等由扫描器/
     * callback_dedup 负责），只写 envelope。</p>
     */
    private void writeEvent(Long taskId, String runId, String eventType, String payload,
                            String actor, String correlationId) {
        String semanticKey = switch (eventType) {
            case EVENT_DISPATCHED -> "task:" + taskId + ":run:" + runId + ":dispatched";
            case EVENT_RUN_STARTED -> "task:" + taskId + ":run:" + runId + ":started";
            case EVENT_RUN_ENDED -> "task:" + taskId + ":run:" + runId + ":ended";
            case EVENT_REPORTED -> correlationId == null || correlationId.isBlank()
                    ? null : "callback:task_status:" + correlationId;
            default -> null;
        };
        eventStore.appendBusinessEvent(new EventStore.BusinessEvent(
                taskId, runId, eventType, payload, actor, correlationId, semanticKey,
                LocalDateTime.now()));
    }
}
