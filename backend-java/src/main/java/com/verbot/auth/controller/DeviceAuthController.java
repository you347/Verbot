package com.verbot.auth.controller;

import com.verbot.auth.dto.request.DeviceApproveRequest;
import com.verbot.auth.dto.request.DeviceCodeRequest;
import com.verbot.auth.dto.request.DeviceTokenRequest;
import com.verbot.auth.dto.response.DeviceCodeData;
import com.verbot.auth.dto.response.DeviceInfoData;
import com.verbot.auth.dto.response.DeviceTokenData;
import com.verbot.auth.service.DeviceAuthorizationService;
import com.verbot.common.api.ApiResponse;
import com.verbot.common.security.AuthCookieService;

import jakarta.servlet.http.HttpServletResponse;
import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 设备授权接口（tag: auth，共 4 个）。
 *
 * <p>用途：实现「网页端登录 → 授权同步到本地」的设备码流程（RFC 8628 精简版）：
 * 申请设备码、网页端确认授权、查询状态、客户端轮询领取 Token。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第二节 auth 的
 * {@code /api/v1/auth/device/**}。</p>
 *
 * <p>鉴权说明：四个接口均在 {@code /api/v1/auth/**} 放行范围内（{@code SaTokenConfig}）；
 * 其中 {@code /approve} 依赖请求头有效 Token 识别用户（Service 内校验），其余免登录。</p>
 */
@RestController
@RequestMapping("/api/v1/auth/device")
public class DeviceAuthController {

    private final DeviceAuthorizationService deviceAuthorizationService;

    private final AuthCookieService authCookieService;

    public DeviceAuthController(DeviceAuthorizationService deviceAuthorizationService,
                                AuthCookieService authCookieService) {
        this.deviceAuthorizationService = deviceAuthorizationService;
        this.authCookieService = authCookieService;
    }

    /**
     * 申请设备授权码。
     *
     * <p>{@code POST /api/v1/auth/device/code}（免登录）。</p>
     */
    @PostMapping("/code")
    public ApiResponse<DeviceCodeData> code(@RequestBody(required = false) DeviceCodeRequest request) {
        return ApiResponse.ok(deviceAuthorizationService.createDeviceCode(request));
    }

    /**
     * 网页端确认设备授权。
     *
     * <p>{@code POST /api/v1/auth/device/approve}（需携带有效 Token）。</p>
     */
    @PostMapping("/approve")
    public ApiResponse<Void> approve(@Valid @RequestBody DeviceApproveRequest request) {
        deviceAuthorizationService.approve(request);
        return ApiResponse.ok();
    }

    /**
     * 查询设备授权码状态（网页端展示用）。
     *
     * <p>{@code GET /api/v1/auth/device/info?user_code=}（免登录）。</p>
     */
    @GetMapping("/info")
    public ApiResponse<DeviceInfoData> info(@RequestParam("user_code") String userCode) {
        return ApiResponse.ok(deviceAuthorizationService.info(userCode));
    }

    /**
     * 本地客户端轮询领取 Token。
     *
     * <p>{@code POST /api/v1/auth/device/token}（免登录）。</p>
     */
    @PostMapping("/token")
    public ApiResponse<DeviceTokenData> token(@Valid @RequestBody DeviceTokenRequest request,
                                              HttpServletResponse response) {
        DeviceTokenData data = deviceAuthorizationService.poll(request);
        if ("approved".equals(data.getStatus()) && data.getToken() != null) {
            authCookieService.writeAccessCookie(response, data.getToken());
        }
        return ApiResponse.ok(data);
    }
}