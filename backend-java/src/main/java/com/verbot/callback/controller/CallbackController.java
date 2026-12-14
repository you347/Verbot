package com.verbot.callback.controller;

import com.verbot.callback.dto.CallbackConversationRequest;
import com.verbot.callback.dto.CallbackMemoryRequest;
import com.verbot.callback.dto.CallbackMessageRequest;
import com.verbot.callback.dto.CallbackNotificationRequest;
import com.verbot.callback.dto.CallbackOutputRequest;
import com.verbot.callback.dto.CallbackReportRequest;
import com.verbot.callback.dto.CallbackRunHeartbeatRequest;
import com.verbot.callback.dto.CallbackTaskPlanProgressRequest;
import com.verbot.callback.dto.CallbackTaskPlanProgressResponse;
import com.verbot.callback.dto.CallbackTaskPlanRequest;
import com.verbot.callback.dto.CallbackTaskStatusRequest;
import com.verbot.callback.dto.CallbackTaskStepRequest;
import com.verbot.callback.dto.CallbackToolResultReadData;
import com.verbot.callback.dto.CallbackToolResultRequest;
import com.verbot.callback.dto.CallbackUsageRequest;
import com.verbot.callback.service.CallbackService;
import com.verbot.callback.service.PlanProgressCallbackService;
import com.verbot.common.api.ApiResponse;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * Python -> Java 回调统一入口（tag: callback，共 13 个：P1 六入口 + M1 三入口 +
 * 计划/心跳（P5）+ 工具结果账本（P6/A1）+ 计划执行对账（R-02J2））。
 *
 * <p>用途：接收 Python 侧回调，由 Java 落库（业务表只有 Java 能写）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第十五节；
 * 全部挂载于 {@code /api/v1/callback/**}，由 X-Internal-Key 拦截器鉴权，与用户侧 JWT 通道分离。</p>
 *
 * <p>调用方向：{@code Python(:8000) --HTTP + X-Internal-Key--> Java(:8082)}。</p>
 *
 * <p>鉴权说明：本模块不走 Sa-Token；请求头 {@code X-Internal-Key} 必须与环境变量
 * {@code VERBOT_INTERNAL_KEY} 一致，否则直接 401（见 InternalKeyInterceptor）。</p>
 */
@RestController
@RequestMapping("/api/v1/callback")
public class CallbackController {

    private final CallbackService callbackService;

    /** 计划执行对账写入口（R-02J2；只写 task_plan_steps）。 */
    private final PlanProgressCallbackService planProgressCallbackService;

    public CallbackController(CallbackService callbackService,
                              PlanProgressCallbackService planProgressCallbackService) {
        this.callbackService = callbackService;
        this.planProgressCallbackService = planProgressCallbackService;
    }

    /**
     * 回调任务状态（写入表 {@code tasks}）。
     *
     * <p>{@code PUT /api/v1/callback/tasks/{task_id}/status}；请求体为强类型
     * {@link CallbackTaskStatusRequest}（契约 G0-3 已定义）。</p>
     */
    @PutMapping("/tasks/{task_id}/status")
    public ApiResponse<Void> callbackTaskStatus(@PathVariable("task_id") Long taskId,
                                                @Valid @RequestBody CallbackTaskStatusRequest request) {
        callbackService.callbackTaskStatus(taskId, request);
        return ApiResponse.ok();
    }

    /**
     * 回调运行心跳（写入表 {@code task_runs}，P5/V2 / T0-2a）。
     *
     * <p>{@code PUT /api/v1/callback/tasks/{task_id}/runs/{run_id}/heartbeat}；
     * 请求体可空（可选 {@code heartbeat_at} / {@code host}）。只更新心跳，
     * 不改 {@code tasks.status}；run 不存在返回 404。</p>
     */
    @PutMapping("/tasks/{task_id}/runs/{run_id}/heartbeat")
    public ApiResponse<Void> callbackTaskRunHeartbeat(
            @PathVariable("task_id") Long taskId,
            @PathVariable("run_id") String runId,
            @RequestBody(required = false) CallbackRunHeartbeatRequest request) {
        callbackService.heartbeatRun(taskId, runId, request);
        return ApiResponse.ok();
    }

    /**
     * 回调任务步骤（写入表 {@code task_steps}）。
     *
     * <p>{@code POST /api/v1/callback/tasks/{task_id}/steps}；请求体为强类型
     * {@link CallbackTaskStepRequest}（契约 G0-3 已定义）。</p>
     */
    @PostMapping("/tasks/{task_id}/steps")
    public ApiResponse<Void> callbackTaskStep(@PathVariable("task_id") Long taskId,
                                              @Valid @RequestBody CallbackTaskStepRequest request) {
        callbackService.callbackTaskStep(taskId, request);
        return ApiResponse.ok();
    }

    /**
     * 回调工具结果原文入账（写入表 {@code tool_result_events}，P6/A1）。
     *
     * <p>{@code POST /api/v1/callback/tasks/{task_id}/tool-results}；Python 每执行完一个工具
     * 回调一次，上报【折叠前的完整正文】，作为上下文折叠（P6/C1）的可回溯依据。
     * 只追加，不修改 {@code tasks} / {@code task_steps}；重复投递按已入账处理。
     * {@code data} 为账本行 id，Python 折叠脚注据此引用原文。</p>
     */
    @PostMapping("/tasks/{task_id}/tool-results")
    public ApiResponse<Long> callbackToolResult(@PathVariable("task_id") Long taskId,
                                                @Valid @RequestBody CallbackToolResultRequest request) {
        return ApiResponse.ok(callbackService.callbackToolResult(taskId, request));
    }

    /**
     * 读取工具结果账本片段（CLC-R1 / R1-B，只读）。
     *
     * <p>{@code GET /api/v1/callback/tasks/{task_id}/tool-results/{result_id}}；
     * {@code user_id} 必填，{@code offset}/{@code max_chars} 可选（默认 0 / 8000）。
     * 只返回切片与元数据，不返回整份正文；任务/行不属于该用户/任务时统一 404。</p>
     */
    @GetMapping("/tasks/{task_id}/tool-results/{result_id}")
    public ApiResponse<CallbackToolResultReadData> callbackReadToolResult(
            @PathVariable("task_id") Long taskId,
            @PathVariable("result_id") Long resultId,
            @RequestParam("user_id") Long userId,
            @RequestParam(value = "offset", required = false, defaultValue = "0") Integer offset,
            @RequestParam(value = "max_chars", required = false,
                    defaultValue = "8000") Integer maxChars) {
        return ApiResponse.ok(callbackService.readToolResult(taskId, userId, resultId, offset, maxChars));
    }

    /**
     * 回调对话日志（写入表 {@code conversation_logs}）。
     *
     * <p>{@code POST /api/v1/callback/conversations}</p>
     */
    /** PUT /api/v1/callback/tasks/{task_id}/plan —— Python 回调已生成的计划步骤。 */
    @PutMapping("/tasks/{task_id}/plan")
    public ApiResponse<Void> callbackTaskPlan(
            @PathVariable("task_id") Long taskId,
            @Valid @RequestBody CallbackTaskPlanRequest request) {
        callbackService.callbackTaskPlan(taskId, request);
        return ApiResponse.ok(null);
    }

    /**
     * 回调计划执行对账（写入表 {@code task_plan_steps}，R-02J2）。
     *
     * <p>{@code POST /api/v1/callback/tasks/{task_id}/plan-progress}；Python 执行期批量
     * 上报「计划 vs 实际」状态，Java 按 {@code (task_id, run_id, step_order)} 幂等 upsert。
     * 只写对账表，不改 {@code tasks}/{@code task_steps}/任务状态机。</p>
     *
     * @return {@code {task_id, run_id, upserted}}；{@code run_id} 可为 null（legacy）
     */
    @PostMapping("/tasks/{task_id}/plan-progress")
    public ApiResponse<CallbackTaskPlanProgressResponse> callbackTaskPlanProgress(
            @PathVariable("task_id") Long taskId,
            @Valid @RequestBody CallbackTaskPlanProgressRequest request) {
        return ApiResponse.ok(planProgressCallbackService.upsertPlanProgress(taskId, request));
    }

    @PostMapping("/conversations")
    public ApiResponse<Void> callbackConversation(@Valid @RequestBody CallbackConversationRequest request) {
        callbackService.callbackConversation(request);
        return ApiResponse.ok();
    }

    /**
     * 回调产出文件（写入表 {@code outputs}）。
     *
     * <p>{@code POST /api/v1/callback/outputs}</p>
     */
    @PostMapping("/outputs")
    public ApiResponse<Void> callbackOutput(@Valid @RequestBody CallbackOutputRequest request) {
        callbackService.callbackOutput(request);
        return ApiResponse.ok();
    }

    /**
     * 回调发送通知（写入表 {@code notifications}）。
     *
     * <p>{@code POST /api/v1/callback/notifications}</p>
     */
    @PostMapping("/notifications")
    public ApiResponse<Void> callbackNotification(@Valid @RequestBody CallbackNotificationRequest request) {
        callbackService.callbackNotification(request);
        return ApiResponse.ok();
    }

    /**
     * 回调全局记忆（写入表 {@code global_memories}）。
     *
     * <p>{@code POST /api/v1/callback/memories}</p>
     *
     * <p>响应 {@code data} 为新建记录 id（幂等命中时为已有记录 id），供 Python 建向量索引。</p>
     */
    @PostMapping("/memories")
    public ApiResponse<Long> callbackMemory(@Valid @RequestBody CallbackMemoryRequest request) {
        return ApiResponse.ok(callbackService.callbackMemory(request));
    }

    /**
     * 回调通信审计消息（写入表 {@code agent_messages}，M1-D）。
     *
     * <p>{@code POST /api/v1/callback/messages}；请求体为强类型
     * {@link CallbackMessageRequest}（M1-G0 契约新增）。</p>
     */
    @PostMapping("/messages")
    public ApiResponse<Void> callbackMessage(@Valid @RequestBody CallbackMessageRequest request) {
        callbackService.callbackMessage(request);
        return ApiResponse.ok();
    }

    /**
     * 回调结构化工作报告（写入表 {@code work_reports}，M1-F）。
     *
     * <p>{@code POST /api/v1/callback/reports}；请求体为强类型
     * {@link CallbackReportRequest}（M1-G0 契约新增）。</p>
     */
    @PostMapping("/reports")
    public ApiResponse<Void> callbackReport(@Valid @RequestBody CallbackReportRequest request) {
        callbackService.callbackReport(request);
        return ApiResponse.ok();
    }

    /**
     * 回调成本统计（写入表 {@code llm_usage}，M1-G）。
     *
     * <p>{@code POST /api/v1/callback/usage}；请求体为强类型
     * {@link CallbackUsageRequest}（M1-G0 契约新增）。</p>
     */
    @PostMapping("/usage")
    public ApiResponse<Void> callbackUsage(@Valid @RequestBody CallbackUsageRequest request) {
        callbackService.callbackUsage(request);
        return ApiResponse.ok();
    }
}