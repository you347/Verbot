package com.verbot.memory.controller;

import com.verbot.common.exception.GlobalExceptionHandler;
import com.verbot.memory.dto.response.AgentShortTermItem;
import com.verbot.memory.dto.response.AgentShortTermListData;
import com.verbot.memory.dto.response.GlobalShortTermClearData;
import com.verbot.memory.dto.response.GlobalShortTermCreateData;
import com.verbot.memory.dto.response.GlobalShortTermDeleteData;
import com.verbot.memory.dto.response.GlobalShortTermItem;
import com.verbot.memory.dto.response.GlobalShortTermListData;
import com.verbot.memory.service.ShortTermMemoryService;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.http.MediaType;
import org.springframework.http.converter.json.JacksonJsonHttpMessageConverter;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.validation.beanvalidation.LocalValidatorFactoryBean;

import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.json.JsonMapper;

import java.util.List;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * {@link ShortTermMemoryController} 路由与序列化测试（standalone MockMvc，不启动 Spring 容器）。
 */
@ExtendWith(MockitoExtension.class)
class ShortTermMemoryControllerTest {

    @Mock
    private ShortTermMemoryService shortTermMemoryService;

    private MockMvc mockMvc;

    @BeforeEach
    void setUp() {
        LocalValidatorFactoryBean validator = new LocalValidatorFactoryBean();
        validator.afterPropertiesSet();
        JsonMapper jsonMapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();
        this.mockMvc = MockMvcBuilders
                .standaloneSetup(new ShortTermMemoryController(shortTermMemoryService))
                .setControllerAdvice(new GlobalExceptionHandler())
                .setValidator(validator)
                .setMessageConverters(new JacksonJsonHttpMessageConverter(jsonMapper))
                .build();
    }

    @Test
    @DisplayName("GET 共享短期：snake_case 输出 entry_id/ttl_seconds")
    void listGlobal() throws Exception {
        when(shortTermMemoryService.listGlobalShortTerm(anyInt())).thenReturn(
                new GlobalShortTermListData(
                        List.of(new GlobalShortTermItem("e1700000000000abcd", "上下文", "manual",
                                "2026-10-29T01:00:00.000Z")),
                        1, 1799));

        mockMvc.perform(get("/api/v1/memories/global/short-term").param("limit", "20"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.total").value(1))
                .andExpect(jsonPath("$.data.ttl_seconds").value(1799))
                .andExpect(jsonPath("$.data.items[0].entry_id").value("e1700000000000abcd"))
                .andExpect(jsonPath("$.data.items[0].source").value("manual"));
    }

    @Test
    @DisplayName("POST 共享短期：content 为空 → 40001")
    void createGlobal_blankContent() throws Exception {
        mockMvc.perform(post("/api/v1/memories/global/short-term")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"content\":\"\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }

    @Test
    @DisplayName("POST 共享短期：成功返回 entry_id/at/total")
    void createGlobal_success() throws Exception {
        when(shortTermMemoryService.createGlobalShortTerm(any())).thenReturn(
                new GlobalShortTermCreateData("e1700000000000abcd", "2026-10-29T01:00:00.000Z", 1));

        mockMvc.perform(post("/api/v1/memories/global/short-term")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"content\":\"记住：先给结论\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.entry_id").value("e1700000000000abcd"))
                .andExpect(jsonPath("$.data.total").value(1));
    }

    @Test
    @DisplayName("DELETE 单条：返回 entry_id 与 deleted")
    void deleteGlobalEntry() throws Exception {
        when(shortTermMemoryService.deleteGlobalShortTermEntry("e1700000000000abcd"))
                .thenReturn(new GlobalShortTermDeleteData("e1700000000000abcd", true));

        mockMvc.perform(delete("/api/v1/memories/global/short-term/{entry_id}", "e1700000000000abcd"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.entry_id").value("e1700000000000abcd"))
                .andExpect(jsonPath("$.data.deleted").value(true));
    }

    @Test
    @DisplayName("DELETE 整键：返回 deleted 数")
    void clearGlobal() throws Exception {
        when(shortTermMemoryService.clearGlobalShortTerm()).thenReturn(new GlobalShortTermClearData(3));

        mockMvc.perform(delete("/api/v1/memories/global/short-term"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.deleted").value(3));
    }

    @Test
    @DisplayName("GET 私有短期：路径含 agent_id，输出 workspace_digest")
    void listAgent() throws Exception {
        when(shortTermMemoryService.listAgentShortTerm(eq(5L), anyInt(), isNull())).thenReturn(
                new AgentShortTermListData(
                        List.of(new AgentShortTermItem("user", "你好", "2026-10-29T01:00:00.000Z",
                                "aaaaaaaaaaaa")),
                        1, 1800));

        mockMvc.perform(get("/api/v1/agents/{agent_id}/memories/short-term", 5))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.ttl_seconds").value(1800))
                .andExpect(jsonPath("$.data.items[0].role").value("user"))
                .andExpect(jsonPath("$.data.items[0].workspace_digest").value("aaaaaaaaaaaa"));
    }

    @Test
    @DisplayName("GET 私有短期：传 session_id 时透传给服务（精确读会话键）")
    void listAgentWithSessionId() throws Exception {
        when(shortTermMemoryService.listAgentShortTerm(eq(5L), anyInt(), eq("sess-1"))).thenReturn(
                new AgentShortTermListData(List.of(), 0, -2));

        mockMvc.perform(get("/api/v1/agents/{agent_id}/memories/short-term", 5)
                        .param("session_id", "sess-1"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.total").value(0));
    }

    @Test
    @DisplayName("DELETE 私有短期：返回 deleted_keys / deleted_items")
    void clearAgent() throws Exception {
        when(shortTermMemoryService.clearAgentShortTerm(5L))
                .thenReturn(new com.verbot.memory.dto.response.AgentShortTermClearData(2, 5));

        mockMvc.perform(delete("/api/v1/agents/{agent_id}/memories/short-term", 5))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.deleted_keys").value(2))
                .andExpect(jsonPath("$.data.deleted_items").value(5));
    }
}