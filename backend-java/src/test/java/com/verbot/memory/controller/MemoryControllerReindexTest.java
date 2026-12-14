package com.verbot.memory.controller;

import com.verbot.common.exception.GlobalExceptionHandler;
import com.verbot.memory.dto.response.MemoryReindexData;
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

import java.util.List;

import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * {@link MemoryController#reindex()} 路由与 snake_case 输出测试（W3-A）。
 */
@ExtendWith(MockitoExtension.class)
class MemoryControllerReindexTest {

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
    @DisplayName("POST reindex：返回 enqueued/upsert/delete + 兼容 total/indexed/skipped（snake_case）")
    void reindex_returnsCounters() throws Exception {
        when(memoryService.reindexGlobal())
                .thenReturn(new MemoryReindexData(3, 2, 1, 3, 2, 1));

        mockMvc.perform(post("/api/v1/memories/reindex"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.total").value(3))
                .andExpect(jsonPath("$.data.indexed").value(2))
                .andExpect(jsonPath("$.data.skipped").value(1))
                .andExpect(jsonPath("$.data.enqueued").value(3))
                .andExpect(jsonPath("$.data.upsert").value(2))
                .andExpect(jsonPath("$.data.delete").value(1));
    }
}
