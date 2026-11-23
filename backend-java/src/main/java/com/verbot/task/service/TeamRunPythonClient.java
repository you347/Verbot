package com.verbot.task.service;

import com.verbot.task.dto.TeamRunPayload;

/**
 * Python 团队执行入口客户端（WB-15，task 包内新增；不扩展冻结的 {@code agent/client}）。
 *
 * <p>端点：{@code POST /api/v1/internal/tasks/{parent_task_id}/team-run}（X-Internal-Key）。
 * Python 只调度 WB-14 已创建的成员 run，不新建实体。</p>
 */
public interface TeamRunPythonClient {

    /**
     * 下发团队执行（立即返回；runner 在 Python 后台跑，终态走既有 callback）。
     *
     * @throws TeamPlanUpstreamException Python 未启动（400/422/502，安全文案）
     */
    void startTeamRun(long parentTaskId, TeamRunPayload payload);
}