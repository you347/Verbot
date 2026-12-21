package com.verbot.common.security;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;

import static org.junit.jupiter.api.Assertions.assertEquals;

class ClientIpResolverTest {

    private final ClientIpResolver resolver = new ClientIpResolver(
            "127.0.0.1/32,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16");

    @Test
    @DisplayName("直连非受信任来源：忽略伪造的 X-Forwarded-For，返回直连地址")
    void untrusted_remote_ignores_forwarded_header() {
        MockHttpServletRequest request = new MockHttpServletRequest();
        request.setRemoteAddr("203.0.113.9");
        request.addHeader("X-Forwarded-For", "1.2.3.4");
        assertEquals("203.0.113.9", resolver.resolve(request));
    }

    @Test
    @DisplayName("受信任代理：从右往左跳过代理，取第一个非受信任地址")
    void trusted_proxy_parses_chain_from_right() {
        MockHttpServletRequest request = new MockHttpServletRequest();
        request.setRemoteAddr("127.0.0.1");
        request.addHeader("X-Forwarded-For", "1.2.3.4, 198.51.100.7, 10.0.0.5");
        assertEquals("198.51.100.7", resolver.resolve(request));
    }

    @Test
    @DisplayName("受信任代理但无 XFF：返回直连地址")
    void trusted_proxy_without_header() {
        MockHttpServletRequest request = new MockHttpServletRequest();
        request.setRemoteAddr("172.18.0.1");
        assertEquals("172.18.0.1", resolver.resolve(request));
    }

    @Test
    @DisplayName("安全加固 12.3：默认配置只信任回环，私网来源伪造 XFF 不生效")
    void default_loopback_only_trust_ignores_private_remote_forwarded_header() {
        ClientIpResolver loopbackOnly = new ClientIpResolver("127.0.0.1/32,::1/128");
        MockHttpServletRequest request = new MockHttpServletRequest();
        request.setRemoteAddr("172.18.0.5");
        request.addHeader("X-Forwarded-For", "1.2.3.4");
        assertEquals("172.18.0.5", loopbackOnly.resolve(request));
    }

    @Test
    @DisplayName("整条链均受信任：回落取最左侧地址")
    void all_trusted_chain_falls_back_to_leftmost() {
        MockHttpServletRequest request = new MockHttpServletRequest();
        request.setRemoteAddr("127.0.0.1");
        request.addHeader("X-Forwarded-For", "192.168.1.20, 10.0.0.5");
        assertEquals("192.168.1.20", resolver.resolve(request));
    }
}
