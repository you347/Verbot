package com.verbot.harness.recovery.execution;

import com.verbot.harness.recovery.adapters.RecoveryPythonClient;
import com.verbot.harness.recovery.dto.RecoveryCreateResult;
import com.verbot.harness.recovery.eligibility.RecoveryDecision;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityService;
import com.verbot.harness.recovery.entity.TaskRunRecovery;
import com.verbot.harness.recovery.service.RecoveryState;
import com.verbot.harness.recovery.service.TaskRunRecoveryService;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.service.TaskRunService;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

import java.time.LocalDateTime;
import java.util.UUID;

/**
 * 恢复执行层（H3-02 · Harness Phase 3 §8.2/§8.3）。
 *
 * <p><b>闭环顺序</b>：</p>
 * <ol>
 *   <li>读取任务并调用 {@link RecoveryEligibilityService#evaluate}（纯评估，无副作用）；</li>
 *   <li>{@link TaskRunService#startRun(Task)} 创建**新的** target attempt；</li>
 *   <li>H3-01 {@link TaskRunRecoveryService#create} 落恢复记录（policy 白名单）；</li>
 *   <li>claim → dispatching；</li>
 *   <li>调用 Python rehang（仅重发 plan/clarify，不 resume）；</li>
 *   <li>{@link TaskRunService#markRunning} → recovery running → succeeded。</li>
 * </ol>
 *
 * <p><b>不包大事务</b>：远程 HTTP 不放在 {@code @Transactional} 内，避免长事务占连接；
 * H3-01 自身方法各自短事务。失败补偿显式执行：recovery → failed（脱敏 last_error）+
 * target run → ended(error)，然后抛出异常，<b>不会留下「succeeded 但没重挂」</b>。</p>
 *
 * <p><b>边界</b>：本卡不新增 Controller/事件；人工触发入口与 {@code run_recovered} canonical
 * 事件留给主控/H3-03 接线。</p>
 */
@Service
public class RecoveryExecutionService {

    private static final Logger log = LoggerFactory.getLogger(RecoveryExecutionService.class);

    private static final String DEFAULT_REASON = "waiting_input";

    private static final String POLICY = RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG;

    private static final int MAX_ERROR_CHARS = 200;

    private final RecoveryEligibilityService eligibilityService;

    private final TaskMapper taskMapper;

    private final TaskRunService taskRunService;

    private final TaskRunRecoveryService recoveryService;

    private final RecoveryPythonClient pythonClient;

    public RecoveryExecutionService(RecoveryEligibilityService eligibilityService,
                                    TaskMapper taskMapper,
                                    TaskRunService taskRunService,
                                    TaskRunRecoveryService recoveryService,
                                    RecoveryPythonClient pythonClient) {
        this.eligibilityService = eligibilityService;
        this.taskMapper = taskMapper;
        this.taskRunService = taskRunService;
        this.recoveryService = recoveryService;
        this.pythonClient = pythonClient;
    }

