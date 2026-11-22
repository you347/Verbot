package com.verbot.callback.controller;

import com.verbot.callback.dto.CallbackClarifyMessageRequest;
import com.verbot.callback.dto.CallbackClarifyMessageResponse;
import com.verbot.callback.service.ClarifyLogService;
import com.verbot.common.api.ApiResponse;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * clarify 卡/答案落库入口（WB-3b D7）。
 *
 * <p>{@code POST /api/v1/callback/clarify/messages}，挂载于 {@code /api/v1/callback/**}
 * （X-Internal-Key 鉴权，与用户侧 JWT 通道分离）。</p>
 *
 * <p>WB-3b 只交付 Java 持久化能力；Python 的 emit 点（{@code clarify.py:_emit} 与
 * resume 路径）由 WB-3d 接入，本卡不改 {@code ai-python/app/**}。</p>
 */
@RestController
@RequestMapping("/api/v1/callback")
public class ClarifyCallbackController {

    private final ClarifyLogService clarifyLogService;

    public ClarifyCallbackController(ClarifyLogService clarifyLogService) {
        this.clarifyLogService = clarifyLogService;
    }

    @PostMapping("/clarify/messages")
    public ApiResponse<CallbackClarifyMessageResponse> persist(
            @Valid @RequestBody CallbackClarifyMessageRequest request) {
        return ApiResponse.ok(clarifyLogService.persist(request));
    }
}