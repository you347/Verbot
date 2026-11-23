package com.verbot.task.service;

import com.verbot.task.dto.TeamPlanPythonPayload;
import com.verbot.task.dto.TeamPlanV1;

/**
 * Java → Python 团队方案内部客户端（WB-14）。
 *
 * <p>定义成接口以便单测用 Mock 断言下发请求体，无需真实连接 Python。
 * 实现必须走 localhost + {@code X-Internal-Key}，失败不静默、不伪造方案。</p>
 */
public interface TeamPlanPythonClient {

    /**
     * {@code POST /api/v1/internal/tasks/{task_id}/team-plan} —— Leader LLM 生成
     * {@code team_plan_v1} 草案（Python 侧零副作用；一次调用一次 LLM）。
     *
     * @param parentTaskId 父任务 ID（路径参数）
     * @param payload      父任务输入 + Agent 简目 + 剩余预算 + 可选 instruction
     * @return 已通过 Python 请求侧快速校验的团队方案
     * @throws TeamPlanUpstreamException 400/422/502（安全文案，不含 prompt/密钥）
     */
    TeamPlanV1 propose(long parentTaskId, TeamPlanPythonPayload payload);
}