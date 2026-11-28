package com.verbot.task.controller;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.exception.GlobalExceptionHandler;
import com.verbot.common.security.InternalKeyInterceptor;
import com.verbot.task.service.TaskMandateService;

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

import java.time.LocalDateTime;
import java.util.List;

import static org.hamcrest.Matchers.nullValue;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * {@link InternalTaskMandateController} 契约形状 / 404 / X-Internal-Key 测试（R-12J）。
 *
 * <p>standalone MockMvc；内部 key 拦截器按既有 {@link InternalKeyInterceptor} 装配，
 * 不改安全配置。既有行为：密钥缺失/不匹配 → <b>401</b>（40101），不是 403。</p>
 */
@ExtendWith(MockitoExtension.class)
class MandateInternalControllerTest {

    private static final String PATH = "/api/v1/internal/tasks/42/mandates/501";

    private static final String KEY = "test-internal-key";

    @Mock
    private TaskMandateService taskMandateService;

    private MockMvc mockMvc;

    @BeforeEach
    void setUp() {
        JsonMapper jsonMapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                // 与 application.yml 的 default-property-inclusion: non_null 对齐
                .changeDefaultPropertyInclusion(
                        inclusion -> inclusion.withValueInclusion(JsonInclude.Include.NON_NULL))
                .build();
        this.mockMvc = MockMvcBuilders
                .standaloneSetup(new InternalTaskMandateController(taskMandateService))
                .setControllerAdvice(new GlobalExceptionHandler())
                .setMessageConverters(new JacksonJsonHttpMessageConverter(jsonMapper))
                .addInterceptors(new InternalKeyInterceptor(KEY))
                .build();
    }

    @Test
    @DisplayName("active：响应字段冻结为 active/revoked/policy_version/scope/revoked_at")
    void active_shape() throws Exception {
        when(taskMandateService.findStatus(42L, 501L)).thenReturn(new TaskMandateService.MandateStatusView(
                true, false, "pv-r12", "C:\\ws",
                List.of("file_read", "file_write"), null));

        mockMvc.perform(get(PATH).header(InternalKeyInterceptor.INTERNAL_KEY_HEADER, KEY))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.active").value(true))
                .andExpect(jsonPath("$.data.revoked").value(false))
                .andExpect(jsonPath("$.data.policy_version").value("pv-r12"))
                .andExpect(jsonPath("$.data.scope.workspace_path").value("C:\\ws"))
                .andExpect(jsonPath("$.data.scope.allowed_tools.length()").value(2))
                .andExpect(jsonPath("$.data.scope.allowed_tools[0]").value("file_read"))
                .andExpect(jsonPath("$.data.scope.allowed_tools[1]").value("file_write"))
                // scope 只投影两字段：不返回 write_outputs 等其他 JSON 内容
                .andExpect(jsonPath("$.data.scope.write_outputs").doesNotExist())
                .andExpect(jsonPath("$.data.revoked_at").value(nullValue()));
    }

    @Test
    @DisplayName("revoked：active=false / revoked=true / revoked_at 为 ISO 时间")
    void revoked_shape() throws Exception {
        when(taskMandateService.findStatus(42L, 501L)).thenReturn(new TaskMandateService.MandateStatusView(
                false, true, "pv-r12", "C:\\ws", List.of("file_read"),
                LocalDateTime.of(2026, 11, 28, 12, 0, 5)));

        mockMvc.perform(get(PATH).header(InternalKeyInterceptor.INTERNAL_KEY_HEADER, KEY))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.active").value(false))
                .andExpect(jsonPath("$.data.revoked").value(true))
                .andExpect(jsonPath("$.data.revoked_at").value("2026-11-28T12:00:05"));
    }

    @Test
    @DisplayName("不存在/跨任务：统一 404（40401），不泄露差异")
    void notFound_returns40401() throws Exception {
        when(taskMandateService.findStatus(42L, 501L))
                .thenThrow(new BusinessException(ResultCode.NOT_FOUND));

        mockMvc.perform(get(PATH).header(InternalKeyInterceptor.INTERNAL_KEY_HEADER, KEY))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value(ResultCode.NOT_FOUND.getCode()))
                .andExpect(jsonPath("$.message").value(ResultCode.NOT_FOUND.getMessage()));
    }

    @Test
    @DisplayName("无 X-Internal-Key：拒绝且不进 service（既有行为 401，非 403）")
    void missingInternalKey_denied() throws Exception {
        mockMvc.perform(get(PATH))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.code").value(ResultCode.UNAUTHORIZED.getCode()));

        verifyNoInteractions(taskMandateService);
    }

    @Test
    @DisplayName("X-Internal-Key 不匹配：401 且不进 service")
    void wrongInternalKey_denied() throws Exception {
        mockMvc.perform(get(PATH).header(InternalKeyInterceptor.INTERNAL_KEY_HEADER, "wrong-key"))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.code").value(ResultCode.UNAUTHORIZED.getCode()));

        verifyNoInteractions(taskMandateService);
    }
}