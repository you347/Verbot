package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.PageResult;
import com.verbot.agent.client.dto.SessionCompactData;
import com.verbot.session.dto.request.SessionPatchRequest;
import com.verbot.session.dto.response.SessionDeleteData;
import com.verbot.session.dto.response.SessionListItem;
import com.verbot.session.dto.response.SessionMessagesData;
import com.verbot.session.service.SessionCompactService;
import com.verbot.session.service.SessionMessageService;
import com.verbot.session.service.SessionService;
import com.verbot.task.dto.request.SessionMessageRequest;
import com.verbot.task.dto.response.SessionMessageData;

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

/**
 * 会话接口（P4.5 S2）。
 *
 * <p>一个 session = 前端侧栏里的一行 = 同一个聊天区的多轮任务。路径与
 * {@code contracts/openapi/java-api.yaml} 的 session 段严格一致：</p>
 *
 * <ul>
 *   <li>GET    /api/v1/sessions                      会话列表</li>
 *   <li>PATCH  /api/v1/sessions/{session_id}         改名 / 置顶 / 归档</li>
 *   <li>DELETE /api/v1/sessions/{session_id}         软删会话与顶层任务</li>
 *   <li>GET    /api/v1/sessions/{session_id}/messages 历史消息（before_id 游标）</li>
 *   <li>POST   /api/v1/sessions/{session_id}/messages 发消息（续写或新开任务）</li>
 * </ul>
 *
 * <p>鉴权：由 {@code SaTokenConfig} 的 {@code /api/v1/**} 统一拦截；
 * 未登录 40101，会话不属于当前用户或已删除统一 40401（不区分以避免枚举）。</p>
 */
@RestController
@RequestMapping("/api/v1/sessions")
public class SessionController {

    private final SessionService sessionService;

    private final SessionMessageService sessionMessageService;

    private final SessionCompactService sessionCompactService;

    public SessionController(SessionService sessionService,
                             SessionMessageService sessionMessageService,
                             SessionCompactService sessionCompactService) {
        this.sessionService = sessionService;
        this.sessionMessageService = sessionMessageService;
        this.sessionCompactService = sessionCompactService;
    }

    /**
     * 会话列表。
     *
     * @param page    页码，从 1 起
     * @param size    每页条数，1~100
     * @param agentId 可选：只看某个 Agent 的会话
     * @param status  active（默认）/ archived / all
     * @param keyword 可选：标题包含
     */
    @GetMapping
    public ApiResponse<PageResult<SessionListItem>> list(
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "20") int size,
            @RequestParam(value = "agent_id", required = false) Long agentId,
            @RequestParam(value = "status", required = false) String status,
            @RequestParam(value = "keyword", required = false) String keyword,
            @RequestParam(value = "project_id", required = false) Long projectId) {
        return ApiResponse.ok(sessionService.list(page, size, agentId, status, keyword, projectId));
    }

    /**
     * 修改会话：title / pinned / status，至少一个。
     *
     * <p>{@code agent_id / workspace_path} 创建后不可改，因此不在请求体里。</p>
     */
    @PatchMapping("/{session_id}")
    public ApiResponse<SessionListItem> patch(
            @PathVariable("session_id") String sessionId,
            @Valid @RequestBody SessionPatchRequest request) {
        return ApiResponse.ok(sessionService.update(sessionId, request));
    }

    /**
     * 删除会话：软删 Session 与该会话的顶层任务，幂等。
     *
     * <p>会话内仍有非终态任务时拒绝（40001「请先停止进行中的任务」）。</p>
     */
    @DeleteMapping("/{session_id}")
    public ApiResponse<SessionDeleteData> delete(
            @PathVariable("session_id") String sessionId) {
        return ApiResponse.ok(sessionService.delete(sessionId));
    }

    /**
     * 会话历史消息。
     *
     * @param sessionId 会话标识
     * @param beforeId  可选：只取 id 小于它的消息（向更早翻页）
     * @param limit     条数，默认 50，1~200
     */
    @GetMapping("/{session_id}/messages")
    public ApiResponse<SessionMessagesData> listMessages(
            @PathVariable("session_id") String sessionId,
            @RequestParam(value = "before_id", required = false) Long beforeId,
            @RequestParam(value = "limit", defaultValue = "50") int limit) {
        return ApiResponse.ok(sessionService.listMessages(sessionId, beforeId, limit));
    }

    /**
     * 在会话里发一条消息。
     *
     * @param sessionId 会话标识（与 {@code tasks.session_id} 同值）
     * @param request   消息内容；首次创建会话时还要带 agent_id / workspace_path / command_mode
     * @return 走了哪条路（input=续写 / created=新开）以及对应任务
     */
    @PostMapping("/{session_id}/messages")
    public ApiResponse<SessionMessageData> sendMessage(
            @PathVariable("session_id") String sessionId,
            @Valid @RequestBody SessionMessageRequest request) {
        return ApiResponse.ok(sessionMessageService.send(sessionId, request));
    }

    /**
     * 压缩当前会话的上下文（用户手动触发）。
     *
     * <p>把 Redis 里更早的短期记忆压成结构化摘要并重写为「摘要 + 最近 N 条」，
     * 后续轮次模型看到的上下文会真的变小；MySQL 历史消息不受影响。</p>
     *
     * @param sessionId  会话标识
     * @param keepRecent 压缩后保留的最近原文条数（0~50，缺省 8）
     */
    @PostMapping("/{session_id}/compact")
    public ApiResponse<SessionCompactData> compact(
            @PathVariable("session_id") String sessionId,
            @RequestParam(value = "keep_recent", required = false) Integer keepRecent) {
        return ApiResponse.ok(sessionCompactService.compact(sessionId, keepRecent));
    }
}