    /**
     * 执行一次 waiting_input 自动恢复（新 attempt + 重挂）。
     *
     * @param taskId      任务 ID
     * @param sourceRunId 被恢复的源 run（必须已 ended）
     * @return 恢复记录与 target run（成功后 recovery=succeeded、target run=running）
     * @throws RecoveryExecutionException 资格拒绝或任一环节失败（已补偿）
     */
    public RecoveryExecutionResult execute(long taskId, String sourceRunId) {
        Task task = taskId > 0 ? taskMapper.selectById(taskId) : null;
        if (task == null || (task.getIsDeleted() != null && task.getIsDeleted() != 0)) {
            throw new RecoveryExecutionException(RecoveryExecutionException.TASK_NOT_FOUND,
                    "任务不存在或已删除，拒绝恢复");
        }

        RecoveryDecision decision = eligibilityService.evaluate(
                taskId, sourceRunId, DEFAULT_REASON, POLICY);
        if (!decision.allowed()) {
            throw new RecoveryExecutionException(RecoveryExecutionException.NOT_ELIGIBLE,
                    "恢复资格判定拒绝：" + decision.reasonCode());
        }

        TaskRun target;
        try {
            target = taskRunService.startRun(task);
        } catch (RuntimeException e) {
            // 尚未创建恢复记录/新 run 之后的资源：这里无补偿对象。
            throw new RecoveryExecutionException(RecoveryExecutionException.EXECUTION_FAILED,
                    "创建恢复目标 run 失败", e);
        }

        String workerId = "recovery-exec:" + UUID.randomUUID();
        TaskRunRecovery recovery = null;
        try {
            RecoveryCreateResult created = recoveryService.create(
                    taskId, task.getUserId(), sourceRunId, target.getRunId(),
                    DEFAULT_REASON, POLICY);
            if (!created.created()) {
                // 幂等命中既有恢复（并发/已有在途）：本次不接管，收口刚建的 target。
                taskRunService.markEnded(target.getRunId(), "superseded", null,
                        "恢复记录已存在，未接管");
                throw new RecoveryExecutionException(RecoveryExecutionException.ALREADY_EXISTS,
                        "同一恢复意图已存在（recovery_id="
                                + created.recovery().getRecoveryId() + "），未重复接管");
            }
            recovery = created.recovery();
            String recoveryId = recovery.getRecoveryId();

            recoveryService.claim(recoveryId, workerId, null);
            recoveryService.transition(recoveryId, RecoveryState.DISPATCHING, workerId);

            // 远程重挂：显式失败（Python 非 2xx/连接失败/中断不唯一）→ 下方补偿。
            pythonClient.rehang(taskId, sourceRunId, target.getRunId(), recoveryId, POLICY);

            taskRunService.markRunning(target.getRunId(), LocalDateTime.now());
            recoveryService.transition(recoveryId, RecoveryState.RUNNING, workerId);
            recoveryService.transition(recoveryId, RecoveryState.SUCCEEDED, workerId);

            log.info("恢复执行成功：task_id={} source_run_id={} target_run_id={} recovery_id={}",
                    taskId, sourceRunId, target.getRunId(), recoveryId);
            return new RecoveryExecutionResult(recoveryId, sourceRunId, target.getRunId(),
                    POLICY, decision);
        } catch (RecoveryExecutionException e) {
            compensate(target, recovery, workerId, e);
            throw e;
        } catch (RuntimeException e) {
            compensate(target, recovery, workerId, e);
            throw new RecoveryExecutionException(RecoveryExecutionException.EXECUTION_FAILED,
                    "恢复执行失败：" + safeError(e), e);
        }
    }

    /**
     * 失败补偿：recovery → failed（脱敏 last_error）+ target run → ended(error)。
     *
     * <p>补偿自身失败只 WARN（保留原始异常），绝不吞掉主失败。已由本方法收口的
     * {@code ALREADY_EXISTS} 分支不重复迁移（recovery 为 null）。</p>
     */
    private void compensate(TaskRun target, TaskRunRecovery recovery, String workerId,
                            RuntimeException cause) {
        String safe = safeError(cause);
        if (recovery != null) {
            try {
                recoveryService.transition(recovery.getRecoveryId(), RecoveryState.FAILED,
                        workerId, safe);
            } catch (RuntimeException e) {
                log.warn("恢复失败补偿：recovery 迁移 failed 未成功 recovery_id={} error={}",
                        recovery.getRecoveryId(), e.getClass().getSimpleName());
            }
        }
        if (target != null) {
            try {
                taskRunService.markEnded(target.getRunId(), "error", "error", safe);
            } catch (RuntimeException e) {
                log.warn("恢复失败补偿：target run 收口未成功 run_id={} error={}",
                        target.getRunId(), e.getClass().getSimpleName());
            }
        }
    }

    /** 安全错误摘要：类型 + 单行消息，截断；不含正文/密钥（调用方异常本身已脱敏）。 */
    static String safeError(Throwable cause) {
        if (cause == null) {
            return "unknown";
        }
        String message = cause.getMessage();
        String text = cause.getClass().getSimpleName()
                + (message == null || message.isBlank() ? "" : ": "
                + message.replaceAll("\\s+", " ").trim());
        return text.length() <= MAX_ERROR_CHARS ? text : text.substring(0, MAX_ERROR_CHARS);
    }
}