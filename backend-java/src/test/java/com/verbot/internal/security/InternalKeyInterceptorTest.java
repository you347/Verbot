package com.verbot.internal.security;

import com.verbot.common.security.InternalKeyInterceptor;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * {@link InternalKeyInterceptor} 对内部命令通道的鉴权行为测试。
 */
class InternalKeyInterceptorTest {

    private static final String INTERNAL_PATH = "/api/v1/internal/wake/execute";

    private MockHttpServletRequest request(String providedKey) {
        MockHttpServletRequest request = new MockHttpServletRequest("POST", INTERNAL_PATH);
        if (providedKey != null) {
            request.addHeader(InternalKeyInterceptor.INTERNAL_KEY_HEADER, providedKey);
        }
        return request;
    }

    @Test
    @DisplayName("不带 X-Internal-Key → 401")
    void missingKey_returns401() throws Exception {
        InternalKeyInterceptor interceptor = new InternalKeyInterceptor("secret-key");
        MockHttpServletResponse response = new MockHttpServletResponse();

        boolean allowed = interceptor.preHandle(request(null), response, new Object());

        assertFalse(allowed);
        assertEquals(401, response.getStatus());
        assertTrue(response.getContentAsString().contains("40101"));
    }

    @Test
    @DisplayName("X-Internal-Key 不匹配 → 401")
    void wrongKey_returns401() throws Exception {
        InternalKeyInterceptor interceptor = new InternalKeyInterceptor("secret-key");
        MockHttpServletResponse response = new MockHttpServletResponse();

        boolean allowed = interceptor.preHandle(request("other-key"), response, new Object());

        assertFalse(allowed);
        assertEquals(401, response.getStatus());
    }

    @Test
    @DisplayName("X-Internal-Key 匹配 → 放行")
    void matchedKey_allowsRequest() throws Exception {
        InternalKeyInterceptor interceptor = new InternalKeyInterceptor("secret-key");
        MockHttpServletResponse response = new MockHttpServletResponse();

        boolean allowed = interceptor.preHandle(request("secret-key"), response, new Object());

        assertTrue(allowed);
    }

    @Test
    @DisplayName("服务端密钥为空 → 拒绝所有内部请求（安全优先）")
    void blankConfiguredKey_rejectsAll() throws Exception {
        InternalKeyInterceptor interceptor = new InternalKeyInterceptor("");
        MockHttpServletResponse response = new MockHttpServletResponse();

        boolean allowed = interceptor.preHandle(request(""), response, new Object());

        assertFalse(allowed);
        assertEquals(401, response.getStatus());
    }
}