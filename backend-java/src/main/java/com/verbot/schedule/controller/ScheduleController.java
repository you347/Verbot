package com.verbot.schedule.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.schedule.dto.ScheduledTaskCreateRequest;
import com.verbot.schedule.dto.ScheduledTaskItem;
import com.verbot.schedule.dto.ScheduledTaskUpdateRequest;
import com.verbot.schedule.service.ScheduleService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/**
 * 定时任务接口。
 *
 * <ul>
 *   <li>GET    /api/v1/schedules          列表</li>
 *   <li>POST   /api/v1/schedules          新建</li>
 *   <li>PUT    /api/v1/schedules/{id}     修改（含启用/暂停）</li>
 *   <li>DELETE /api/v1/schedules/{id}     删除</li>
 *   <li>POST   /api/v1/schedules/{id}/run 立即运行一次</li>
 * </ul>
 */
@RestController
@RequestMapping("/api/v1/schedules")
public class ScheduleController {

    private final ScheduleService scheduleService;

    public ScheduleController(ScheduleService scheduleService) {
        this.scheduleService = scheduleService;
    }

    @GetMapping
    public ApiResponse<List<ScheduledTaskItem>> list() {
        return ApiResponse.ok(scheduleService.list());
    }

    @PostMapping
    public ApiResponse<ScheduledTaskItem> create(
            @Valid @RequestBody ScheduledTaskCreateRequest request) {
        return ApiResponse.ok(scheduleService.create(request));
    }

    @PutMapping("/{id}")
    public ApiResponse<ScheduledTaskItem> update(
            @PathVariable("id") long id,
            @Valid @RequestBody ScheduledTaskUpdateRequest request) {
        return ApiResponse.ok(scheduleService.update(id, request));
    }

    @DeleteMapping("/{id}")
    public ApiResponse<Void> delete(@PathVariable("id") long id) {
        scheduleService.delete(id);
        return ApiResponse.ok(null);
    }

    @PostMapping("/{id}/run")
    public ApiResponse<ScheduledTaskItem> runNow(@PathVariable("id") long id) {
        return ApiResponse.ok(scheduleService.runNow(id));
    }
}
