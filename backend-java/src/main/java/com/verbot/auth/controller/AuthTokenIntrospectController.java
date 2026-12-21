package com.verbot.auth.controller;

import com.verbot.auth.service.AuthTokenIntrospectionService;
import com.verbot.common.api.ApiResponse;
import com.verbot.learning.dto.InternalTokenIntrospectData;
import com.verbot.learning.dto.InternalTokenIntrospectRequest;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 用户 JWT 登录态回查（#1；仅内部 X-Internal-Key 通道，不对外暴露）。
 *
 * <p>{@code POST /api/v1/internal/auth/introspect}：接收 {@code {user_id, token}}，
 * 返回 {@code {active}}。用于 Python 语音侧在本地验签/exp 之后回查登出、改密、禁用等即时吊销状态。</p>
 */
@RestController
@RequestMapping("/api/v1/internal/auth")
public class AuthTokenIntrospectController {

    private final AuthTokenIntrospectionService introspectionService;

    public AuthTokenIntrospectController(AuthTokenIntrospectionService introspectionService) {
        this.introspectionService = introspectionService;
    }

    @PostMapping("/introspect")
    public ApiResponse<InternalTokenIntrospectData> introspect(
            @RequestBody(required = false) InternalTokenIntrospectRequest request) {
        long userId = request == null || request.getUserId() == null ? 0L : request.getUserId();
        String token = request == null ? null : request.getToken();
        return ApiResponse.ok(new InternalTokenIntrospectData(
                introspectionService.isActive(userId, token)));
    }
}
