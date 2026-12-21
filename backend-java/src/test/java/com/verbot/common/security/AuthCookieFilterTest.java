package com.verbot.common.security;

import jakarta.servlet.FilterChain;
import jakarta.servlet.http.Cookie;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * HttpOnly Access Cookie 过滤器与 Cookie 属性测试。
 */
class AuthCookieFilterTest {

    private static AuthCookieService service(boolean secure) {
        return new AuthCookieService(secure, 86400L);
    }

    @Test
    @DisplayName("写 Cookie：HttpOnly + SameSite=Strict + Path=/ + Max-Age；secure 可配置")
    void writesHttpOnlyCookie() {
        MockHttpServletResponse response = new MockHttpServletResponse();
        service(false).writeAccessCookie(response, "jwt-token");
        String header = response.getHeader("Set-Cookie");
        assertTrue(header.contains("verbot_access=jwt-token"));
        assertTrue(header.contains("HttpOnly"));
        assertTrue(header.contains("SameSite=Strict"));
        assertTrue(header.contains("Path=/"));
        assertTrue(header.contains("Max-Age=86400"));
        assertFalse(header.contains("Secure"));

        MockHttpServletResponse secureResponse = new MockHttpServletResponse();
        service(true).writeAccessCookie(secureResponse, "jwt-token");
        assertTrue(secureResponse.getHeader("Set-Cookie").contains("Secure"));
    }

    @Test
    @DisplayName("清 Cookie：Max-Age=0")
    void clearsCookie() {
        MockHttpServletResponse response = new MockHttpServletResponse();
        service(false).clearAccessCookie(response);
        String header = response.getHeader("Set-Cookie");
        assertTrue(header.contains("verbot_access="));
        assertTrue(header.contains("Max-Age=0"));
    }

    @Test
    @DisplayName("读 Cookie：缺失返回 null，存在返回 token")
    void readsCookie() {
        MockHttpServletRequest request = new MockHttpServletRequest();
        assertNull(service(false).readAccessToken(request));
        request.setCookies(new Cookie("other", "x"), new Cookie("verbot_access", "abc"));
        assertEquals("abc", service(false).readAccessToken(request));
    }

    @Test
    @DisplayName("Cookie 提升为 Bearer 头：GET 无需 CSRF 头")
    void elevatesCookieToBearer() throws Exception {
        MockHttpServletRequest request = new MockHttpServletRequest("GET", "/api/v1/users/profile");
        request.setCookies(new Cookie("verbot_access", "jwt-1"));
        MockHttpServletResponse response = new MockHttpServletResponse();
        AtomicReference<String> seen = new AtomicReference<>();
        FilterChain chain = (req, res) -> seen.set(((jakarta.servlet.http.HttpServletRequest) req).getHeader("Authorization"));

        new AuthCookieFilter(service(false)).doFilter(request, response, chain);

        assertEquals("Bearer jwt-1", seen.get());
    }

    @Test
    @DisplayName("Cookie 认证写操作缺少 CSRF 头 → 403 + 40301 统一响应体")
    void rejectsCookieWriteWithoutCsrf() throws Exception {
        MockHttpServletRequest request = new MockHttpServletRequest("POST", "/api/v1/tasks");
        request.setCookies(new Cookie("verbot_access", "jwt-1"));
        MockHttpServletResponse response = new MockHttpServletResponse();
        AtomicReference<Boolean> called = new AtomicReference<>(false);
        FilterChain chain = (req, res) -> called.set(true);

        new AuthCookieFilter(service(false)).doFilter(request, response, chain);

        assertFalse(called.get());
        assertEquals(403, response.getStatus());
        String body = new String(response.getContentAsByteArray(), StandardCharsets.UTF_8);
        assertTrue(body.contains("\"code\":40301"));
    }

    @Test
    @DisplayName("Cookie 认证写操作携带 CSRF 头 → 放行并提升 Bearer")
    void allowsCookieWriteWithCsrf() throws Exception {
        MockHttpServletRequest request = new MockHttpServletRequest("POST", "/api/v1/tasks");
        request.setCookies(new Cookie("verbot_access", "jwt-1"));
        request.addHeader("X-Verbot-CSRF", "1");
        MockHttpServletResponse response = new MockHttpServletResponse();
        AtomicReference<String> seen = new AtomicReference<>();
        FilterChain chain = (req, res) -> seen.set(((jakarta.servlet.http.HttpServletRequest) req).getHeader("Authorization"));

        new AuthCookieFilter(service(false)).doFilter(request, response, chain);

        assertEquals("Bearer jwt-1", seen.get());
    }

    @Test
    @DisplayName("Authorization 头路径不做 CSRF 校验；内部回调路径不参与 Cookie 认证")
    void headerAndInternalPathsSkipCsrf() throws Exception {
        MockHttpServletRequest headerRequest = new MockHttpServletRequest("POST", "/api/v1/tasks");
        headerRequest.addHeader("Authorization", "Bearer script-token");
        headerRequest.setCookies(new Cookie("verbot_access", "jwt-1"));
        MockHttpServletResponse headerResponse = new MockHttpServletResponse();
        AtomicReference<String> seen = new AtomicReference<>();
        new AuthCookieFilter(service(false)).doFilter(headerRequest, headerResponse,
                (req, res) -> seen.set(((jakarta.servlet.http.HttpServletRequest) req).getHeader("Authorization")));
        assertEquals("Bearer script-token", seen.get());

        MockHttpServletRequest callback = new MockHttpServletRequest("POST", "/api/v1/callback/learning/memory-relations");
        callback.setCookies(new Cookie("verbot_access", "jwt-1"));
        MockHttpServletResponse callbackResponse = new MockHttpServletResponse();
        AtomicReference<String> callbackHeader = new AtomicReference<>("unset");
        new AuthCookieFilter(service(false)).doFilter(callback, callbackResponse,
                (req, res) -> callbackHeader.set(
                        ((jakarta.servlet.http.HttpServletRequest) req).getHeader("Authorization")));
        assertNull(callbackHeader.get());
    }
}
