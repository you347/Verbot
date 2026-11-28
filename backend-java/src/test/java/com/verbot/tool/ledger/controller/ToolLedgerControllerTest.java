package com.verbot.tool.ledger.controller;

import com.verbot.common.exception.GlobalExceptionHandler;
import com.verbot.tool.ledger.dto.InternalToolExecutionListData;
import com.verbot.tool.ledger.dto.ToolAttemptView;
import com.verbot.tool.ledger.dto.ToolExecutionView;
import com.verbot.tool.ledger.service.ToolLedgerException;
import com.verbot.tool.ledger.service.ToolLedgerService;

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

import java.time.LocalDateTime;
import java.util.List;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * {@link InternalToolExecutionController} 路由/参数校验/错误响应结构测试（C3-J）。
 *
 * <p>standalone MockMvc，不启动 Spring 容器；内部 key 拦截器属于既有
 * {@code /api/v1/internal/**} 配置，此处只验证契约形状：
 * snake_case 字段、5 条路由、400/409/503 的 reason_code（Python 客户端据此识别）。</p>
 */
@ExtendWith(MockitoExtension.class)
class ToolLedgerControllerTest {

    private static final String KEY = "a".repeat(64);

    private static final String HASH = "b".repeat(64);

    @Mock
    private ToolLedgerService ledgerService;

    private MockMvc mockMvc;

    @BeforeEach
    void setUp() {
        LocalValidatorFactoryBean validator = new LocalValidatorFactoryBean();
        validator.afterPropertiesSet();
        JsonMapper jsonMapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();
        this.mockMvc = MockMvcBuilders
                .standaloneSetup(new InternalToolExecutionController(ledgerService))
                .setControllerAdvice(new ToolLedgerExceptionHandler(), new GlobalExceptionHandler())
                .setValidator(validator)
                .setMessageConverters(new JacksonJsonHttpMessageConverter(jsonMapper))
                .build();
    }

    @Test
    @DisplayName("创建：snake_case 请求/响应、幂等键透传")
    void create_success() throws Exception {
        when(ledgerService.create(any())).thenReturn(executionView("exec-1"));

        mockMvc.perform(post("/api/v1/internal/tool-executions")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"task_id\":7,\"run_id\":\"run-1\",\"step_order\":2,"
                                + "\"tool_call_id\":\"call-1\",\"tool\":\"file_read\","
                                + "\"idempotency_key\":\"" + KEY + "\","
                                + "\"args_hash\":\"" + HASH + "\","
                                + "\"args_preview\":\"{}\",\"retry_mode\":\"transient\","
                                + "\"max_attempts\":3}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.execution_id").value("exec-1"))
                .andExpect(jsonPath("$.data.idempotency_key").value(KEY))
                .andExpect(jsonPath("$.data.task_id").value(7))
                .andExpect(jsonPath("$.data.step_order").value(2))
                .andExpect(jsonPath("$.data.max_attempts").value(3))
                .andExpect(jsonPath("$.data.state").value("pending"));
    }

    @Test
    @DisplayName("创建校验：缺 task_id / 非法 idempotency_key → 40001")
    void create_validation() throws Exception {
        mockMvc.perform(post("/api/v1/internal/tool-executions")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"step_order\":0,\"tool_call_id\":\"call-1\","
                                + "\"tool\":\"file_read\",\"idempotency_key\":\"" + KEY + "\","
                                + "\"args_hash\":\"" + HASH + "\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));

        mockMvc.perform(post("/api/v1/internal/tool-executions")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"task_id\":7,\"step_order\":0,\"tool_call_id\":\"call-1\","
                                + "\"tool\":\"file_read\",\"idempotency_key\":\"zz\","
                                + "\"args_hash\":\"" + HASH + "\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }

    @Test
    @DisplayName("创建冲突：409 + data.reason_code=TOOL_LEDGER_CONFLICT（message 亦含标识）")
    void create_conflict() throws Exception {
        when(ledgerService.create(any()))
                .thenThrow(ToolLedgerException.ledgerConflict("调用坐标不一致"));

        mockMvc.perform(post("/api/v1/internal/tool-executions")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"task_id\":7,\"step_order\":0,\"tool_call_id\":\"call-1\","
                                + "\"tool\":\"file_read\",\"idempotency_key\":\"" + KEY + "\","
                                + "\"args_hash\":\"" + HASH + "\"}"))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.code").value(40001))
                .andExpect(jsonPath("$.data.reason_code").value("TOOL_LEDGER_CONFLICT"))
                .andExpect(jsonPath("$.message").value(
                        org.hamcrest.Matchers.containsString("TOOL_LEDGER_CONFLICT")));
    }

    @Test
    @DisplayName("开关关闭：503 + TOOL_LEDGER_DISABLED")
    void disabled() throws Exception {
        when(ledgerService.create(any())).thenThrow(ToolLedgerException.disabled());

        mockMvc.perform(post("/api/v1/internal/tool-executions")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"task_id\":7,\"step_order\":0,\"tool_call_id\":\"call-1\","
                                + "\"tool\":\"file_read\",\"idempotency_key\":\"" + KEY + "\","
                                + "\"args_hash\":\"" + HASH + "\"}"))
                .andExpect(status().isServiceUnavailable())
                .andExpect(jsonPath("$.data.reason_code").value("TOOL_LEDGER_DISABLED"));
    }

    @Test
    @DisplayName("attempt 开始/结束路由与 snake_case 响应")
    void attemptRoutes() throws Exception {
        when(ledgerService.startAttempt(eq("exec-1"), any())).thenReturn(attemptView("exec-1", 1));
        mockMvc.perform(post("/api/v1/internal/tool-executions/exec-1/attempts")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"attempt_no\":1,\"worker_id\":\"worker-a\","
                                + "\"fencing_token\":\"token-a\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.execution_id").value("exec-1"))
                .andExpect(jsonPath("$.data.attempt_no").value(1))
                .andExpect(jsonPath("$.data.worker_id").value("worker-a"));

        when(ledgerService.finishAttempt(eq("exec-1"), eq(1), any()))
                .thenReturn(attemptView("exec-1", 1));
        mockMvc.perform(put("/api/v1/internal/tool-executions/exec-1/attempts/1")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"state\":\"failed\",\"duration_ms\":120,"
                                + "\"error_class\":\"RetryableTransient\",\"result_ref\":\"job:1\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.attempt_no").value(1));
        verify(ledgerService).finishAttempt(eq("exec-1"), eq(1), any());
    }

    @Test
    @DisplayName("finish 路由与列表查询参数绑定")
    void finishAndList() throws Exception {
        when(ledgerService.finishExecution(eq("exec-1"), any()))
                .thenReturn(executionView("exec-1"));
        mockMvc.perform(put("/api/v1/internal/tool-executions/exec-1/finish")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"state\":\"unknown\",\"attempt_count\":1,"
                                + "\"error_code\":\"side_effect_uncertain\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.execution_id").value("exec-1"));

        when(ledgerService.list(7L, "pending", 10))
                .thenReturn(new InternalToolExecutionListData(List.of(executionView("exec-1"))));
        mockMvc.perform(get("/api/v1/internal/tool-executions")
                        .param("task_id", "7")
                        .param("state", "pending")
                        .param("limit", "10"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.executions[0].execution_id").value("exec-1"));
    }

    private static ToolExecutionView executionView(String executionId) {
        return new ToolExecutionView(executionId, KEY, 7L, "run-1", 2, "call-1", "file_read",
                HASH, "{}", "transient", 3, "pending", 0, null, null, null, null,
                LocalDateTime.of(2026, 11, 28, 10, 0), LocalDateTime.of(2026, 11, 28, 10, 0),
                null);
    }

    private static ToolAttemptView attemptView(String executionId, int attemptNo) {
        return new ToolAttemptView("attempt-" + attemptNo, executionId, attemptNo, "running",
                "worker-a", "token-a", LocalDateTime.of(2026, 11, 28, 10, 0), null, null,
                null, null);
    }
}