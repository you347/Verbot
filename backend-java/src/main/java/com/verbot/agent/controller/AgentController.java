package com.verbot.agent.controller;

import com.verbot.agent.dto.request.AgentCreateRequest;
import com.verbot.agent.dto.request.AgentDraftRequest;
import com.verbot.agent.dto.request.AgentUpdateRequest;
import com.verbot.agent.dto.response.AgentActionData;
import com.verbot.agent.dto.response.AgentDeleteData;
import com.verbot.agent.dto.response.AgentDetail;
import com.verbot.agent.dto.response.AgentDraftData;
import com.verbot.agent.dto.response.AgentListItem;
import com.verbot.agent.dto.response.AgentRestoreData;
import com.verbot.agent.dto.response.AgentStatusData;
import com.verbot.agent.dto.response.TrashAgentItem;
import com.verbot.agent.service.AgentService;
import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.PageResult;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * Agent 模块接口，路径与 {@code contracts/openapi/java-api.yaml} 第五节严格一致。
 *
 * <p>鉴权：全部需登录（{@code SaTokenConfig} 仅放行 {@code /api/v1/auth/**} 等）；
 * 未登录返回 40101，越权访问他人 Agent 返回 40402。</p>
 */
@RestController
@RequestMapping("/api/v1/agents")
public class AgentController {

    private final AgentService agentService;

    public AgentController(AgentService agentService) {
        this.agentService = agentService;
    }

    @GetMapping
    public ApiResponse<PageResult<AgentListItem>> list(
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "20") int size,
            @RequestParam(value = "status", required = false) String status,
            @RequestParam(value = "include_deleted", defaultValue = "false") boolean includeDeleted) {
        return ApiResponse.ok(agentService.list(page, size, status, includeDeleted));
    }

    @PostMapping
    public ApiResponse<AgentDetail> create(@Valid @RequestBody AgentCreateRequest request) {
        return ApiResponse.ok(agentService.create(request));
    }

    /**
     * {@code POST /api/v1/agents/draft} —— 自然语言生成 Agent 定义草稿（M1-B）。
     *
     * <p>仅返回草稿、<b>不落库</b>；保存仍走 {@code POST /api/v1/agents}。
     * LLM 失败/Python 不可用时返回兜底草稿（{@code fallback=true}），不阻塞创建。</p>
     */
    @PostMapping("/draft")
    public ApiResponse<AgentDraftData> draft(@Valid @RequestBody AgentDraftRequest request) {
        return ApiResponse.ok(agentService.draft(request));
    }

    @GetMapping("/{agent_id}")
    public ApiResponse<AgentDetail> getDetail(@PathVariable("agent_id") long agentId) {
        return ApiResponse.ok(agentService.getDetail(agentId));
    }

    @PutMapping("/{agent_id}")
    public ApiResponse<AgentDetail> update(@PathVariable("agent_id") long agentId,
                                           @Valid @RequestBody AgentUpdateRequest request) {
        return ApiResponse.ok(agentService.update(agentId, request));
    }

    @DeleteMapping("/{agent_id}")
    public ApiResponse<AgentDeleteData> delete(@PathVariable("agent_id") long agentId) {
        return ApiResponse.ok(agentService.delete(agentId));
    }

    @PutMapping("/{agent_id}/restore")
    public ApiResponse<AgentRestoreData> restore(@PathVariable("agent_id") long agentId) {
        return ApiResponse.ok(agentService.restore(agentId));
    }

    @GetMapping("/trash")
    public ApiResponse<PageResult<TrashAgentItem>> listTrash(
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "20") int size) {
        return ApiResponse.ok(agentService.listTrash(page, size));
    }

    @PostMapping("/{agent_id}/start")
    public ApiResponse<AgentActionData> start(@PathVariable("agent_id") long agentId) {
        return ApiResponse.ok(agentService.start(agentId));
    }

    @PostMapping("/{agent_id}/stop")
    public ApiResponse<AgentActionData> stop(@PathVariable("agent_id") long agentId) {
        return ApiResponse.ok(agentService.stop(agentId));
    }

    @GetMapping("/status")
    public ApiResponse<AgentStatusData> status() {
        return ApiResponse.ok(agentService.status());
    }
}