package com.verbot.callback.service;

import com.verbot.callback.dto.CallbackConversationRequest;
import com.verbot.callback.dto.CallbackMemoryRequest;
import com.verbot.callback.dto.CallbackMessageRequest;
import com.verbot.callback.dto.CallbackNotificationRequest;
import com.verbot.callback.dto.CallbackOutputRequest;
import com.verbot.callback.dto.CallbackReportRequest;
import com.verbot.callback.dto.CallbackRunHeartbeatRequest;
import com.verbot.callback.dto.CallbackTaskPlanRequest;
import com.verbot.callback.dto.CallbackTaskStatusRequest;
import com.verbot.callback.dto.CallbackTaskStepRequest;
import com.verbot.callback.dto.CallbackToolResultReadData;
import com.verbot.callback.dto.CallbackToolResultRequest;
import com.verbot.callback.dto.CallbackUsageRequest;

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
 * <p>实现状态：六入口均已实现真实落库（T9）；请求体全部为强类型 DTO
 * （schema 见 {@code java-api.yaml} 第十五节）。</p>
 */
public interface CallbackService {

    /**
     * 回调任务状态（{@code PUT /api/v1/callback/tasks/{task_id}/status}），更新表 {@code tasks}。
     *
     * @param taskId  任务 ID（路径参数）
     * @param request 强类型请求体 {@link CallbackTaskStatusRequest}
     */
    void callbackTaskStatus(Long taskId, CallbackTaskStatusRequest request);

    /**
     * 回调运行心跳（{@code PUT /api/v1/callback/tasks/{task_id}/runs/{run_id}/heartbeat}）。
     *
     * <p>只更新 {@code task_runs.heartbeat_at}（必要时 pending→running 并补 {@code started_at}），
     * 不改 {@code tasks.status}（T0-2a）。run 不存在时抛 {@code NOT_FOUND}（404）——
     * 契约只列了 200、未列 404，属契约缺口，已在验收记录上报。</p>
     */
    void heartbeatRun(Long taskId, String runId, CallbackRunHeartbeatRequest request);

    /**
     * 回调任务步骤（{@code POST /api/v1/callback/tasks/{task_id}/steps}），写入表 {@code task_steps}。
     *
     * @param taskId  任务 ID（路径参数）
     * @param request 强类型请求体 {@link CallbackTaskStepRequest}
     */
    void callbackTaskStep(Long taskId, CallbackTaskStepRequest request);

    /**
     * 回调任务计划（plan 模式）：把已生成的计划步骤写入 {@code tasks.plan_steps}。
     *
     * <p>单独一个入口而不是复用 status：计划只写一次，状态会反复更新，
     * 混在一起会让幂等与并发都变复杂。</p>
     */
    void callbackTaskPlan(Long taskId, CallbackTaskPlanRequest request);

    /** 回调对话日志（{@code POST /api/v1/callback/conversations}），写入表 {@code conversation_logs}。 */
    void callbackConversation(CallbackConversationRequest request);

    /** 回调产出文件（{@code POST /api/v1/callback/outputs}），写入表 {@code outputs}。 */
    void callbackOutput(CallbackOutputRequest request);

    /** 回调通知（{@code POST /api/v1/callback/notifications}），写入表 {@code notifications}。 */
    void callbackNotification(CallbackNotificationRequest request);

    /**
     * 回调全局记忆（{@code POST /api/v1/callback/memories}），写入表 {@code global_memories}。
     *
     * <p>返回新建记录的 {@code global_memories.id}：Python 侧需要该 id 作为
     * {@code memory_vectors.source_id}（NOT NULL）来建立向量索引，故不能再返回 void。
     * R-09 起落库 {@code review_status=pending}，须用户审核通过后才进入普通列表 / 语义召回；
     * 幂等命中（同一 {@code request_id} 重复投递）时回查已有记录并返回其 id；
     * 回查不到时返回 {@code null}（Python 跳过本次索引，由补偿重建兜底）。</p>
     */
    Long callbackMemory(CallbackMemoryRequest request);

    /**
     * 回调通信审计消息（{@code POST /api/v1/callback/messages}），写入表 {@code agent_messages}（M1-D）。
     *
     * <p>幂等：若携带 {@code request_id} 且已存在同 {@code request_id} 的记录，则跳过重复落库。</p>
     */
    void callbackMessage(CallbackMessageRequest request);

    /** 回调结构化工作报告（{@code POST /api/v1/callback/reports}），写入表 {@code work_reports}（M1-F）。 */
    void callbackReport(CallbackReportRequest request);

    /** 回调成本统计（{@code POST /api/v1/callback/usage}），写入表 {@code llm_usage}（M1-G）。 */
    void callbackUsage(CallbackUsageRequest request);

    /**
     * 回调工具结果账本（{@code POST /api/v1/callback/tasks/{task_id}/tool-results}），
     * 写入表 {@code tool_result_events}（P6/A1，只追加）。
     *
     * <p>与 {@code callbackTaskStep} 的分工：步骤回调维护「步骤视图」（{@code task_steps}
     * 允许同一 {@code (task_id, step_order)} 被后续上报原地更新，且只带摘要），
     * 本回调维护「结果账本」——一次工具执行一行、只 INSERT、正文为折叠前的完整文本。</p>
     *
     * <p>幂等：{@code request_id} 走 {@code callback_dedup(op='tool_result')}；
     * 另有唯一键 {@code (task_id, run_id, step_order, tool_call_id)} 作为第二道防线，
     * 命中重复时按「已入账」处理，不抛错（Python 侧是 best-effort 上报）。</p>
     *
     * @return 账本行 {@code id}（Python 折叠脚注据此引用原文）；重复投递时返回既有行的 id，
     *         查不到（如仅 {@code request_id} 命中、{@code run_id} 口径变了）返回 {@code null}
     */
    Long callbackToolResult(Long taskId, CallbackToolResultRequest request);

    /**
     * 读取工具结果账本片段（{@code GET /api/v1/callback/tasks/{task_id}/tool-results/{result_id}}，
     * CLC-R1 / R1-B）。
     *
     * <p>只读：不写 {@code task_events} / {@code tool_result_events}，不推进任务状态。
     * 必须同时校验任务归属（{@code tasks.user_id == userId}）与账本行归属
     * （{@code tool_result_events.task_id == taskId}），任一不满足统一 404，不泄露
     * 其他用户/任务的行是否存在。</p>
     *
     * @param taskId   任务 ID（路径参数）
     * @param userId   归属用户 ID（必填；与 {@code tasks.user_id} 不一致按 404 拒绝）
     * @param resultId 账本行 ID（{@code tool_result_events.id}）
     * @param offset   切片起始字符偏移（{@code >= 0}，缺省 0）
     * @param maxChars 单次最大字符数（1～12000，缺省 8000）
     * @return 账本行元数据与本次切片；{@code content_slice} 只是切片，不是全文
     */
    CallbackToolResultReadData readToolResult(Long taskId, Long userId, Long resultId,
                                              Integer offset, Integer maxChars);
}