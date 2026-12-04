package com.verbot.task.service;

import com.verbot.common.api.PageResult;
import com.verbot.task.dto.TaskPlanStep;
import com.verbot.task.dto.request.TaskDecomposeRequest;
import com.verbot.task.dto.request.TaskPermissionRequest;
import com.verbot.task.dto.request.TaskConfirmRequest;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.dto.request.TaskInputRequest;
import com.verbot.task.dto.request.TaskMandateRevokeRequest;
import com.verbot.task.dto.request.TaskSuperviseRequest;
import com.verbot.task.dto.request.TaskUpdateRequest;
import com.verbot.task.dto.response.TaskActionData;
import com.verbot.task.dto.response.TaskCreateData;
import com.verbot.task.dto.response.TaskDecomposeData;
import com.verbot.task.dto.response.TaskDetail;
import com.verbot.task.dto.response.TaskListItem;
import com.verbot.task.dto.response.TaskPlanStepsData;
import com.verbot.task.dto.response.TaskRetryData;
import com.verbot.task.dto.response.TaskStopData;
import com.verbot.task.dto.response.TaskSuperviseData;
import com.verbot.task.dto.response.ToolPermissionPendingData;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 任务模块服务接口。
 *
 * <p>用途：承载任务 CRUD 与执行编排，对应表 {@code tasks} / {@code task_steps} /
 * {@code task_snapshots}。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第七节（tag: task）；
 * {@code contracts/openapi/python-internal.yaml}（Java -> Python 下发）；
 * {@code database/schema.sql} tasks 表（status: created/planning/executing/waiting_input/
 * done/error/retrying/cancelled）。</p>
 *
 * <p>鉴权：实现类从登录态取 {@code userId}，所有查询/写入强制带 {@code user_id}。</p>
 */
public interface TaskService {

    /** 任务列表（分页，可按 agent_id / status 过滤）。 */
    default PageResult<TaskListItem> list(int page, int size, Long agentId, String status) {
        return list(page, size, agentId, status, null);
    }

    /** 任务列表（分页，额外可按 session_id 过滤；P4.5 §6.6）。 */
    PageResult<TaskListItem> list(int page, int size, Long agentId, String status, String sessionId);

    /** 新建任务（校验 Agent 归属与任务数上限）。 */
    TaskCreateData create(TaskCreateRequest request);

    /**
     * 以指定用户身份新建任务（只落 {@code status=created}，不下发）。
     *
     * <p>供 {@code SessionMessageService} 在发送消息的事务内建 Task 行：
     * 建行与 user 消息、会话计数必须同事务提交，派发由调用方在提交后触发。</p>
     */
    TaskCreateData create(long userId, TaskCreateRequest request);

    /**
     * 以指定用户身份下发执行。
     *
     * <p>供 {@code SessionMessageService} 在事务提交后（{@code afterCommit}）派发新任务。</p>
     */
    TaskActionData execute(long userId, long taskId);

    /**
     * 以指定用户身份提交用户输入（续写 {@code waiting_input} 任务）。
     *
     * <p>供 {@code SessionMessageService} 在事务提交后派发续写消息。</p>
     */
    TaskActionData replyInput(long userId, long taskId, TaskInputRequest request);

    /**
     * 以指定用户身份建任务并立即下发执行，返回任务 ID。
     *
     * <p>给定时调度器用：它没有登录态，但必须遵守同一套归属与配额校验。</p>
     */
    long createAndDispatch(long userId, TaskCreateRequest request);

    /** 任务详情（含步骤时间线）。 */
    TaskDetail getDetail(long taskId);

    /** 下发执行（调 Python {@code POST /api/v1/tasks/execute}）。 */
    TaskActionData execute(long taskId);

    /** 确认计划（plan 模式）。 */
    TaskActionData confirm(long taskId, TaskConfirmRequest request);

