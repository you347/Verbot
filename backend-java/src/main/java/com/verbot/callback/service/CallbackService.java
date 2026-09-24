package com.verbot.callback.service;

import com.verbot.callback.dto.CallbackConversationRequest;
import com.verbot.callback.dto.CallbackMemoryRequest;
import com.verbot.callback.dto.CallbackNotificationRequest;
import com.verbot.callback.dto.CallbackOutputRequest;

import java.util.Map;

/**
 * Python -> Java 回调服务。
 *
 * <p>用途：承接 {@code /api/v1/callback/**} 的 6 个回调，由 Java 落库。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第十五节（tag: callback），
 * 全部挂载于 {@code /api/v1/callback/**}，由 X-Internal-Key 拦截器鉴权。</p>
 *
 * <p>边界铁律（违反即架构错误）：业务表只有 Java 能写；Python 仅对
 * {@code agent_memories}、{@code memory_vectors} 有直连读写权限，其余数据全部经本模块落库。</p>
 *
 * <p>实现状态：本类为 P0 骨架，全部方法体内标 TODO(P1) 并抛出统一业务异常，未编造任何落库结果。</p>
 */
public interface CallbackService {

    /**
     * 回调任务状态（{@code PUT /api/v1/callback/tasks/{task_id}/status}），写入表 {@code tasks}。
     *
     * <p>注：契约未定义该请求体字段（java-api.yaml 已标 TODO），故以 Map 承接原始 JSON，
     * P1 补齐 schema 后再替换为 DTO。</p>
     *
     * @param taskId 任务 ID（路径参数）
     * @param body   原始请求体
     */
    void callbackTaskStatus(Long taskId, Map<String, Object> body);

    /**
     * 回调任务步骤（{@code POST /api/v1/callback/tasks/{task_id}/steps}），写入表 {@code task_steps}。
     *
     * <p>注：契约未定义该请求体字段（java-api.yaml 已标 TODO），暂以 Map 承接。</p>
     *
     * @param taskId 任务 ID（路径参数）
     * @param body   原始请求体
     */
    void callbackTaskStep(Long taskId, Map<String, Object> body);

    /** 回调对话日志（{@code POST /api/v1/callback/conversations}），写入表 {@code conversation_logs}。 */
    void callbackConversation(CallbackConversationRequest request);

    /** 回调产出文件（{@code POST /api/v1/callback/outputs}），写入表 {@code outputs}。 */
    void callbackOutput(CallbackOutputRequest request);

    /** 回调通知（{@code POST /api/v1/callback/notifications}），写入表 {@code notifications}。 */
    void callbackNotification(CallbackNotificationRequest request);

    /** 回调全局记忆（{@code POST /api/v1/callback/memories}），写入表 {@code global_memories}。 */
    void callbackMemory(CallbackMemoryRequest request);
}