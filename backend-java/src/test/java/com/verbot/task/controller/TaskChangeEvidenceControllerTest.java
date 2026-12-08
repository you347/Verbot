package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.exception.GlobalExceptionHandler;
import com.verbot.common.exception.ServiceUnavailableException;
import com.verbot.task.dto.response.TaskChangesSummaryData;
import com.verbot.task.service.TaskChangeEvidenceService;
import com.verbot.task.service.TaskService;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * Wave 2 任务变更证据控制器单测（不启动 Spring 容器）。
 *
 * <p>覆盖：控制器透传、Python 快照服务不可达 → HTTP 503 + 业务码 50001。</p>
 */
class TaskChangeEvidenceControllerTest {

    private static TaskController controller(TaskChangeEvidenceService evidenceService) {
        TaskController controller = new TaskController(mock(TaskService.class));
        ReflectionTestUtils.setField(controller, "taskChangeEvidenceService", evidenceService);
        return controller;
    }

    @Test
    @DisplayName("GET changes：控制器透传 limit/run_id 并返回 200")
    void changes_delegates() {
        TaskChangeEvidenceService service = mock(TaskChangeEvidenceService.class);
        TaskChangesSummaryData data = new TaskChangesSummaryData();
        data.setTaskId(7L);
        data.setSource("none");
        when(service.listChanges(eq(7L), eq(20), eq("0f8fad5b-d9cb-469f-a165-70867728950e")))
                .thenReturn(data);

        ApiResponse<TaskChangesSummaryData> response = controller(service).changes(
                7L, 20, "0f8fad5b-d9cb-469f-a165-70867728950e");

        assertEquals(200, response.getCode());
        assertEquals(7L, response.getData().getTaskId());
        verify(service).listChanges(eq(7L), eq(20), eq("0f8fad5b-d9cb-469f-a165-70867728950e"));
    }

    @Test
    @DisplayName("GET changes：Python 快照服务不可达 → HTTP 503 + body 50001")
    void changes_serviceUnavailable_mapsTo503() throws Exception {
        TaskChangeEvidenceService service = mock(TaskChangeEvidenceService.class);
        when(service.listChanges(eq(7L), isNull(), isNull()))
                .thenThrow(new ServiceUnavailableException("Python 快照服务不可用，请稍后重试"));

        MockMvc mockMvc = MockMvcBuilders.standaloneSetup(controller(service))
                .setControllerAdvice(new GlobalExceptionHandler())
                .build();

        mockMvc.perform(get("/api/v1/tasks/7/changes"))
                .andExpect(status().isServiceUnavailable())
                .andExpect(jsonPath("$.code").value(50001));
    }
}