    /**
     * 修改计划步骤（只保存、不触发执行；T32 / L1-P3-2）。
     *
     * <p>整体覆盖 {@code tasks.plan_steps}，order 重排 1..N；仅在计划尚未执行时可改，
     * 已开始执行或已结束返回 HTTP 409。</p>
     */
    TaskPlanStepsData updatePlanSteps(long taskId, List<TaskPlanStep> steps);

    /** 回执高风险工具的操作许可（转发 Python）。 */
    void submitPermission(long taskId, TaskPermissionRequest request);

    /**
     * owner-only 查询仍 pending 的审批请求（V2-A1；浏览器刷新/重连补拉）。
     *
     * <p>只返回当前用户该任务未过期的 requested/submitting/failed；过期按 expired 处理。</p>
     */
    List<ToolPermissionPendingData> listPendingPermissions(long taskId, String status);

    /** 停止任务（调 Python {@code POST /api/v1/tasks/{task_id}/stop}）。 */
    TaskStopData stop(long taskId);

    /** 运行中任务安全暂停（AA-18；调 Python pause，成功后才落 paused）。 */
    TaskActionData pause(long taskId);

    /** 从安全边界恢复暂停任务（AA-18）。 */
    TaskActionData resume(long taskId);

    /** 重试失败任务。 */
    TaskRetryData retry(long taskId);

    /** 用户输入回复（调 Python {@code POST /api/v1/tasks/{task_id}/input}）。 */
    TaskActionData replyInput(long taskId, TaskInputRequest request);

    /**
     * 多 Agent 编排：依据子任务描述建子任务行（{@code parent_task_id} 非空）并派发（M1-E）。
     *
     * <p>调 Python {@code POST /api/v1/tasks/supervisor}；子任务行由 Java 落库，
     * Python 仅据 {@code task_id} 执行并经回调更新状态（ADR §5 业务表只 Java 写）。</p>
     */
    TaskSuperviseData supervise(long taskId, TaskSuperviseRequest request);

    /**
     * 自动拆解：Leader LLM 生成 2..max_subtasks 个候选子任务方案（WB-7A Stage A）。
     *
     * <p>仅任务所有者、仅顶层任务；一次调用一次 LLM；<b>零副作用</b>——
     * 不建子任务/run/mandate、不改任务状态、不调 {@code /tasks/supervisor}。
     * 用户确认后前端才走既有 {@link #supervise(long, TaskSuperviseRequest)}。</p>
     *
     * @param taskId  顶层任务 ID（须属于当前用户）
     * @param request {@code max_subtasks}（2..4，缺省 3）与可选 {@code instruction}（≤500 字）
     * @return 候选方案（agent_id/description/depends_on/reason）
     */
    TaskDecomposeData decompose(long taskId, TaskDecomposeRequest request);

    /**
     * 更新任务（重命名 / 置顶）。
     *
     * @param taskId  任务 ID（须属于当前用户且未删除）
     * @param request 待更新字段（title / pinned，均可为空表示不修改）
     * @return 更新后的任务详情
     */
    TaskDetail updateTask(long taskId, TaskUpdateRequest request);

    /**
     * 删除任务（**软删除**：置 {@code is_deleted=1}，数据保留可追溯）。
     *
     * @param taskId 任务 ID（须属于当前用户）
     */
    void deleteTask(long taskId);

    /**
     * 撤销任务授权（仅任务所有者；P5/V3）。
     *
     * <p>只写 {@code revoked_at/revoked_by/revoke_reason} 与 {@code task_events(mandate_revoked)}，
     * 不硬停当前 run（T0 裁决 T0-3b）。已撤销时幂等返回首次撤销时间。</p>
     */
    MandateRevokeResult revokeMandate(long taskId, TaskMandateRevokeRequest request);

    /** 撤销授权响应（{@code task_id} / {@code revoked_at}）。 */
    record MandateRevokeResult(Long taskId, LocalDateTime revokedAt) {
    }
}