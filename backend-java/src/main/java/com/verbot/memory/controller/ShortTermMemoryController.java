package com.verbot.memory.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.memory.dto.request.GlobalShortTermCreateRequest;
import com.verbot.memory.dto.response.AgentShortTermClearData;
import com.verbot.memory.dto.response.AgentShortTermListData;
import com.verbot.memory.dto.response.GlobalShortTermClearData;
import com.verbot.memory.dto.response.GlobalShortTermCreateData;
import com.verbot.memory.dto.response.GlobalShortTermDeleteData;
import com.verbot.memory.dto.response.GlobalShortTermListData;
import com.verbot.memory.service.ShortTermMemoryService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 短期记忆接口，路径与 {@code contracts/openapi/java-api.yaml} 中 short-term 三条路径严格一致。
 *
 * <p>同时覆盖 {@code /api/v1/memories/**} 与 {@code /api/v1/agents/{agent_id}/memories/**}，
 * 故<b>不使用类级 {@code @RequestMapping}</b>，由各方法声明完整路径。</p>
 *
 * <p>数据源为 Redis（{@code session:global:*} / {@code session:agent:*:ws:*}），Java 直读直写，
 * 不经过 Python。用户身份只取登录态（{@code StpUtil}），不接受外部传入的 user_id。</p>
 *
 * <p>边界：私有短期只提供读取与整键清空（写入归 Python，不提供单条删除）。</p>
 */
@RestController
public class ShortTermMemoryController {

    private final ShortTermMemoryService shortTermMemoryService;

    public ShortTermMemoryController(ShortTermMemoryService shortTermMemoryService) {
        this.shortTermMemoryService = shortTermMemoryService;
    }

    // ---------------------------------------------------------------------
    // 共享短期
    // ---------------------------------------------------------------------

    /** GET /api/v1/memories/global/short-term —— 共享短期记忆列表（时间倒序）。 */
    @GetMapping("/api/v1/memories/global/short-term")
    public ApiResponse<GlobalShortTermListData> listGlobalShortTerm(
            @RequestParam(value = "limit", defaultValue = "20") int limit) {
        return ApiResponse.ok(shortTermMemoryService.listGlobalShortTerm(limit));
    }

    /** POST /api/v1/memories/global/short-term —— 用户手动追加一条共享短期记忆。 */
    @PostMapping("/api/v1/memories/global/short-term")
    public ApiResponse<GlobalShortTermCreateData> createGlobalShortTerm(
            @Valid @RequestBody GlobalShortTermCreateRequest request) {
        return ApiResponse.ok(shortTermMemoryService.createGlobalShortTerm(request));
    }

    /** DELETE /api/v1/memories/global/short-term/{entry_id} —— 删除单条共享短期记忆。 */
    @DeleteMapping("/api/v1/memories/global/short-term/{entry_id}")
    public ApiResponse<GlobalShortTermDeleteData> deleteGlobalShortTermEntry(
            @PathVariable("entry_id") String entryId) {
        return ApiResponse.ok(shortTermMemoryService.deleteGlobalShortTermEntry(entryId));
    }

    /** DELETE /api/v1/memories/global/short-term —— 清空共享短期记忆（整键）。 */
    @DeleteMapping("/api/v1/memories/global/short-term")
    public ApiResponse<GlobalShortTermClearData> clearGlobalShortTerm() {
        return ApiResponse.ok(shortTermMemoryService.clearGlobalShortTerm());
    }

    // ---------------------------------------------------------------------
    // 私有短期（只读 + 整键清空）
    // ---------------------------------------------------------------------

    /**
     * GET /api/v1/agents/{agent_id}/memories/short-term —— 私有短期记忆列表。
     *
     * <p>传 {@code session_id} 时按 {@code session:agent:{user}:{agent}:s:{session_id}}
     * 精确读取（P4.5 §7.3）；不传保持旧行为，跨 Session 合并该 Agent 的全部私有短期。</p>
     */
    @GetMapping("/api/v1/agents/{agent_id}/memories/short-term")
    public ApiResponse<AgentShortTermListData> listAgentShortTerm(
            @PathVariable("agent_id") long agentId,
            @RequestParam(value = "limit", defaultValue = "20") int limit,
            @RequestParam(value = "session_id", required = false) String sessionId) {
        return ApiResponse.ok(shortTermMemoryService.listAgentShortTerm(agentId, limit, sessionId));
    }

    /** DELETE /api/v1/agents/{agent_id}/memories/short-term —— 清空该 Agent 全部工作区的私有短期记忆。 */
    @DeleteMapping("/api/v1/agents/{agent_id}/memories/short-term")
    public ApiResponse<AgentShortTermClearData> clearAgentShortTerm(
            @PathVariable("agent_id") long agentId) {
        return ApiResponse.ok(shortTermMemoryService.clearAgentShortTerm(agentId));
    }
}