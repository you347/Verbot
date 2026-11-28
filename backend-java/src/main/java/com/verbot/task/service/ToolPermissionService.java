package com.verbot.task.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.request.InternalToolPermissionRegisterRequest;
import com.verbot.task.dto.request.TaskPermissionRequest;
import com.verbot.task.dto.response.ToolPermissionPendingData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskRunMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.List;
import java.util.Map;

/**
 * 高风险工具审批状态服务（V2-A1）。
 *
 * <p>职责：</p>
 * <ul>
 *   <li><b>注册</b>（Python → Java internal）：校验 task/approval_task/run/user/agent 归属，
 *       按 {@code (approval_task_id, request_id)} 幂等写入 {@code requested}，不覆盖绑定字段；</li>
 *   <li><b>owner-only 补拉</b>：返回该用户该任务未过期的 pending（过期按 expired 处理）；</li>
 *   <li><b>回执</b>：归属校验 → 记录不存在 404 / 已过期 410 / 已决同决定 200 幂等 /
 *       异决定 409 → 条件认领 {@code submitting} → 转发 Python（带 request_id + args_hash +
 *       policy_version + tool + run_id）→ approved/denied；转发失败置 {@code failed} 允许重试。</li>
 * </ul>
 *
 * <p>与 Python 的分工：Java 只持久化/转发，不执行工具；Python 回执时复核绑定并决定是否放行。
 * 到期是否补写 Java {@code expired} 是 best-effort（不阻断主流程）。</p>
 */
@Service
public class ToolPermissionService {

    private static final Logger log = LoggerFactory.getLogger(ToolPermissionService.class);

    private static final String STATUS_PENDING = "pending";

    private static final String DECISION_DENY = "deny";

    private static final TypeReference<Map<String, Object>> ARGS_TYPE = new TypeReference<>() {
    };

    private final TaskMapper taskMapper;

    private final TaskRunMapper taskRunMapper;

    private final ToolPermissionRepository repository;

    private final ToolPermissionPythonClient pythonClient;

    private final ObjectMapper objectMapper;

    public ToolPermissionService(TaskMapper taskMapper,
                                 TaskRunMapper taskRunMapper,
                                 ToolPermissionRepository repository,
                                 ToolPermissionPythonClient pythonClient,
                                 ObjectMapper objectMapper) {
        this.taskMapper = taskMapper;
        this.taskRunMapper = taskRunMapper;
        this.repository = repository;
        this.pythonClient = pythonClient;
        this.objectMapper = objectMapper;
    }

