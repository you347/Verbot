package com.verbot.callback.controller;

import com.verbot.callback.dto.CallbackToolResultReadData;
import com.verbot.callback.service.CallbackService;
import com.verbot.callback.service.PlanProgressCallbackService;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.exception.GlobalExceptionHandler;
import com.verbot.common.security.InternalKeyInterceptor;

import com.fasterxml.jackson.annotation.JsonInclude;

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

import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.nullValue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * CLC-R1 / R1-B 账本读取端点形状与 HTTP 状态码测试（standalone MockMvc）。
 *
 * <p>证明契约要求的 400/404 不是「HTTP 200 + body 错误码」：参数/归属失败由
 * {@link GlobalExceptionHandler} 映射为真实 HTTP 状态；成功响应的字段名走全局
 * snake_case，且 {@code next_offset} 无更多时显式为 null（不是静默缺失）。</p>
 */
@ExtendWith(MockitoExtension.class)
class CallbackToolResultReadControllerTest {

    private static final String PATH = "/api/v1/callback/tasks/42/tool-results/501";
    private static final String KEY = "test-internal-key";

    @Mock
    private CallbackService callbackService;
    @Mock
    private PlanProgressCallbackService planProgressCallbackService;

    private MockMvc mockMvc;

    @BeforeEach
    void setUp() {
        JsonMapper jsonMapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .changeDefaultPropertyInclusion(
                        inclusion -> inclusion.withValueInclusion(JsonInclude.Include.NON_NULL))
                .build();
        mockMvc = MockMvcBuilders
                .standaloneSetup(new CallbackController(callbackService, planProgressCallbackService))
                .setControllerAdvice(new GlobalExceptionHandler())
                .setMessageConverters(new JacksonJsonHttpMessageConverter(jsonMapper))
                .addInterceptors(new InternalKeyInterceptor(KEY))
                .build();
    }

    private static CallbackToolResultReadData data(Integer nextOffset, Boolean hasMore) {
        return new CallbackToolResultReadData(
                501L, 42L, "run-1", 4, "file_read", "call_abc", "done",
                "片段正文", 0, nextOffset, 10, hasMore, "a".repeat(64), false, false,
                java.time.LocalDateTime.of(2026, 12, 2, 12, 0));
    }

    @Test
    @DisplayName("成功：字段 snake_case，content_slice/next_offset/total_chars/has_more 形状正确")
    void read_success_shape() throws Exception {
        when(callbackService.readToolResult(42L, 7L, 501L, 0, 5))
                .thenReturn(data(5, true));

        mockMvc.perform(get(PATH)
                        .param("user_id", "7")
                        .param("offset", "0")
                        .param("max_chars", "5")
                        .header(InternalKeyInterceptor.INTERNAL_KEY_HEADER, KEY))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.result_id").value(501))
                .andExpect(jsonPath("$.data.task_id").value(42))
                .andExpect(jsonPath("$.data.run_id").value("run-1"))
                .andExpect(jsonPath("$.data.step_order").value(4))
                .andExpect(jsonPath("$.data.tool").value("file_read"))
                .andExpect(jsonPath("$.data.tool_call_id").value("call_abc"))
                .andExpect(jsonPath("$.data.status").value("done"))
                .andExpect(jsonPath("$.data.content_slice").value("片段正文"))
                .andExpect(jsonPath("$.data.offset").value(0))
                .andExpect(jsonPath("$.data.next_offset").value(5))
                .andExpect(jsonPath("$.data.total_chars").value(10))
                .andExpect(jsonPath("$.data.has_more").value(true))
                .andExpect(jsonPath("$.data.sha256").value("a".repeat(64)))
                .andExpect(jsonPath("$.data.ledger_truncated").value(false))
                .andExpect(jsonPath("$.data.source_truncated").value(false))
                .andExpect(jsonPath("$.data.created_at").value(containsString("2026-12-02")));
    }

    @Test
    @DisplayName("无更多内容：next_offset 显式为 null（契约要求，不是字段缺失）")
    void read_lastSlice_nextOffsetIsExplicitNull() throws Exception {
        when(callbackService.readToolResult(42L, 7L, 501L, 0, 8000))
                .thenReturn(data(null, false));

        mockMvc.perform(get(PATH)
                        .param("user_id", "7")
                        .header(InternalKeyInterceptor.INTERNAL_KEY_HEADER, KEY))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.has_more").value(false))
                .andExpect(jsonPath("$.data.next_offset").value(nullValue()));
    }

    @Test
    @DisplayName("越权/不存在：业务 40401 → HTTP 404，不泄露行存在性")
    void read_notFound_returns404() throws Exception {
        when(callbackService.readToolResult(42L, 7L, 501L, 0, 8000))
                .thenThrow(new BusinessException(ResultCode.NOT_FOUND, "工具结果账本不存在"));

        mockMvc.perform(get(PATH)
                        .param("user_id", "7")
                        .header(InternalKeyInterceptor.INTERNAL_KEY_HEADER, KEY))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value(40401))
                .andExpect(jsonPath("$.data").doesNotExist());
    }

    @Test
    @DisplayName("参数越界：业务 40001 → HTTP 400")
    void read_invalidParams_returns400() throws Exception {
        when(callbackService.readToolResult(42L, 7L, 501L, 0, 12001))
                .thenThrow(new BusinessException(ResultCode.PARAM_INVALID, "max_chars 越界"));

        mockMvc.perform(get(PATH)
                        .param("user_id", "7")
                        .param("max_chars", "12001")
                        .header(InternalKeyInterceptor.INTERNAL_KEY_HEADER, KEY))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }

    @Test
    @DisplayName("缺少 user_id：HTTP 400，且不调用 service")
    void read_missingUserId_returns400() throws Exception {
        mockMvc.perform(get(PATH)
                        .header(InternalKeyInterceptor.INTERNAL_KEY_HEADER, KEY))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));

        verifyNoInteractions(callbackService);
    }

    @Test
    @DisplayName("内部密钥缺失：HTTP 401，且不调用 service")
    void read_missingInternalKey_returns401() throws Exception {
        mockMvc.perform(get(PATH).param("user_id", "7"))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.code").value(40101));

        verifyNoInteractions(callbackService);
    }

    @Test
    @DisplayName("默认参数：缺省 offset=0、max_chars=8000 原样传给 service")
    void read_defaultsAreForwarded() throws Exception {
        when(callbackService.readToolResult(any(), any(), any(), any(), any()))
                .thenReturn(data(null, false));

        mockMvc.perform(get(PATH)
                        .param("user_id", "7")
                        .header(InternalKeyInterceptor.INTERNAL_KEY_HEADER, KEY))
                .andExpect(status().isOk());

        verify(callbackService).readToolResult(42L, 7L, 501L, 0, 8000);
    }
}
