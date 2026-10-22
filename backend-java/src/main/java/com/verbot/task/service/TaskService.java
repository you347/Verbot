package com.verbot.task.service;

import com.verbot.common.api.PageResult;
import com.verbot.task.dto.request.TaskConfirmRequest;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.dto.request.TaskInputRequest;
import com.verbot.task.dto.request.TaskSuperviseRequest;
import com.verbot.task.dto.request.TaskUpdateRequest;
import com.verbot.task.dto.response.TaskActionData;
import com.verbot.task.dto.response.TaskCreateData;
import com.verbot.task.dto.response.TaskDetail;
import com.verbot.task.dto.response.TaskListItem;
import com.verbot.task.dto.response.TaskRetryData;
import com.verbot.task.dto.response.TaskStopData;
import com.verbot.task.dto.response.TaskSuperviseData;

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
    PageResult<TaskListItem> list(int page, int size, Long agentId, String status);

    /** 新建任务（校验 Agent 归属与任务数上限）。 */
    TaskCreateData create(TaskCreateRequest request);

    /** 任务详情（含步骤时间线）。 */
    TaskDetail getDetail(long taskId);

    /** 下发执行（调 Python {@code POST /api/v1/tasks/execute}）。 */
    TaskActionData execute(long taskId);

    /** 确认计划（plan 模式）。 */
    TaskActionData confirm(long taskId, TaskConfirmRequest request);

    /** 停止任务（调 Python {@code POST /api/v1/tasks/{task_id}/stop}）。 */
    TaskStopData stop(long taskId);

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
}