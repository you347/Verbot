package com.verbot.task.controller;

import com.verbot.agent.client.PythonDecomposeException;
import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.request.ClarifyResumeRequest;
import com.verbot.task.dto.request.SteerRequest;
import com.verbot.task.dto.request.TaskConfirmRequest;
import com.verbot.task.dto.request.TaskDecomposeRequest;
import com.verbot.task.dto.request.TaskPermissionRequest;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.dto.request.TaskInputRequest;
import com.verbot.task.dto.request.TaskMandateRevokeRequest;
import com.verbot.task.dto.request.TaskPlanStepsUpdateRequest;
import com.verbot.task.dto.request.TaskSuperviseRequest;
import com.verbot.task.dto.request.TaskUpdateRequest;
import com.verbot.task.dto.response.ClarifyResumeData;
import com.verbot.task.dto.response.SteerResponse;
import com.verbot.task.dto.response.TaskActionData;
import com.verbot.task.dto.response.TaskChangeSetData;
import com.verbot.task.dto.response.TaskChangesSummaryData;
import com.verbot.task.dto.response.TaskCreateData;
import com.verbot.task.dto.response.TaskDecomposeData;
import com.verbot.task.dto.response.TaskDetail;
import com.verbot.task.dto.response.TaskListItem;
import com.verbot.task.dto.response.TaskPlanStepsData;
import com.verbot.task.dto.response.TaskRetryData;
import com.verbot.task.dto.response.TaskStopData;
import com.verbot.task.dto.response.TaskSuperviseData;
import com.verbot.task.dto.response.ToolPermissionPendingData;
import com.verbot.task.service.TaskClarifyService;
import com.verbot.task.service.TaskChangeEvidenceService;
import com.verbot.task.service.PlanStaleException;
import com.verbot.task.service.TaskSteerService;
import com.verbot.task.service.TaskService;
import com.verbot.task.service.ToolPermissionConflictException;
import com.verbot.task.service.ToolPermissionGoneException;

import jakarta.validation.Valid;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;
import java.util.Map;

/**
 * 任务模块接口，路径与 {@code contracts/openapi/java-api.yaml} 第七节严格一致。
 *
 * <p>鉴权：全部需登录（{@code SaTokenConfig} 仅放行 {@code /api/v1/auth/**} 等）；
 * 未登录返回 40101，越权访问他人任务返回 40401。</p>
 *
 * <p>端点清单：</p>
 * <ul>
 *   <li>GET  /api/v1/tasks                    任务列表</li>
 *   <li>POST /api/v1/tasks                    新建任务（command_mode = plan/goal）</li>
 *   <li>GET  /api/v1/tasks/{task_id}          任务详情（含步骤时间线）</li>
 *   <li>POST /api/v1/tasks/{task_id}/execute  下发执行（调 Python）</li>
 *   <li>POST /api/v1/tasks/{task_id}/confirm  确认计划</li>
 *   <li>POST /api/v1/tasks/{task_id}/stop     停止任务（调 Python）</li>
 *   <li>POST /api/v1/tasks/{task_id}/retry    重试任务</li>
 *   <li>POST /api/v1/tasks/{task_id}/input    用户输入回复（调 Python）</li>
 *   <li>POST /api/v1/tasks/{task_id}/clarify  澄清卡续跑（SE-6B / D58，调 Python）</li>
 *   <li>POST /api/v1/tasks/{task_id}/steer    运行中插话（SE-7B / D58，调 Python）</li>
 *   <li>POST /api/v1/tasks/{task_id}/supervise 多 Agent 编排：拆子任务并派发（M1-E，调 Python）</li>
 *   <li>POST /api/v1/tasks/{task_id}/mandate/revoke 撤销任务授权（P5/V3，不硬停 run）</li>
 * </ul>
 */
@RestController
@RequestMapping("/api/v1/tasks")
public class TaskController {

    private final TaskService taskService;

