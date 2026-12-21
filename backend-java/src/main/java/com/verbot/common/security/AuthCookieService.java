package com.verbot.common.security;

import jakarta.servlet.http.Cookie;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpHeaders;
import org.springframework.http.ResponseCookie;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

import java.time.Duration;

/**
 * 用户侧 access token 的 HttpOnly Cookie 读写（2026-12-21 安全加固）。
 *
 * <p>浏览器/桌面壳不再把 JWT 放在 localStorage，而是由 Java 在登录、注册、刷新、设备授权
 * 领取 Token 时下发 {@code HttpOnly + SameSite=Strict} 的 {@value #ACCESS_COOKIE} Cookie；
 * 请求由 {@link AuthCookieFilter} 把 Cookie 值提升为内部 {@code Authorization: Bearer} 头，
 * Sa-Token 与既有 Bearer 校验链路保持不变。</p>
 *
 * <p>安全属性：</p>
 * <ul>
 *   <li>{@code HttpOnly}：脚本不可读取；</li>
 *   <li>{@code SameSite=Strict}：跨站请求不携带，降低 CSRF 面；</li>
 *   <li>Cookie 认证的非安全方法还要求自定义头 {@value #CSRF_HEADER}: {@value #CSRF_HEADER_VALUE}
 *       （跨站页面无法在无预检放行的情况下附带该头）；</li>
 *   <li>{@code Secure} 由 {@code verbot.auth.cookie-secure} 控制（本地 http://localhost 默认 false，
 *       HTTPS 部署应显式开启）；</li>
 *   <li>Max-Age 默认 24 小时（与刷新宽限期一致），登出/改密/重置/注销时立即清除。</li>
 * </ul>
 */
@Component
public class AuthCookieService {

    /** 访问 token Cookie 名。 */
    public static final String ACCESS_COOKIE = "verbot_access";

    /** Cookie 认证写操作需携带的 CSRF 头名与固定值（自定义头触发 CORS 预检）。 */
    public static final String CSRF_HEADER = "X-Verbot-CSRF";

    /** CSRF 头固定值。 */
    public static final String CSRF_HEADER_VALUE = "1";

    private final boolean secure;

    private final long maxAgeSeconds;

    public AuthCookieService(
            @Value("${verbot.auth.cookie-secure:false}") boolean secure,
            @Value("${verbot.auth.cookie-max-age-seconds:86400}") long maxAgeSeconds) {
        this.secure = secure;
        this.maxAgeSeconds = Math.max(60L, maxAgeSeconds);
    }

    /** 写入/轮换 access token Cookie（HttpOnly + SameSite=Strict + Path=/）。 */
    public void writeAccessCookie(HttpServletResponse response, String token) {
        if (response == null || !StringUtils.hasText(token)) {
            return;
        }
        ResponseCookie cookie = ResponseCookie.from(ACCESS_COOKIE, token)
                .httpOnly(true)
                .secure(secure)
                .sameSite("Strict")
                .path("/")
                .maxAge(Duration.ofSeconds(maxAgeSeconds))
                .build();
        response.addHeader(HttpHeaders.SET_COOKIE, cookie.toString());
    }

    /** 清除 access token Cookie（Max-Age=0）。 */
    public void clearAccessCookie(HttpServletResponse response) {
        if (response == null) {
            return;
        }
        ResponseCookie cookie = ResponseCookie.from(ACCESS_COOKIE, "")
                .httpOnly(true)
                .secure(secure)
                .sameSite("Strict")
                .path("/")
                .maxAge(Duration.ZERO)
                .build();
        response.addHeader(HttpHeaders.SET_COOKIE, cookie.toString());
    }

    /** 从请求 Cookie 中读取 access token；缺失返回 null。 */
    public String readAccessToken(HttpServletRequest request) {
        if (request == null) {
            return null;
        }
        Cookie[] cookies = request.getCookies();
        if (cookies == null) {
            return null;
        }
        for (Cookie cookie : cookies) {
            if (ACCESS_COOKIE.equals(cookie.getName())) {
                String value = cookie.getValue();
                return StringUtils.hasText(value) ? value.trim() : null;
            }
        }
        return null;
    }

    public boolean isSecure() {
        return secure;
    }

    public long getMaxAgeSeconds() {
        return maxAgeSeconds;
    }
}
