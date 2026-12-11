package com.verbot.session.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.callback.entity.ConversationLog;
import com.verbot.callback.mapper.ConversationLogMapper;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.conversation.dto.response.ConversationMessage;
import com.verbot.conversation.dto.response.ConversationMetadata;
import com.verbot.session.dto.request.SessionPatchRequest;
import com.verbot.session.dto.response.SessionDeleteData;
import com.verbot.session.dto.response.SessionListItem;
import com.verbot.session.dto.response.SessionMessagesData;
import com.verbot.session.entity.Session;
import com.verbot.session.mapper.SessionMapper;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import tools.jackson.databind.ObjectMapper;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.stream.Collectors;

/**
 * 会话服务实现（P4.5）。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：所有读写强制带 {@code user_id}；不存在/非本人/已软删统一 40401，不区分以避免枚举；</li>
 *   <li>排序：{@code pinned DESC, last_message_at DESC, session_id}，分页手工 {@code LIMIT/OFFSET}；</li>
 *   <li>{@code last_task_status} 用一次 {@code IN} 批量查 tasks 得到（按 {@code last_task_id}），不做 N+1；</li>
 *   <li>消息历史用 {@code before_id} 游标：按 id 倒序取 {@code limit+1} 条、升序返回，
 *       {@code has_more} 与 {@code next_before_id} 由多取的那条判定；</li>
 *   <li>删除只软删 Session 与顶层 Task，{@code conversation_logs / outputs / memories} 保留审计（设计 §3.2-8）。</li>
 * </ul>
 */
@Service
public class SessionServiceImpl implements SessionService {

    private static final int DEFAULT_PAGE_SIZE = 20;

    private static final int MAX_PAGE_SIZE = 100;

    private static final int MAX_MESSAGE_LIMIT = 200;

    private static final int TITLE_MAX_LENGTH = 200;

    private static final int KEYWORD_MAX_LENGTH = 50;

    private static final int SESSION_ID_MAX_LENGTH = 64;

    private static final String STATUS_ACTIVE = "active";

    private static final String STATUS_ARCHIVED = "archived";

    private static final String STATUS_ALL = "all";

    private static final Set<String> SESSION_STATUSES = Set.of(STATUS_ACTIVE, STATUS_ARCHIVED);

    private static final Set<String> TERMINAL_STATUSES = Set.of("done", "cancelled", "error");

    private final SessionMapper sessionMapper;

    private final TaskMapper taskMapper;

    private final ConversationLogMapper conversationLogMapper;

    private final ObjectMapper objectMapper;

    public SessionServiceImpl(SessionMapper sessionMapper,
                              TaskMapper taskMapper,
                              ConversationLogMapper conversationLogMapper,
                              ObjectMapper objectMapper) {
        this.sessionMapper = sessionMapper;
        this.taskMapper = taskMapper;
        this.conversationLogMapper = conversationLogMapper;
        this.objectMapper = objectMapper;
    }

    @Override
    public PageResult<SessionListItem> list(int page, int size, Long agentId, String status, String keyword) {
        return list(page, size, agentId, status, keyword, null);
    }

    @Override
    public PageResult<SessionListItem> list(int page, int size, Long agentId, String status, String keyword,
                                            Long projectId) {
        return list(requireLoginUserId(), page, size, agentId, status, keyword, projectId);
    }

    PageResult<SessionListItem> list(long userId, int page, int size, Long agentId, String status, String keyword) {
        return list(userId, page, size, agentId, status, keyword, null);
    }

    PageResult<SessionListItem> list(long userId, int page, int size, Long agentId, String status, String keyword,
                                     Long projectId) {
        int p = normalizePage(page);
        int s = normalizeSize(size);
        String normalizedStatus = normalizeListStatus(status);
        String normalizedKeyword = normalizeKeyword(keyword);

        LambdaQueryWrapper<Session> wrapper = Wrappers.<Session>lambdaQuery()
                .eq(Session::getUserId, userId)
                .eq(Session::getIsDeleted, 0);
        if (agentId != null) {
            wrapper.eq(Session::getAgentId, agentId);
        }
        if (normalizedStatus != null) {
            wrapper.eq(Session::getStatus, normalizedStatus);
        }
        if (normalizedKeyword != null) {
            wrapper.like(Session::getTitle, normalizedKeyword);
        }
        if (projectId != null) {
            wrapper.eq(Session::getProjectId, projectId);
        }
        long total = sessionMapper.selectCount(wrapper);

        wrapper.orderByDesc(Session::getPinned)
                .orderByDesc(Session::getLastMessageAt)
                .orderByAsc(Session::getSessionId);
        List<Session> rows = sessionMapper.selectList(wrapper.last(buildLimitSql(p, s)));
        Map<Long, String> lastTaskStatuses = loadLastTaskStatuses(rows);
        List<SessionListItem> records = rows.stream()
                .map(row -> toListItem(row, lastTaskStatuses))
                .toList();
        return PageResult.of(records, total, p, s);
    }

