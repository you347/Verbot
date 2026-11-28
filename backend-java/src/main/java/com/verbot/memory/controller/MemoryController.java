package com.verbot.memory.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.PageResult;
import com.verbot.memory.dto.request.GlobalMemoryCreateRequest;
import com.verbot.memory.dto.request.GlobalMemoryUpdateRequest;
import com.verbot.memory.dto.response.AgentPrivateMemoryItem;
import com.verbot.memory.dto.response.GlobalMemoryItem;
import com.verbot.memory.dto.response.MemoryDeleteData;
import com.verbot.memory.dto.response.MemoryReindexData;
import com.verbot.memory.dto.response.MemorySemanticSearchData;
import com.verbot.memory.service.MemoryService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 记忆模块接口，路径与 {@code contracts/openapi/java-api.yaml} 第十一节严格一致。
 *
 * <p>本控制器同时覆盖两类路径（{@code /api/v1/memories/**} 与
 * {@code /api/v1/agents/{agent_id}/memories/**}），故<b>不使用类级 {@code @RequestMapping}</b>，
 * 由各方法声明完整路径。</p>
 *
 * <p>鉴权：需登录；越权访问他人记忆 / Agent 返回 40401 / 40402。</p>
 *
 * <p>边界：私有记忆写入归 Python；本控制器对私有记忆仅提供查询与软删除。</p>
 */
@RestController
public class MemoryController {

    private final MemoryService memoryService;

    public MemoryController(MemoryService memoryService) {
        this.memoryService = memoryService;
    }

    // ---------------------------------------------------------------------
    // 全局长期记忆
    // ---------------------------------------------------------------------

    /** GET /api/v1/memories/global —— 全局记忆列表（分页，可按 category 过滤）。 */
    @GetMapping("/api/v1/memories/global")
    public ApiResponse<PageResult<GlobalMemoryItem>> listGlobal(
            @RequestParam(value = "category", required = false) String category,
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "20") int size) {
        return ApiResponse.ok(memoryService.listGlobal(category, page, size));
    }

    /** GET /api/v1/memories/global/pending —— 待审核全局记忆列表（R-09，仅 pending）。 */
    @GetMapping("/api/v1/memories/global/pending")
    public ApiResponse<PageResult<GlobalMemoryItem>> listPendingGlobal(
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "20") int size) {
        return ApiResponse.ok(memoryService.listPendingGlobal(page, size));
    }

    /** POST /api/v1/memories/global/{memory_id}/approve —— 审核通过（owner-only，幂等）。 */
    @PostMapping("/api/v1/memories/global/{memory_id}/approve")
    public ApiResponse<GlobalMemoryItem> approveGlobal(@PathVariable("memory_id") long memoryId) {
        return ApiResponse.ok(memoryService.approveGlobal(memoryId));
    }

    /** POST /api/v1/memories/global/{memory_id}/reject —— 审核拒绝（owner-only，幂等）。 */
    @PostMapping("/api/v1/memories/global/{memory_id}/reject")
    public ApiResponse<GlobalMemoryItem> rejectGlobal(@PathVariable("memory_id") long memoryId) {
        return ApiResponse.ok(memoryService.rejectGlobal(memoryId));
    }

    /** POST /api/v1/memories/global —— 用户手动添加全局记忆。 */
    @PostMapping("/api/v1/memories/global")
    public ApiResponse<GlobalMemoryItem> createGlobal(@Valid @RequestBody GlobalMemoryCreateRequest request) {
        return ApiResponse.ok(memoryService.createGlobal(request));
    }

    /** PUT /api/v1/memories/global/{memory_id} —— 修改全局记忆。 */
    @PutMapping("/api/v1/memories/global/{memory_id}")
    public ApiResponse<GlobalMemoryItem> updateGlobal(@PathVariable("memory_id") long memoryId,
                                                      @Valid @RequestBody GlobalMemoryUpdateRequest request) {
        return ApiResponse.ok(memoryService.updateGlobal(memoryId, request));
    }

    /** DELETE /api/v1/memories/global/{memory_id} —— 软删除全局记忆。 */
    @DeleteMapping("/api/v1/memories/global/{memory_id}")
    public ApiResponse<MemoryDeleteData> deleteGlobal(@PathVariable("memory_id") long memoryId) {
        return ApiResponse.ok(memoryService.deleteGlobal(memoryId));
    }

    /**
     * GET /api/v1/memories/semantic-search —— 语义检索（P3 / T38）。
     *
     * <p>Java 转发 Python ChromaDB，再按 memory_id 回查本库；失败不降级为关键词匹配。</p>
     */
    @GetMapping("/api/v1/memories/semantic-search")
    public ApiResponse<MemorySemanticSearchData> semanticSearch(
            @RequestParam("query") String query,
            @RequestParam(value = "scope", defaultValue = "global") String scope,
            @RequestParam(value = "agent_id", required = false) Long agentId,
            @RequestParam(value = "top_k", defaultValue = "5") int topK) {
        return ApiResponse.ok(memoryService.semanticSearch(query, scope, agentId, topK));
    }

    /**
     * POST /api/v1/memories/reindex —— 重建当前用户的全局长期记忆向量索引（W3-A）。
     *
     * <p>幂等：只对缺失向量计费，重复调用 indexed 应逐次下降。</p>
     */
    @PostMapping("/api/v1/memories/reindex")
    public ApiResponse<MemoryReindexData> reindex() {
        return ApiResponse.ok(memoryService.reindexGlobal());
    }

    // ---------------------------------------------------------------------
    // Agent 私有记忆（只读 + 软删）
    // ---------------------------------------------------------------------

    /** GET /api/v1/agents/{agent_id}/memories —— 私有记忆列表（分页，只读）。 */
    @GetMapping("/api/v1/agents/{agent_id}/memories")
    public ApiResponse<PageResult<AgentPrivateMemoryItem>> listAgentPrivate(
            @PathVariable("agent_id") long agentId,
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "20") int size) {
        return ApiResponse.ok(memoryService.listAgentPrivate(agentId, page, size));
    }

    /** DELETE /api/v1/agents/{agent_id}/memories/{memory_id} —— 软删除私有记忆。 */
    @DeleteMapping("/api/v1/agents/{agent_id}/memories/{memory_id}")
    public ApiResponse<MemoryDeleteData> deleteAgentPrivate(
            @PathVariable("agent_id") long agentId,
            @PathVariable("memory_id") long memoryId) {
        return ApiResponse.ok(memoryService.deleteAgentPrivate(agentId, memoryId));
    }
}
