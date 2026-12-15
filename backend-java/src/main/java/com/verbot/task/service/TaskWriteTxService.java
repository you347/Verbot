package com.verbot.task.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

/**
 * 任务写事务边界（P5/R1）。
 *
 * <p><b>为什么需要独立 Bean</b>：{@code TaskServiceImpl} 里原来把 {@code @Transactional}
 * 标在包私有方法上，再由同类 public 方法自调用。Spring 的代理被绕过，事务<b>从未生效</b>：
 * supervise 中途抛错时已插入的子任务行、Mandate、run 不会回滚；retry 的 retry_count
 * 与状态写入也不原子。</p>
 *
 * <p>本类只承载「必须原子提交的 DB 写入」，由 {@code TaskServiceImpl} 通过注入的代理调用。
 * 网络调用（Python 下发）一律留在事务之外：先提交落库，再下发；下发失败走显式补偿，
 * 不在长事务里跨 HTTP 持有 {@code tasks} 行锁。</p>
 */
@Service
public class TaskWriteTxService {

    private static final Logger log = LoggerFactory.getLogger(TaskWriteTxService.class);

    private static final String STATUS_EXECUTING = "executing";

    private static final String STATUS_ERROR = "error";

    private static final String STATUS_CANCELLED = "cancelled";

    private static final String STATUS_RETRYING = "retrying";

    private static final Set<String> TERMINAL_STATUSES = TaskStateMachine.TERMINAL_STATUSES;

    /** 非终态集合：停止等「收口」类迁移只允许从这些状态出发（P5/R7）。 */
    private static final Set<String> ACTIVE_STATUSES = TaskStateMachine.ACTIVE_STATUSES;

    /** 占用「单 Agent 并发 ≤1」的任务状态 SQL（与 TaskDelegateService.ACTIVE_STATUS_SQL 同口径）。 */
    private static final String ACTIVE_STATUS_SQL =
            "('created','planning','executing','waiting_input','retrying','paused')";

    /** 撤销后允许被收敛的非终态（P5/R2）。 */
    private static final Set<String> REVOKE_CONVERGE_STATUSES = ACTIVE_STATUSES;

    private static final String EVENT_REVOKED_CONVERGED = "revoked_converged";

    /** 重复编排收口旧子任务 run 的 ended_reason（P5/B8；不新增任务状态枚举）。 */
    private static final String ENDED_REASON_SUPERSEDED = "superseded";

    private final TaskMapper taskMapper;

    private final TaskRunService taskRunService;

    private final TaskMandateService taskMandateService;

    private final TaskDispatchLimiter taskDispatchLimiter;

    private final JdbcTemplate jdbcTemplate;

    /** 可观测指标（可选注入：单测直接 new 时不依赖 Spring 容器）。 */
    @Autowired(required = false)
    private MeterRegistry meterRegistry;

    private final Map<String, Counter> transitionCounters = new ConcurrentHashMap<>();

    public TaskWriteTxService(TaskMapper taskMapper,
                              TaskRunService taskRunService,
                              TaskMandateService taskMandateService,
                              TaskDispatchLimiter taskDispatchLimiter,
                              JdbcTemplate jdbcTemplate) {
        this.taskMapper = taskMapper;
        this.taskRunService = taskRunService;
        this.taskMandateService = taskMandateService;
        this.taskDispatchLimiter = taskDispatchLimiter;
        this.jdbcTemplate = jdbcTemplate;
    }

