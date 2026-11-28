package com.verbot.autonomy.inbox.controller;

import com.verbot.autonomy.inbox.dto.AutonomyInboxDecisionRequest;
import com.verbot.autonomy.inbox.dto.AutonomyInboxItem;
import com.verbot.autonomy.inbox.dto.AutonomyInboxListData;
import com.verbot.autonomy.inbox.service.AutonomyInboxService;
import com.verbot.common.api.ApiResponse;

import cn.dev33.satoken.stp.StpUtil;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * Autonomy 收件箱用户接口（K-J2；{@code contracts/openapi/java-api.yaml} autonomy inbox 路径）。
 *
 * <ul>
 *   <li>GET  /api/v1/autonomy/inbox                 待审核提案/等待输入列表</li>
 *   <li>POST /api/v1/autonomy/inbox/{id}/decision   approve/reject/defer（幂等）</li>
 * </ul>
 *
 * <p>归属只取 JWT {@code user_id}；不存在/越权统一 404。路径 id/limit/cursor 以字符串
 * 接收并在服务层校验，保证非法值返回 400（而非框架类型转换 500）。</p>
 */
@RestController
@RequestMapping("/api/v1/autonomy/inbox")
public class AutonomyInboxController {

    private final AutonomyInboxService inboxService;

    public AutonomyInboxController(AutonomyInboxService inboxService) {
        this.inboxService = inboxService;
    }

    @GetMapping
    public ApiResponse<AutonomyInboxListData> list(
            @RequestParam(value = "status", required = false) String status,
            @RequestParam(value = "event_type", required = false) String eventType,
            @RequestParam(value = "limit", required = false) String limit,
            @RequestParam(value = "cursor", required = false) String cursor) {
        return ApiResponse.ok(inboxService.list(currentUserId(), status, eventType, limit, cursor));
    }

    @PostMapping("/{id}/decision")
    public ApiResponse<AutonomyInboxItem> decide(
            @PathVariable("id") String id,
            @Valid @RequestBody AutonomyInboxDecisionRequest request) {
        return ApiResponse.ok(inboxService.decide(currentUserId(), id, request));
    }

    /** 当前登录用户（SaTokenConfig 已对 /api/v1/** 做登录校验）。 */
    private static long currentUserId() {
        return StpUtil.getLoginIdAsLong();
    }
}