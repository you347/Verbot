package com.verbot.task.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;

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

    private static final String STATUS_EXECUTING = "executing";

    private static final String STATUS_ERROR = "error";

    private static final String STATUS_CANCELLED = "cancelled";

    private static final String STATUS_RETRYING = "retrying";

    private static final Set<String> TERMINAL_STATUSES = Set.of("done", "cancelled", "error");

    /** 撤销后允许被收敛的非终态（P5/R2）。 */
    private static final Set<String> REVOKE_CONVERGE_STATUSES =
            Set.of("created", "planning", "executing", "waiting_input", "retrying");

    private static final String EVENT_REVOKED_CONVERGED = "revoked_converged";

    private final TaskMapper taskMapper;

    private final TaskRunService taskRunService;

    private final TaskMandateService taskMandateService;

    public TaskWriteTxService(TaskMapper taskMapper,
                              TaskRunService taskRunService,
                              TaskMandateService taskMandateService) {
        this.taskMapper = taskMapper;
        this.taskRunService = taskRunService;
        this.taskMandateService = taskMandateService;
    }

    /** 派发准备结果：run 已建、任务已置 executing，可供事务外下发使用。 */
    public record DispatchPreparation(String runId) {
    }

    /** 编排准备结果：父 run + 子任务行/子 run 均已提交。 */
    public record SupervisePreparation(String parentRunId,
                                       List<Long> childTaskIds,
                                       List<String> childRunIds) {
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
            return null;
        }
        task.setRetryCount(retryCount);
        return prepareDispatchInternal(task, userId, now);
    }

    private DispatchPreparation prepareDispatchInternal(Task task, long userId, LocalDateTime now) {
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
            throw new BusinessException(ResultCode.PARAM_INVALID, "任务已结束，无法下发执行");
        }
        return new DispatchPreparation(run.getRunId());
    }

    /** 下发失败补偿：run 收口 error + 任务置 error（独立事务，幂等）。 */
    @Transactional
    public void failDispatch(long taskId, long userId, String runId, String message) {
        taskRunService.markEnded(runId, "error", STATUS_ERROR, message);
        taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .set(Task::getStatus, STATUS_ERROR)
                .set(Task::getErrorMessage, message)
                .set(Task::getUpdatedAt, LocalDateTime.now()));
    }

    /**
     * 编排准备：父 run、每个子任务行 + Mandate + 子 run、父任务 executing 一次提交。
     *
     * <p>{@code children} 由调用方在事务外完成校验与组装；插入后 id 会回填到同一批对象上，
     * 同时按入参顺序返回 id 与 run_id 供装配 descriptor。</p>
     */
    @Transactional
    public SupervisePreparation prepareSupervise(Task parent, long userId, List<Task> children) {
        LocalDateTime now = LocalDateTime.now();
        TaskRun parentRun = taskRunService.startRun(parent);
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

    /** 停止收口：active run 立即 markEnded（归还并发槽）+ 任务置 cancelled，同一事务。 */
    @Transactional
    public void cancelTask(long taskId, long userId, LocalDateTime now) {
        TaskRun activeRun = taskRunService.findActiveRun(taskId);
        if (activeRun != null) {
            taskRunService.markEnded(activeRun.getRunId(), "cancelled", null, "用户停止任务");
        }
        taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .set(Task::getStatus, STATUS_CANCELLED)
                .set(Task::getCompletedAt, now)
                .set(Task::getUpdatedAt, now));
    }

    /** 状态推进（confirm / replyInput 等单语句写入）。 */
    @Transactional
    public void updateStatus(long taskId, long userId, String status, LocalDateTime now) {
        taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .set(Task::getStatus, status)
                .set(Task::getUpdatedAt, now));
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
            return false;
        }
        TaskRun activeRun = taskRunService.findActiveRun(taskId);
        if (activeRun != null) {
            taskRunService.markEnded(activeRun.getRunId(), "revoked", STATUS_ERROR, message);
        }
        taskMandateService.writeEvent(taskId, EVENT_REVOKED_CONVERGED, Map.of("reason", message));
        return true;
    }

    /** 计划步骤整体覆盖落库。 */
    @Transactional
    public void savePlanSteps(long taskId, long userId, String planJson) {
        taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .eq(Task::getIsDeleted, 0)
                .set(Task::getPlanSteps, planJson)
                .set(Task::getUpdatedAt, LocalDateTime.now()));
    }
}