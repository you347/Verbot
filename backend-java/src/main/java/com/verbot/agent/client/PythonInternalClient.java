package com.verbot.agent.client;

import com.verbot.agent.client.dto.AgentDraftPayload;
import com.verbot.agent.client.dto.AgentStartPayload;
import com.verbot.agent.client.dto.CommMessagePayload;
import com.verbot.agent.client.dto.DecomposeTaskPayload;
import com.verbot.agent.client.dto.DecomposeTaskResult;
import com.verbot.agent.client.dto.MemoryReindexPayload;
import com.verbot.agent.client.dto.MemoryReindexResult;
import com.verbot.agent.client.dto.MemorySearchData;
import com.verbot.agent.client.dto.MemorySearchPayload;
import com.verbot.agent.client.dto.MandateRevokedPayload;
import com.verbot.agent.client.dto.SupervisorTaskPayload;
import com.verbot.agent.client.dto.TaskExecutePayload;
import com.verbot.agent.client.dto.TaskPermissionPayload;
import com.verbot.agent.client.dto.TaskInputPayload;
import com.verbot.agent.client.dto.TaskStopPayload;
import com.verbot.agent.dto.response.AgentDraftData;

/**
 * Java -> Python 内部接口客户端（{@code python-internal.yaml} 的 5 个入口 + M1-B draft +
 * M1-H 新增的编排 / 通信入口）。
 *
 * <p>说明：定义成接口以便在单测中以 Mock 替换，从而断言"下发请求体"的结构
 * （含 {@code user_id} 与 {@code agent_config.api_key}），无需真实连接 Python。</p>
 *
 * <p>实现约定：一律走 localhost 且携带 {@code X-Internal-Key}；失败不静默、不伪造成功。</p>
 */
public interface PythonInternalClient {

    /** {@code POST /api/v1/agents/{agent_id}/start} —— 启动 Agent。 */
    void startAgent(long agentId, AgentStartPayload payload);

    /**
     * {@code POST /api/v1/agents/draft} —— 自然语言生成 Agent 定义草稿（M1-B，仅草稿不落库）。
     *
     * @return Python 返回的结构化草稿与兜底标记
     */
    AgentDraftData draftAgent(AgentDraftPayload payload);

    /** {@code POST /api/v1/agents/{agent_id}/stop} —— 停止 Agent。 */
    void stopAgent(long agentId);

    /** {@code POST /api/v1/tasks/execute} —— 下发任务执行。 */
    void executeTask(TaskExecutePayload payload);

    /** {@code POST /api/v1/tasks/{task_id}/stop} —— 停止任务。 */
    void stopTask(long taskId, TaskStopPayload payload);

    /** {@code POST /api/v1/tasks/{task_id}/pause} —— 请求在安全边界暂停（AA-18）。 */
    void pauseTask(long taskId);

    /** {@code POST /api/v1/tasks/{task_id}/resume} —— 从安全边界恢复（AA-18）。 */
    void resumeTask(long taskId);

    /**
     * {@code POST /api/v1/tasks/{task_id}/mandate/revoked} —— 通知 Python Mandate 已撤销（V3-P）。
     *
     * <p>T0-3b：只通知 + Python 在安全点重校验，不做 stop_task 硬停；任务未运行时 Python 侧幂等 no-op。</p>
     */
    void notifyMandateRevoked(long taskId, String reason);

    /** {@code POST /api/v1/tasks/{task_id}/input} —— 转发用户输入回复。 */
    void submitTaskInput(long taskId, TaskInputPayload payload);

    /**
     * {@code POST /api/v1/tasks/{task_id}/permission} —— 转发操作许可决定。
     *
     * <p>高风险工具执行前 Python 会挂起并发 WS 事件，用户在前端选择后经此回执。</p>
     */
    void submitToolPermission(long taskId, TaskPermissionPayload payload);

    /**
     * {@code POST /api/v1/tasks/supervisor} —— 多 Agent 编排（M1-E）。
     *
     * <p>Java 已建好子任务行（{@code parent_task_id} 非空）后调用；
     * 触发调度器排程 → 参数化 worker 并行 → 管理者汇总。</p>
     */
    void runSupervisor(SupervisorTaskPayload payload);

    /** {@code POST /api/v1/comm/messages} —— 通信中心 8 步流程（M1-D）。 */
    void sendCommMessage(CommMessagePayload payload);

    /**
     * {@code POST /api/v1/memories/search} —— 记忆语义检索（P3 / T38）。
     *
     * <p>Python 信任 Java 传入的 {@code user_id}；失败抛业务错误，不降级为关键词匹配。</p>
     */
    MemorySearchData searchMemories(MemorySearchPayload payload);

    /**
     * {@code POST /api/v1/memories/reindex} —— 全局长期记忆索引重建（W3-A）。
     *
     * <p>Java 传入 {@code user_id} 与待重建条目；Python 只对缺失向量计费。</p>
     */
    MemoryReindexResult reindexMemories(MemoryReindexPayload payload);

    /**
     * {@code POST /api/v1/tasks/decompose} —— 自动拆解：Leader LLM 生成候选子任务方案（WB-7A）。
     *
     * <p>一次调用生成 2..max 个方案，<b>零副作用</b>（Python 不写业务表、不执行工具）；
     * 用户确认后才由既有 {@code /tasks/supervisor} 执行。失败按 400/422/502 抛
     * {@link PythonDecomposeException}（安全文案，不含 prompt/密钥）。</p>
     */
    DecomposeTaskResult decomposeTask(DecomposeTaskPayload payload);
}