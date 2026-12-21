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
import com.verbot.agent.client.dto.McpTestData;
import com.verbot.agent.client.dto.McpTestPayload;
import com.verbot.agent.client.dto.PythonTaskSnapshotData;
import com.verbot.agent.client.dto.PythonTaskSnapshotsData;
import com.verbot.agent.client.dto.SessionCompactData;
import com.verbot.agent.client.dto.SupervisorTaskPayload;
import com.verbot.agent.client.dto.TaskExecutePayload;
import com.verbot.agent.client.dto.TaskPermissionPayload;
import com.verbot.agent.client.dto.TaskInputPayload;
import com.verbot.agent.client.dto.TaskStopPayload;
import com.verbot.agent.dto.response.AgentDraftData;
import com.verbot.learning.dto.LearningDecayData;
import com.verbot.learning.dto.LearningRuntimeStateData;
import com.verbot.learning.dto.TaskFeedbackData;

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
     * {@code POST /api/v1/tasks/{task_id}/feedback} —— 任务显式「有用 / 没用」评价（LA-11 / D1）。
     *
     * <p>Python 读取任务召回映射（Redis）并应用 explicit_positive / explicit_negative；
     * 开关关闭 / 无召回 / 重复评价均以 data 标记返回，不抛业务错误。</p>
     */
    TaskFeedbackData submitTaskFeedback(long taskId, long userId, long agentId, boolean useful);

    /**
     * {@code GET /api/v1/internal/learning/runtime-state} —— Python 学习适应运行时状态
     * （LA-15 自动降级作业判断是否处于 enforce；只读）。
     */
    LearningRuntimeStateData getLearningRuntimeState();

    /**
     * {@code POST /api/v1/internal/learning/decay} —— 触发 Python 对私有记忆应用效用衰减（LA-15）。
     */
    LearningDecayData triggerLearningDecay(double minDays, int maxRows);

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

    /**
     * {@code POST /api/v1/mcp/test} —— MCP 连接测试（2026-12-11）。
     *
     * <p>携带解密后的 env/headers 建连并拉取工具目录；Python 侧只做连接测试，
     * 不注册任何工具、不写业务表。返回 {@code ok/tools/error}，不抛 5xx 语义的业务错误
     * （由上层决定如何落库）。</p>
     */
    McpTestData testMcpServer(McpTestPayload payload);

    /** {@code POST /api/v1/sessions/{session_id}/compact} —— 会话上下文压缩（手动触发）。 */
    SessionCompactData compactSession(long userId, long agentId, String sessionId, int keepRecent);

    /**
     * {@code GET /api/v1/tasks/{task_id}/snapshots} —— 列出任务 AG-4 checkpoint（Wave 2，只读）。
     *
     * <p>Python 侧按 {@code workspace_path} 校验 manifest 一致性；AG-4 未启用时返回
     * {@code available=false + reason_code=snapshot_disabled}。不可达 / 5xx 抛
     * {@link com.verbot.common.exception.ServiceUnavailableException}（对外 503），
     * 4xx 按资源/参数错误抛出，由上层决定是否降级。
     *
     * @param workspacePath 任务工作区绝对路径（Java 从 tasks.workspace_path 读取）
     * @param limit         返回 checkpoint 条数（1..50）
     */
    PythonTaskSnapshotsData listTaskSnapshots(long taskId, String workspacePath, int limit);

    /**
     * {@code GET /api/v1/tasks/{task_id}/snapshots/{checkpoint_id}} —— 读取单 checkpoint
     * 的文件与 Diff（Wave 2，只读）。
     *
     * <p>checkpoint 不属于任务 → 40401；路径越界/符号链接 → 40001；不可达 / 5xx → 503。
     *
     * @param path         可选单文件相对路径（null/空 = 聚合 Diff）
     * @param contextLines unified diff 上下文行数（0..10，null = 默认 3）
     * @param maxChars     Diff 文本上限（1..500000，null = 默认 200000）
     */
    PythonTaskSnapshotData getTaskSnapshot(long taskId, String checkpointId, String workspacePath,
                                           String path, Integer contextLines, Integer maxChars);
}