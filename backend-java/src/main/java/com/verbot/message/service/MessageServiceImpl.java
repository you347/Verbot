package com.verbot.message.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.entity.AgentMessage;
import com.verbot.callback.mapper.AgentMessageMapper;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.message.dto.response.AgentMessageItem;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import tools.jackson.databind.ObjectMapper;

import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.util.List;

/**
 * 通信审计消息只读查询实现（M1-D）。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>隔离：{@code agent_messages} 无 {@code user_id}，以「当前用户的 Agent 集合」为边界，
 *       仅返回发送方或接收方属于当前用户的消息；</li>
 *   <li>分页：与 {@code AgentServiceImpl} 一致，采用 count + 手工 LIMIT/OFFSET
 *       （pom 未引入 mybatis-plus-jsqlparser，无分页拦截器）；分页参数已归一化，不拼接外部输入；</li>
 *   <li>字段映射：契约 {@code info_scope} 为 string（原样回传），{@code body} 为 object
 *       （落库 JSON 文本解析），{@code priority} 为 string（TINYINT 0=normal / 1=high）。</li>
 * </ul>
 */
@Service
public class MessageServiceImpl implements MessageService {

    private static final int DEFAULT_PAGE_SIZE = 20;

    private static final int MAX_PAGE_SIZE = 100;

    private static final String PRIORITY_HIGH = "high";

    private static final String PRIORITY_NORMAL = "normal";

    private final AgentMessageMapper agentMessageMapper;

    private final AgentMapper agentMapper;

    private final ObjectMapper objectMapper;

    public MessageServiceImpl(AgentMessageMapper agentMessageMapper,
                              AgentMapper agentMapper,
                              ObjectMapper objectMapper) {
        this.agentMessageMapper = agentMessageMapper;
        this.agentMapper = agentMapper;
        this.objectMapper = objectMapper;
    }

    @Override
    public PageResult<AgentMessageItem> list(Long workspaceId, Long taskId, Long agentId,
                                             String messageType, String status, int page, int size) {
        return list(requireLoginUserId(), workspaceId, taskId, agentId, messageType, status, page, size);
    }

    PageResult<AgentMessageItem> list(long userId, Long workspaceId, Long taskId, Long agentId,
                                      String messageType, String status, int page, int size) {
        int p = normalizePage(page);
        int s = normalizeSize(size);
        List<Long> ownedAgentIds = ownedAgentIds(userId);
        if (ownedAgentIds.isEmpty()) {
            return PageResult.empty(p, s);
        }
        LambdaQueryWrapper<AgentMessage> wrapper = Wrappers.<AgentMessage>lambdaQuery()
                .and(w -> w.in(AgentMessage::getSenderAgentId, ownedAgentIds)
                        .or().in(AgentMessage::getRecipientAgentId, ownedAgentIds));
        if (workspaceId != null) {
            wrapper.eq(AgentMessage::getWorkspaceId, workspaceId);
        }
        if (taskId != null) {
            wrapper.eq(AgentMessage::getTaskId, taskId);
        }
        if (agentId != null) {
            wrapper.and(w -> w.eq(AgentMessage::getSenderAgentId, agentId)
                    .or().eq(AgentMessage::getRecipientAgentId, agentId));
        }
        if (StringUtils.hasText(messageType)) {
            wrapper.eq(AgentMessage::getMessageType, messageType);
        }
        if (StringUtils.hasText(status)) {
            wrapper.eq(AgentMessage::getStatus, status);
        }
        long total = agentMessageMapper.selectCount(wrapper);
        wrapper.orderByDesc(AgentMessage::getCreatedAt);
        List<AgentMessageItem> records = agentMessageMapper.selectList(wrapper.last(buildLimitSql(p, s)))
                .stream().map(this::toItem).toList();
        return PageResult.of(records, total, p, s);
    }

    /** 当前用户未软删的 Agent id 集合（隔离边界）。 */
    private List<Long> ownedAgentIds(long userId) {
        return agentMapper.selectList(Wrappers.<Agent>lambdaQuery()
                        .eq(Agent::getUserId, userId)
                        .eq(Agent::getIsDeleted, false)
                        .select(Agent::getId))
                .stream().map(Agent::getId).toList();
    }

    private AgentMessageItem toItem(AgentMessage message) {
        AgentMessageItem item = new AgentMessageItem();
        item.setId(message.getId());
        item.setWorkspaceId(message.getWorkspaceId());
        item.setSenderAgentId(message.getSenderAgentId());
        item.setRecipientAgentId(message.getRecipientAgentId());
        item.setMessageType(message.getMessageType());
        item.setTaskId(message.getTaskId());
        item.setRequestId(message.getRequestId());
        item.setPurpose(message.getPurpose());
        item.setInfoScope(message.getInfoScope());
        item.setBody(parseJson(message.getBody()));
        item.setStatus(message.getStatus());
        item.setPriority(priorityToString(message.getPriority()));
        item.setTokenBudget(message.getTokenBudget());
        item.setCreatedAt(message.getCreatedAt());
        item.setUpdatedAt(message.getUpdatedAt());
        return item;
    }

    /** 优先级 TINYINT（0=普通 1=高）→ 契约 string（normal/high）。 */
    private String priorityToString(Integer priority) {
        if (priority == null) {
            return null;
        }
        return priority == 1 ? PRIORITY_HIGH : PRIORITY_NORMAL;
    }

    /** 落库 JSON 文本 → 对象（空值/解析失败返回 null，不伪造）。 */
    private Object parseJson(String json) {
        if (json == null || json.isBlank()) {
            return null;
        }
        try {
            return objectMapper.readValue(json, Object.class);
        } catch (RuntimeException e) {
            return null;
        }
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    private int normalizePage(int page) {
        return page < 1 ? 1 : page;
    }

    private int normalizeSize(int size) {
        if (size < 1) {
            return DEFAULT_PAGE_SIZE;
        }
        return Math.min(size, MAX_PAGE_SIZE);
    }

    private String buildLimitSql(int page, int size) {
        long offset = (long) (page - 1) * size;
        return "LIMIT " + size + " OFFSET " + offset;
    }
}