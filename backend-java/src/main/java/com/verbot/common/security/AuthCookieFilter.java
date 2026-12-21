package com.verbot.common.security;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletRequestWrapper;
import jakarta.servlet.http.HttpServletResponse;

import org.springframework.http.HttpHeaders;
import org.springframework.util.StringUtils;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.Enumeration;
import java.util.List;
import java.util.Set;

/**
 * HttpOnly Cookie → Authorization Bearer 提升与 CSRF 校验过滤器。
 *
 * <p>处理顺序（CORS Filter 之后、Sa-Token 拦截器之前）：</p>
 * <ol>
 *   <li>请求已带 {@code Authorization} 头（脚本/CLI/旧客户端）→ 原样放行，不做 CSRF 校验；</li>
 *   <li>否则读取 {@link AuthCookieService#ACCESS_COOKIE}：</li>
 *   <li>Cookie 认证的 {@code POST/PUT/PATCH/DELETE} 请求到 {@code /api/v1/**}
 *       （内部密钥通道、公开渲染通道除外）必须携带 {@code X-Verbot-CSRF: 1}，
 *       否则返回 403 + 统一响应体；</li>
 *   <li>校验通过后包装请求，把 Cookie 值转成 {@code Authorization: Bearer <token>}，
 *       后续 Sa-Token / {@code StpUtil.getTokenValue()} 与既有逻辑完全一致。</li>
 * </ol>
 *
 * <p>注意：若浏览器残留无效 Cookie 而访问的是匿名接口，不会在这里拒绝，仍由目标接口决定
 * 是否需要登录；CSRF 头只对写方法强制要求。</p>
 */
public class AuthCookieFilter extends OncePerRequestFilter {

    private static final Set<String> SAFE_METHODS = Set.of("GET", "HEAD", "OPTIONS", "TRACE");

    /** 内部密钥与公开渲染通道不参与用户 Cookie/CSRF 判定。 */
    private static final String[] AUTH_COOKIE_EXEMPT_PREFIXES = {
            "/api/v1/callback/",
            "/api/v1/internal/",
            "/api/v1/public-workspace/",
            "/api/v1/public-sites/"
    };

    private final AuthCookieService cookieService;

    public AuthCookieFilter(AuthCookieService cookieService) {
        this.cookieService = cookieService;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request,
                                    HttpServletResponse response,
                                    FilterChain filterChain) throws ServletException, IOException {
        if ("OPTIONS".equalsIgnoreCase(request.getMethod())) {
            filterChain.doFilter(request, response);
            return;
        }

        String header = request.getHeader(HttpHeaders.AUTHORIZATION);
        if (StringUtils.hasText(header)) {
            filterChain.doFilter(request, response);
            return;
        }

        String token = cookieService.readAccessToken(request);
        if (!StringUtils.hasText(token)) {
            filterChain.doFilter(request, response);
            return;
        }

        String path = requestPath(request);
        if (isExempt(path)) {
            // 内部密钥 / 公开渲染通道不接受用户 Cookie 凭据，原样放行
            filterChain.doFilter(request, response);
            return;
        }
        if (!SAFE_METHODS.contains(request.getMethod().toUpperCase())
                && path.startsWith("/api/v1/")) {
            String csrf = request.getHeader(AuthCookieService.CSRF_HEADER);
            if (!AuthCookieService.CSRF_HEADER_VALUE.equals(csrf)) {
                writeCsrfFailure(response);
                return;
            }
        }

        filterChain.doFilter(new BearerFromCookieRequest(request, token), response);
    }

    private static String requestPath(HttpServletRequest request) {
        String uri = request.getRequestURI();
        if (!StringUtils.hasText(uri)) {
            return "";
        }
        String context = request.getContextPath();
        if (StringUtils.hasText(context) && uri.startsWith(context)) {
            return uri.substring(context.length());
        }
        return uri;
    }

    private static boolean isExempt(String path) {
        for (String prefix : AUTH_COOKIE_EXEMPT_PREFIXES) {
            if (path.startsWith(prefix)) {
                return true;
            }
        }
        return false;
    }

    private static void writeCsrfFailure(HttpServletResponse response) throws IOException {
        response.setStatus(HttpServletResponse.SC_FORBIDDEN);
        response.setCharacterEncoding(StandardCharsets.UTF_8.name());
        response.setContentType("application/json;charset=UTF-8");
        response.getWriter().write(
                "{\"code\":40301,\"message\":\"CSRF 校验失败\",\"data\":null}");
    }

    /** 把 Cookie 中的 token 提升为请求头 Authorization: Bearer &lt;token&gt;。 */
    static final class BearerFromCookieRequest extends HttpServletRequestWrapper {

        private final String authorization;

        BearerFromCookieRequest(HttpServletRequest request, String token) {
            super(request);
            this.authorization = "Bearer " + token;
        }

        @Override
        public String getHeader(String name) {
            if (HttpHeaders.AUTHORIZATION.equalsIgnoreCase(name)) {
                return authorization;
            }
            return super.getHeader(name);
        }

        @Override
        public Enumeration<String> getHeaders(String name) {
            if (HttpHeaders.AUTHORIZATION.equalsIgnoreCase(name)) {
                return Collections.enumeration(List.of(authorization));
            }
            return super.getHeaders(name);
        }
    }
}
