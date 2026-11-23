package com.verbot.agentrun.service;

import com.verbot.agentrun.dto.AgentRunItem;
import com.verbot.agentrun.dto.AgentRunStopData;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.response.TaskStopData;
import com.verbot.task.service.TaskService;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.stereotype.Service;

/**
 * AgentRun 控制面（WB-9）：按 {@code agent_run_id} 停止所属任务。
 *
 * <p><b>不做新语义</b>：先以 run_id 反查 {@code task_runs → tasks}（复用
 * {@link AgentRunQueryService#getAgentRun}，owner-only，不存在/越权/软删 40401、
 * 非法 run_id 40001），再调用**既有** {@link TaskService#stop(long)}：
 * Python 停止 best-effort、run 收口与并发槽归还、终态拒绝、条件更新竞态全部沿用
 * 原实现，本类不新增状态、不新增 WS、不写业务表。</p>
 *
 * <p><b>终态</b>：任务已是 done/cancelled/error 时由既有 stop 抛 40001
 * （「任务已结束，无需停止」），本类不吞、不改写——与
 * {@code POST /api/v1/tasks/{task_id}/stop} 完全一致。</p>
 *
 * <p><b>send/wait 不在此处</b>：发送复用既有
 * {@code POST /api/v1/tasks/{task_id}/input}（waiting_input 续写）或
 * {@code /steer}（运行中插话）；wait 由客户端轮询 run detail，不新增服务端阻塞。</p>
 */
@Service
public class AgentRunControlService {

    private final AgentRunQueryService agentRunQueryService;

    private final TaskService taskService;

    public AgentRunControlService(AgentRunQueryService agentRunQueryService,
                                  TaskService taskService) {
        this.agentRunQueryService = agentRunQueryService;
        this.taskService = taskService;
    }

    /**
     * 停止 run 所属任务（当前登录用户）。
     *
     * @param agentRunId 路径参数 {@code agent_run_id}（UUID；非法 40001）
     * @return {@code {agent_run_id, task_id, status}}（status 透传既有 stop 结果）
     */
    public AgentRunStopData stopAgentRun(String agentRunId) {
        return stopAgentRun(requireLoginUserId(), agentRunId);
    }

    /**
     * 包内可见便于真库/单测显式注入 userId；最终仍由
     * {@link TaskService#stop(long)} 按登录态做二次归属校验。
     */
    AgentRunStopData stopAgentRun(long userId, String agentRunId) {
        // run_id 反查 + 归属 + 格式校验都在只读服务内完成（与 detail 同一口径）
        AgentRunItem run = agentRunQueryService.getAgentRun(userId, agentRunId);
        // 复用既有 stop：终态 40001 / 不存在 40401 / Python best-effort / run 收口
        TaskStopData stopped = taskService.stop(run.getTaskId());
        return new AgentRunStopData(run.getAgentRunId(), run.getTaskId(), stopped.getStatus());
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}