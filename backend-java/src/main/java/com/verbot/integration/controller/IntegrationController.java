package com.verbot.integration.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.integration.dto.DispatchCreateRequest;
import com.verbot.integration.dto.DispatchItem;
import com.verbot.integration.dto.IntegrationStatusData;
import com.verbot.integration.dto.TerminalExecRequest;
import com.verbot.integration.service.IntegrationService;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;
import java.util.Map;

/**
 * 第二右栏接口（需登录）：集成状态 / 派发 / DayMind 任务 / Kwey 笔记 / 只读终端。
 *
 * <p>外部服务失败时状态接口降级为 unreachable，派发失败返回可读错误；
 * 不伪造成功，不回显密钥。</p>
 */
@RestController
@RequestMapping("/api/v1")
public class IntegrationController {

    private final IntegrationService integrationService;

    public IntegrationController(IntegrationService integrationService) {
        this.integrationService = integrationService;
    }

    @GetMapping("/integrations/status")
    public ApiResponse<IntegrationStatusData> status() {
        return ApiResponse.ok(integrationService.status());
    }

    @PostMapping("/integrations/dispatch")
    public ApiResponse<DispatchItem> dispatch(@RequestBody DispatchCreateRequest request) {
        return ApiResponse.ok(integrationService.dispatch(request));
    }

    @GetMapping("/integrations/dispatches")
    public ApiResponse<List<DispatchItem>> dispatches(
            @RequestParam(value = "task_id", required = false) Long taskId) {
        return ApiResponse.ok(integrationService.listDispatches(taskId));
    }

    @GetMapping("/integrations/daymind/tasks")
    public ApiResponse<Map<String, Object>> daymindTasks() {
        return ApiResponse.ok(integrationService.daymindTasks());
    }

    @GetMapping("/integrations/kwey/note")
    public ApiResponse<Map<String, Object>> kweyNote(@RequestParam("path") String path) {
        return ApiResponse.ok(integrationService.kweyNote(path));
    }

    @PostMapping("/terminal/exec")
    public ApiResponse<Map<String, Object>> terminalExec(@RequestBody TerminalExecRequest request) {
        return ApiResponse.ok(integrationService.terminalExec(request));
    }
}