    /**
     * 记录一次任务状态迁移（结构化日志 + 指标），非法迁移仅告警不阻断兜底收敛，
     * 便于线上按 task_id 追溯「谁在什么路径把任务推到了哪个状态」。
     */
    private void recordTransition(Long taskId, String from, String to, String source, boolean applied) {
        boolean unexpected = applied && from != null && !TaskStateMachine.canTransition(from, to);
        String result = !applied ? "rejected" : (unexpected ? "unexpected" : "applied");
        if (unexpected) {
            log.warn("task_state_transition task_id={} from={} to={} source={} result={}",
                    taskId, from, to, source, result);
        } else if (applied) {
            log.info("task_state_transition task_id={} from={} to={} source={} result={}",
                    taskId, from, to, source, result);
        } else {
            log.debug("task_state_transition task_id={} from={} to={} source={} result={}",
                    taskId, from, to, source, result);
        }
        if (meterRegistry != null) {
            String fromTag = from == null ? "unknown" : from;
            String toTag = to == null ? "unknown" : to;
            String key = fromTag + "->" + toTag + ":" + source + ":" + result;
            transitionCounters.computeIfAbsent(key, ignored -> Counter.builder("verbot_task_state_transitions_total")
                    .description("任务状态迁移次数")
                    .tags("from", fromTag, "to", toTag, "source", source, "result", result)
                    .register(meterRegistry)).increment();
        }
    }

    /** 派发准备结果：run 已建、任务已置 executing，可供事务外下发使用。 */
    public record DispatchPreparation(String runId) {
    }

    /** 编排准备结果：父 run + 子任务行/子 run 均已提交。 */
    public record SupervisePreparation(String parentRunId,
                                       List<Long> childTaskIds,
                                       List<String> childRunIds) {
    }

    /** delegate 准备结果：子任务行 + 收窄 Mandate + 子 run 均已提交（WB-8/WB-10）。 */
    public record DelegatePreparation(long childTaskId,
                                      String runId,
                                      long mandateId,
                                      String policyVersion) {
    }

    /**
     * 建 run 并把任务置 executing（同一事务）。
     *
     * <p>条件更新失败（任务已被 stop/回调收口）时直接抛错回滚，刚建的 run 与
     * {@code task_events(dispatched)} 一并撤销，不留 pending 的 active run。</p>
     */
    @Transactional
    public DispatchPreparation prepareDispatch(Task task, long userId) {
        return prepareDispatchInternal(task, userId, LocalDateTime.now());
    }