    /**
     * 注册审批请求（Python 发 WS 之前调用，幂等）。
     *
     * <p>重复 {@code (approval_task_id, request_id)} 返回首次结果，不覆盖
     * args_hash/policy_version（首写即真）；归属不一致一律 404，不枚举他人任务。</p>
     */
    public ToolPermissionPendingData register(InternalToolPermissionRegisterRequest request) {
        long taskId = request.getTaskId();
        long approvalTaskId = request.getApprovalTaskId();
        Task task = findTask(taskId);
        assertTaskOwner(task, request.getUserId());
        if (task.getAgentId() == null || !task.getAgentId().equals(request.getAgentId())) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        Task approvalTask = findTask(approvalTaskId);
        assertTaskOwner(approvalTask, request.getUserId());
        if (approvalTaskId != taskId) {
            Long parentTaskId = task.getParentTaskId();
            if (parentTaskId == null || parentTaskId != approvalTaskId) {
                // 只允许「本任务」或「直接父任务」作为审批归属，防止同用户跨任务串批。
                throw new BusinessException(ResultCode.NOT_FOUND);
            }
        }
        assertRunOwnedByTask(taskId, request.getRunId());
        validateBinding(request);
        validateReasonCode(request.getReasonCode());

        ToolPermissionRecord existing = repository.find(approvalTaskId, request.getRequestId())
                .orElse(null);
        if (existing != null) {
            return toData(existing);
        }

        int expiresIn = request.getExpiresIn() == null ? 120 : request.getExpiresIn();
        ToolPermissionRecord record = new ToolPermissionRecord(
                0L,
                request.getRequestId(),
                taskId,
                approvalTaskId,
                request.getUserId(),
                request.getAgentId(),
                request.getRunId(),
                request.getTool(),
                StringUtils.hasText(request.getRisk()) ? request.getRisk() : "exec",
                writeArgs(request.getArgs()),
                request.getArgsHash(),
                request.getPolicyVersion(),
                ToolPermissionRecord.STATUS_REQUESTED,
                null,
                truncate(request.getReason(), 512),
                normalizeReasonCode(request.getReasonCode()),
                null,
                truncate(request.getWorkspacePath(), 1024),
                request.getStepOrder(),
                truncate(request.getToolCallId(), 64),
                LocalDateTime.now().plusSeconds(expiresIn),
                null,
                null);
        if (!repository.insertIfAbsent(record)) {
            // 并发注册：唯一键冲突后回查首次结果（首写即真，不覆盖）。
            return repository.find(approvalTaskId, request.getRequestId())
                    .map(this::toData)
                    .orElseThrow(() -> new BusinessException(ResultCode.INTERNAL_ERROR,
                            "审批请求注册冲突且回查失败"));
        }
        log.info("审批请求已注册：task_id={} approval_task_id={} request_id={} tool={}",
                taskId, approvalTaskId, request.getRequestId(), request.getTool());
        return toData(record);
    }

