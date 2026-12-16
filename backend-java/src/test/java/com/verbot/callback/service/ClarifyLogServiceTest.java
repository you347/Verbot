package com.verbot.callback.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.callback.dedup.CallbackDedupStore;
import com.verbot.callback.dto.CallbackClarifyMessageRequest;
import com.verbot.callback.dto.CallbackClarifyMessageResponse;
import com.verbot.callback.entity.ConversationLog;
import com.verbot.callback.mapper.ConversationLogMapper;
import com.verbot.common.exception.BusinessException;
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
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.ResultSetExtractor;

import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link ClarifyLogService} 单元测试（WB-3b D7）：clarify 卡/答案 → conversation_logs。
 */
@ExtendWith(MockitoExtension.class)
class ClarifyLogServiceTest {

    @Mock
    private TaskMapper taskMapper;

    @Mock
    private ConversationLogMapper conversationLogMapper;

    @Mock
    private SessionMapper sessionMapper;

    @Mock
    private CallbackDedupStore callbackDedupStore;

    @Mock
    private JdbcTemplate jdbcTemplate;

    private ClarifyLogService service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Session.class);
    }

    @BeforeEach
    void setUp() {
        service = new ClarifyLogService(taskMapper, conversationLogMapper, sessionMapper,
                callbackDedupStore, new ObjectMapper(), jdbcTemplate);
        Task task = new Task();
        task.setId(42L);
        task.setUserId(1L);
        task.setAgentId(5L);
        task.setSessionId("s-1");
        lenient().when(taskMapper.selectById(42L)).thenReturn(task);
        lenient().when(callbackDedupStore.claim(any(), any(), any())).thenReturn(true);
        lenient().when(conversationLogMapper.insert(any(ConversationLog.class))).thenAnswer(invocation -> {
            ConversationLog row = invocation.getArgument(0);
            row.setId(900L);
            return 1;
        });
    }

    private static CallbackClarifyMessageRequest card() {
        CallbackClarifyMessageRequest request = new CallbackClarifyMessageRequest();
        request.setTaskId(42L);
        request.setRequestId("req-card-1");
        request.setKind("card");
        request.setCardId("clarify-42-1");
        request.setRound(1);
        request.setContent("请选择输出格式");
        return request;
    }

    private static CallbackClarifyMessageRequest answer() {
        CallbackClarifyMessageRequest request = new CallbackClarifyMessageRequest();
        request.setTaskId(42L);
        request.setRequestId("req-answer-1");
        request.setKind("answer");
        request.setCardId("clarify-42-1");
        request.setRound(1);
        request.setContent("Markdown");
        request.setDecisionKind("answer");
        request.setResumeTokenHash("hash-abc");
        request.setSlotKeys(List.of("output_format"));
        request.setMetadata(Map.of("source", "clarify_store"));
        return request;
    }

    @Test
    @DisplayName("card → assistant 消息，metadata.clarify 带 card_id/round；返回 message_id")
    void persistCard_writesAssistantWithClarifyMetadata() {
        CallbackClarifyMessageResponse response = service.persist(card());

        assertEquals(900L, response.getMessageId());
        assertEquals("assistant", response.getRole());
        assertEquals("s-1", response.getSessionId());
        assertFalse(response.isDuplicate());

        ArgumentCaptor<ConversationLog> captor = ArgumentCaptor.forClass(ConversationLog.class);
        verify(conversationLogMapper).insert(captor.capture());
        ConversationLog row = captor.getValue();
        assertEquals("assistant", row.getRole());
        assertEquals("s-1", row.getSessionId());
        assertEquals(42L, row.getTaskId());
        assertTrue(row.getMetadata().contains("\"clarify\""));
        assertTrue(row.getMetadata().contains("clarify-42-1"));
        assertTrue(row.getMetadata().contains("req-card-1"));
        verify(sessionMapper).update(any(), any());
    }

    @Test
    @DisplayName("card：完整 metadata.clarify 展开到顶层（questions/resumeToken 可回放）")
    void persistCard_mergesFullClarifyMetadata() {
        CallbackClarifyMessageRequest request = card();
        request.setMetadata(Map.of(
                "cardId", "clarify-42-1",
                "round", 1,
                "resumeToken", "clr-42-r1-abc",
                "questions", List.of(Map.of("slot", "output_format", "question", "请选择输出格式")),
                "status", "awaiting_input"
        ));

        service.persist(request);

        ArgumentCaptor<ConversationLog> captor = ArgumentCaptor.forClass(ConversationLog.class);
        verify(conversationLogMapper).insert(captor.capture());
        String metadata = captor.getValue().getMetadata();
        assertTrue(metadata.contains("\"resumeToken\":\"clr-42-r1-abc\""));
        assertTrue(metadata.contains("\"questions\""));
        assertTrue(metadata.contains("\"cardId\":\"clarify-42-1\""));
        assertTrue(metadata.contains("\"callback_request_id\":\"req-card-1\""));
    }

    @Test
    @DisplayName("answer → user 消息，metadata.clarify_resume 带 decision_kind/resume_token_hash")
    void persistAnswer_writesUserWithResumeMetadata() {
        CallbackClarifyMessageResponse response = service.persist(answer());

        assertEquals("user", response.getRole());
        ArgumentCaptor<ConversationLog> captor = ArgumentCaptor.forClass(ConversationLog.class);
        verify(conversationLogMapper).insert(captor.capture());
        String metadata = captor.getValue().getMetadata();
        assertTrue(metadata.contains("clarify_resume"));
        assertTrue(metadata.contains("\"decision_kind\":\"answer\""));
        assertTrue(metadata.contains("hash-abc"));
        assertTrue(metadata.contains("extra_metadata"));
    }

    @Test
    @DisplayName("重复 request_id：claim 命中 → 按 callback_request_id 回查首次 message_id，不新增行")
    void duplicateRequestId_returnsExistingMessageId() {
        when(callbackDedupStore.claim(any(), any(), any())).thenReturn(false);
        when(jdbcTemplate.query(anyString(), any(ResultSetExtractor.class), any(Object[].class)))
                .thenReturn(777L);

        CallbackClarifyMessageResponse response = service.persist(answer());

        assertTrue(response.isDuplicate());
        assertEquals(777L, response.getMessageId());
        verify(conversationLogMapper, never()).insert(any(ConversationLog.class));
    }

    @Test
    @DisplayName("校验：kind 非法 / request_id 超 36 / content 为空 → 40001")
    void validationRejectsBadInput() {
        CallbackClarifyMessageRequest badKind = card();
        badKind.setKind("other");
        assertEquals(40001, assertThrows(BusinessException.class, () -> service.persist(badKind)).getCode());

        CallbackClarifyMessageRequest longId = card();
        longId.setRequestId("x".repeat(37));
        assertEquals(40001, assertThrows(BusinessException.class, () -> service.persist(longId)).getCode());

        CallbackClarifyMessageRequest blank = card();
        blank.setContent("   ");
        assertEquals(40001, assertThrows(BusinessException.class, () -> service.persist(blank)).getCode());
    }

    @Test
    @DisplayName("任务不存在 → 40001（不写任何消息行）")
    void missingTask_rejected() {
        when(taskMapper.selectById(anyLong())).thenReturn(null);
        assertEquals(40001, assertThrows(BusinessException.class, () -> service.persist(card())).getCode());
        verify(conversationLogMapper, never()).insert(any(ConversationLog.class));
    }
}