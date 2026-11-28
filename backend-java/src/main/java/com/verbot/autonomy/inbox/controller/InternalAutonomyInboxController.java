package com.verbot.autonomy.inbox.controller;

import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxAckRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxClaimRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventData;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxItem;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxListData;
import com.verbot.autonomy.inbox.service.AutonomyInboxService;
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
 * 内部 inbox 控制通道（Python → Java，K-J2 · K-C 契约）。
 *
 * <p>挂载于 {@code /api/v1/internal/**}：由既有 {@code InternalKeyInterceptor} 校验
 * {@code X-Internal-Key}（SaTokenConfig 已放行该前缀），<b>不修改任何安全配置</b>。</p>
 *
 * <p>端点与契约 {@code internalInbox*} 逐项对齐：写入（dedupe 幂等）/到期查询/
 * claim（单赢家 + 60s 租约）/ack（终态幂等）。开关关闭时统一 503
 * {@code AUTONOMY_DISABLED}（服务层 fail-closed）。</p>
 */
@RestController
@RequestMapping("/api/v1/internal/inbox")
public class InternalAutonomyInboxController {

    private final AutonomyInboxService inboxService;

    public InternalAutonomyInboxController(AutonomyInboxService inboxService) {
        this.inboxService = inboxService;
    }

    /** 写入事件（dedupe_key 重复返回已有行，deduplicated=true）。 */
    @PostMapping("/events")
    public ApiResponse<InternalAutonomyInboxEventData> createEvent(
            @Valid @RequestBody InternalAutonomyInboxEventRequest request) {
        return ApiResponse.ok(inboxService.createEvent(request));
    }

    /** 内部到期查询（status 缺省 pending；稳定排序 available_at ASC, id ASC）。 */
    @GetMapping
    public ApiResponse<InternalAutonomyInboxListData> list(
            @RequestParam(value = "status", required = false) String status,
            @RequestParam(value = "available_before", required = false) String availableBefore,
            @RequestParam(value = "limit", required = false) String limit) {
        return ApiResponse.ok(inboxService.listInternal(status, availableBefore, limit));
    }

    /** 领取（单赢家；租约默认 60s；过期可被重新领取）。 */
    @PostMapping("/{id}/claim")
    public ApiResponse<InternalAutonomyInboxItem> claim(
            @PathVariable("id") String id,
            @Valid @RequestBody InternalAutonomyInboxClaimRequest request) {
        return ApiResponse.ok(inboxService.claim(id, request));
    }

    /** 回写终态（done/dropped/failed；重复相同 outcome 幂等）。 */
    @PostMapping("/{id}/ack")
    public ApiResponse<InternalAutonomyInboxItem> ack(
            @PathVariable("id") String id,
            @Valid @RequestBody InternalAutonomyInboxAckRequest request) {
        return ApiResponse.ok(inboxService.ack(id, request));
    }
}