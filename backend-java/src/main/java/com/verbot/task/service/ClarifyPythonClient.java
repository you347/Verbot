package com.verbot.task.service;

import com.verbot.task.dto.response.ClarifyResumeData;

import java.util.Map;

/**
 * Java → Python 澄清续跑转发客户端（{@code POST /api/v1/tasks/{task_id}/clarify}）。
 *
 * <p>依据契约：{@code contracts/openapi/python-internal.yaml#TaskClarifyRequest}（SE-0 契约冻结 /
 * ADR D58）。既有的 {@code com.verbot.agent.client.PythonInternalClient} 负责既有入口，
 * 澄清续跑的新入口独立成接口，**不改动既有客户端的任何方法**（D52 只增闸门 + SE-6B 白名单）。</p>
 *
 * <p>定义成接口以便单测用 Mock 替换，断言「转发请求体结构」与「错误码映射」，无需连真 Python。</p>
 */
public interface ClarifyPythonClient {

    /**
     * 转发澄清卡续跑。
     *
     * @param taskId  任务 ID
     * @param payload 内部请求体（snake_case 由全局 Jackson 保证）
     * @return Python 侧结果（{@code data: {ok, card_version, new_intents?}}）
     */
    ClarifyResumeData submitClarify(long taskId, ClarifyPayload payload);

    /**
     * 运行中 Plan → Goal 模式切换（{@code POST /api/v1/tasks/{task_id}/mode}）。
     *
     * <p>在转发「确认执行 / 切回执行模式」类澄清作答前调用，使 Python ReAct 循环下一轮
     * 读到有效模式 goal 并解除 Plan 只读门禁；Redis 不可用时抛错，由调用方回滚任务模式。</p>
     */
    void switchTaskMode(long taskId, String commandMode);

    /**
     * Python 内部接口请求体（{@code python-internal.yaml#TaskClarifyRequest}）。
     *
     * <p>{@code sessionId} 必带：Python 用它拼 {@code thread_id}
     * （D56：主图 {@code session_id}；worker {@code {session_id}:{task_id}}），
     * 续跑必须回到挂起时同一个 thread，否则 checkpointer 找不到挂起点。</p>
     *
     * @param resumeToken 澄清卡 resumeToken（幂等键）
     * @param sessionId   会话标识（Java 从 {@code tasks.session_id} 回填）
     * @param slotPatch   槽位补丁；可空
     * @param otherText   「其他补充」自由文本；可空
     * @param skip        是否跳过澄清
     */
    record ClarifyPayload(
            String resumeToken,
            String sessionId,
            Map<String, Object> slotPatch,
            String otherText,
            boolean skip) {
    }
}