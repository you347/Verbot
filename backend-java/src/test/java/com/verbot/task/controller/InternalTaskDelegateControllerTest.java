package com.verbot.task.controller;

import com.verbot.common.exception.GlobalExceptionHandler;
import com.verbot.task.dto.DelegateWriteScope;
import com.verbot.task.dto.request.InternalDelegateRequest;
import com.verbot.task.dto.response.InternalDelegateData;
import com.verbot.task.service.TaskDelegateService;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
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
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * {@link InternalTaskDelegateController} 路由/参数校验/拒绝响应结构测试（WB-8）。
 *
 * <p>standalone MockMvc，不启动 Spring 容器；内部 key 拦截器属于
 * {@code /api/v1/internal/**} 既有配置（{@code InternalKeyInterceptorTest} 已覆盖），
 * 此处只验证契约形状。</p>
 */
@ExtendWith(MockitoExtension.class)
class InternalTaskDelegateControllerTest {

    @Mock
    private TaskDelegateService taskDelegateService;

    private MockMvc mockMvc;

    @BeforeEach
    void setUp() {
        LocalValidatorFactoryBean validator = new LocalValidatorFactoryBean();
        validator.afterPropertiesSet();
        JsonMapper jsonMapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();
        this.mockMvc = MockMvcBuilders
                .standaloneSetup(new InternalTaskDelegateController(taskDelegateService))
                .setControllerAdvice(new GlobalExceptionHandler())
                .setValidator(validator)
                .setMessageConverters(new JacksonJsonHttpMessageConverter(jsonMapper))
                .build();
    }

    @Test
    @DisplayName("成功：返回 accepted/task_id/agent_run_id/status=created")
    void delegate_success() throws Exception {
        InternalDelegateData data = accepted(1080L, "run-abc");
        when(taskDelegateService.delegate(eq(42L), any(InternalDelegateRequest.class))).thenReturn(data);

        mockMvc.perform(post("/api/v1/internal/tasks/42/delegate")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"agent_id\":7,\"description\":\"调研 X\",\"tool_allowlist\":[\"file_read\"]}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.accepted").value(true))
                .andExpect(jsonPath("$.data.task_id").value(1080))
                .andExpect(jsonPath("$.data.agent_run_id").value("run-abc"))
                .andExpect(jsonPath("$.data.status").value("created"))
                // WB-10：模式归一 + 收窄 Mandate 引用随响应下发（additive）
                .andExpect(jsonPath("$.data.permission_mode").value("workspace_write"))
                .andExpect(jsonPath("$.data.mandate.mandate_id").value(77))
                .andExpect(jsonPath("$.data.mandate.allowed_tools[0]").value("file_read"));
    }

    @Test
    @DisplayName("WB-11：isolation/write_scope/base_ref 请求可反序列化，响应 additive 回显")
    void delegate_worktreeAdditiveFields() throws Exception {
        InternalDelegateData data = accepted(1081L, "run-wt");
        data.setIsolation("worktree");
        data.setWriteScope(new DelegateWriteScope("files", List.of("src/", "docs/x.md")));
        data.setBaseRef("HEAD");
        when(taskDelegateService.delegate(eq(42L), any(InternalDelegateRequest.class))).thenReturn(data);

        mockMvc.perform(post("/api/v1/internal/tasks/42/delegate")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"agent_id\":7,\"description\":\"写代码\","
                                + "\"isolation\":\"worktree\","
                                + "\"write_scope\":{\"mode\":\"files\",\"paths\":[\"src/\",\"docs/x.md\"]},"
                                + "\"base_ref\":\"HEAD\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.isolation").value("worktree"))
                .andExpect(jsonPath("$.data.write_scope.mode").value("files"))
                .andExpect(jsonPath("$.data.write_scope.paths[0]").value("src/"))
                .andExpect(jsonPath("$.data.write_scope.paths[1]").value("docs/x.md"))
                .andExpect(jsonPath("$.data.base_ref").value("HEAD"));

        ArgumentCaptor<InternalDelegateRequest> captor =
                ArgumentCaptor.forClass(InternalDelegateRequest.class);
        verify(taskDelegateService).delegate(eq(42L), captor.capture());
        InternalDelegateRequest captured = captor.getValue();
        org.junit.jupiter.api.Assertions.assertEquals("worktree", captured.getIsolation());
        org.junit.jupiter.api.Assertions.assertNotNull(captured.getWriteScope());
        org.junit.jupiter.api.Assertions.assertEquals("files", captured.getWriteScope().getMode());
        org.junit.jupiter.api.Assertions.assertEquals(
                List.of("src/", "docs/x.md"), captured.getWriteScope().getPaths());
        org.junit.jupiter.api.Assertions.assertEquals("HEAD", captured.getBaseRef());
    }

    @Test
    @DisplayName("业务拒绝：HTTP 200 + accepted=false + reason_code")
    void delegate_rejected() throws Exception {
        InternalDelegateData data = new InternalDelegateData();
        data.setAccepted(false);
        data.setStatus("rejected");
        data.setReasonCode(TaskDelegateService.REASON_CHILDREN_LIMIT);
        data.setReason("单父任务子任务数已达上限（4）");
        when(taskDelegateService.delegate(eq(42L), any(InternalDelegateRequest.class))).thenReturn(data);

        mockMvc.perform(post("/api/v1/internal/tasks/42/delegate")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"agent_id\":7,\"description\":\"调研 X\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.accepted").value(false))
                .andExpect(jsonPath("$.data.reason_code").value("children_limit"));
    }

    @Test
    @DisplayName("缺 agent_id → 40001")
    void delegate_missingAgentId_returns40001() throws Exception {
        mockMvc.perform(post("/api/v1/internal/tasks/42/delegate")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"description\":\"调研 X\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }

    @Test
    @DisplayName("缺 description → 40001")
    void delegate_missingDescription_returns40001() throws Exception {
        mockMvc.perform(post("/api/v1/internal/tasks/42/delegate")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"agent_id\":7}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }

    private static InternalDelegateData accepted(long taskId, String runId) {
        InternalDelegateData data = new InternalDelegateData();
        data.setAccepted(true);
        data.setTaskId(taskId);
        data.setAgentRunId(runId);
        data.setStatus("created");
        data.setParentTaskId(42L);
        data.setAgentId(7L);
        data.setPermissionMode("workspace_write");
        data.setMandate(new InternalDelegateData.Mandate(
                77L, "pv-wb10", List.of("file_read"), "/tmp"));
        return data;
    }
}