    /**
     * owner-only pending 查询（浏览器重连/任务加载后补拉）。
     *
     * <p>只返回该用户该任务未过期的 requested/submitting/failed；到期 requested/failed
     * 先 best-effort 标 expired 再查询（submitting 留给回执路径收口）。</p>
     */
    public List<ToolPermissionPendingData> listPending(long userId, long taskId, String status) {
        findOwnedTask(userId, taskId);
        if (StringUtils.hasText(status) && !STATUS_PENDING.equalsIgnoreCase(status)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "status 仅支持 pending");
        }
        try {
            repository.expireOverdue(taskId, ToolPermissionRecord.REASON_TIMEOUT);
        } catch (RuntimeException ex) {
            log.warn("标记过期审批失败（不阻断 pending 查询）：task_id={} error={}",
                    taskId, ex.getClass().getSimpleName());
        }
        return repository.listPending(taskId).stream().map(this::toData).toList();
    }

    /**
     * 回执审批决定（owner-only）。
     *
     * <p>状态口径：</p>
     * <ul>
     *   <li>记录不存在 → 404；</li>
     *   <li>已过期 → 410（固定 Gone，前端标 expired 不再重试）；</li>
     *   <li>已 approved/denied：同决定 200 幂等，异决定 409；</li>
     *   <li>submitting：同决定视为重复提交幂等（不二次转发），异决定 409；</li>
     *   <li>requested/failed：条件认领后转发 Python；成功 approved/denied，
     *       Python 404 → expired/410，其余失败 → failed（同决定可重试）。</li>
     * </ul>
     */
    public void submit(long userId, long taskId, TaskPermissionRequest request) {
        findOwnedTask(userId, taskId);
        String decision = request.getDecision();
        ToolPermissionRecord record = repository.find(taskId, request.getRequestId())
                .orElseThrow(() -> new BusinessException(ResultCode.NOT_FOUND));

        if (isDecided(record.status())) {
            requireSameDecision(record, decision);
            return;
        }
        if (isExpired(record)) {
            repository.markExpired(taskId, request.getRequestId(), ToolPermissionRecord.REASON_TIMEOUT);
            throw gone();
        }
        if (ToolPermissionRecord.STATUS_SUBMITTING.equals(record.status())) {
            // 同一请求在途：同决定幂等返回（不二次转发），异决定冲突。
            requireSameDecision(record, decision);
            return;
        }

        int claimed = repository.claim(taskId, request.getRequestId(), decision);
        if (claimed == 0) {
            // 并发回执抢输：以库内最新状态为准（幂等/冲突/过期），绝不二次转发。
            ToolPermissionRecord latest = repository.find(taskId, request.getRequestId())
                    .orElseThrow(() -> new BusinessException(ResultCode.NOT_FOUND));
            if (isDecided(latest.status()) || ToolPermissionRecord.STATUS_SUBMITTING.equals(latest.status())) {
                requireSameDecision(latest, decision);
                return;
            }
            if (isExpired(latest)) {
                repository.markExpired(taskId, request.getRequestId(),
                        ToolPermissionRecord.REASON_TIMEOUT);
                throw gone();
            }
            throw new ToolPermissionConflictException("审批状态正在变化，请稍后重试");
        }

        ToolPermissionDecisionPayload payload = new ToolPermissionDecisionPayload(
                record.requestId(),
                decision,
                record.tool(),
                record.argsHash(),
                record.policyVersion(),
                record.runId());
        try {
            pythonClient.submitDecision(taskId, payload);
        } catch (ToolPermissionForwardException ex) {
            handleForwardFailure(taskId, record, decision, ex);
            return;
        }

        String status = DECISION_DENY.equals(decision)
                ? ToolPermissionRecord.STATUS_DENIED
                : ToolPermissionRecord.STATUS_APPROVED;
        // R-03P：用户拒绝写原因码 user；批准不写原因（保持 NULL）。
        // repository 用 COALESCE 保留注册时 Python 提供的更具体原因（如 no_approver/policy）。
        String reasonCode = DECISION_DENY.equals(decision)
                ? ToolPermissionRecord.REASON_USER
                : null;
        int updated = repository.markDecided(taskId, record.requestId(), decision, status,
                userId, reasonCode);
        if (updated == 0) {
            // Python 已放行但本地状态已变（并发 expired）：不谎报失败，记录告警即可。
            log.warn("审批已转发成功但本地状态未更新：approval_task_id={} request_id={}",
                    taskId, record.requestId());
        }
        log.info("审批决定已生效：approval_task_id={} request_id={} decision={}",
                taskId, record.requestId(), decision);
    }

    private void handleForwardFailure(long taskId,
                                      ToolPermissionRecord record,
                                      String decision,
                                      ToolPermissionForwardException ex) {
        Integer upstream = ex.getUpstreamStatus();
        if (upstream != null && (upstream == 404 || upstream == 410)) {
            repository.markExpired(taskId, record.requestId(), ToolPermissionRecord.REASON_TIMEOUT);
            throw gone();
        }
        if (upstream != null && upstream == 409) {
            repository.markFailed(taskId, record.requestId(), decision,
                    "Python 回执冲突（工具/参数/策略版本不一致或决定冲突）");
            throw new ToolPermissionConflictException(
                    "审批回执与执行侧记录不匹配（工具/参数/策略版本），已拒绝执行");
        }
        repository.markFailed(taskId, record.requestId(), decision, ex.getMessage());
        throw new BusinessException(ResultCode.INTERNAL_ERROR,
                "审批转发失败，请重试（原请求与决定已保留）");
    }

    private void requireSameDecision(ToolPermissionRecord record, String decision) {
        if (record.decision() != null && record.decision().equals(decision)) {
            return;
        }
        throw new ToolPermissionConflictException("该审批请求已用不同决定处理");
    }

    private boolean isDecided(String status) {
        return ToolPermissionRecord.STATUS_APPROVED.equals(status)
                || ToolPermissionRecord.STATUS_DENIED.equals(status);
    }

    private boolean isExpired(ToolPermissionRecord record) {
        if (ToolPermissionRecord.STATUS_EXPIRED.equals(record.status())) {
            return true;
        }
        return record.expiresAt() != null && !record.expiresAt().isAfter(LocalDateTime.now());
    }

    private ToolPermissionGoneException gone() {
        return new ToolPermissionGoneException("审批请求已过期或已结束，不再接受回执");
    }

    private Task findTask(long taskId) {
        Task task = taskMapper.selectById(taskId);
        if (task == null) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        return task;
    }

    private Task findOwnedTask(long userId, long taskId) {
        Task task = findTask(taskId);
        assertTaskOwner(task, userId);
        return task;
    }

    private void assertTaskOwner(Task task, long userId) {
        if (task.getUserId() == null || task.getUserId() != userId) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        if (task.getIsDeleted() != null && task.getIsDeleted() != 0) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
    }

    private void assertRunOwnedByTask(long taskId, String runId) {
        TaskRun run = taskRunMapper.selectOne(Wrappers.<TaskRun>lambdaQuery()
                .eq(TaskRun::getRunId, runId)
                .eq(TaskRun::getTaskId, taskId)
                .last("LIMIT 1"));
        if (run == null) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
    }

    private void validateBinding(InternalToolPermissionRegisterRequest request) {
        if (!StringUtils.hasText(request.getArgsHash())
                || !request.getArgsHash().matches("[0-9a-f]{64}")) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "args_hash 必须是 64 位小写十六进制");
        }
        if (!StringUtils.hasText(request.getPolicyVersion())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "policy_version 不能为空");
        }
        if (!StringUtils.hasText(request.getRunId())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "run_id 不能为空");
        }
    }

    private void validateReasonCode(String reasonCode) {
        if (!StringUtils.hasText(reasonCode)) {
            return;
        }
        if (!ToolPermissionRecord.REASON_CODES.contains(reasonCode)) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "reason_code 仅支持 user/timeout/no_approver/unavailable/policy/no_context");
        }
    }

    private String normalizeReasonCode(String reasonCode) {
        return StringUtils.hasText(reasonCode) ? reasonCode : null;
    }

    private String writeArgs(Map<String, Object> args) {
        try {
            return objectMapper.writeValueAsString(args == null ? Map.of() : args);
        } catch (RuntimeException ex) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "args 无法序列化为 JSON");
        }
    }

    private Map<String, Object> readArgs(String argsJson) {
        if (!StringUtils.hasText(argsJson)) {
            return Map.of();
        }
        try {
            Map<String, Object> parsed = objectMapper.readValue(argsJson, ARGS_TYPE);
            return parsed == null ? Map.of() : parsed;
        } catch (RuntimeException ex) {
            // 展示层降级为空对象（不伪造命令原文），不影响审批状态机。
            log.warn("审批 args_json 解析失败，按空对象返回：error={}", ex.getClass().getSimpleName());
            return Map.of();
        }
    }

    private ToolPermissionPendingData toData(ToolPermissionRecord record) {
        return new ToolPermissionPendingData(
                record.requestId(),
                record.taskId(),
                record.approvalTaskId(),
                record.runId(),
                record.tool(),
                record.risk(),
                readArgs(record.argsJson()),
                record.argsHash(),
                record.policyVersion(),
                record.status(),
                record.decision(),
                record.reason(),
                record.reasonCode(),
                record.lastError(),
                record.workspacePath(),
                record.stepOrder(),
                record.toolCallId(),
                formatTime(record.expiresAt()),
                formatTime(record.decidedAt()));
    }

    private String formatTime(LocalDateTime time) {
        if (time == null) {
            return null;
        }
        return time.atZone(ZoneId.systemDefault()).toOffsetDateTime()
                .format(DateTimeFormatter.ISO_OFFSET_DATE_TIME);
    }

    private static String truncate(String value, int max) {
        if (value == null || value.length() <= max) {
            return value;
        }
        return value.substring(0, max);
    }
}