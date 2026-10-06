package com.verbot.agent.client;

import com.verbot.agent.client.dto.AgentStartPayload;
import com.verbot.agent.client.dto.TaskExecutePayload;
import com.verbot.agent.client.dto.TaskInputPayload;
import com.verbot.agent.client.dto.TaskStopPayload;

/**
 * Java -> Python 内部接口客户端（{@code python-internal.yaml} 的 5 个入口）。
 *
 * <p>说明：定义成接口以便在单测中以 Mock 替换，从而断言"下发请求体"的结构
 * （含 {@code user_id} 与 {@code agent_config.api_key}），无需真实连接 Python。</p>
 *
 * <p>实现约定：一律走 localhost 且携带 {@code X-Internal-Key}；失败不静默、不伪造成功。</p>
 */
public interface PythonInternalClient {

    /** {@code POST /api/v1/agents/{agent_id}/start} —— 启动 Agent。 */
    void startAgent(long agentId, AgentStartPayload payload);

    /** {@code POST /api/v1/agents/{agent_id}/stop} —— 停止 Agent。 */
    void stopAgent(long agentId);

    /** {@code POST /api/v1/tasks/execute} —— 下发任务执行。 */
    void executeTask(TaskExecutePayload payload);

    /** {@code POST /api/v1/tasks/{task_id}/stop} —— 停止任务。 */
    void stopTask(long taskId, TaskStopPayload payload);

    /** {@code POST /api/v1/tasks/{task_id}/input} —— 转发用户输入回复。 */
    void submitTaskInput(long taskId, TaskInputPayload payload);
}