package com.verbot.event.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.event.dto.CallbackEventBatchRequest;
import com.verbot.event.dto.CallbackEventBatchResponse;
import com.verbot.event.service.EventIngestService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * canonical 事件上报入口（WB-3b · AG-6）。
 *
 * <p>{@code POST /api/v1/callback/events}，挂载于 {@code /api/v1/callback/**}，
 * 由 X-Internal-Key 拦截器鉴权（与用户侧 JWT 通道分离；无需改 SaTokenConfig）。</p>
 *
 * <p>方向：{@code Python(:8000) --X-Internal-Key--> Java(:8080)}；Python 侧 emit 点由
 * WB-3d 接入（本卡只交付 Java 侧端点与契约）。批次语义见 {@link EventIngestService}。</p>
 */
@RestController
@RequestMapping("/api/v1/callback")
public class EventCallbackController {

    private final EventIngestService eventIngestService;

    public EventCallbackController(EventIngestService eventIngestService) {
        this.eventIngestService = eventIngestService;
    }

    @PostMapping("/events")
    public ApiResponse<CallbackEventBatchResponse> ingest(
            @Valid @RequestBody CallbackEventBatchRequest request) {
        return ApiResponse.ok(eventIngestService.ingest(request));
    }
}