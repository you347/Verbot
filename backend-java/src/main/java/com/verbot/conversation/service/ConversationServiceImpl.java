package com.verbot.conversation.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.entity.ConversationLog;
import com.verbot.callback.mapper.ConversationLogMapper;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.conversation.dto.response.ConversationMessage;
import com.verbot.conversation.dto.response.ConversationMetadata;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import tools.jackson.databind.ObjectMapper;

import org.springframework.stereotype.Service;

import java.util.List;

/**
 * 对话服务实现（只读）。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：先校验 {@code agent_id} 归属当前登录用户（不属于即 40402），
 *       再以 {@code agent_id} + {@code user_id} 过滤 {@code conversation_logs}；</li>
 *   <li>排序：按 {@code created_at} 升序（对话时间线）；</li>
 *   <li>metadata：库中为 JSON 字符串，反序列化为对象输出；解析失败降级为 {@code null}（不伪造）；</li>
 *   <li>分页：手工 {@code LIMIT/OFFSET}（与 agent/task 模块一致）。</li>
 * </ul>
 */
@Service
public class ConversationServiceImpl implements ConversationService {

    private static final int DEFAULT_PAGE_SIZE = 50;

    private static final int MAX_PAGE_SIZE = 200;

    private final ConversationLogMapper conversationLogMapper;

    private final AgentMapper agentMapper;

    private final ObjectMapper objectMapper;

    public ConversationServiceImpl(ConversationLogMapper conversationLogMapper,
                                   AgentMapper agentMapper,
                                   ObjectMapper objectMapper) {
        this.conversationLogMapper = conversationLogMapper;
        this.agentMapper = agentMapper;
        this.objectMapper = objectMapper;
    }

    @Override
    public PageResult<ConversationMessage> listByAgent(long agentId, int page, int size) {
        long userId = requireLoginUserId();
        ensureAgentOwned(userId, agentId);

        int p = page < 1 ? 1 : page;
        int s = size < 1 ? DEFAULT_PAGE_SIZE : Math.min(size, MAX_PAGE_SIZE);

        LambdaQueryWrapper<ConversationLog> wrapper = Wrappers.<ConversationLog>lambdaQuery()
                .eq(ConversationLog::getUserId, userId)
                .eq(ConversationLog::getAgentId, agentId);
        long total = conversationLogMapper.selectCount(wrapper);
        wrapper.orderByAsc(ConversationLog::getCreatedAt).orderByAsc(ConversationLog::getId);
        List<ConversationMessage> records = conversationLogMapper
                .selectList(wrapper.last("LIMIT " + s + " OFFSET " + (long) (p - 1) * s))
                .stream().map(this::toMessage).toList();
        return PageResult.of(records, total, p, s);
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    private void ensureAgentOwned(long userId, long agentId) {
        long owned = agentMapper.selectCount(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId));
        if (owned == 0) {
            throw new BusinessException(ResultCode.AGENT_NOT_FOUND);
        }
    }

    private ConversationMessage toMessage(ConversationLog log) {
        ConversationMessage message = new ConversationMessage();
        message.setId(log.getId());
        message.setTaskId(log.getTaskId());
        message.setSessionId(log.getSessionId());
        message.setRole(log.getRole());
        message.setContent(log.getContent());
        message.setCreatedAt(log.getCreatedAt());
        message.setMetadata(parseMetadata(log.getMetadata()));
        return message;
    }

    private ConversationMetadata parseMetadata(String json) {
        if (json == null || json.isBlank()) {
            return null;
        }
        try {
            return objectMapper.readValue(json, ConversationMetadata.class);
        } catch (RuntimeException e) {
            return null;
        }
    }
}
