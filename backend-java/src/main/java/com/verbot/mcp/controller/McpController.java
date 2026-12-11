package com.verbot.mcp.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.mcp.dto.request.McpServerCreateRequest;
import com.verbot.mcp.dto.request.McpServerUpdateRequest;
import com.verbot.mcp.dto.response.McpPreset;
import com.verbot.mcp.dto.response.McpServerItem;
import com.verbot.mcp.dto.response.McpTestResult;
import com.verbot.mcp.service.McpServerService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/**
 * MCP 服务器管理接口（2026-12-11），路径与 {@code contracts/openapi/java-api.yaml} 一致。
 *
 * <p>鉴权：需登录；越权访问他人服务器一律 404。凭据只回掩码，明文永不回显。</p>
 */
@RestController
@RequestMapping("/api/v1/mcp")
public class McpController {

    private final McpServerService mcpServerService;

    public McpController(McpServerService mcpServerService) {
        this.mcpServerService = mcpServerService;
    }

    /** GET /api/v1/mcp/presets —— 内置预设模板（gitee / qqmail）。 */
    @GetMapping("/presets")
    public ApiResponse<List<McpPreset>> presets() {
        return ApiResponse.ok(mcpServerService.presets());
    }

    /** GET /api/v1/mcp/servers —— 服务器列表。 */
    @GetMapping("/servers")
    public ApiResponse<List<McpServerItem>> list(
            @RequestParam(value = "include_inactive", defaultValue = "true") boolean includeInactive) {
        return ApiResponse.ok(mcpServerService.list(includeInactive));
    }

    /** POST /api/v1/mcp/servers —— 添加服务器。 */
    @PostMapping("/servers")
    public ApiResponse<McpServerItem> create(@Valid @RequestBody McpServerCreateRequest request) {
        return ApiResponse.ok(mcpServerService.create(request));
    }

    /** PATCH /api/v1/mcp/servers/{server_id} —— 更新服务器（含启停）。 */
    @PatchMapping("/servers/{server_id}")
    public ApiResponse<McpServerItem> update(
            @PathVariable("server_id") long serverId,
            @Valid @RequestBody McpServerUpdateRequest request) {
        return ApiResponse.ok(mcpServerService.update(serverId, request));
    }

    /** DELETE /api/v1/mcp/servers/{server_id} —— 软删并解绑所有 Agent。 */
    @DeleteMapping("/servers/{server_id}")
    public ApiResponse<Void> delete(@PathVariable("server_id") long serverId) {
        mcpServerService.delete(serverId);
        return ApiResponse.ok(null);
    }

    /** POST /api/v1/mcp/servers/{server_id}/test —— 连接测试并拉取工具目录。 */
    @PostMapping("/servers/{server_id}/test")
    public ApiResponse<McpTestResult> test(@PathVariable("server_id") long serverId) {
        return ApiResponse.ok(mcpServerService.test(serverId));
    }
}
