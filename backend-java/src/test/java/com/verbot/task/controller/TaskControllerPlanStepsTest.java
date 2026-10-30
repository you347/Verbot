package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.exception.GlobalExceptionHandler;
import com.verbot.common.exception.PlanStateConflictException;
import com.verbot.task.dto.TaskPlanStep;
import com.verbot.task.dto.request.TaskPlanStepsUpdateRequest;
import com.verbot.task.dto.response.TaskPlanStepsData;
import com.verbot.task.service.TaskService;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.http.ResponseEntity;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

/**
 * T32 控制器与 409 映射单测（不启动 Spring 容器，避免 Sa-Token/Jackson 配置牵连）。
 */
class TaskControllerPlanStepsTest {

    @Test
    @DisplayName("PUT plan-steps：控制器透传 service 并返回 200")
    void updatePlanSteps_delegates() {
        TaskService service = mock(TaskService.class);
        when(service.updatePlanSteps(eq(7L), any())).thenReturn(
                new TaskPlanStepsData(7L, List.of(new TaskPlanStep(1, "第一步", "none"))));
        TaskPlanStepsUpdateRequest request = new TaskPlanStepsUpdateRequest();
        request.setSteps(List.of(new TaskPlanStep(null, "第一步", "none")));

        ApiResponse<TaskPlanStepsData> response = new TaskController(service)
                .updatePlanSteps(7L, request);

        assertEquals(200, response.getCode());
        assertEquals(7L, response.getData().taskId());
        assertEquals(1, response.getData().planSteps().get(0).order());
    }

    @Test
    @DisplayName("409 映射：PlanStateConflictException → HTTP 409 + body 40001")
    void planStateConflict_mapsTo409() {
        GlobalExceptionHandler handler = new GlobalExceptionHandler();
        String message = "任务不在可编辑计划的状态（当前：executing），计划已锁定";

        ResponseEntity<ApiResponse<Void>> response =
                handler.handlePlanStateConflict(new PlanStateConflictException(message));

        assertEquals(409, response.getStatusCode().value());
        assertEquals(40001, response.getBody().getCode());
        assertEquals(message, response.getBody().getMessage());
    }
}
