package com.verbot.memory.controller;

import com.verbot.common.api.PageResult;
import com.verbot.common.exception.GlobalExceptionHandler;
import com.verbot.memory.dto.response.GlobalMemoryItem;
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

import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * R-09J 记忆审核路由与 snake_case 输出测试。
 *
 * <p>覆盖：GET pending（分页）、POST approve、POST reject；DTO 必须返回 review_status。</p>
 */
@ExtendWith(MockitoExtension.class)
class MemoryReviewControllerTest {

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

    private static GlobalMemoryItem item(long id, String reviewStatus) {
        GlobalMemoryItem item = new GlobalMemoryItem();
        item.setId(id);
        item.setCategory("preference");
        item.setContent("喜欢深色主题");
        item.setSource("ai_extracted");
        item.setReviewStatus(reviewStatus);
        item.setCreatedAt(LocalDateTime.of(2026, 11, 28, 10, 0));
        return item;
    }

    @Test
    @DisplayName("GET /memories/global/pending：分页返回 pending，字段 review_status")
    void listPending_returnsReviewStatus() throws Exception {
        when(memoryService.listPendingGlobal(2, 5))
                .thenReturn(PageResult.of(List.of(item(7L, "pending")), 1, 2, 5));

        mockMvc.perform(get("/api/v1/memories/global/pending").param("page", "2").param("size", "5"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.total").value(1))
                .andExpect(jsonPath("$.data.page").value(2))
                .andExpect(jsonPath("$.data.records[0].id").value(7))
                .andExpect(jsonPath("$.data.records[0].review_status").value("pending"));

        verify(memoryService).listPendingGlobal(2, 5);
    }

    @Test
    @DisplayName("POST /memories/global/{id}/approve：返回 approved")
    void approve_returnsApproved() throws Exception {
        when(memoryService.approveGlobal(7L)).thenReturn(item(7L, "approved"));

        mockMvc.perform(post("/api/v1/memories/global/7/approve"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.id").value(7))
                .andExpect(jsonPath("$.data.review_status").value("approved"));

        verify(memoryService).approveGlobal(7L);
    }

    @Test
    @DisplayName("POST /memories/global/{id}/reject：返回 rejected")
    void reject_returnsRejected() throws Exception {
        when(memoryService.rejectGlobal(8L)).thenReturn(item(8L, "rejected"));

        mockMvc.perform(post("/api/v1/memories/global/8/reject"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.id").value(8))
                .andExpect(jsonPath("$.data.review_status").value("rejected"));

        verify(memoryService).rejectGlobal(8L);
    }
}