    @Override
    @Transactional
    public SessionListItem update(String sessionId, SessionPatchRequest request) {
        return update(requireLoginUserId(), sessionId, request);
    }

    SessionListItem update(long userId, String sessionId, SessionPatchRequest request) {
        Session session = findOwnedSession(userId, sessionId);
        boolean hasTitle = request != null && request.getTitle() != null;
        boolean hasPinned = request != null && request.getPinned() != null;
        boolean hasStatus = request != null && request.getStatus() != null;
        if (!hasTitle && !hasPinned && !hasStatus) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "至少需要提供 title / pinned / status 中的一个字段");
        }

        LocalDateTime now = LocalDateTime.now();
        LambdaUpdateWrapper<Session> update = Wrappers.<Session>lambdaUpdate()
                .eq(Session::getSessionId, session.getSessionId())
                .eq(Session::getUserId, userId)
                .eq(Session::getIsDeleted, 0);
        if (hasTitle) {
            String title = request.getTitle().strip();
            if (title.isEmpty() || title.length() > TITLE_MAX_LENGTH) {
                throw new BusinessException(ResultCode.PARAM_INVALID,
                        "title 去首尾空白后需为 1~" + TITLE_MAX_LENGTH + " 个字符");
            }
            update.set(Session::getTitle, title);
        }
        if (hasPinned) {
            update.set(Session::getPinned, Boolean.TRUE.equals(request.getPinned()) ? 1 : 0);
        }
        if (hasStatus) {
            String status = request.getStatus().trim();
            if (!SESSION_STATUSES.contains(status)) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "status 仅支持 active / archived");
            }
            update.set(Session::getStatus, status);
        }
        update.set(Session::getUpdatedAt, now);
        sessionMapper.update(null, update);

        Session updated = sessionMapper.selectById(session.getSessionId());
        return toListItem(updated, loadLastTaskStatuses(List.of(updated)));
    }

    @Override
    @Transactional
    public SessionDeleteData delete(String sessionId) {
        return delete(requireLoginUserId(), sessionId);
    }

    SessionDeleteData delete(long userId, String sessionId) {
        Session session = findSession(sessionId);
        if (session == null || !Objects.equals(session.getUserId(), userId)) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        if (session.getIsDeleted() != null && session.getIsDeleted() == 1) {
            return new SessionDeleteData(session.getSessionId(), true);
        }
        Long active = taskMapper.selectCount(Wrappers.<Task>lambdaQuery()
                .eq(Task::getUserId, userId)
                .eq(Task::getSessionId, session.getSessionId())
                .eq(Task::getIsDeleted, 0)
                .isNull(Task::getParentTaskId)
                .notIn(Task::getStatus, TERMINAL_STATUSES));
        if (active != null && active > 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请先停止进行中的任务");
        }

        LocalDateTime now = LocalDateTime.now();
        sessionMapper.update(null, Wrappers.<Session>lambdaUpdate()
                .eq(Session::getSessionId, session.getSessionId())
                .eq(Session::getUserId, userId)
                .set(Session::getIsDeleted, 1)
                .set(Session::getDeletedAt, now)
                .set(Session::getUpdatedAt, now));
        taskMapper.update(null, Wrappers.<Task>lambdaUpdate()
                .eq(Task::getUserId, userId)
                .eq(Task::getSessionId, session.getSessionId())
                .eq(Task::getIsDeleted, 0)
                .isNull(Task::getParentTaskId)
                .set(Task::getIsDeleted, 1)
                .set(Task::getUpdatedAt, now));
        return new SessionDeleteData(session.getSessionId(), true);
    }

    @Override
    public SessionMessagesData listMessages(String sessionId, Long beforeId, int limit) {
        return listMessages(requireLoginUserId(), sessionId, beforeId, limit);
    }

    SessionMessagesData listMessages(long userId, String sessionId, Long beforeId, int limit) {
        Session session = findOwnedSession(userId, sessionId);
        if (beforeId != null && beforeId < 1) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "before_id 必须为正整数");
        }
        if (limit < 1 || limit > MAX_MESSAGE_LIMIT) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "limit 取值范围为 1~" + MAX_MESSAGE_LIMIT);
        }

        LambdaQueryWrapper<ConversationLog> wrapper = Wrappers.<ConversationLog>lambdaQuery()
                .eq(ConversationLog::getUserId, userId)
                .eq(ConversationLog::getSessionId, session.getSessionId());
        if (beforeId != null) {
            wrapper.lt(ConversationLog::getId, beforeId);
        }
        wrapper.orderByDesc(ConversationLog::getId).last("LIMIT " + (limit + 1));
        List<ConversationLog> rows = conversationLogMapper.selectList(wrapper);

        boolean hasMore = rows.size() > limit;
        List<ConversationLog> pageRows = hasMore ? rows.subList(0, limit) : rows;
        List<ConversationMessage> items = new ArrayList<>(pageRows.size());
        for (int i = pageRows.size() - 1; i >= 0; i--) {
            items.add(toMessage(pageRows.get(i)));
        }
        Long nextBeforeId = hasMore && !pageRows.isEmpty()
                ? pageRows.get(pageRows.size() - 1).getId()
                : null;
        return new SessionMessagesData(items, hasMore, nextBeforeId);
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

    private Session findSession(String sessionId) {
        if (!StringUtils.hasText(sessionId) || sessionId.trim().length() > SESSION_ID_MAX_LENGTH) {
            return null;
        }
        return sessionMapper.selectById(sessionId.trim());
    }

    private Session findOwnedSession(long userId, String sessionId) {
        Session session = findSession(sessionId);
        if (session == null
                || !Objects.equals(session.getUserId(), userId)
                || (session.getIsDeleted() != null && session.getIsDeleted() == 1)) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        return session;
    }

    private Map<Long, String> loadLastTaskStatuses(List<Session> rows) {
        List<Long> taskIds = rows.stream()
                .map(Session::getLastTaskId)
                .filter(Objects::nonNull)
                .distinct()
                .toList();
        if (taskIds.isEmpty()) {
            return Map.of();
        }
        return taskMapper.selectList(Wrappers.<Task>lambdaQuery()
                        .select(Task::getId, Task::getStatus)
                        .in(Task::getId, taskIds))
                .stream()
                .filter(task -> task.getStatus() != null)
                .collect(Collectors.toMap(Task::getId, Task::getStatus, (a, b) -> a));
    }

    private SessionListItem toListItem(Session session, Map<Long, String> lastTaskStatuses) {
        SessionListItem item = new SessionListItem();
        item.setSessionId(session.getSessionId());
        item.setTitle(session.getTitle());
        item.setAgentId(session.getAgentId());
        item.setProjectId(session.getProjectId());
        item.setWorkspacePath(session.getWorkspacePath());
        item.setStatus(session.getStatus());
        item.setPinned(session.getPinned() != null && session.getPinned() == 1);
        Long lastTaskId = session.getLastTaskId();
        item.setLastTaskId(lastTaskId);
        item.setLastTaskStatus(lastTaskId == null ? null : lastTaskStatuses.get(lastTaskId));
        item.setTaskCount(session.getTaskCount());
        item.setMessageCount(session.getMessageCount());
        item.setLastMessageAt(session.getLastMessageAt());
        item.setCreatedAt(session.getCreatedAt());
        item.setUpdatedAt(session.getUpdatedAt());
        return item;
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

    private int normalizePage(int page) {
        return page < 1 ? 1 : page;
    }

    private int normalizeSize(int size) {
        if (size < 1) {
            return DEFAULT_PAGE_SIZE;
        }
        return Math.min(size, MAX_PAGE_SIZE);
    }

    private String normalizeListStatus(String status) {
        if (!StringUtils.hasText(status)) {
            return STATUS_ACTIVE;
        }
        String trimmed = status.trim();
        if (STATUS_ALL.equals(trimmed)) {
            return null;
        }
        if (!SESSION_STATUSES.contains(trimmed)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "status 仅支持 active / archived / all");
        }
        return trimmed;
    }

    private String normalizeKeyword(String keyword) {
        if (!StringUtils.hasText(keyword)) {
            return null;
        }
        String trimmed = keyword.trim();
        if (trimmed.length() > KEYWORD_MAX_LENGTH) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "keyword 不能超过 " + KEYWORD_MAX_LENGTH + " 个字符");
        }
        return trimmed;
    }

    private String buildLimitSql(int page, int size) {
        return "LIMIT " + size + " OFFSET " + (long) (page - 1) * size;
    }
}