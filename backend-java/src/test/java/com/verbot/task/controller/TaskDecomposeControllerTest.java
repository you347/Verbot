package com.verbot.task.controller;

import com.verbot.agent.client.PythonDecomposeException;
import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.ResultCode;
import com.verbot.task.dto.request.TaskDecomposeRequest;
import com.verbot.task.dto.response.TaskDecomposeData;
import com.verbot.task.service.TaskService;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * WB-7A Stage A · 自动拆解控制器单测（不启动 Spring 容器）。
 *
 * <p>覆盖：控制器透传、空请求体归一化为默认请求、上游错误 → 400/422/502 映射。</p>
 */
class TaskDecomposeControllerTest {

    @Test
    @DisplayName("POST decompose：控制器透传 service 并返回 200")
    void decompose_delegates() {
        TaskService service = mock(TaskService.class);
        TaskDecomposeData data = new TaskDecomposeData(List.of(
                new TaskDecomposeData.SubtaskItem(5L, "审查接口命名", List.of(), "只读审查"),
                new TaskDecomposeData.SubtaskItem(6L, "补齐文档", List.of(0), "写作")));
        when(service.decompose(eq(7L), any())).thenReturn(data);
        TaskDecomposeRequest request = new TaskDecomposeRequest();
        request.setMaxSubtasks(3);

        ApiResponse<TaskDecomposeData> response =
                new TaskController(service).decompose(7L, request);

        assertEquals(200, response.getCode());
        assertEquals(2, response.getData().getSubtasks().size());
        assertEquals(5L, response.getData().getSubtasks().get(0).getAgentId());
    }

    @Test
    @DisplayName("POST decompose：空请求体 → 传默认请求（不 NPE）")
    void decompose_nullBodyUsesDefaults() {
        TaskService service = mock(TaskService.class);
        when(service.decompose(eq(7L), any())).thenReturn(
                new TaskDecomposeData(List.of()));
        TaskController controller = new TaskController(service);

        controller.decompose(7L, null);

        verify(service).decompose(eq(7L), any(TaskDecomposeRequest.class));
    }

    @Test
    @DisplayName("上游 422 → HTTP 422 + body 40001（模型输出不合法）")
    void handleDecomposeFailure_maps422() {
        PythonDecomposeException ex = new PythonDecomposeException(422,
                ResultCode.PARAM_INVALID.getCode(), "自动拆解失败：模型输出不合法，请重试或手工填写子任务");

        ResponseEntity<ApiResponse<Void>> response =
                new TaskController(mock(TaskService.class)).handleDecomposeFailure(ex);

        assertEquals(422, response.getStatusCode().value());
        assertNotNull(response.getBody());
        assertEquals(40001, response.getBody().getCode());
        assertEquals(ex.getMessage(), response.getBody().getMessage());
    }

    @Test
    @DisplayName("上游 502 → HTTP 502 + body 50001（超时/模型失败）")
    void handleDecomposeFailure_maps502() {
        PythonDecomposeException ex = new PythonDecomposeException(502,
                ResultCode.INTERNAL_ERROR.getCode(), "自动拆解服务不可用（模型调用失败或超时），请稍后重试或手工填写子任务");

        ResponseEntity<ApiResponse<Void>> response =
                new TaskController(mock(TaskService.class)).handleDecomposeFailure(ex);

        assertEquals(502, response.getStatusCode().value());
        assertNotNull(response.getBody());
        assertEquals(50001, response.getBody().getCode());
    }

    @Test
    @DisplayName("控制器级 @ExceptionHandler 在 Spring MVC 内生效：422 → HTTP 422 + body 40001")
    void decompose_422_throughMockMvc() throws Exception {
        TaskService service = mock(TaskService.class);
        when(service.decompose(eq(7L), any())).thenThrow(new PythonDecomposeException(422,
                ResultCode.PARAM_INVALID.getCode(),
                "自动拆解失败：模型输出不合法，请重试或手工填写子任务"));
        MockMvc mockMvc = MockMvcBuilders.standaloneSetup(new TaskController(service)).build();

        mockMvc.perform(post("/api/v1/tasks/7/decompose")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{}"))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.code").value(40001));
    }

    @Test
    @DisplayName("上游 400 → HTTP 400 + body 40001（参数不合法）")
    void handleDecomposeFailure_maps400() {
        PythonDecomposeException ex = new PythonDecomposeException(400,
                ResultCode.PARAM_INVALID.getCode(), "自动拆解参数不合法，请调整后重试");

        ResponseEntity<ApiResponse<Void>> response =
                new TaskController(mock(TaskService.class)).handleDecomposeFailure(ex);

        assertEquals(400, response.getStatusCode().value());
        assertNotNull(response.getBody());
        assertEquals(40001, response.getBody().getCode());
    }
}