    /**
     * 重试派发：retry_count+1、状态 retrying 与建 run、置 executing 在同一事务内完成，
     * 避免只写了一半 retry_count 的不一致状态。
     * <p>{@code expectedStatus} 非空时带前置状态条件（排队补位只接受 {@code error}）；
     * 条件不满足说明状态被并发修改，本事务未写任何行，返回 {@code null} 由调用方放弃本轮派发。</p>
     */
    @Transactional
    public DispatchPreparation prepareRetry(Task task, long userId, int retryCount, String expectedStatus) {
        String fromStatus = task.getStatus();
        if (fromStatus != null && !TaskStateMachine.canTransition(fromStatus, STATUS_RETRYING)) {
            recordTransition(task.getId(), fromStatus, STATUS_RETRYING, "retry", false);
            throw new BusinessException(ResultCode.PARAM_INVALID, "当前任务状态不允许重试");
        }
        LocalDateTime now = LocalDateTime.now();
        var update = Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, task.getId())
                .eq(Task::getUserId, userId);
        if (expectedStatus != null) {
            update.eq(Task::getStatus, expectedStatus);
        }
        update.set(Task::getRetryCount, retryCount)
                .set(Task::getStatus, STATUS_RETRYING)
                .set(Task::getErrorMessage, null)
                .set(Task::getUpdatedAt, now);
        int updated = taskMapper.update(null, update);
        if (updated < 1) {
            recordTransition(task.getId(), fromStatus, STATUS_RETRYING, "retry", false);
            return null;
        }
        recordTransition(task.getId(), fromStatus, STATUS_RETRYING, "retry", true);
        task.setRetryCount(retryCount);
        return prepareDispatchInternal(task, userId, now);
    }

    private DispatchPreparation prepareDispatchInternal(Task task, long userId, LocalDateTime now) {
        String fromStatus = task.getStatus();
        if (fromStatus != null && !TaskStateMachine.canTransition(fromStatus, STATUS_EXECUTING)) {
            recordTransition(task.getId(), fromStatus, STATUS_EXECUTING, "dispatch", false);
            throw new BusinessException(ResultCode.PARAM_INVALID, "当前任务状态不允许下发执行");
        }
        // startRun 内部锁 tasks 行并拒绝重复派发；失败抛错 → 本事务整体回滚
        TaskRun run = taskRunService.startRun(task);
        int updated = taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, task.getId())
                .eq(Task::getUserId, userId)
                .notIn(Task::getStatus, TERMINAL_STATUSES)
                .set(Task::getStatus, STATUS_EXECUTING)
                .set(Task::getStartedAt, task.getStartedAt() != null ? task.getStartedAt() : now)
                .set(Task::getUpdatedAt, now));
        if (updated < 1) {
            // 并发收口（stop/回调先到）：抛错回滚，run 不会残留
            recordTransition(task.getId(), fromStatus, STATUS_EXECUTING, "dispatch", false);
            throw new BusinessException(ResultCode.PARAM_INVALID, "任务已结束，无法下发执行");
        }
        recordTransition(task.getId(), fromStatus, STATUS_EXECUTING, "dispatch", true);
        return new DispatchPreparation(run.getRunId());
    }

    /** 下发失败补偿：run 收口 error + 任务置 error（独立事务，幂等）。 */
    @Transactional
    public void failDispatch(long taskId, long userId, String runId, String message) {
        taskRunService.markEnded(runId, "error", STATUS_ERROR, message);
        int updated = taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .set(Task::getStatus, STATUS_ERROR)
                .set(Task::getErrorMessage, message)
                .set(Task::getUpdatedAt, LocalDateTime.now()));
        recordTransition(taskId, STATUS_EXECUTING, STATUS_ERROR, "dispatch_failure", updated > 0);
    }

    /**
     * 编排准备：父 run、每个子任务行 + Mandate + 子 run、父任务 executing 一次提交。
     *
     * <p>{@code children} 由调用方在事务外完成校验与组装；插入后 id 会回填到同一批对象上，
     * 同时按入参顺序返回 id 与 run_id 供装配 descriptor。</p>
     *
     * <p><b>槽位</b>（P5/B1；P5/B10 改为 DB 行级许可）：supervisor 与单 Agent 一样受并发上限约束，
     * 由父任务占 1 槽，子 run 不占槽（与配额只统计顶层任务的口径一致）。占不到槽时在写任何行
     * 之前直接失败；槽写入在 {@link TaskDispatchLimiter} 的独立事务中提交，调用方事务回滚
     * 不会撤销许可，因此本次新占的槽要显式归还（父任务原本已持槽则保留）。</p>
     *
     * <p><b>重复编排</b>（P5/B8）：{@code startRun(parent)} 成功后、写入新一批之前，先收口
     * 同一父任务上一批子任务——active run 以 {@code ended_reason='superseded'} 结束，
     * 非终态子任务行收敛为 {@code cancelled}（行保留，不物理删除）。只动子任务：父任务槽位
     * 与父 run 不受影响；父任务仍有 active run 时 {@code startRun} 会先失败，不会误收口
     * 正在执行的批次。</p>
     */
    @Transactional
    public SupervisePreparation prepareSupervise(Task parent, long userId, List<Task> children) {
        boolean acquiredHere = !taskDispatchLimiter.isHeld(parent.getId());
        if (!taskDispatchLimiter.tryAcquire(parent.getId(), userId)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "并发执行已满，请稍后重试");
        }
        try {
            LocalDateTime now = LocalDateTime.now();
            TaskRun parentRun = taskRunService.startRun(parent);
            // P5/B8：旧批次必须先于新一批插入收口，否则父任务下会累积活跃子任务/run
            supersedePreviousChildren(parent.getId(), now);
            List<Long> childTaskIds = new ArrayList<>(children.size());
            List<String> childRunIds = new ArrayList<>(children.size());
            for (Task child : children) {
                taskMapper.insert(child);
                // 子任务也是独立执行单位：Python 执行前会校验其 Mandate
                taskMandateService.issue(child);
                childRunIds.add(taskRunService.startRun(child).getRunId());
                childTaskIds.add(child.getId());
            }
            taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                    .eq(Task::getId, parent.getId())
                    .eq(Task::getUserId, userId)
                    .set(Task::getStatus, STATUS_EXECUTING)
                    .set(Task::getStartedAt, parent.getStartedAt() != null ? parent.getStartedAt() : now)
                    .set(Task::getUpdatedAt, now));
            return new SupervisePreparation(parentRun.getRunId(), childTaskIds, childRunIds);
        } catch (RuntimeException ex) {
            if (acquiredHere) {
                taskDispatchLimiter.release(parent.getId());
            }
            throw ex;
        }
    }

    /**
     * delegate 准备（WB-8 / L1-C3）：父状态 + 子配额复查、子任务行、收窄 Mandate、子 run
     * 在**同一事务**内提交；任一步失败整体回滚，不留半套数据。
     *
     * <p>与 {@link #prepareSupervise} 的差异：</p>
     * <ul>
     *   <li>不新开父 run、不占父槽、不收口旧批次——父任务已在执行中，delegate 只加一个子任务；</li>
     *   <li>子 Mandate 使用调用方传入的**收窄工具集**（父 mandate ∩ 子 agent 技能 ∩ allowlist），
     *       而不是子 Agent 的全量绑定技能（D7：只收紧）；</li>
     *   <li>父行用 {@code SELECT ... FOR UPDATE} 锁住后再数子任务，避免并发 delegate 突破上限。</li>
     * </ul>
     *
     * <p>事务内只重做「结构性 + 配额」检查（父存在/未软删、嵌套深度、子任务上限）；
     * 预算/超时/工具交集/Agent 归属在事务外先校验（读取同一父行，见
     * {@link TaskDelegateService}）。</p>
     *
     * @throws DelegateRejectedException 父不存在/已删除（{@code parent_not_found}）、
     *                                   父本身是子任务（{@code depth_limit}）、
     *                                   子任务已达上限（{@code children_limit}）、
     *                                   收窄工具集为空（{@code no_effective_tools}，D7 fail-closed）
     */
    @Transactional
    public DelegatePreparation prepareDelegate(Task parent, long userId, Task child,
                                               List<String> allowedTools, int maxChildren) {
        if (parent == null || parent.getId() == null) {
            throw new DelegateRejectedException("parent_not_found", "父任务不存在");
        }
        // D7 双保险：交集为空不得签发空授权（空集在 Python 侧无法区分「未收紧」，会放大权限）。
        if (allowedTools == null || allowedTools.isEmpty()) {
            throw new DelegateRejectedException("no_effective_tools",
                    "父授权、子 Agent 技能与派发 allowlist 的交集为空");
        }
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT id, parent_task_id, is_deleted FROM tasks WHERE id = ? FOR UPDATE",
                parent.getId());
        if (rows.isEmpty()) {
            throw new DelegateRejectedException("parent_not_found", "父任务不存在");
        }
        Map<String, Object> row = rows.get(0);
        Object deleted = row.get("is_deleted");
        if (deleted instanceof Number number && number.intValue() != 0) {
            throw new DelegateRejectedException("parent_not_found", "父任务已删除");
        }
        if (row.get("parent_task_id") != null) {
            throw new DelegateRejectedException("depth_limit", "嵌套深度超过上限（子任务不得再派发）");
        }
        Long existing = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM tasks WHERE parent_task_id = ? AND is_deleted = 0",
                Long.class, parent.getId());
        if (existing != null && existing >= maxChildren) {
            throw new DelegateRejectedException("children_limit",
                    "单父任务子任务数已达上限（" + maxChildren + "）");
        }
        // WB-13：持父行锁后再查一次「同一 Agent 活跃子任务」，关闭并发派发绕过
        // 「单 Agent 在父下并发 ≤1」的竞态（复用既有 DB 计数，不新增并发器）。
        if (child.getAgentId() != null) {
            Long sameAgentActive = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM tasks WHERE parent_task_id = ? AND agent_id = ?"
                            + " AND is_deleted = 0 AND status IN " + ACTIVE_STATUS_SQL,
                    Long.class, parent.getId(), child.getAgentId());
            if (sameAgentActive != null && sameAgentActive > 0) {
                throw new DelegateRejectedException("agent_busy",
                        "同一 Agent 在该父任务下已有运行中的子任务");
            }
        }
        taskMapper.insert(child);
        // 子任务也是独立执行单位：签发**收窄**授权（与子任务行/子 run 同一事务）
        TaskMandateService.Mandate mandate = taskMandateService.issueScoped(child, allowedTools);
        String runId = taskRunService.startRun(child).getRunId();
        log.info("delegate 已建子任务：parent_id={} child_id={} agent_id={} run_id={} tools={}",
                parent.getId(), child.getId(), child.getAgentId(), runId,
                allowedTools == null ? 0 : allowedTools.size());
        return new DelegatePreparation(child.getId(), runId, mandate.id(), mandate.policyVersion());
    }

    /**
     * 收口同一父任务上一批子任务（P5/B8）。
     *
     * <p>旧子任务的 {@code pending/running} run 以 {@code ended_reason='superseded'} 结束；
     * 旧子任务行保留（不物理删除），非终态收敛为 {@code cancelled}，避免父任务下同时存在
     * 两批活跃子任务。只动子任务：父任务槽位与父 run 不受影响，子任务从未持槽，
     * {@code markEnded} 里的 {@code release} 对它们是无副作用的 DB DELETE。</p>
     */
    private void supersedePreviousChildren(long parentId, LocalDateTime now) {
        List<Long> childIds = jdbcTemplate.queryForList(
                "SELECT id FROM tasks WHERE parent_task_id = ?", Long.class, parentId);
        if (childIds.isEmpty()) {
            // 首次编排：没有旧批次，不产生额外 UPDATE（也保持既有调用方断言稳定）
            return;
        }
        List<String> activeRunIds = jdbcTemplate.queryForList(
                "SELECT r.run_id FROM task_runs r JOIN tasks c ON c.id = r.task_id"
                        + " WHERE c.parent_task_id = ? AND r.state IN ('pending','running')",
                String.class, parentId);
        for (String runId : activeRunIds) {
            taskRunService.markEnded(runId, ENDED_REASON_SUPERSEDED, null,
                    "superseded by a new supervise batch");
        }
        int converged = taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getParentTaskId, parentId)
                .notIn(Task::getStatus, TERMINAL_STATUSES)
                .set(Task::getStatus, STATUS_CANCELLED)
                .set(Task::getCompletedAt, now)
                .set(Task::getUpdatedAt, now));
        if (!activeRunIds.isEmpty() || converged > 0) {
            log.info("重复编排收口旧子任务：parent_id={} 结束 run={} 收敛任务={}",
                    parentId, activeRunIds.size(), converged);
        }
    }

    /** 编排下发失败补偿：父子 run 全部收口 error，父任务置 error（独立事务，幂等）。 */
    @Transactional
    public void failSupervise(long parentId, long userId, String parentRunId, List<String> childRunIds) {
        taskRunService.markEnded(parentRunId, "error", STATUS_ERROR, "supervisor dispatch failed");
        for (String childRunId : childRunIds) {
            taskRunService.markEnded(childRunId, "error", STATUS_ERROR, "supervisor dispatch failed");
        }
        taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, parentId)
                .eq(Task::getUserId, userId)
                .set(Task::getStatus, STATUS_ERROR)
                .set(Task::getUpdatedAt, LocalDateTime.now()));
    }

    /**
     * 记录停止请求（R-07）：进入 stop 即写 {@code stop_requested_at}。
     *
     * <p>只写"已请求"，不触碰 {@code stop_confirmed_at}：确认必须等 Python 明确回执后
     * 由 {@link #cancelTaskWithStop} 写入，避免把"已发起"伪装成"已停止"。</p>
     *
     * @return true = 已写入；false = 任务已不在可停止状态（由调用方按 CAS 失败处理）
     */
    @Transactional
    public boolean recordStopRequested(long taskId, long userId, LocalDateTime requestedAt) {
        int updated = taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .eq(Task::getIsDeleted, 0)
                .in(Task::getStatus, ACTIVE_STATUSES)
                .set(Task::getStopRequestedAt, requestedAt)
                .set(Task::getUpdatedAt, requestedAt));
        return updated > 0;
    }

    /**
     * 停止收口（R-07）：在既有 canceled 收口语义上，按 Python 的真实结果写
     * {@code stop_confirmed_at} / {@code stop_error}。
     *
     * <p>两者互斥：只有调用成功才传 {@code stopConfirmedAt}；调用异常只传
     * {@code stopError}（且仍按既有 best-effort 语义把本地状态收口为 cancelled，
     * 不新增"假成功"状态）。{@code null} 表示本次没有该结果，对应列保持原值。</p>
     *
     * <p>P5/R7：条件更新仍限定在非终态，任务已被并发回调推进到终态时返回
     * {@code false}，不写任何行、不收口 run。</p>
     */
    @Transactional
    public boolean cancelTaskWithStop(long taskId, long userId, LocalDateTime now,
                                      LocalDateTime stopConfirmedAt, String stopError) {
        var update = Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .in(Task::getStatus, ACTIVE_STATUSES)
                .set(Task::getStatus, STATUS_CANCELLED)
                .set(Task::getCompletedAt, now)
                .set(Task::getUpdatedAt, now);
        if (stopConfirmedAt != null) {
            update.set(Task::getStopConfirmedAt, stopConfirmedAt);
        }
        if (stopError != null) {
            update.set(Task::getStopError, stopError);
        }
        int updated = taskMapper.update(null, update);
        if (updated < 1) {
            recordTransition(taskId, null, STATUS_CANCELLED, "stop_with_confirm", false);
            return false;
        }
        recordTransition(taskId, null, STATUS_CANCELLED, "stop_with_confirm", true);
        TaskRun activeRun = taskRunService.findActiveRun(taskId);
        if (activeRun != null) {
            taskRunService.markEnded(activeRun.getRunId(), "cancelled", null, "用户停止任务");
        }
        return true;
    }

    /**
     * 停止收口：任务置 cancelled + active run 立即 markEnded（归还并发槽），同一事务。
     *
     * <p>P5/R7：状态迁移改为条件更新，只有任务仍未终态时才写库；返回 {@code false} 表示
     * 任务已被并发推进到终态（例如刚回调 done），此时不写任何行、也不收口 run。</p>
     *
     * @return true = 已停止；false = 任务已终态，本次未写库
     */
    @Transactional
    public boolean cancelTask(long taskId, long userId, LocalDateTime now) {
        return cancelTask(taskId, userId, now, "用户停止任务");
    }

    /**
     * 停止收口（可定制 run 收口原因，P5/R9 删除复用）。
     *
     * @param runEndReason run 收口明细（{@code ended_reason} 仍固定为 {@code cancelled}），
     *                     用于区分「用户停止」与「任务删除」等渠道
     */
    @Transactional
    public boolean cancelTask(long taskId, long userId, LocalDateTime now, String runEndReason) {
        int updated = taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .in(Task::getStatus, ACTIVE_STATUSES)
                .set(Task::getStatus, STATUS_CANCELLED)
                .set(Task::getCompletedAt, now)
                .set(Task::getUpdatedAt, now));
        if (updated < 1) {
            recordTransition(taskId, null, STATUS_CANCELLED, "cancel", false);
            return false;
        }
        recordTransition(taskId, null, STATUS_CANCELLED, "cancel", true);
        TaskRun activeRun = taskRunService.findActiveRun(taskId);
        if (activeRun != null) {
            taskRunService.markEnded(activeRun.getRunId(), "cancelled", null, runEndReason);
        }
        return true;
    }

    /**
     * 软删除 + 运行态收口（P5/R9，Backlog B2）：置 {@code is_deleted=1}；任务仍未终态时
     * 一并置 {@code cancelled} 并收口 active run（归还并发槽），同一事务。
     *
     * <p>原实现只写 {@code is_deleted}，删除正在执行的任务会留下 active run：Python 心跳
     * 持续续命，失联扫描永远收不到它，并发槽被永久占用。收口复用 {@link #cancelTask} 的
     * 条件写与 run 收口语义（同一事务内调用，不再单独开代理）。</p>
     *
     * @return true = 本次删除生效；false = 任务已被删除（幂等，不重复收口）
     */
    @Transactional
    public boolean deleteTask(long taskId, long userId) {
        int updated = taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .eq(Task::getIsDeleted, 0)
                .set(Task::getIsDeleted, 1)
                .set(Task::getUpdatedAt, LocalDateTime.now()));
        if (updated < 1) {
            return false;
        }
        cancelTask(taskId, userId, LocalDateTime.now(), "任务已删除，执行中止");
        return true;
    }

    /**
     * 条件状态推进（P5/R7）：仅当当前状态在 {@code fromStatuses} 内时才写入目标状态。
     *
     * @return true = 已写入；false = 状态已被并发修改（本次不写库）
     */
    @Transactional
    public boolean advanceStatus(long taskId, long userId, String targetStatus, Set<String> fromStatuses) {
        int updated = taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .in(Task::getStatus, fromStatuses)
                .set(Task::getStatus, targetStatus)
                .set(Task::getUpdatedAt, LocalDateTime.now()));
        recordTransition(taskId, null, targetStatus, "advance_status", updated > 0);
        return updated > 0;
    }

    /**
     * 新建任务落库 + Mandate 签发，并把配额检查纳入同一事务（P5/R7）。
     *
     * <p>先用 {@code SELECT ... FOR UPDATE} 锁住 {@code agent_configs} 行：同一 Agent 的并发
     * create 在此串行化，后到的事务必须等前一个提交后才做 COUNT，避免「COUNT 后并发 INSERT」
     * 突破上限。锁的是主键行，范围最小，不影响其它 Agent。</p>
     *
     * <p>配额口径：只统计该 Agent 下的顶层任务（{@code parent_task_id IS NULL}），
     * supervise 子任务不计入。这是既有产品口径，P5/R7 复核后保留并在本处显式标注豁免。</p>
     *
     * @param task            已完成参数组装、尚未落库的任务
     * @param userId          归属用户（条件写入隔离）
     * @param maxTasksPerAgent 单 Agent 活跃任务上限
     * @return 签发的 Mandate；超限时抛 {@code PARAM_INVALID}（沿用既有错误码）
     */
    @Transactional
    public TaskMandateService.Mandate insertWithQuota(Task task, long userId, int maxTasksPerAgent) {
        jdbcTemplate.queryForList("SELECT id FROM agent_configs WHERE id = ? FOR UPDATE", task.getAgentId());
        Long active = taskMapper.selectCount(Wrappers.<Task>lambdaQuery()
                .eq(Task::getUserId, userId)
                .eq(Task::getAgentId, task.getAgentId())
                .isNull(Task::getParentTaskId)
                .notIn(Task::getStatus, TERMINAL_STATUSES));
        if (active != null && active >= maxTasksPerAgent) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "该 Agent 活跃任务数已达上限（" + maxTasksPerAgent + " 条），请等待现有任务结束后重试");
        }
        taskMapper.insert(task);
        return taskMandateService.issue(task);
    }

    /**
     * Mandate 撤销后的任务收敛（P5/R2）：任务置 error、收口 active run、写收敛事件；幂等。
     *
     * <p>授权已被重新签发（撤销字段复位）时直接返回 {@code false}，避免与用户 retry 竞态
     * 把刚开始的新执行打回 error。收口 run 只落 Java 真源（{@code ended_reason=revoked}），
     * 不调用 Python stop（T0-3b）；执行中的 Python 在安全点重校验后自行收尾。</p>
     *
     * <p>用 {@link Propagation#REQUIRES_NEW}：调用方可能在 {@code @Transactional}
     * 的 confirm/replyInput 中因 403 触发兜底收敛，外层随后回滚不能把收敛一起撤销。</p>
     *
     * @return true = 本次确实收敛；false = 状态已终态/授权已恢复/任务不属于该用户
     */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public boolean convergeRevokedTask(long taskId, long userId, String message) {
        TaskMandateService.Mandate mandate = taskMandateService.findByTaskId(taskId);
        if (mandate == null || mandate.active()) {
            return false;
        }
        LocalDateTime now = LocalDateTime.now();
        int updated = taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .in(Task::getStatus, REVOKE_CONVERGE_STATUSES)
                .set(Task::getStatus, STATUS_ERROR)
                .set(Task::getErrorMessage, message)
                .set(Task::getCompletedAt, now)
                .set(Task::getUpdatedAt, now));
        if (updated < 1) {
            recordTransition(taskId, null, STATUS_ERROR, "revoked", false);
            return false;
        }
        recordTransition(taskId, null, STATUS_ERROR, "revoked", true);
        TaskRun activeRun = taskRunService.findActiveRun(taskId);
        if (activeRun != null) {
            taskRunService.markEnded(activeRun.getRunId(), "revoked", STATUS_ERROR, message);
        }
        taskMandateService.writeEvent(taskId, EVENT_REVOKED_CONVERGED, Map.of("reason", message));
        return true;
    }

    /**
     * 超时补偿收口：任务已被条件更新为终态后，把仍处于 {@code pending/running} 的
     * active run 一并收口（写 run_ended 事件并归还并发槽），避免残留 run 持续占槽。
     *
     * <p>看门狗（stale 超时 / waiting_input TTL）在 CAS 成功后调用；尽力而为，失败只告警，
     * 不回滚已生效的任务状态（后续 sweepStaleRuns 仍会兜底收口失联 run）。</p>
     *
     * @param taskId       任务 id
     * @param endedReason  run 收口原因（如 {@code error}/{@code cancelled}）
     * @param reportStatus 回报状态（可为 null，取消类收口沿用既有口径）
     * @param message      收口摘要
     */
    public void closeActiveRunsForTask(long taskId, String endedReason, String reportStatus, String message) {
        try {
            TaskRun activeRun = taskRunService.findActiveRun(taskId);
            if (activeRun != null) {
                taskRunService.markEnded(activeRun.getRunId(), endedReason, reportStatus, message);
                log.info("超时补偿收口 active run：task_id={} run_id={} reason={}",
                        taskId, activeRun.getRunId(), endedReason);
            }
        } catch (RuntimeException ex) {
            log.warn("超时补偿收口 run 失败（不影响任务状态）：task_id={} err={}",
                    taskId, ex.getMessage());
        }
    }

    /** 计划步骤整体覆盖落库（含 R-02 计划 hash/版本，带乐观版本校验）。 */
    @Transactional
    public boolean savePlanSteps(long taskId, long userId, String planJson,
                                 String planHash, int expectedVersion) {
        int updated = taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .eq(Task::getIsDeleted, 0)
                .eq(Task::getPlanVersion, expectedVersion)
                .set(Task::getPlanSteps, planJson)
                .set(Task::getPlanHash, planHash)
                .set(Task::getPlanVersion, expectedVersion + 1)
                .set(Task::getUpdatedAt, LocalDateTime.now()));
        return updated > 0;
    }

    /**
     * 用户拒绝计划收口（R-02）：任务置 cancelled + error_message=user_rejected_plan，
     * 并收口 active run（DB-only，**不调用 Python stop**，避免丢失拒绝语义）。
     *
     * <p>条件更新只接受非终态；返回 {@code false} 表示状态已被并发推进，本次不写库。</p>
     *
     * @param errorMessage 拒绝审计文案（固定 {@code user_rejected_plan}，列宽足够）
     * @return true = 已收口；false = 任务已终态/不属于该用户
     */
    @Transactional
    public boolean rejectPlan(long taskId, long userId, String errorMessage) {
        LocalDateTime now = LocalDateTime.now();
        int updated = taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .eq(Task::getIsDeleted, 0)
                .in(Task::getStatus, ACTIVE_STATUSES)
                .set(Task::getStatus, STATUS_CANCELLED)
                .set(Task::getErrorMessage, errorMessage)
                .set(Task::getCompletedAt, now)
                .set(Task::getUpdatedAt, now));
        if (updated < 1) {
            recordTransition(taskId, null, STATUS_CANCELLED, "reject_plan", false);
            return false;
        }
        recordTransition(taskId, null, STATUS_CANCELLED, "reject_plan", true);
        TaskRun activeRun = taskRunService.findActiveRun(taskId);
        if (activeRun != null) {
            taskRunService.markEnded(activeRun.getRunId(), "cancelled", null, "用户拒绝计划");
        }
        return true;
    }
}