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

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;

import java.time.Duration;
import java.util.Collections;
import java.util.UUID;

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

    /**
     * 可选注入：单测用三参构造时不注入（退化为无跨端幂等，保持原有用例语义）；
     * Spring 容器内自动注入用于按 {@code request_id} 防重建。
     */
    @Autowired(required = false)
    private StringRedisTemplate stringRedisTemplate;

    private static final String TASK_KEY_PREFIX = "verbot:wake:task:";
    private static final Duration TASK_KEY_TTL = Duration.ofHours(24);
    private static final Duration RESERVE_TTL = Duration.ofSeconds(60);
    private static final int POLL_MAX_ROUNDS = 40;
    private static final long POLL_INTERVAL_MS = 50L;
    private static final DefaultRedisScript<Long> COMPARE_AND_DELETE = new DefaultRedisScript<>(
            "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end",
            Long.class);

    public InternalWakeServiceImpl(UserMapper userMapper, AgentMapper agentMapper, TaskService taskService) {
        this.userMapper = userMapper;
        this.agentMapper = agentMapper;
        this.taskService = taskService;
    }

    /** 供测试显式注入 Redis（生产由字段注入）。 */
    void setStringRedisTemplate(StringRedisTemplate stringRedisTemplate) {
        this.stringRedisTemplate = stringRedisTemplate;
    }

    @Override
    public WakeExecuteData execute(WakeExecuteRequest request) {
        String requestId = request.getRequestId() == null ? "" : request.getRequestId().trim();
        String idemKey = StringUtils.hasText(requestId)
                ? TASK_KEY_PREFIX + request.getUserId() + ":" + requestId
                : null;
        String reserveToken = "reserved:" + UUID.randomUUID();

        if (idemKey != null && stringRedisTemplate != null) {
            Long existing = awaitExistingTaskId(idemKey);
            if (existing != null) {
                return new WakeExecuteData(existing, STATUS_EXECUTING);
            }
            Boolean reserved;
            try {
                reserved = stringRedisTemplate.opsForValue()
                        .setIfAbsent(idemKey, reserveToken, RESERVE_TTL);
            } catch (Exception ignored) {
                // Redis 短暂异常不阻塞建任务
                reserved = null;
            }
            if (Boolean.FALSE.equals(reserved)) {
                // 另一个请求（前端 / 另一个守护）已抢占同一 request_id：等它给出 task_id，绝不重复建
                Long winner = awaitExistingTaskId(idemKey);
                if (winner != null) {
                    return new WakeExecuteData(winner, STATUS_EXECUTING);
                }
                throw new BusinessException(ResultCode.TOO_MANY_REQUESTS, "语音指令正在处理中，请稍候");
            }
            try {
                long taskId = doCreateAndDispatch(request);
                try {
                    stringRedisTemplate.opsForValue().set(idemKey, String.valueOf(taskId), TASK_KEY_TTL);
                } catch (Exception ignored) {
                    // 缓存写失败不影响已建成的任务返回
                }
                return new WakeExecuteData(taskId, STATUS_EXECUTING);
            } catch (RuntimeException ex) {
                releaseReservation(idemKey, reserveToken);
                throw ex;
            }
        }

        return new WakeExecuteData(doCreateAndDispatch(request), STATUS_EXECUTING);
    }

    /** 已缓存的 task_id 直接返回；遇到他人占位标记则短暂轮询，占位过期/释放后返回 null 交调用方抢占。 */
    private Long awaitExistingTaskId(String idemKey) {
        for (int round = 0; round < POLL_MAX_ROUNDS; round++) {
            String value;
            try {
                value = stringRedisTemplate.opsForValue().get(idemKey);
            } catch (Exception ignored) {
                return null;
            }
            if (!StringUtils.hasText(value)) {
                return null;
            }
            String trimmed = value.trim();
            if (!trimmed.startsWith("reserved:")) {
                try {
                    return Long.parseLong(trimmed);
                } catch (NumberFormatException ignored) {
                    return null;
                }
            }
            try {
                Thread.sleep(POLL_INTERVAL_MS);
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
                return null;
            }
        }
        return null;
    }

    private void releaseReservation(String idemKey, String reserveToken) {
        try {
            stringRedisTemplate.execute(COMPARE_AND_DELETE, Collections.singletonList(idemKey), reserveToken);
        } catch (Exception ignored) {
            // 预留 TTL 60s 兜底自动过期
        }
    }

    private long doCreateAndDispatch(WakeExecuteRequest request) {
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

        return taskService.createAndDispatch(request.getUserId(), createRequest);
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
