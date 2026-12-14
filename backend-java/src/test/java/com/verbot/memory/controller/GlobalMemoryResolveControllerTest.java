package com.verbot.memory.controller;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.exception.GlobalExceptionHandler;
import com.verbot.memory.dto.response.CallbackGlobalMemoryResolveData;
import com.verbot.memory.dto.response.CallbackGlobalMemoryResolveItem;
import com.verbot.memory.service.GlobalMemoryAuthorityService;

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
import java.util.stream.LongStream;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * {@link GlobalMemoryResolveController} 路由/校验/snake_case 测试（CLC-R1 / R1-A）。
 */
@ExtendWith(MockitoExtension.class)
class GlobalMemoryResolveControllerTest {

    private static final String PATH = "/api/v1/callback/memories/global/resolve";

    @Mock
    private GlobalMemoryAuthorityService authorityService;

    private MockMvc mockMvc;

    @BeforeEach
    void setUp() {
        JsonMapper jsonMapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();
        this.mockMvc = MockMvcBuilders
                .standaloneSetup(new GlobalMemoryResolveController(authorityService))
                .setControllerAdvice(new GlobalExceptionHandler())
                .setMessageConverters(new JacksonJsonHttpMessageConverter(jsonMapper))
                .build();
    }

    @Test
    @DisplayName("正常：只返回 data.items，字段 snake_case")
    void resolve_returnsItems() throws Exception {
        when(authorityService.resolve(anyLong(), any())).thenReturn(
                new CallbackGlobalMemoryResolveData(List.of(
                        new CallbackGlobalMemoryResolveItem(
                                101L, "preference", "用户偏好深色主题", 3,
                                LocalDateTime.of(2027, 1, 1, 0, 0)))));

        mockMvc.perform(post(PATH)
                        .contentType("application/json")
                        .content("{\"user_id\":7,\"memory_ids\":[101,102]}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.items[0].memory_id").value(101))
                .andExpect(jsonPath("$.data.items[0].category").value("preference"))
                .andExpect(jsonPath("$.data.items[0].content").value("用户偏好深色主题"))
                .andExpect(jsonPath("$.data.items[0].version").value(3))
                .andExpect(jsonPath("$.data.items[0].valid_until").exists());
    }

    @Test
    @DisplayName("memory_ids 超过 32 个 → 40001")
    void resolve_tooManyIdsIs400() throws Exception {
        String ids = LongStream.rangeClosed(1, 33).boxed()
                .map(String::valueOf)
                .reduce((left, right) -> left + "," + right)
                .orElse("");

        mockMvc.perform(post(PATH)
                        .contentType("application/json")
                        .content("{\"user_id\":7,\"memory_ids\":[" + ids + "]}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(ResultCode.PARAM_INVALID.getCode()));
    }

    @Test
    @DisplayName("memory_ids 为空 → 40001")
    void resolve_emptyIdsIs400() throws Exception {
        mockMvc.perform(post(PATH)
                        .contentType("application/json")
                        .content("{\"user_id\":7,\"memory_ids\":[]}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(ResultCode.PARAM_INVALID.getCode()));
    }

    @Test
    @DisplayName("用户不存在 → 40401（不泄露记忆存在性）")
    void resolve_unknownUserIs404() throws Exception {
        when(authorityService.resolve(anyLong(), any()))
                .thenThrow(new BusinessException(ResultCode.NOT_FOUND, "用户不存在"));

        mockMvc.perform(post(PATH)
                        .contentType("application/json")
                        .content("{\"user_id\":7,\"memory_ids\":[101]}"))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value(ResultCode.NOT_FOUND.getCode()));
    }
}
