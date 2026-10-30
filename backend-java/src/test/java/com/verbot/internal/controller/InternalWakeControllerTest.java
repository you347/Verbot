package com.verbot.internal.controller;

import com.verbot.common.exception.GlobalExceptionHandler;
import com.verbot.internal.dto.WakeExecuteData;
import com.verbot.internal.dto.WakeExecuteRequest;
import com.verbot.internal.service.InternalWakeService;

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

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * {@link InternalWakeController} 参数校验与响应结构测试（standalone MockMvc，不启动 Spring 容器）。
 */
@ExtendWith(MockitoExtension.class)
class InternalWakeControllerTest {

    @Mock
    private InternalWakeService internalWakeService;

    private MockMvc mockMvc;

    @BeforeEach
    void setUp() {
        LocalValidatorFactoryBean validator = new LocalValidatorFactoryBean();
        validator.afterPropertiesSet();
        JsonMapper jsonMapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();
        this.mockMvc = MockMvcBuilders
                .standaloneSetup(new InternalWakeController(internalWakeService))
                .setControllerAdvice(new GlobalExceptionHandler())
                .setValidator(validator)
                .setMessageConverters(new JacksonJsonHttpMessageConverter(jsonMapper))
                .build();
    }

    @Test
    @DisplayName("成功：返回 task_id 与 status=executing")
    void execute_success() throws Exception {
        when(internalWakeService.execute(any(WakeExecuteRequest.class)))
                .thenReturn(new WakeExecuteData(123L, "executing"));

        mockMvc.perform(post("/api/v1/internal/wake/execute")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"user_id\":1,\"agent_id\":3,\"input_text\":\"列出任务列表\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.task_id").value(123))
                .andExpect(jsonPath("$.data.status").value("executing"));
    }

    @Test
    @DisplayName("缺 user_id → 40001")
    void execute_missingUserId_returns40001() throws Exception {
        mockMvc.perform(post("/api/v1/internal/wake/execute")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"agent_id\":3,\"input_text\":\"列出任务列表\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }

    @Test
    @DisplayName("缺 agent_id → 40001")
    void execute_missingAgentId_returns40001() throws Exception {
        mockMvc.perform(post("/api/v1/internal/wake/execute")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"user_id\":1,\"input_text\":\"列出任务列表\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }

    @Test
    @DisplayName("缺 input_text → 40001")
    void execute_missingInputText_returns40001() throws Exception {
        mockMvc.perform(post("/api/v1/internal/wake/execute")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"user_id\":1,\"agent_id\":3}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }
}