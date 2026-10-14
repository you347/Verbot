package com.verbot.report.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.PageResult;
import com.verbot.report.dto.response.WorkReportItem;
import com.verbot.report.service.ReportService;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 结构化工作报告只读查询接口（M1-F），路径 {@code GET /api/v1/reports}。
 *
 * <p><b>契约缺口</b>：该用户侧端点尚未在 {@code contracts/openapi/java-api.yaml} 定义
 * （当前仅有回调 {@code POST /api/v1/callback/reports}）。本实现依据落库实体设计，
 * 待契约补齐后核对字段。</p>
 *
 * <p>鉴权：{@code SaTokenConfig} 已对 {@code /api/v1/**} 强制登录，未登录返回 40101。</p>
 */
@RestController
@RequestMapping("/api/v1/reports")
public class ReportController {

    private final ReportService reportService;

    public ReportController(ReportService reportService) {
        this.reportService = reportService;
    }

    @GetMapping
    public ApiResponse<PageResult<WorkReportItem>> list(
            @RequestParam(value = "workspace_id", required = false) Long workspaceId,
            @RequestParam(value = "task_id", required = false) Long taskId,
            @RequestParam(value = "agent_id", required = false) Long agentId,
            @RequestParam(value = "status", required = false) String status,
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "20") int size) {
        return ApiResponse.ok(
                reportService.list(workspaceId, taskId, agentId, status, page, size));
    }
}