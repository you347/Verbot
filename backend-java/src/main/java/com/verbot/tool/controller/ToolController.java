package com.verbot.tool.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.tool.dto.response.ToolDetail;
import com.verbot.tool.dto.response.ToolListItem;
import com.verbot.tool.service.ToolService;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/** 原子工具目录接口（只读）。 */
@RestController
@RequestMapping("/api/v1/tools")
public class ToolController {

    private final ToolService toolService;

    public ToolController(ToolService toolService) {
        this.toolService = toolService;
    }

    @GetMapping
    public ApiResponse<List<ToolListItem>> list() {
        return ApiResponse.ok(toolService.list());
    }

    @GetMapping("/{tool_id}")
    public ApiResponse<ToolDetail> getDetail(@PathVariable("tool_id") long toolId) {
        return ApiResponse.ok(toolService.getDetail(toolId));
    }
}
