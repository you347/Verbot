package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.request.ClarifyResumeRequest;
import com.verbot.task.dto.request.SteerRequest;
import com.verbot.task.dto.response.SteerResponse;
import com.verbot.task.service.TaskClarifyService;
import com.verbot.task.service.TaskService;
import com.verbot.task.service.TaskSteerService;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.web.bind.annotation.PostMapping;

import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

/**
 * SE-7B 动作 2：运行中插话端点的控制器层单测（不启动 Spring 容器，避免 Sa-Token/Jackson 牵连）。
 *
 * <p>验证：路由契约 {@code POST /api/v1/tasks/{task_id}/steer} 注册正确（additive），
 * 控制器透传 service 并返回 {@code {ok, accepted, pending?, reason?, at_step?}}；
 * 同时确认 SE-6B 的 {@code /clarify} 端点仍原样存在（并行泳道并存）。
 * 真后端 E2E 属主控 G3，本用例不冒充。</p>
 */
class TaskSteerControllerTest {

    private static SteerRequest request() {
        SteerRequest request = new SteerRequest();
        request.setClientMessageId("cm-12-1");
        request.setQueueId("q-1");
        request.setVersion(3);
        request.setPayload(Map.of("text", "改用周报格式"));
        return request;
    }

    @Test
    @DisplayName("端点注册：@PostMapping(\"/{task_id}/steer\")")
    void steerEndpointPath() throws NoSuchMethodException {
        PostMapping mapping = TaskController.class
                .getMethod("steer", long.class, SteerRequest.class)
                .getAnnotation(PostMapping.class);

        assertArrayEquals(new String[]{"/{task_id}/steer"}, mapping.value());
    }

    @Test
    @DisplayName("并存：SE-6B 的 @PostMapping(\"/{task_id}/clarify\") 仍在（未被本卡改动）")
    void clarifyEndpointStillRegistered() throws NoSuchMethodException {
        PostMapping mapping = TaskController.class
                .getMethod("clarify", long.class, ClarifyResumeRequest.class)
                .getAnnotation(PostMapping.class);

        assertArrayEquals(new String[]{"/{task_id}/clarify"}, mapping.value());
    }

    @Test
    @DisplayName("控制器：透传 service 并返回 200 + data（accepted/pending/reason 原样）")
    void steer_delegatesToService() {
        TaskService taskService = mock(TaskService.class);
        TaskClarifyService clarifyService = mock(TaskClarifyService.class);
        TaskSteerService steerService = mock(TaskSteerService.class);
        SteerResponse expected = new SteerResponse(Boolean.TRUE, Boolean.TRUE, Boolean.TRUE, null, null);
        when(steerService.submitSteer(eq(12L), any())).thenReturn(expected);

        TaskController controller = new TaskController(taskService, clarifyService);
        ReflectionTestUtils.setField(controller, "taskSteerService", steerService);

        ApiResponse<SteerResponse> response = controller.steer(12L, request());

        assertEquals(200, response.getCode());
        assertEquals(Boolean.TRUE, response.getData().getAccepted());
        assertEquals(Boolean.TRUE, response.getData().getPending());
    }

    @Test
    @DisplayName("控制器：拒绝透传（accepted=false + reason）")
    void steer_passesThroughRejection() {
        TaskSteerService steerService = mock(TaskSteerService.class);
        when(steerService.submitSteer(eq(12L), any()))
                .thenReturn(new SteerResponse(Boolean.TRUE, Boolean.FALSE, null, "建议新建任务", null));

        TaskController controller = new TaskController(mock(TaskService.class), mock(TaskClarifyService.class));
        ReflectionTestUtils.setField(controller, "taskSteerService", steerService);

        ApiResponse<SteerResponse> response = controller.steer(12L, request());

        assertEquals(200, response.getCode());
        assertFalse(response.getData().getAccepted());
        assertEquals("建议新建任务", response.getData().getReason());
    }

    @Test
    @DisplayName("未装配插话服务（手工构造）时明确报 50001，不静默成功")
    void steer_withoutService_fails() {
        TaskController controller = new TaskController(mock(TaskService.class), mock(TaskClarifyService.class));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> controller.steer(12L, request()));

        assertNotNull(ex.getMessage());
        assertEquals(50001, ex.getCode());
    }
}