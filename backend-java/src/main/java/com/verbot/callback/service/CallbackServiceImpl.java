package com.verbot.callback.service;

import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.callback.dto.CallbackConversationRequest;
import com.verbot.callback.dto.CallbackMemoryRequest;
import com.verbot.callback.dto.CallbackNotificationRequest;
import com.verbot.callback.dto.CallbackOutputRequest;
import com.verbot.callback.dto.CallbackTaskStatusRequest;
import com.verbot.callback.dto.CallbackTaskStepRequest;
import com.verbot.callback.entity.ConversationLog;
import com.verbot.callback.entity.GlobalMemory;
import com.verbot.callback.entity.Notification;
import com.verbot.callback.entity.Output;
import com.verbot.callback.mapper.ConversationLogMapper;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.callback.mapper.NotificationMapper;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskStep;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.Map;
import java.util.Set;

/**
 * Python -> Java 回调服务实现。
 *
 * <p>用途：把六入口回调落库到 {@code tasks} / {@code task_steps} / {@code conversation_logs} /
 * {@code outputs} / {@code notifications} / {@code global_memories} 六表（业务表只有 Java 能写）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第十五节（tag: callback）；
 * 字段与列映射见 {@code database/schema.sql}。</p>
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>状态/步骤枚举以 schema.sql 注释枚举为准，契约外取值一律拒绝，不写脏值；</li>
 *   <li>{@code user_id} 以回调体为准（Python 信任传递，ADR §5 铁律 3），不臆造、
 *       不做跨用户二次认证（本模块已由 X-Internal-Key 拦截器保证来源可信）；</li>
 *   <li>{@code task_steps} 按 {@code (task_id, step_order)} 做存在性判断，重复回调走更新，
 *       避免重复插入（schema 该组合为普通索引而非唯一约束，故在应用层做幂等）；</li>
 *   <li>{@code global_memories.source} 固定 {@code ai_extracted}；
 *       {@code agent_memories} 写入归 Python，本模块不提供其写接口（ADR D4/R4）；</li>
 *   <li>错误码仅复用冻结码表：落库/契约校验失败复用 {@code INTERNAL_ERROR(50001)}，
 *       不新增码值。</li>
 * </ul>
 */
@Service
@Transactional
public class CallbackServiceImpl implements CallbackService {

    private static final Logger log = LoggerFactory.getLogger(CallbackServiceImpl.class);

    /** tasks 表允许通过回调设置的状态（schema.sql：created/planning/executing/waiting_input/done/error/retrying/cancelled）。 */
    private static final Set<String> TASK_STATUSES = Set.of(
            "planning", "executing", "waiting_input", "done", "error", "retrying", "cancelled");

    /** task_steps 表允许的步骤状态（schema.sql：pending/executing/done/error/skipped）。 */
    private static final Set<String> STEP_STATUSES = Set.of(
            "pending", "executing", "done", "error", "skipped");

    /** 全局记忆来源：回调固定为 AI 提取。 */
    private static final String MEMORY_SOURCE_AI_EXTRACTED = "ai_extracted";

    private final TaskMapper taskMapper;

    private final TaskStepMapper taskStepMapper;

    private final ConversationLogMapper conversationLogMapper;

    private final OutputMapper outputMapper;

    private final NotificationMapper notificationMapper;

    private final GlobalMemoryMapper globalMemoryMapper;

    private final ObjectMapper objectMapper;

    public CallbackServiceImpl(TaskMapper taskMapper,
                               TaskStepMapper taskStepMapper,
                               ConversationLogMapper conversationLogMapper,
                               OutputMapper outputMapper,
                               NotificationMapper notificationMapper,
                               GlobalMemoryMapper globalMemoryMapper,
                               ObjectMapper objectMapper) {
        this.taskMapper = taskMapper;
        this.taskStepMapper = taskStepMapper;
        this.conversationLogMapper = conversationLogMapper;
        this.outputMapper = outputMapper;
        this.notificationMapper = notificationMapper;
        this.globalMemoryMapper = globalMemoryMapper;
        this.objectMapper = objectMapper;
    }

    // ---------------------------------------------------------------------
    // 1) 任务状态 -> tasks
    // ---------------------------------------------------------------------

