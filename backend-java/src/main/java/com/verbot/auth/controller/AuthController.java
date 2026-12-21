package com.verbot.auth.controller;

import com.verbot.auth.dto.request.BindEmailRequest;
import com.verbot.auth.dto.request.BindPhoneRequest;
import com.verbot.auth.dto.request.ChangePasswordRequest;
import com.verbot.auth.dto.request.LoginRequest;
import com.verbot.auth.dto.request.RegisterRequest;
import com.verbot.auth.dto.request.ResetPasswordRequest;
import com.verbot.auth.dto.request.SendCodeRequest;
import com.verbot.auth.dto.request.UnbindEmailRequest;
import com.verbot.auth.dto.request.UnbindPhoneRequest;
import com.verbot.auth.dto.response.CheckPhoneData;
import com.verbot.auth.dto.response.LoginData;
import com.verbot.auth.dto.response.RegisterData;
import com.verbot.auth.dto.response.SendCodeData;
import com.verbot.auth.dto.response.SessionListData;
import com.verbot.auth.dto.response.TokenData;
import com.verbot.auth.service.AuthService;
import com.verbot.common.api.ApiResponse;
import com.verbot.common.security.AuthCookieService;
import com.verbot.common.security.ClientIpResolver;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 认证接口（tag: auth，共 9 个）。
 *
 * <p>用途：注册、三种登录、刷新 Token、改密、重置密码、绑定邮箱、手机号检查、注销。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第二节（tag: auth）；
 * {@code doc/架构决策记录.md §十五 第 8 条（注册/登录方式升级 + verification_codes 规则）}。</p>
 *
 * <p>鉴权说明：本模块全部接口免登录（已在 {@code SaTokenConfig} 放行 {@code /api/v1/auth/**}）；
 * 其中 refresh / password / bind-email / account 仍依赖请求头中的有效 Token 完成用户识别，
 * 具体校验在 Service 内实现（TODO(P1)）。</p>
 */
@RestController
@RequestMapping("/api/v1/auth")
public class AuthController {

    private final AuthService authService;

    private final ClientIpResolver clientIpResolver;

    private final AuthCookieService authCookieService;

    public AuthController(AuthService authService,
                          ClientIpResolver clientIpResolver,
                          AuthCookieService authCookieService) {
        this.authService = authService;
        this.clientIpResolver = clientIpResolver;
        this.authCookieService = authCookieService;
    }

    /**
     * 发送手机或邮箱验证码。
     *
     * <p>{@code POST /api/v1/auth/send-code}；同一 target 每分钟最多 1 次，超出返回 42901。</p>
     *
     * <p>注：契约未定义该接口成功时的 data 结构（java-api.yaml 已标 TODO），故返回无 data。</p>
     */
    @PostMapping("/send-code")
    public ApiResponse<SendCodeData> sendCode(@Valid @RequestBody SendCodeRequest request,
                                              HttpServletRequest httpRequest) {
        String localCode = authService.sendCode(request, resolveClientIp(httpRequest));
        return localCode == null ? ApiResponse.ok() : ApiResponse.ok(new SendCodeData(localCode));
    }

    /**
     * 用户注册（手机号或邮箱二选一验证，均不强制绑定）。
     *
     * <p>{@code POST /api/v1/auth/register}</p>
     */
    @PostMapping("/register")
    public ApiResponse<RegisterData> register(@Valid @RequestBody RegisterRequest request,
                                              HttpServletResponse response) {
        RegisterData data = authService.register(request);
        authCookieService.writeAccessCookie(response, data.getToken());
        return ApiResponse.ok(data);
    }

    /**
     * 用户登录（密码 / 手机验证码 / 邮箱验证码 三选一）。
     *
     * <p>{@code POST /api/v1/auth/login}；请求体对应契约 {@code oneOf} 三种 schema。</p>
     */
    @PostMapping("/login")
    public ApiResponse<LoginData> login(@Valid @RequestBody LoginRequest request,
                                        HttpServletRequest httpRequest,
                                        HttpServletResponse response) {
        LoginData data = authService.login(request, resolveClientIp(httpRequest));
        authCookieService.writeAccessCookie(response, data.getToken());
        return ApiResponse.ok(data);
    }

    /**
     * 刷新 JWT Token。
     *
     * <p>{@code POST /api/v1/auth/refresh}</p>
     */
    @PostMapping("/refresh")
    public ApiResponse<TokenData> refresh(HttpServletResponse response) {
        TokenData data = authService.refreshToken();
        authCookieService.writeAccessCookie(response, data.getToken());
        return ApiResponse.ok(data);
    }

    /**
     * 退出登录：吊销当前 Token、刷新凭证与设备会话。
     *
     * <p>{@code POST /api/v1/auth/logout}</p>
     */
    @PostMapping("/logout")
    public ApiResponse<Void> logout(HttpServletResponse response) {
        try {
            authService.logout();
        } finally {
            authCookieService.clearAccessCookie(response);
        }
        return ApiResponse.ok();
    }

    /**
     * 修改密码（需旧密码验证）。
     *
     * <p>{@code PUT /api/v1/auth/password}</p>
     */
    @PutMapping("/password")
    public ApiResponse<Void> changePassword(@Valid @RequestBody ChangePasswordRequest request,
                                            HttpServletResponse response) {
        try {
            authService.changePassword(request);
        } finally {
            // 改密后服务端吊销全部 Token；同时清除浏览器 Cookie，要求重新登录
            authCookieService.clearAccessCookie(response);
        }
        return ApiResponse.ok();
    }

    /**
     * 通过手机号或邮箱验证码重置密码。
     *
     * <p>{@code POST /api/v1/auth/reset-password}</p>
     */
    @PostMapping("/reset-password")
    public ApiResponse<Void> resetPassword(@Valid @RequestBody ResetPasswordRequest request,
                                           HttpServletResponse response) {
        authService.resetPassword(request);
        authCookieService.clearAccessCookie(response);
        return ApiResponse.ok();
    }

    /**
     * 为已注册用户绑定邮箱。
     *
     * <p>{@code POST /api/v1/auth/bind-email}；邮箱已被绑定时返回 40903。</p>
     */
    @PostMapping("/bind-email")
    public ApiResponse<Void> bindEmail(@Valid @RequestBody BindEmailRequest request) {
        authService.bindEmail(request);
        return ApiResponse.ok();
    }

    /**
     * 绑定手机号（需新手机验证码，type=bind_phone）。
     *
     * <p>{@code POST /api/v1/auth/bind-phone}；手机号已被占用返回 40902。</p>
     */
    @PostMapping("/bind-phone")
    public ApiResponse<Void> bindPhone(@Valid @RequestBody BindPhoneRequest request) {
        authService.bindPhone(request);
        return ApiResponse.ok();
    }

    /**
     * 解绑手机号（需当前绑定手机验证码，type=unbind_phone；账号需已绑定邮箱）。
     *
     * <p>{@code POST /api/v1/auth/unbind-phone}</p>
     */
    @PostMapping("/unbind-phone")
    public ApiResponse<Void> unbindPhone(@Valid @RequestBody UnbindPhoneRequest request) {
        authService.unbindPhone(request);
        return ApiResponse.ok();
    }

    /**
     * 解绑邮箱（需当前绑定邮箱验证码，type=unbind_email；账号需已绑定手机号）。
     *
     * <p>{@code POST /api/v1/auth/unbind-email}</p>
     */
    @PostMapping("/unbind-email")
    public ApiResponse<Void> unbindEmail(@Valid @RequestBody UnbindEmailRequest request) {
        authService.unbindEmail(request);
        return ApiResponse.ok();
    }

    /**
     * 列出当前用户有效登录会话。
     *
     * <p>{@code GET /api/v1/auth/sessions}</p>
     */
    @GetMapping("/sessions")
    public ApiResponse<SessionListData> listSessions() {
        return ApiResponse.ok(authService.listSessions());
    }

    /**
     * 踢出指定会话。
     *
     * <p>{@code DELETE /api/v1/auth/sessions/{sessionId}}</p>
     */
    @DeleteMapping("/sessions/{sessionId}")
    public ApiResponse<Void> revokeSession(@PathVariable("sessionId") String sessionId) {
        authService.revokeSession(sessionId);
        return ApiResponse.ok();
    }

    /**
     * 下线当前用户全部会话。
     *
     * <p>{@code DELETE /api/v1/auth/sessions}</p>
     */
    @DeleteMapping("/sessions")
    public ApiResponse<Void> revokeAllSessions(HttpServletResponse response) {
        try {
            authService.revokeAllSessions();
        } finally {
            authCookieService.clearAccessCookie(response);
        }
        return ApiResponse.ok();
    }

    /**
     * 检查手机号是否已注册。
     *
     * <p>{@code GET /api/v1/auth/check-phone?phone=}</p>
     */
    @GetMapping("/check-phone")
    public ApiResponse<CheckPhoneData> checkPhone(@RequestParam("phone") String phone,
                                                  HttpServletRequest httpRequest) {
        return ApiResponse.ok(authService.checkPhone(phone, resolveClientIp(httpRequest)));
    }

    /**
     * 注销当前用户账号（软注销，保留 30 天）。
     *
     * <p>{@code DELETE /api/v1/auth/account}</p>
     */
    @DeleteMapping("/account")
    public ApiResponse<Void> deleteAccount(HttpServletResponse response) {
        try {
            authService.deleteAccount();
        } finally {
            authCookieService.clearAccessCookie(response);
        }
        return ApiResponse.ok();
    }

    /**
     * 解析客户端 IP，写入 verification_codes.send_ip 用于风控。
     *
     * <p>仅当直连来源是受信任代理（默认仅回环/私有网段）时才采信 X-Forwarded-For，
     * 并从右往左跳过受信任代理，避免客户端伪造该头绕过限流。</p>
     */
    private String resolveClientIp(HttpServletRequest request) {
        return clientIpResolver.resolve(request);
    }
}