package com.verbot.task.service;

import com.verbot.task.dto.response.SteerResponse;

import java.util.Map;

/**
 * Java → Python 运行中插话（steer）转发客户端（{@code POST /api/v1/tasks/{task_id}/steer}）。
 *
 * <p>依据契约：{@code contracts/openapi/python-internal.yaml#TaskSteerRequest}（SE-0 契约冻结 /
 * ADR D58）。既有的 {@code com.verbot.agent.client.PythonInternalClient} 负责既有入口，
 * 插话的新入口独立成接口，**不改动既有客户端的任何方法**（D52 只增闸门 + SE-7B 白名单）。</p>
 *
 * <p>定义成接口以便单测用 Mock 替换，断言「转发请求体结构」与「错误码映射」，无需连真 Python。</p>
 */
public interface SteerPythonClient {

    /**
     * 转发运行中插话。
     *
     * @param taskId  任务 ID
     * @param payload 内部请求体（snake_case 由全局 Jackson 保证）
     * @return Python 侧结果（{@code data: {ok, accepted, pending?, reason?, at_step?}}）
     */
    SteerResponse submitSteer(long taskId, SteerPayload payload);

    /**
     * Python 内部接口请求体（{@code python-internal.yaml#TaskSteerRequest}）。
     *
     * <p>{@code sessionId} 必带：Python 用它定位运行中图的 {@code thread_id}
     * （D56：主图 {@code session_id}；worker {@code {session_id}:{task_id}}）。
     * 幂等（{@code steer:{task_id}:{client_message_id}} SETNX）、上限（{@code steer:count}）、
     * 临界区 pending 与步界注入**全在 Python**（D58：幂等键写读均 Python，Java 只转发）。</p>
     *
     * @param clientMessageId 客户端消息 ID（幂等键）
     * @param queueId         outbox 队列项稳定 ID
     * @param version         队列项版本（原样透传）
     * @param sessionId       会话标识（Java 从 {@code tasks.session_id} 回填）
     * @param payload         全元数据快照（{@code text} 必填）
     */
    record SteerPayload(
            String clientMessageId,
            String queueId,
            Integer version,
            String sessionId,
            Map<String, Object> payload) {
    }
}