    @Override
    public void callbackTaskStatus(Long taskId, CallbackTaskStatusRequest request) {
        requireTaskId(taskId);
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        String status = normalizeStatus(request.getStatus(), TASK_STATUSES, "任务状态");
        requireTaskExists(taskId);

        LocalDateTime now = LocalDateTime.now();
        LambdaUpdateWrapper<Task> update = Wrappers.<Task>lambdaUpdate()
                .eq(Task::getId, taskId)
                .set(Task::getStatus, status)
                .set(Task::getUpdatedAt, now);
        if (request.getResultSummary() != null) {
            update.set(Task::getResultSummary, request.getResultSummary());
        }
        if (request.getErrorMessage() != null) {
            update.set(Task::getErrorMessage, request.getErrorMessage());
        }
        if (request.getRetryCount() != null) {
            update.set(Task::getRetryCount, request.getRetryCount());
        }
        if (request.getStartedAt() != null) {
            update.set(Task::getStartedAt, request.getStartedAt());
        }
        if (request.getCompletedAt() != null) {
            update.set(Task::getCompletedAt, request.getCompletedAt());
        }

        int rows = taskMapper.update(null, update);
        if (rows < 1) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "回调任务状态落库失败：未更新任何任务（task_id=" + taskId + "）");
        }
        log.info("回调落库 tasks: task_id={} status={}", taskId, status);
    }

    // ---------------------------------------------------------------------
    // 2) 任务步骤 -> task_steps（幂等：按 task_id + step_order）
    // ---------------------------------------------------------------------

    @Override
    public void callbackTaskStep(Long taskId, CallbackTaskStepRequest request) {
        requireTaskId(taskId);
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        Integer stepOrder = request.getStepOrder();
        if (stepOrder == null || stepOrder < 1) {
            throw invalid("step_order 必须为不小于 1 的整数");
        }
        String status = normalizeStatus(request.getStatus(), STEP_STATUSES, "步骤状态");
        requireTaskExists(taskId);

        LocalDateTime now = LocalDateTime.now();
        String inputParamsJson = toJson(request.getInputParams());

        TaskStep existing = taskStepMapper.selectOne(Wrappers.<TaskStep>lambdaQuery()
                .eq(TaskStep::getTaskId, taskId)
                .eq(TaskStep::getStepOrder, stepOrder)
                .last("LIMIT 1"));

        if (existing != null) {
            existing.setDescription(request.getDescription());
            existing.setToolUsed(request.getToolUsed());
            existing.setInputParams(inputParamsJson);
            existing.setOutputResult(request.getOutputResult());
            existing.setStatus(status);
            existing.setDurationMs(request.getDurationMs());
            existing.setStartedAt(request.getStartedAt());
            existing.setCompletedAt(request.getCompletedAt());
            existing.setUpdatedAt(now);
            taskStepMapper.updateById(existing);
            log.info("回调落库 task_steps(更新): task_id={} step_order={} status={}", taskId, stepOrder, status);
        } else {
            TaskStep step = new TaskStep();
            step.setTaskId(taskId);
            step.setStepOrder(stepOrder);
            step.setDescription(request.getDescription());
            step.setToolUsed(request.getToolUsed());
            step.setInputParams(inputParamsJson);
            step.setOutputResult(request.getOutputResult());
            step.setStatus(status);
            step.setDurationMs(request.getDurationMs());
            step.setStartedAt(request.getStartedAt());
            step.setCompletedAt(request.getCompletedAt());
            step.setCreatedAt(now);
            step.setUpdatedAt(now);
            taskStepMapper.insert(step);
            log.info("回调落库 task_steps(新增): task_id={} step_order={} status={}", taskId, stepOrder, status);
        }
    }

    // ---------------------------------------------------------------------
    // 3) 对话日志 -> conversation_logs
    // ---------------------------------------------------------------------

    @Override
    public void callbackConversation(CallbackConversationRequest request) {
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        LocalDateTime now = LocalDateTime.now();
        ConversationLog conversationLog = new ConversationLog();
        conversationLog.setUserId(request.getUserId());
        conversationLog.setAgentId(request.getAgentId());
        conversationLog.setTaskId(request.getTaskId());
        conversationLog.setRole(request.getRole());
        conversationLog.setContent(request.getContent());
        conversationLog.setTokenCount(request.getTokenCount());
        conversationLog.setMetadata(toJson(request.getMetadata()));
        conversationLog.setCreatedAt(now);
        conversationLog.setUpdatedAt(now);
        conversationLogMapper.insert(conversationLog);
        log.info("回调落库 conversation_logs: user_id={} agent_id={} role={}",
                request.getUserId(), request.getAgentId(), request.getRole());
    }

    // ---------------------------------------------------------------------
    // 4) 产出文件 -> outputs
    // ---------------------------------------------------------------------

    @Override
    public void callbackOutput(CallbackOutputRequest request) {
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        LocalDateTime now = LocalDateTime.now();
        Output output = new Output();
        output.setUserId(request.getUserId());
        output.setAgentId(request.getAgentId());
        output.setTaskId(request.getTaskId());
        output.setFileName(request.getFileName());
        output.setFileType(request.getFileType());
        output.setFilePath(request.getFilePath());
        output.setFileSize(request.getFileSize());
        output.setIsDeleted(false);
        output.setCreatedAt(now);
        output.setUpdatedAt(now);
        outputMapper.insert(output);
        log.info("回调落库 outputs: user_id={} file_name={}", request.getUserId(), request.getFileName());
    }

    // ---------------------------------------------------------------------
    // 5) 通知 -> notifications
    // ---------------------------------------------------------------------

    @Override
    public void callbackNotification(CallbackNotificationRequest request) {
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        LocalDateTime now = LocalDateTime.now();
        Notification notification = new Notification();
        notification.setUserId(request.getUserId());
        notification.setType(request.getType());
        notification.setTitle(request.getTitle());
        notification.setContent(request.getContent());
        notification.setAgentId(request.getAgentId());
        notification.setTaskId(request.getTaskId());
        notification.setIsRead(false);
        notification.setCreatedAt(now);
        notification.setUpdatedAt(now);
        notificationMapper.insert(notification);
        log.info("回调落库 notifications: user_id={} type={}", request.getUserId(), request.getType());
    }

    // ---------------------------------------------------------------------
    // 6) 全局记忆 -> global_memories（source 固定 ai_extracted）
    // ---------------------------------------------------------------------

    @Override
    public void callbackMemory(CallbackMemoryRequest request) {
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        if (request.getUserId() == null) {
            throw invalid("user_id 不能为空（全局记忆必填）");
        }
        LocalDateTime now = LocalDateTime.now();
        GlobalMemory memory = new GlobalMemory();
        memory.setUserId(request.getUserId());
        memory.setCategory(request.getCategory());
        memory.setContent(request.getContent());
        memory.setSource(MEMORY_SOURCE_AI_EXTRACTED);
        memory.setIsDeleted(false);
        memory.setCreatedAt(now);
        memory.setUpdatedAt(now);
        globalMemoryMapper.insert(memory);
        log.info("回调落库 global_memories: user_id={} category={}", request.getUserId(), request.getCategory());
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    private void requireTaskId(Long taskId) {
        if (taskId == null) {
            throw invalid("task_id 不能为空");
        }
    }

    private void requireTaskExists(Long taskId) {
        Task task = taskMapper.selectById(taskId);
        if (task == null) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "回调目标任务不存在（task_id=" + taskId + "）");
        }
    }

    private String normalizeStatus(String status, Set<String> allowed, String label) {
        if (!StringUtils.hasText(status)) {
            throw invalid(label + "不能为空");
        }
        String normalized = status.strip();
        if (!allowed.contains(normalized)) {
            throw invalid(label + "取值非法：" + normalized);
        }
        return normalized;
    }

    private String toJson(Map<String, Object> value) {
        if (value == null || value.isEmpty()) {
            return null;
        }
        try {
            return objectMapper.writeValueAsString(value);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "回调参数序列化失败");
        }
    }

    private BusinessException invalid(String message) {
        return new BusinessException(ResultCode.INTERNAL_ERROR, "回调落库参数校验失败：" + message);
    }
}