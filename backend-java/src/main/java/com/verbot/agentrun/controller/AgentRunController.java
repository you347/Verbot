package com.verbot.agentrun.controller;

import com.verbot.agentrun.dto.AgentRunItem;
import com.verbot.agentrun.dto.AgentRunListData;
import com.verbot.agentrun.dto.AgentRunStopData;
import com.verbot.agentrun.service.AgentRunControlService;
import com.verbot.agentrun.service.AgentRunQueryService;
import com.verbot.common.api.ApiResponse;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * AgentRun 只读投影与最小控制面端点（WB-7 / WB-9 已签口径）。
 *
 * <p>端点：</p>
 * <ul>
 *   <li>{@code GET /api/v1/tasks/{task_id}/agent-runs}（WB-7）：该任务自身 run +
 *       直接子任务 runs；</li>
 *   <li>{@code GET /api/v1/agent-runs/{agent_run_id}}（WB-9）：run_id 反查单 run 详情，
 *       复用 {@link AgentRunItem}；只读；</li>
 *   <li>{@code POST /api/v1/agent-runs/{agent_run_id}/stop}（WB-9）：反查 task 后调用
 *       既有 {@code TaskService.stop(task_id)}，返回
 *       {@code {agent_run_id, task_id, status}}；不新增状态/WS。</li>
 * </ul>
 *
 * <p><b>send/wait 不新增端点</b>：send 复用既有
 * {@code POST /api/v1/tasks/{task_id}/input}（waiting_input 续写）或
 * {@code POST /api/v1/tasks/{task_id}/steer}（运行中插话）；wait 由客户端轮询
 * run detail（本文件 GET 端点）实现，不新增服务端阻塞。</p>
 *
 * <p><b>鉴权</b>：{@code SaTokenConfig} 对 {@code /api/v1/**} 统一要求用户 JWT（未登录
 * 401 + 40101）；归属校验在 service 内完成（不存在/越权/已软删统一 40401，不枚举）。</p>
 *
 * <p><b>为什么路径参数用 String 接收</b>：与 WB-3c 事件读端、WB-7 task_id 一致——非法输入
 * 由 service 统一解析并抛 40001，避免 Spring 绑定失败落到全局兜底 500。</p>
 */
@RestController
@RequestMapping("/api/v1")
public class AgentRunController {

    private final AgentRunQueryService agentRunQueryService;

    private final AgentRunControlService agentRunControlService;

    public AgentRunController(AgentRunQueryService agentRunQueryService,
                              AgentRunControlService agentRunControlService) {
        this.agentRunQueryService = agentRunQueryService;
        this.agentRunControlService = agentRunControlService;
    }

    /**
     * 任务 AgentRun 读模型。
     *
     * @param taskId 任务 ID（正整数；非法 400）
     */
    @GetMapping("/tasks/{task_id}/agent-runs")
    public ApiResponse<AgentRunListData> agentRuns(@PathVariable("task_id") String taskId) {
        return ApiResponse.ok(agentRunQueryService.listAgentRuns(taskId));
    }

    /**
     * 单个 AgentRun 详情（WB-9）。
     *
     * @param agentRunId 运行 ID（UUID；非法 400）
     */
    @GetMapping("/agent-runs/{agent_run_id}")
    public ApiResponse<AgentRunItem> agentRun(@PathVariable("agent_run_id") String agentRunId) {
        return ApiResponse.ok(agentRunQueryService.getAgentRun(agentRunId));
    }

    /**
     * 停止 AgentRun 所属任务（WB-9；复用既有 stop 语义）。
     *
     * @param agentRunId 运行 ID（UUID；非法 400）
     */
    @PostMapping("/agent-runs/{agent_run_id}/stop")
    public ApiResponse<AgentRunStopData> stopAgentRun(
            @PathVariable("agent_run_id") String agentRunId) {
        return ApiResponse.ok(agentRunControlService.stopAgentRun(agentRunId));
    }
}