package com.verbot.session.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.callback.entity.ConversationLog;
import com.verbot.callback.mapper.ConversationLogMapper;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.session.dto.request.SessionPatchRequest;
import com.verbot.session.dto.response.SessionDeleteData;
import com.verbot.session.dto.response.SessionListItem;
import com.verbot.session.dto.response.SessionMessagesData;
import com.verbot.session.entity.Session;
import com.verbot.session.mapper.SessionMapper;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link SessionServiceImpl} 单元测试（纯 Mockito，不连 MySQL）。
 *
 * <p>覆盖设计 §6.1~§6.4：列表排序与批量状态、PATCH 校验、DELETE 软删与 40001、消息游标分页。</p>
 */
@ExtendWith(MockitoExtension.class)
class SessionServiceImplTest {

    private static final long USER_ID = 1L;

    @Mock
    private SessionMapper sessionMapper;

    @Mock
    private TaskMapper taskMapper;

    @Mock
    private ConversationLogMapper conversationLogMapper;

    private SessionServiceImpl service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Session.class);
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, ConversationLog.class);
    }

    @BeforeEach
    void setUp() {
        service = new SessionServiceImpl(sessionMapper, taskMapper, conversationLogMapper, new ObjectMapper());
    }

    private Session session(String id, long userId, String status, int pinned, Long lastTaskId) {
        Session session = new Session();
        session.setSessionId(id);
        session.setUserId(userId);
        session.setAgentId(5L);
        session.setWorkspacePath("/tmp/ws");
        session.setTitle("会话 " + id);
        session.setStatus(status);
        session.setPinned(pinned);
        session.setLastTaskId(lastTaskId);
        session.setTaskCount(1);
        session.setMessageCount(2);
        session.setIsDeleted(0);
        session.setLastMessageAt(LocalDateTime.now());
        session.setCreatedAt(LocalDateTime.now());
        session.setUpdatedAt(LocalDateTime.now());
        return session;
    }

    private Task task(long id, long userId, String status) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(userId);
        task.setStatus(status);
        return task;
    }

    private ConversationLog log(long id, String sessionId, String role, String content) {
        ConversationLog log = new ConversationLog();
        log.setId(id);
        log.setUserId(USER_ID);
        log.setSessionId(sessionId);
        log.setRole(role);
        log.setContent(content);
        log.setCreatedAt(LocalDateTime.now());
        return log;
    }

    // ---------------------- 列表 ----------------------

    @Test
    @DisplayName("列表：默认只查 active，并按 last_task_id 批量取状态（不 N+1）")
    void list_batchesLastTaskStatus() {
        Session a = session("s-a", USER_ID, "active", 1, 70L);
        Session b = session("s-b", USER_ID, "active", 0, 71L);
        when(sessionMapper.selectCount(any())).thenReturn(2L);
        when(sessionMapper.selectList(any())).thenReturn(List.of(a, b));
        when(taskMapper.selectList(any())).thenReturn(List.of(task(70L, USER_ID, "executing"),
                task(71L, USER_ID, "done")));

        PageResult<SessionListItem> result = service.list(USER_ID, 1, 20, null, null, null);

        assertEquals(2, result.getTotal());
        assertEquals(2, result.getRecords().size());
        assertEquals("executing", result.getRecords().get(0).getLastTaskStatus());
        assertEquals("done", result.getRecords().get(1).getLastTaskStatus());
        assertTrue(result.getRecords().get(0).getPinned());
        assertFalse(result.getRecords().get(1).getPinned());
        verify(taskMapper, times(1)).selectList(any());
    }

    @Test
    @DisplayName("列表：status=all 时不过滤状态")
    void list_statusAll() {
        when(sessionMapper.selectCount(any())).thenReturn(1L);
        when(sessionMapper.selectList(any())).thenReturn(List.of(session("s-a", USER_ID, "archived", 0, null)));

        PageResult<SessionListItem> result = service.list(USER_ID, 1, 20, 5L, "all", null);

        assertEquals(1, result.getRecords().size());
        assertEquals("archived", result.getRecords().get(0).getStatus());
        assertNull(result.getRecords().get(0).getLastTaskStatus());
        verify(taskMapper, never()).selectList(any());
    }

    @Test
    @DisplayName("列表：status 非法 → 40001")
    void list_invalidStatus() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.list(USER_ID, 1, 20, null, "deleted", null));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("列表：keyword 超长 → 40001")
    void list_keywordTooLong() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.list(USER_ID, 1, 20, null, "active", "k".repeat(51)));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    // ---------------------- PATCH ----------------------

    @Test
    @DisplayName("改名：title 去首尾空白后落库并返回最新记录")
    void update_title_strips() {
        Session owned = session("s-a", USER_ID, "active", 0, null);
        Session updated = session("s-a", USER_ID, "active", 0, null);
        updated.setTitle("新标题");
        when(sessionMapper.selectById("s-a")).thenReturn(owned, updated);

        SessionPatchRequest request = new SessionPatchRequest();
        request.setTitle("  新标题  ");

        SessionListItem item = service.update(USER_ID, "s-a", request);

        assertEquals("新标题", item.getTitle());
        verify(sessionMapper).update(any(), any());
    }

    @Test
    @DisplayName("PATCH：title/pinned/status 全空 → 40001")
    void update_noFields() {
        when(sessionMapper.selectById("s-a")).thenReturn(session("s-a", USER_ID, "active", 0, null));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.update(USER_ID, "s-a", new SessionPatchRequest()));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(sessionMapper, never()).update(any(), any());
    }

    @Test
    @DisplayName("PATCH：title 全空白 → 40001")
    void update_blankTitle() {
        when(sessionMapper.selectById("s-a")).thenReturn(session("s-a", USER_ID, "active", 0, null));
        SessionPatchRequest request = new SessionPatchRequest();
        request.setTitle("   ");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.update(USER_ID, "s-a", request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("PATCH：非本人会话 → 40401（不区分不存在，避免枚举）")
    void update_notOwner() {
        when(sessionMapper.selectById("s-a")).thenReturn(session("s-a", 9L, "active", 0, null));
        SessionPatchRequest request = new SessionPatchRequest();
        request.setPinned(true);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.update(USER_ID, "s-a", request));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("PATCH：status 非 active/archived → 40001")
    void update_invalidStatus() {
        when(sessionMapper.selectById("s-a")).thenReturn(session("s-a", USER_ID, "active", 0, null));
        SessionPatchRequest request = new SessionPatchRequest();
        request.setStatus("deleted");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.update(USER_ID, "s-a", request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    // ---------------------- DELETE ----------------------

    @Test
    @DisplayName("删除：有非终态顶层任务 → 40001，且不改任何行")
    void delete_activeTaskRejected() {
        when(sessionMapper.selectById("s-a")).thenReturn(session("s-a", USER_ID, "active", 0, 70L));
        when(taskMapper.selectCount(any())).thenReturn(1L);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.delete(USER_ID, "s-a"));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(sessionMapper, never()).update(any(), any());
        verify(taskMapper, never()).update(any(), any());
    }

    @Test
    @DisplayName("删除：软删 Session 与顶层 Task，子任务不动")
    void delete_softDeletesSessionAndTopLevelTasks() {
        when(sessionMapper.selectById("s-a")).thenReturn(session("s-a", USER_ID, "active", 0, 70L));
        when(taskMapper.selectCount(any())).thenReturn(0L);

        SessionDeleteData data = service.delete(USER_ID, "s-a");

        assertEquals("s-a", data.getSessionId());
        assertTrue(data.isDeleted());
        verify(sessionMapper).update(any(), any());
        verify(taskMapper).update(any(), any());
    }

    @Test
    @DisplayName("删除：已软删 → 幂等返回，不再写库")
    void delete_idempotent() {
        Session deleted = session("s-a", USER_ID, "active", 0, null);
        deleted.setIsDeleted(1);
        when(sessionMapper.selectById("s-a")).thenReturn(deleted);

        SessionDeleteData data = service.delete(USER_ID, "s-a");

        assertTrue(data.isDeleted());
        verify(sessionMapper, never()).update(any(), any());
        verify(taskMapper, never()).update(any(), any());
    }

    @Test
    @DisplayName("删除：非本人 → 40401")
    void delete_notOwner() {
        when(sessionMapper.selectById("s-a")).thenReturn(session("s-a", 9L, "active", 0, null));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.delete(USER_ID, "s-a"));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    // ---------------------- 消息历史 ----------------------

    @Test
    @DisplayName("消息：多取一条判定 has_more，升序返回，next_before_id 为本页最旧")
    void listMessages_cursorPaging() {
        when(sessionMapper.selectById("s-a")).thenReturn(session("s-a", USER_ID, "active", 0, null));
        when(conversationLogMapper.selectList(any())).thenReturn(List.of(
                log(13L, "s-a", "assistant", "第三条"),
                log(12L, "s-a", "user", "第二条"),
                log(11L, "s-a", "assistant", "第一条")));

        SessionMessagesData data = service.listMessages(USER_ID, "s-a", null, 2);

        assertTrue(data.isHasMore());
        assertEquals(12L, data.getNextBeforeId());
        assertEquals(2, data.getItems().size());
        assertEquals("第二条", data.getItems().get(0).getContent());
        assertEquals("第三条", data.getItems().get(1).getContent());
        assertEquals("s-a", data.getItems().get(0).getSessionId());
    }

    @Test
    @DisplayName("消息：不足 limit+1 条 → has_more=false，next_before_id 为空")
    void listMessages_noMore() {
        when(sessionMapper.selectById("s-a")).thenReturn(session("s-a", USER_ID, "active", 0, null));
        when(conversationLogMapper.selectList(any())).thenReturn(List.of(
                log(12L, "s-a", "user", "第二条"),
                log(11L, "s-a", "assistant", "第一条")));

        SessionMessagesData data = service.listMessages(USER_ID, "s-a", 13L, 50);

        assertFalse(data.isHasMore());
        assertNull(data.getNextBeforeId());
        assertEquals(2, data.getItems().size());
    }

    @Test
    @DisplayName("消息：limit 超出 1~200 → 40001")
    void listMessages_invalidLimit() {
        when(sessionMapper.selectById("s-a")).thenReturn(session("s-a", USER_ID, "active", 0, null));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.listMessages(USER_ID, "s-a", null, 201));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(conversationLogMapper, never()).selectList(any());
    }

    @Test
    @DisplayName("消息：before_id 非正 → 40001")
    void listMessages_invalidBeforeId() {
        when(sessionMapper.selectById("s-a")).thenReturn(session("s-a", USER_ID, "active", 0, null));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.listMessages(USER_ID, "s-a", 0L, 50));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("消息：会话不存在 → 40401")
    void listMessages_sessionNotFound() {
        when(sessionMapper.selectById("s-x")).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.listMessages(USER_ID, "s-x", null, 50));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }
}