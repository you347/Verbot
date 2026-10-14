package com.verbot.message.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.AbstractWrapper;
import com.baomidou.mybatisplus.core.conditions.SharedString;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.entity.AgentMessage;
import com.verbot.callback.mapper.AgentMessageMapper;
import com.verbot.common.api.PageResult;
import com.verbot.message.dto.response.AgentMessageItem;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;

import java.lang.reflect.Field;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link MessageServiceImpl} 单元测试（M1-D，纯 Mockito，不连 MySQL）。
 *
 * <p>覆盖：分页字段映射（body JSON→object、priority TINYINT→string）、
 * 手工 LIMIT/OFFSET、用户隔离边界（无 Agent 直接空页）。</p>
 */
@ExtendWith(MockitoExtension.class)
class MessageServiceImplTest {

    @Mock
    private AgentMessageMapper agentMessageMapper;
    @Mock
    private AgentMapper agentMapper;

    private final ObjectMapper objectMapper = new ObjectMapper();

    private MessageServiceImpl service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Agent.class);
        TableInfoHelper.initTableInfo(assistant, AgentMessage.class);
    }

    @BeforeEach
    void setUp() {
        service = new MessageServiceImpl(agentMessageMapper, agentMapper, objectMapper);
    }

    private Agent ownedAgent(long id) {
        Agent agent = new Agent();
        agent.setId(id);
        agent.setUserId(1L);
        agent.setIsDeleted(false);
        return agent;
    }

    private AgentMessage message(long id, long sender, long recipient, int priority) {
        AgentMessage message = new AgentMessage();
        message.setId(id);
        message.setSenderAgentId(sender);
        message.setRecipientAgentId(recipient);
        message.setMessageType("info_request");
        message.setTaskId(50L);
        message.setStatus("pending");
        message.setPriority(priority);
        message.setInfoScope("[\"report\"]");
        message.setBody("{\"query\":\"x\"}");
        message.setTokenBudget(1000);
        message.setCreatedAt(LocalDateTime.now());
        message.setUpdatedAt(LocalDateTime.now());
        return message;
    }

    @Test
    @DisplayName("列表：映射 body→object、priority→string，并返回分页字段")
    void list_mapsFields() {
        when(agentMapper.selectList(any())).thenReturn(List.of(ownedAgent(5L)));
        when(agentMessageMapper.selectCount(any())).thenReturn(1L);
        when(agentMessageMapper.selectList(any())).thenReturn(List.of(message(1L, 5L, 6L, 1)));

        PageResult<AgentMessageItem> result =
                service.list(1L, null, null, null, null, null, 1, 20);

        assertEquals(1L, result.getTotal());
        assertEquals(1, result.getPage());
        assertEquals(20, result.getSize());
        assertEquals(1, result.getRecords().size());
        AgentMessageItem item = result.getRecords().get(0);
        assertEquals(1L, item.getId());
        assertEquals(5L, item.getSenderAgentId());
        assertEquals(6L, item.getRecipientAgentId());
        assertEquals("high", item.getPriority());
        assertEquals("[\"report\"]", item.getInfoScope());
        assertTrue(item.getBody() instanceof Map);
        assertEquals("x", ((Map<?, ?>) item.getBody()).get("query"));
    }

    @Test
    @DisplayName("列表：page=3,size=10 -> 追加 LIMIT 10 OFFSET 20")
    void list_appliesManualLimitOffset() throws Exception {
        when(agentMapper.selectList(any())).thenReturn(List.of(ownedAgent(5L)));
        when(agentMessageMapper.selectCount(any())).thenReturn(25L);
        when(agentMessageMapper.selectList(any())).thenReturn(List.of());

        service.list(1L, null, null, null, null, null, 3, 10);

        @SuppressWarnings({"unchecked", "rawtypes"})
        ArgumentCaptor<Wrapper<AgentMessage>> captor =
                (ArgumentCaptor) ArgumentCaptor.forClass(Wrapper.class);
        verify(agentMessageMapper).selectList(captor.capture());

        Field lastSqlField = AbstractWrapper.class.getDeclaredField("lastSql");
        lastSqlField.setAccessible(true);
        SharedString lastSql = (SharedString) lastSqlField.get(captor.getValue());
        assertEquals("LIMIT 10 OFFSET 20", lastSql.getStringValue().trim());
    }

    @Test
    @DisplayName("列表：priority=0 -> normal；无 body -> null")
    void list_priorityNormalAndNullBody() {
        AgentMessage message = message(2L, 5L, 6L, 0);
        message.setBody(null);
        when(agentMapper.selectList(any())).thenReturn(List.of(ownedAgent(5L)));
        when(agentMessageMapper.selectCount(any())).thenReturn(1L);
        when(agentMessageMapper.selectList(any())).thenReturn(List.of(message));

        PageResult<AgentMessageItem> result =
                service.list(1L, null, null, null, null, null, 1, 20);

        AgentMessageItem item = result.getRecords().get(0);
        assertEquals("normal", item.getPriority());
        assertNull(item.getBody());
    }

    @Test
    @DisplayName("隔离：当前用户无 Agent -> 直接空页且不查消息表")
    void list_noOwnedAgents_returnsEmpty() {
        when(agentMapper.selectList(any())).thenReturn(List.of());

        PageResult<AgentMessageItem> result =
                service.list(1L, null, null, null, null, null, 1, 20);

        assertEquals(0L, result.getTotal());
        assertTrue(result.getRecords().isEmpty());
        verify(agentMessageMapper, never()).selectCount(any());
        verify(agentMessageMapper, never()).selectList(any());
    }
}