    /** 澄清卡续跑转发（SE-6B / D58）；单参构造（既有单测）下为 {@code null}。 */
    private final TaskClarifyService taskClarifyService;

    public TaskController(TaskService taskService) {
        this(taskService, null);
    }

    @Autowired
    public TaskController(TaskService taskService, TaskClarifyService taskClarifyService) {
        this.taskService = taskService;
        this.taskClarifyService = taskClarifyService;
    }

    /**
     * 运行中插话转发（SE-7B / D58）。
     *
     * <p>字段注入而非构造器注入：SE-6B 已占用两个构造器（并行泳道交付），本卡只允许**新增**、
     * 不改既有构造器签名；Spring 构造器注入后回填本字段。</p>
     */
    @Autowired
    private TaskSteerService taskSteerService;

    /**
     * 任务变更证据（Wave 2，只读）。
     *
     * <p>字段注入与 {@link #taskSteerService} 同理：不改既有构造器签名，Spring 回填。</p>
     */
    @Autowired
    private TaskChangeEvidenceService taskChangeEvidenceService;

    @GetMapping
    public ApiResponse<PageResult<TaskListItem>> list(
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "20") int size,
            @RequestParam(value = "agent_id", required = false) Long agentId,
            @RequestParam(value = "status", required = false) String status,
            @RequestParam(value = "session_id", required = false) String sessionId) {
        return ApiResponse.ok(taskService.list(page, size, agentId, status, sessionId));
    }

    @PostMapping
    public ApiResponse<TaskCreateData> create(@Valid @RequestBody TaskCreateRequest request) {
        return ApiResponse.ok(taskService.create(request));
    }

    @GetMapping("/{task_id}")
    public ApiResponse<TaskDetail> getDetail(@PathVariable("task_id") long taskId) {
        return ApiResponse.ok(taskService.getDetail(taskId));
    }

    /**
     * owner-only 查询仍 pending 的审批请求（V2-A1，additive）。
     *
     * <p>浏览器刷新/WS 重连后补拉；只返回当前用户该任务未过期的
     * requested/submitting/failed（过期按 expired 处理，不返回）。</p>
     */
    @GetMapping("/{task_id}/permissions")
    public ApiResponse<List<ToolPermissionPendingData>> pendingPermissions(
            @PathVariable("task_id") long taskId,
            @RequestParam(value = "status", defaultValue = "pending") String status) {
        return ApiResponse.ok(taskService.listPendingPermissions(taskId, status));
    }

    /**
     * 回执高风险工具的操作许可。
     *
     * <p>用户在前端看到命令原文后选择「允许一次 / 本任务内允许 / 拒绝」，
     * 决定经 Java 持久化并转发给挂起中的 Python 工具循环。</p>
     *
     * <p>V2-A1 状态口径：不存在 404；已过期 410（固定 Gone）；已决同决定 200 幂等、
     * 异决定 409；转发失败 500 且原请求保留可重试。Python 侧还会复核
     * {@code tool/args_hash/policy_version/run_id}，不符即拒绝执行。</p>
     */
    @PostMapping("/{task_id}/permission")
    public ApiResponse<Void> submitPermission(
            @PathVariable("task_id") long taskId,
            @Valid @RequestBody TaskPermissionRequest request) {
        taskService.submitPermission(taskId, request);
        return ApiResponse.ok(null);
    }

    /** V2-A1：审批已决异决定/状态冲突 → HTTP 409 + 冻结码 40001（不扩充码表）。 */
    @ExceptionHandler(ToolPermissionConflictException.class)
    public ResponseEntity<ApiResponse<Void>> handleToolPermissionConflict(
            ToolPermissionConflictException ex) {
        return ResponseEntity.status(HttpStatus.CONFLICT)
                .body(ApiResponse.fail(ResultCode.PARAM_INVALID, ex.getMessage()));
    }

    /**
     * R-02：计划已陈旧（expected_plan_hash 不符/缺失）→ HTTP 409 + 40001 +
     * {@code data.reason_code=plan_stale}，任务保持原状态。
     *
     * <p>用局部处理器而不是改全局 {@code GlobalExceptionHandler}（common 不在本卡白名单）；
     * 冻结码表不扩充，reason_code 放在 data 中供前端机器识别。</p>
     */
    @ExceptionHandler(PlanStaleException.class)
    public ResponseEntity<ApiResponse<Map<String, String>>> handlePlanStale(PlanStaleException ex) {
        return ResponseEntity.status(HttpStatus.CONFLICT)
                .body(new ApiResponse<>(ResultCode.PARAM_INVALID.getCode(), ex.getMessage(),
                        Map.of("reason_code", "plan_stale")));
    }

    /**
     * V2-A1：审批已过期/已结束 → HTTP 410 + 冻结码 40401。
     *
     * <p>body 用 40401（资源不存在）而非 40001：前端 ApiError.code 优先取 body.code，
     * 只有 40401 会走「expired 不再重试」分支；HTTP 410 仍保留 Gone 语义。</p>
     */
    @ExceptionHandler(ToolPermissionGoneException.class)
    public ResponseEntity<ApiResponse<Void>> handleToolPermissionGone(ToolPermissionGoneException ex) {
        return ResponseEntity.status(HttpStatus.GONE)
                .body(ApiResponse.fail(ResultCode.NOT_FOUND, ex.getMessage()));
    }

    /**
     * 任务变更证据摘要（Wave 2，additive，只读）。
     *
     * <p>snapshot-first：AG-4 checkpoint 提供精确 before/after；AG-4 未启用/无 checkpoint
     * 时降级为 {@code task_steps} 写工具触碰文件（无内容 Diff）。Python 快照服务不可达
     * 返回 503（50001），不伪装成「没有变更」。</p>
     *
     * @param taskId 任务 ID（正整数）
     * @param limit  checkpoint 条数（1..50，默认 20）
     * @param runId  可选 run_id 过滤（UUID）
     */
    @GetMapping("/{task_id}/changes")
    public ApiResponse<TaskChangesSummaryData> changes(
            @PathVariable("task_id") long taskId,
            @RequestParam(value = "limit", required = false) Integer limit,
            @RequestParam(value = "run_id", required = false) String runId) {
        if (taskChangeEvidenceService == null) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "变更证据服务未装配");
        }
        return ApiResponse.ok(taskChangeEvidenceService.listChanges(taskId, limit, runId));
    }

    /**
     * 单 checkpoint 变更文件与 Diff（Wave 2，additive，只读）。
     *
     * <p>checkpoint 必须属于该 task；{@code path} 只取单文件 Diff，不传则返回聚合 Diff；
     * 路径越界/绝对路径/符号链接 → 400；不存在/越权 → 404。</p>
     *
     * @param taskId       任务 ID（正整数）
     * @param checkpointId checkpoint ID（{@code cp_} 前缀）
     * @param path         可选单文件相对路径（大 Diff 下钻）
     * @param contextLines unified diff 上下文行数（0..10，默认 3）
     * @param maxChars     Diff 文本上限（1..500000，默认 200000）
     */
    @GetMapping("/{task_id}/changes/{checkpoint_id}")
    public ApiResponse<TaskChangeSetData> changeSet(
            @PathVariable("task_id") long taskId,
            @PathVariable("checkpoint_id") String checkpointId,
            @RequestParam(value = "path", required = false) String path,
            @RequestParam(value = "context_lines", required = false) Integer contextLines,
            @RequestParam(value = "max_chars", required = false) Integer maxChars) {
        if (taskChangeEvidenceService == null) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "变更证据服务未装配");
        }
        return ApiResponse.ok(taskChangeEvidenceService.getChangeSet(
                taskId, checkpointId, path, contextLines, maxChars));
    }

    @PostMapping("/{task_id}/execute")
    public ApiResponse<TaskActionData> execute(@PathVariable("task_id") long taskId) {
        return ApiResponse.ok(taskService.execute(taskId));
    }

    @PostMapping("/{task_id}/confirm")
    public ApiResponse<TaskActionData> confirm(@PathVariable("task_id") long taskId,
                                               @Valid @RequestBody TaskConfirmRequest request) {
        return ApiResponse.ok(taskService.confirm(taskId, request));
    }

    /**
     * 修改计划步骤（只保存、不触发执行；T32 / L1-P3-2）。
     *
     * <p>仅在计划尚未执行时可改；已开始执行或已结束返回 HTTP 409。</p>
     */
    @PutMapping("/{task_id}/plan-steps")
    public ApiResponse<TaskPlanStepsData> updatePlanSteps(
            @PathVariable("task_id") long taskId,
            @Valid @RequestBody TaskPlanStepsUpdateRequest request) {
        return ApiResponse.ok(taskService.updatePlanSteps(taskId, request.getSteps()));
    }

    @PostMapping("/{task_id}/stop")
    public ApiResponse<TaskStopData> stop(@PathVariable("task_id") long taskId) {
        return ApiResponse.ok(taskService.stop(taskId));
    }

    /** AA-18：运行中安全暂停（下一个 ReAct turn 边界生效）。 */
    @PostMapping("/{task_id}/pause")
    public ApiResponse<TaskActionData> pause(@PathVariable("task_id") long taskId) {
        return ApiResponse.ok(taskService.pause(taskId));
    }

    /** AA-18：从安全边界恢复。 */
    @PostMapping("/{task_id}/resume")
    public ApiResponse<TaskActionData> resume(@PathVariable("task_id") long taskId) {
        return ApiResponse.ok(taskService.resume(taskId));
    }

    @PostMapping("/{task_id}/retry")
    public ApiResponse<TaskRetryData> retry(@PathVariable("task_id") long taskId) {
        return ApiResponse.ok(taskService.retry(taskId));
    }

    @PostMapping("/{task_id}/input")
    public ApiResponse<TaskActionData> replyInput(@PathVariable("task_id") long taskId,
                                                  @Valid @RequestBody TaskInputRequest request) {
        return ApiResponse.ok(taskService.replyInput(taskId, request));
    }

    /**
     * 澄清卡续跑（SE-6B 动作 3 / ADR D58）。
     *
     * <p>用户对澄清卡提交槽位补丁 / 其他补充 / 跳过，Java 只做归属校验后原样转发 Python：
     * 幂等（同 {@code resume_token} 返回首次结果）、轮数上限、三层记忆回写全在 Python 侧；
     * 既有 {@code /input}（waiting_input 续写）语义**完全不动**。</p>
     *
     * @param taskId  任务 ID
     * @param request 续跑请求体（{@code resume_token} 必填）
     * @return {@code {ok, card_version, new_intents?}}
     */
    @PostMapping("/{task_id}/clarify")
    public ApiResponse<ClarifyResumeData> clarify(@PathVariable("task_id") long taskId,
                                                  @Valid @RequestBody ClarifyResumeRequest request) {
        if (taskClarifyService == null) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "澄清服务未装配");
        }
        return ApiResponse.ok(taskClarifyService.submitClarify(taskId, request));
    }

    /**
     * 运行中插话（SE-7B 动作 2 / ADR D58）。
     *
     * <p>Java 只做归属/运行态校验后原样转发 Python：幂等
     * （{@code steer:{task_id}:{client_message_id}} SETNX）、上限（{@code maxSteerPerRun=5}）、
     * 临界区 pending 与 ReAct 步骤边界注入全在 Python（D58：幂等键写读均 Python）。
     * 生效经既有 {@code conversation_message}（role=user，metadata
     * {@code steered/queueId/atStep}）下发，**无新 WS 事件**；既有
     * {@code /input} / {@code /clarify} 语义完全不动。</p>
     *
     * @param taskId  任务 ID
     * @param request 插话请求体（{@code client_message_id} / {@code queue_id} / {@code version} / {@code payload}）
     * @return {@code {ok, accepted, pending?, reason?, at_step?}}（accepted/pending/reason 透传 Python）
     */
    @PostMapping("/{task_id}/steer")
    public ApiResponse<SteerResponse> steer(@PathVariable("task_id") long taskId,
                                            @Valid @RequestBody SteerRequest request) {
        if (taskSteerService == null) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "插话服务未装配");
        }
        return ApiResponse.ok(taskSteerService.submitSteer(taskId, request));
    }

    @PostMapping("/{task_id}/supervise")
    public ApiResponse<TaskSuperviseData> supervise(@PathVariable("task_id") long taskId,
                                                    @Valid @RequestBody TaskSuperviseRequest request) {
        return ApiResponse.ok(taskService.supervise(taskId, request));
    }

    /**
     * 自动拆解（WB-7A Stage A，additive）：Leader LLM 生成 2..4 个候选子任务方案。
     *
     * <p>仅任务所有者（越权 404）、仅顶层任务（子任务 400）；请求体可省略
     * （默认 {@code max_subtasks=3}）。<b>不写库、不派发</b>：用户确认后前端才调用
     * 既有 {@code POST /api/v1/tasks/{task_id}/supervise}（Q-D2）。</p>
     *
     * <p>上游错误映射：参数非法 400、模型输出不合法 422、模型失败/超时 502
     * （由下方控制器级 {@link ExceptionHandler} 处理，语义见卡 §3.1）。</p>
     */
    @PostMapping("/{task_id}/decompose")
    public ApiResponse<TaskDecomposeData> decompose(
            @PathVariable("task_id") long taskId,
            @Valid @RequestBody(required = false) TaskDecomposeRequest request) {
        return ApiResponse.ok(taskService.decompose(taskId,
                request == null ? new TaskDecomposeRequest() : request));
    }

    /**
     * 自动拆解上游失败 → 400/422/502 统一响应体（控制器级处理器，不动全局冻结码表）。
     *
     * <p>只处理 {@link PythonDecomposeException}；message 为安全文案，不含 prompt/密钥。</p>
     */
    @ExceptionHandler(PythonDecomposeException.class)
    public ResponseEntity<ApiResponse<Void>> handleDecomposeFailure(PythonDecomposeException ex) {
        return ResponseEntity.status(ex.getHttpStatus())
                .body(ApiResponse.fail(ex.getCode(), ex.getMessage()));
    }

    /**
     * 撤销任务授权（P5/V3）。
     *
     * <p>仅任务所有者；只写 revoked_at/revoked_by/revoke_reason + task_events(mandate_revoked)，
     * 不硬停当前 run（T0 裁决 T0-3b）。已撤销时幂等返回首次撤销时间。</p>
     */
    @PostMapping("/{task_id}/mandate/revoke")
    public ApiResponse<TaskService.MandateRevokeResult> revokeMandate(
            @PathVariable("task_id") long taskId,
            @Valid @RequestBody(required = false) TaskMandateRevokeRequest request) {
        return ApiResponse.ok(taskService.revokeMandate(taskId, request));
    }

    /**
     * 更新任务（重命名 / 置顶）。两个字段均可选，只更新传入的字段。
     *
     * @param taskId  任务 ID
     * @param request 待更新字段（title / pinned）
     * @return 更新后的任务详情
     */
    @PatchMapping("/{task_id}")
    public ApiResponse<TaskDetail> updateTask(@PathVariable("task_id") long taskId,
                                              @RequestBody TaskUpdateRequest request) {
        return ApiResponse.ok(taskService.updateTask(taskId, request));
    }

    /**
     * 删除任务（**软删除**：置 {@code is_deleted=1}，数据保留可追溯）。
     *
     * @param taskId 任务 ID
     */
    @DeleteMapping("/{task_id}")
    public ApiResponse<Void> deleteTask(@PathVariable("task_id") long taskId) {
        taskService.deleteTask(taskId);
        return ApiResponse.ok(null);
    }
}