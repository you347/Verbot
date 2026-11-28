package com.verbot.autonomy.outbox.controller;

import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxItem;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxListData;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMarkFailedRequest;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMarkSentRequest;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMessageData;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMessageRequest;
import com.verbot.autonomy.outbox.service.AutonomyOutboxService;
import com.verbot.common.api.ApiResponse;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 内部 outbox 控制通道（Python → Java，K-J2 · K-C 契约）。
 *
 * <p>挂载于 {@code /api/v1/internal/**}：由既有 {@code InternalKeyInterceptor} 校验
 * {@code X-Internal-Key}（SaTokenConfig 已放行该前缀），<b>不修改任何安全配置</b>。</p>
 *
 * <p>端点与契约 {@code internalOutbox*} 逐项对齐：入队（dedupe 幂等）/到期查询/
 * mark-sent（幂等）/mark-failed（attempts/退避/死信）。开关关闭时统一 503
 * {@code AUTONOMY_DISABLED}（服务层 fail-closed）。</p>
 */
@RestController
@RequestMapping("/api/v1/internal/outbox")
public class InternalAutonomyOutboxController {

    private final AutonomyOutboxService outboxService;

    public InternalAutonomyOutboxController(AutonomyOutboxService outboxService) {
        this.outboxService = outboxService;
    }

    /** 入队（dedupe_key 重复返回已有行，deduplicated=true）。 */
    @PostMapping("/messages")
    public ApiResponse<InternalAutonomyOutboxMessageData> createMessage(
            @Valid @RequestBody InternalAutonomyOutboxMessageRequest request) {
        return ApiResponse.ok(outboxService.createMessage(request));
    }

    /** 内部到期查询（status 缺省 pending；稳定排序 next_attempt_at ASC, id ASC）。 */
    @GetMapping
    public ApiResponse<InternalAutonomyOutboxListData> list(
            @RequestParam(value = "status", required = false) String status,
            @RequestParam(value = "limit", required = false) String limit) {
        return ApiResponse.ok(outboxService.listInternal(status, limit));
    }

    /** 回写投递成功（重复回写幂等；已 dead 409）。 */
    @PostMapping("/{id}/mark-sent")
    public ApiResponse<InternalAutonomyOutboxItem> markSent(
            @PathVariable("id") String id,
            @RequestBody(required = false) InternalAutonomyOutboxMarkSentRequest request) {
        return ApiResponse.ok(outboxService.markSent(id, request));
    }

    /** 回写投递失败（attempts/退避；超过上限或不可重试 → dead）。 */
    @PostMapping("/{id}/mark-failed")
    public ApiResponse<InternalAutonomyOutboxItem> markFailed(
            @PathVariable("id") String id,
            @Valid @RequestBody InternalAutonomyOutboxMarkFailedRequest request) {
        return ApiResponse.ok(outboxService.markFailed(id, request));
    }
}