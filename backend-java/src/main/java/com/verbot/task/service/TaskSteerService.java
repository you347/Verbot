package com.verbot.task.service;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.request.SteerRequest;
import com.verbot.task.dto.response.SteerResponse;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;

/**
 * 运行中插话（steer）的转发服务 —— 契约 {@code POST /api/v1/tasks/{task_id}/steer}。
 *
 * <p>依据：{@code contracts/openapi/java-api.yaml} / {@code python-internal.yaml}（SE-0 契约冻结，
 * ADR **D58** §16.8）、{@code doc/电子规划/se/cards/SE-7B-STEER-BE.md} 动作 2。</p>
 *
 * <p><b>职责边界</b>：只做「归属校验 + 运行态校验 + 原样转发」。幂等
 * （{@code steer:{task_id}:{client_message_id}} SETNX + TTL 7d）、上限
 * （{@code steer:count:{task_id}} INCR，maxSteerPerRun=5）、临界区 pending 与步骤边界注入
 * 全在 Python（D58：幂等键**写读均 Python，Java 只转发**）；Java 不写任何 steer 专属业务列
 * （零新 DB 列），也不在 Java 侧重放/缓存插话。</p>
 *
 * <p><b>为什么校验运行态</b>：java-api.yaml 该端点 409 描述为「任务非运行态」；
 * 与前端 {@code SESSION_BLOCKING=['planning','executing','retrying']}（SE-7F steerBridge
 * {@code runActive}）保持同一口径，避免后端受理一条永远等不到步骤边界的插话。
 * Python 侧另有运行态兜底（{@code accepted=false} 透传），Java 不伪造受理结果。</p>
 *
 * <p><b>错误码</b>（沿用既有族，不扩充码表）：任务不存在/越权 → 40401；
 * 非运行态 → 40901（HTTP 409）；payload.text 为空 → 40001；其余上游异常 → 50001。</p>
 */
@Service
public class TaskSteerService {

    private static final Logger log = LoggerFactory.getLogger(TaskSteerService.class);

    /** 可插话的运行态（与 SE-7F {@code SESSION_BLOCKING} 一致；waiting_input / 终态拒绝）。 */
    private static final Set<String> RUNNING_STATUSES = Set.of("planning", "executing", "retrying");

    private final TaskMapper taskMapper;

    private final SteerPythonClient steerPythonClient;

    public TaskSteerService(TaskMapper taskMapper, SteerPythonClient steerPythonClient) {
        this.taskMapper = taskMapper;
        this.steerPythonClient = steerPythonClient;
    }

    /**
     * 运行中插话（生产入口：登录态 userId 由 Sa-Token 注入）。
     *
     * @param taskId  任务 ID
     * @param request 插话请求体（{@code client_message_id} / {@code queue_id} / {@code version} / {@code payload}）
     * @return {@code {ok, accepted, pending?, reason?, at_step?}}；幂等命中返回首次结果
     */
    public SteerResponse submitSteer(long taskId, SteerRequest request) {
        return submitSteer(requireLoginUserId(), taskId, request);
    }

    /**
     * 运行中插话（显式 userId，便于单测；生产由上方方法注入登录态）。
     *
     * @param userId  当前登录用户
     * @param taskId  任务 ID
     * @param request 插话请求体
     */
    SteerResponse submitSteer(long userId, long taskId, SteerRequest request) {
        Task task = findOwnedTask(userId, taskId);
        String status = task.getStatus() == null ? "" : task.getStatus();
        if (!RUNNING_STATUSES.contains(status)) {
            throw new BusinessException(ResultCode.ACCOUNT_EXISTS,
                    "任务当前非运行态（" + status + "），无法插话");
        }
        Map<String, Object> payload = normalizePayload(request.getPayload());
        SteerPythonClient.SteerPayload pythonPayload = new SteerPythonClient.SteerPayload(
                request.getClientMessageId() == null ? null : request.getClientMessageId().trim(),
                request.getQueueId() == null ? null : request.getQueueId().trim(),
                request.getVersion(),
                // session_id 必带（python-internal.yaml）：Python 据此定位运行中图的 thread_id（D56）。
                // 历史任务 session_id 为空时传空串，Python 按既有 legacy 规则处理。
                task.getSessionId() == null ? "" : task.getSessionId(),
                payload);
        SteerResponse data = steerPythonClient.submitSteer(taskId, pythonPayload);
        if (data == null) {
            // Python 未返回 data 时不伪造受理成功（SE-7F：accepted=false → steering 回 queued）
            data = new SteerResponse(Boolean.FALSE, Boolean.FALSE, null, "Python 未返回插话受理结果", null);
        }
        log.info("插话已转发：task_id={} queueId={} version={} accepted={} pending={}",
                taskId, pythonPayload.queueId(), pythonPayload.version(), data.getAccepted(), data.getPending());
        return data;
    }

    /** payload 必须含非空 {@code text}（契约 required）；返回去掉首尾空白后的快照副本。 */
    private Map<String, Object> normalizePayload(Map<String, Object> payload) {
        if (payload == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "payload 不能为空");
        }
        Object rawText = payload.get("text");
        String text = rawText == null ? "" : String.valueOf(rawText).trim();
        if (text.isEmpty()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "payload.text 不能为空");
        }
        Map<String, Object> normalized = new LinkedHashMap<>(payload);
        normalized.put("text", text);
        return normalized;
    }

    /**
     * 任务归属校验（多用户隔离）：不存在 / 已删除 / 越权统一 40401（不泄漏他人任务是否存在）。
     */
    private Task findOwnedTask(long userId, long taskId) {
        Task task = taskMapper.selectOne(Wrappers.<Task>lambdaQuery()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .eq(Task::getIsDeleted, 0)
                .last("LIMIT 1"));
        if (task == null) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        return task;
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}