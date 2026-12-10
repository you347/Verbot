package com.verbot.agent.service;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.AgentDraftPayload;
import com.verbot.agent.dto.request.AgentDraftRequest;
import com.verbot.agent.dto.response.AgentDraftData;
import com.verbot.agent.dto.response.AgentDraftDefinition;
import com.verbot.agent.dto.response.AgentDraftIOSchema;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.AesUtils;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.workspace.service.WorkspaceService;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.data.redis.core.RedisTemplate;

import tools.jackson.databind.ObjectMapper;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link AgentServiceImpl#draft} 单元测试（M1-B，纯 Mockito，不连 Python）。
 *
 * <p>覆盖：成功代理 Python 草稿、Python 异常/空返回转本地兜底、空描述兜底；
 * 并断言兜底草稿仍含输入/输出 JSON Schema（M1-B 陷阱②③）。</p>
 */
@ExtendWith(MockitoExtension.class)
class AgentDraftServiceTest {

    @Mock
    private AgentMapper agentMapper;
    @Mock
    private AgentSkillMapper agentSkillMapper;
    @Mock
    private ApiKeyMapper apiKeyMapper;
    @Mock
    private com.verbot.model.mapper.ModelMapper modelMapper;
    @Mock
    private TaskMapper taskMapper;
    @Mock
    private PythonInternalClient pythonInternalClient;
    @Mock
    private AesUtils aesUtils;
    @Mock
    private AgentConfigAssembler agentConfigAssembler;
    @Mock
    private RedisTemplate<String, String> redisTemplate;
    @Mock
    private ObjectMapper objectMapper;
    @Mock
    private WorkspaceService workspaceService;

    private AgentServiceImpl service;

    @BeforeEach
    void setUp() {
        service = new AgentServiceImpl(agentMapper, agentSkillMapper, apiKeyMapper, modelMapper, taskMapper,
                pythonInternalClient, aesUtils, agentConfigAssembler, redisTemplate, objectMapper,
                workspaceService);
    }

    private AgentDraftRequest request(String description) {
        AgentDraftRequest request = new AgentDraftRequest();
        request.setDescription(description);
        return request;
    }

    private AgentDraftDefinition pythonDraft() {
        AgentDraftDefinition draft = new AgentDraftDefinition();
        draft.setName("财务分析助手");
        draft.setDuty("负责财务数据分析与报告");
        draft.setCapabilities(List.of("data_analysis"));
        draft.setIoSchema(new AgentDraftIOSchema());
        return draft;
    }

    @Test
    @DisplayName("draft：Python 正常返回 → 原样透传草稿且 fallback=false，并下发描述")
    void draft_pythonSuccess_returnsDraft() {
        when(pythonInternalClient.draftAgent(any()))
                .thenReturn(new AgentDraftData(pythonDraft(), false));

        AgentDraftData result = service.draft(request("帮我做一个财务分析助手"));

        assertFalse(result.isFallback());
        assertEquals("财务分析助手", result.getDraft().getName());

        ArgumentCaptor<AgentDraftPayload> captor = ArgumentCaptor.forClass(AgentDraftPayload.class);
        verify(pythonInternalClient).draftAgent(captor.capture());
        assertEquals("帮我做一个财务分析助手", captor.getValue().getDescription());
    }

    @Test
    @DisplayName("draft：Python 抛业务异常 → 本地兜底 fallback=true，不阻塞创建")
    void draft_pythonFailure_fallsBack() {
        when(pythonInternalClient.draftAgent(any()))
                .thenThrow(new BusinessException(ResultCode.INTERNAL_ERROR, "无法连接 Python"));

        AgentDraftData result = service.draft(request("总结财报数据"));

        assertTrue(result.isFallback());
        assertNotNull(result.getDraft());
        assertEquals("总结财报数据", result.getDraft().getName());
        assertNotNull(result.getDraft().getIoSchema());
        assertNotNull(result.getDraft().getIoSchema().getInput());
        assertNotNull(result.getDraft().getIoSchema().getOutput());
    }

    @Test
    @DisplayName("draft：Python 返回空数据 → 本地兜底 fallback=true")
    void draft_pythonNull_fallsBack() {
        when(pythonInternalClient.draftAgent(any())).thenReturn(null);

        AgentDraftData result = service.draft(request("数据核对"));

        assertTrue(result.isFallback());
        assertNotNull(result.getDraft());
    }

    @Test
    @DisplayName("draft：空描述 → 兜底草稿（名称默认、必含 Schema），不调用 Python")
    void draft_blankDescription_fallsBackWithoutPython() {
        AgentDraftData result = service.draft(request("   "));

        assertTrue(result.isFallback());
        assertEquals("新 Agent", result.getDraft().getName());
        assertNotNull(result.getDraft().getIoSchema().getInput());
        verify(pythonInternalClient, never()).draftAgent(any());
    }

    @Test
    @DisplayName("draft：兜底草稿截断名称至 50 字以内")
    void draft_fallbackNameClipped() {
        String longName = "A".repeat(80);
        when(pythonInternalClient.draftAgent(any()))
                .thenThrow(new BusinessException(ResultCode.INTERNAL_ERROR, "boom"));

        AgentDraftData result = service.draft(request(longName));

        assertEquals(50, result.getDraft().getName().length());
    }
}