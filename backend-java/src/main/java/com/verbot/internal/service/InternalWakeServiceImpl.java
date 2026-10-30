package com.verbot.internal.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.auth.entity.User;
import com.verbot.auth.mapper.UserMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.internal.dto.WakeExecuteData;
import com.verbot.internal.dto.WakeExecuteRequest;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.service.TaskService;

import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

/**
 * {@link InternalWakeService} 实现。
 *
 * <p>建任务与派发完全复用 {@link TaskService#createAndDispatch(long, TaskCreateRequest)}，
 * 不另写一套落库/下发逻辑；{@code parent_task_id} 保持为空（父任务语义），
 * {@code session_id} 有值则透传。</p>
 */
@Service
public class InternalWakeServiceImpl implements InternalWakeService {

    private static final String STATUS_EXECUTING = "executing";

    private static final String INPUT_TYPE_TEXT = "text";

    private static final String COMMAND_MODE_GOAL = "goal";

    private final UserMapper userMapper;

    private final AgentMapper agentMapper;

    private final TaskService taskService;

    public InternalWakeServiceImpl(UserMapper userMapper, AgentMapper agentMapper, TaskService taskService) {
        this.userMapper = userMapper;
        this.agentMapper = agentMapper;
        this.taskService = taskService;
    }

    @Override
    public WakeExecuteData execute(WakeExecuteRequest request) {
        User user = userMapper.selectById(request.getUserId());
        if (user == null || Boolean.TRUE.equals(user.getIsDeleted())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "user_id 不存在");
        }
        Agent agent = findOwnedAgent(request.getUserId(), request.getAgentId());

        TaskCreateRequest createRequest = new TaskCreateRequest();
        createRequest.setAgentId(agent.getId());
        createRequest.setInputText(request.getInputText());
        createRequest.setInputType(INPUT_TYPE_TEXT);
        createRequest.setCommandMode(COMMAND_MODE_GOAL);
        createRequest.setWorkspacePath(resolveWorkspacePath(request.getWorkspacePath(), agent.getWorkspacePath()));
        createRequest.setSessionId(request.getSessionId());

        long taskId = taskService.createAndDispatch(request.getUserId(), createRequest);
        return new WakeExecuteData(taskId, STATUS_EXECUTING);
    }

    /** 归属校验：agent 不存在、已删除或不属于该 user 一律拒绝（禁止静默成功）。 */
    private Agent findOwnedAgent(long userId, Long agentId) {
        Agent agent = agentMapper.selectOne(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId)
                .eq(Agent::getIsDeleted, false)
                .last("LIMIT 1"));
        if (agent == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "agent_id 不存在或不属于该 user_id");
        }
        return agent;
    }

    /** 请求未带工作区时回落到 Agent 配置的工作区（tasks.workspace_path 为 NOT NULL）。 */
    private String resolveWorkspacePath(String requestPath, String agentPath) {
        if (StringUtils.hasText(requestPath)) {
            return requestPath.trim();
        }
        if (StringUtils.hasText(agentPath)) {
            return agentPath;
        }
        return "";
    }
}