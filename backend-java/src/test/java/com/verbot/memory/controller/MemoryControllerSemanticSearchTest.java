package com.verbot.memory.controller;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.exception.GlobalExceptionHandler;
import com.verbot.memory.dto.response.MemorySemanticItem;
import com.verbot.memory.dto.response.MemorySemanticSearchData;
import com.verbot.memory.service.MemoryService;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.http.converter.json.JacksonJsonHttpMessageConverter;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.json.JsonMapper;

import java.time.LocalDateTime;
import java.util.List;

import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * {@link MemoryController#semanticSearch} 路由与序列化测试（P3 / T38，standalone MockMvc）。
 */
@ExtendWith(MockitoExtension.class)
class MemoryControllerSemanticSearchTest {

    @Mock
    private MemoryService memoryService;

    private MockMvc mockMvc;

    @BeforeEach
    void setUp() {
        JsonMapper jsonMapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();
        this.mockMvc = MockMvcBuilders
                .standaloneSetup(new MemoryController(memoryService))
                .setControllerAdvice(new GlobalExceptionHandler())
                .setMessageConverters(new JacksonJsonHttpMessageConverter(jsonMapper))
                .build();
    }

    @Test
    @DisplayName("GET semantic-search：透传 query/scope/agent_id/top_k，输出 snake_case")
    void semanticSearch_returnsData() throws Exception {
        MemorySemanticItem item = new MemorySemanticItem();
        item.setId(7L);
        item.setAgentId(5L);
        item.setCategory("task_preference");
        item.setContent("整理文件先按扩展名分组");
        item.setSource("ai_auto");
        item.setCreatedAt(LocalDateTime.of(2026, 10, 30, 9, 30));
        item.setDistance(0.12);
        MemorySemanticSearchData data = new MemorySemanticSearchData(
                "文件怎么整理", "agent", List.of(item));
        when(memoryService.semanticSearch("文件怎么整理", "agent", 5L, 3)).thenReturn(data);

        mockMvc.perform(get("/api/v1/memories/semantic-search")
                        .param("query", "文件怎么整理")
                        .param("scope", "agent")
                        .param("agent_id", "5")
                        .param("top_k", "3"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.query").value("文件怎么整理"))
                .andExpect(jsonPath("$.data.scope").value("agent"))
                .andExpect(jsonPath("$.data.items[0].id").value(7))
                .andExpect(jsonPath("$.data.items[0].agent_id").value(5))
                .andExpect(jsonPath("$.data.items[0].created_at").exists())
                .andExpect(jsonPath("$.data.items[0].distance").value(0.12));
    }

    @Test
    @DisplayName("GET semantic-search：空查询由服务层判 40001 → HTTP 400")
    void semanticSearch_blankQueryIs400() throws Exception {
        when(memoryService.semanticSearch(eq("   "), eq("global"), eq(null), eq(5)))
                .thenThrow(new BusinessException(ResultCode.PARAM_INVALID, "语义检索需要非空查询文本"));

        mockMvc.perform(get("/api/v1/memories/semantic-search").param("query", "   "))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }
}
