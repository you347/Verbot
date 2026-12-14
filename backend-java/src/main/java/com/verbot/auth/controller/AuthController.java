package com.verbot.auth.controller;

import com.verbot.auth.dto.request.BindEmailRequest;
import com.verbot.auth.dto.request.ChangePasswordRequest;
import com.verbot.auth.dto.request.LoginRequest;
import com.verbot.auth.dto.request.RegisterRequest;
import com.verbot.auth.dto.request.ResetPasswordRequest;
import com.verbot.auth.dto.request.SendCodeRequest;
import com.verbot.auth.dto.response.CheckPhoneData;
import com.verbot.auth.dto.response.LoginData;
import com.verbot.auth.dto.response.RegisterData;
import com.verbot.auth.dto.response.SendCodeData;
import com.verbot.auth.dto.response.TokenData;
import com.verbot.auth.service.AuthService;
import com.verbot.common.api.ApiResponse;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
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

    public AuthController(AuthService authService) {
        this.authService = authService;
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
     * 用户注册（手机号必填，邮箱推荐可选）。
     *
     * <p>{@code POST /api/v1/auth/register}</p>
     */
    @PostMapping("/register")
    public ApiResponse<RegisterData> register(@Valid @RequestBody RegisterRequest request) {
        return ApiResponse.ok(authService.register(request));
    }

    /**
     * 用户登录（密码 / 手机验证码 / 邮箱验证码 三选一）。
     *
     * <p>{@code POST /api/v1/auth/login}；请求体对应契约 {@code oneOf} 三种 schema。</p>
     */
    @PostMapping("/login")
    public ApiResponse<LoginData> login(@Valid @RequestBody LoginRequest request,
                                        HttpServletRequest httpRequest) {
        return ApiResponse.ok(authService.login(request, resolveClientIp(httpRequest)));
    }

    /**
     * 刷新 JWT Token。
     *
     * <p>{@code POST /api/v1/auth/refresh}</p>
     */
    @PostMapping("/refresh")
    public ApiResponse<TokenData> refresh() {
        return ApiResponse.ok(authService.refreshToken());
    }

    /**
     * 修改密码（需旧密码验证）。
     *
     * <p>{@code PUT /api/v1/auth/password}</p>
     */
    @PutMapping("/password")
    public ApiResponse<Void> changePassword(@Valid @RequestBody ChangePasswordRequest request) {
        authService.changePassword(request);
        return ApiResponse.ok();
    }

    /**
     * 通过手机验证码重置密码。
     *
     * <p>{@code POST /api/v1/auth/reset-password}</p>
     */
    @PostMapping("/reset-password")
    public ApiResponse<Void> resetPassword(@Valid @RequestBody ResetPasswordRequest request) {
        authService.resetPassword(request);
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
    public ApiResponse<Void> deleteAccount() {
        authService.deleteAccount();
        return ApiResponse.ok();
    }

    /**
     * 解析客户端 IP，写入 verification_codes.send_ip 用于风控。
     *
     * <p>TODO(P1)：若部署在反向代理之后，需按受信任代理层数解析 X-Forwarded-For，
     * 直接采信该头存在伪造风险。</p>
     */
    private String resolveClientIp(HttpServletRequest request) {
        return request.getRemoteAddr();
    }
}