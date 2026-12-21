package com.verbot.auth.service;

import com.verbot.auth.dto.response.WsTicketData;
import com.verbot.auth.entity.User;
import com.verbot.auth.mapper.UserMapper;
import com.verbot.common.exception.BusinessException;

import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.slf4j.LoggerFactory;

import tools.jackson.databind.ObjectMapper;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

/**
 * {@link WsTicketService} 单测（V2-A6 · V-2）。
 *
 * <p>覆盖：HS256 签发与 claim 绑定（user_id/jti/scope/exp/origin）、TTL 硬钳制 ≤60s、
 * 未登录之外的禁用/注销/不存在用户拒绝、密钥缺失 fail-closed、进程内限流、
 * ticket 不进日志、与 Python 相同算法的固定向量验签。</p>
 *
 * <p>不启动 Spring、不连 Redis；UserMapper 用 Mockito 桩。</p>
 */
class WsTicketServiceTest {

    private static final String SECRET = "unit-secret";
    private static final long FIXED_NOW = 1_700_000_000L;
    private static final String ORIGIN = "http://localhost:5175";

    private final ObjectMapper objectMapper = new ObjectMapper();
    private UserMapper userMapper;
    private User activeUser;

    @BeforeEach
    void setUp() {
        userMapper = mock(UserMapper.class);
        activeUser = new User();
        activeUser.setStatus(1);
        activeUser.setIsDeleted(false);
        when(userMapper.selectById(7L)).thenReturn(activeUser);
    }

    private WsTicketService service(long ttl, int maxPerMinute, String secret) {
        return new WsTicketService(secret, ttl, maxPerMinute, userMapper, objectMapper);
    }

    private Map<?, ?> payloadOf(String ticket) {
        String[] parts = ticket.split("\\.");
        assertEquals(3, parts.length, "ticket 必须是三段式 JWT");
        byte[] json = Base64.getUrlDecoder().decode(parts[1]);
        return objectMapper.readValue(json, Map.class);
    }

    private void assertSignatureValid(String ticket) throws Exception {
        String[] parts = ticket.split("\\.");
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(SECRET.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        String expected = Base64.getUrlEncoder().withoutPadding().encodeToString(
                mac.doFinal((parts[0] + "." + parts[1]).getBytes(StandardCharsets.US_ASCII)));
        assertEquals(expected, parts[2], "签名必须可由共享 JWT_SECRET 的 HS256 复算");
    }

    @Test
    @DisplayName("签发：scope=ws + user_id/jti/iat/exp/origin，TTL=60，签名可复算")
    void issue_ticket_binds_user_scope_and_origin() throws Exception {
        WsTicketData data = service(60, 30, SECRET)
                .issueTicket(7L, ORIGIN + "/", FIXED_NOW);

        assertNotNull(data.getTicket());
        assertEquals(60, data.getExpiresIn());

        Map<?, ?> payload = payloadOf(data.getTicket());
        assertEquals("ws", payload.get("scope"));
        assertEquals(7, ((Number) payload.get("user_id")).intValue());
        assertEquals(FIXED_NOW, ((Number) payload.get("iat")).longValue());
        assertEquals(FIXED_NOW + 60, ((Number) payload.get("exp")).longValue());
        assertEquals(ORIGIN, payload.get("origin"), "Origin 去尾斜杠后绑定");
        String jti = String.valueOf(payload.get("jti"));
        assertEquals(32, jti.length(), "jti 使用 32 位 hex");
        assertFalse(jti.isBlank());
        assertSignatureValid(data.getTicket());
    }

    @Test
    @DisplayName("语音独立短票：scope=voice_stream（#2），与 ws scope 隔离")
    void issue_voice_ticket_uses_voice_scope() {
        WsTicketData data = service(60, 30, SECRET)
                .issueVoiceTicket(7L, ORIGIN, FIXED_NOW);

        assertEquals(60, data.getExpiresIn());
        Map<?, ?> payload = payloadOf(data.getTicket());
        assertEquals("voice_stream", payload.get("scope"));
        assertEquals(7, ((Number) payload.get("user_id")).intValue());
        assertEquals(FIXED_NOW + 60, ((Number) payload.get("exp")).longValue());
        assertEquals(ORIGIN, payload.get("origin"));
    }

    @Test
    @DisplayName("TTL 硬钳制：配置 300s -> 60s；配置 0s -> 1s")
    void ttl_is_clamped_to_at_most_60_seconds() {
        assertEquals(60, service(300, 30, SECRET).normalizedTtlSeconds());
        assertEquals(1, service(0, 30, SECRET).normalizedTtlSeconds());

        WsTicketData longTtl = service(300, 30, SECRET).issueTicket(7L, null, FIXED_NOW);
        Map<?, ?> payload = payloadOf(longTtl.getTicket());
        assertEquals(FIXED_NOW + 60, ((Number) payload.get("exp")).longValue());
    }

    @Test
    @DisplayName("空 Origin 不写入 origin claim（非浏览器客户端不伪造绑定）")
    void blank_origin_is_not_bound() {
        WsTicketData data = service(60, 30, SECRET).issueTicket(7L, "   ", FIXED_NOW);
        assertFalse(payloadOf(data.getTicket()).containsKey("origin"));
    }

    @Test
    @DisplayName("密钥缺失 fail-closed：50001，绝不签发无签名 ticket")
    void missing_secret_fails_closed() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service(60, 30, "").issueTicket(7L, null, FIXED_NOW));
        assertEquals(50001, ex.getCode());
    }

    @Test
    @DisplayName("禁用用户拒绝：40301；已注销/不存在用户拒绝：40101")
    void inactive_users_are_rejected() {
        activeUser.setStatus(0);
        assertEquals(40301, assertThrows(BusinessException.class,
                () -> service(60, 30, SECRET).issueTicket(7L, null, FIXED_NOW)).getCode());

        activeUser.setStatus(1);
        activeUser.setIsDeleted(true);
        assertEquals(40101, assertThrows(BusinessException.class,
                () -> service(60, 30, SECRET).issueTicket(7L, null, FIXED_NOW)).getCode());

        when(userMapper.selectById(99L)).thenReturn(null);
        assertEquals(40101, assertThrows(BusinessException.class,
                () -> service(60, 30, SECRET).issueTicket(99L, null, FIXED_NOW)).getCode());
    }

    @Test
    @DisplayName("限流：单用户每分钟 2 次，第 3 次 42901；窗口滑过后恢复")
    void rate_limit_per_user_window() {
        WsTicketService service = service(60, 2, SECRET);
        service.issueTicket(7L, null, FIXED_NOW);
        service.issueTicket(7L, null, FIXED_NOW);
        assertEquals(42901, assertThrows(BusinessException.class,
                () -> service.issueTicket(7L, null, FIXED_NOW)).getCode());

        // 其他用户不受影响
        User other = new User();
        other.setStatus(1);
        other.setIsDeleted(false);
        when(userMapper.selectById(8L)).thenReturn(other);
        service.issueTicket(8L, null, FIXED_NOW);

        // 窗口滑过 60s 后允许再次签发
        service.issueTicket(7L, null, FIXED_NOW + 61);
    }

    @Test
    @DisplayName("ticket/jti 不写日志（只记录 user_id 与 TTL）")
    void ticket_is_never_logged() {
        Logger logger = (Logger) LoggerFactory.getLogger(WsTicketService.class);
        ListAppender<ILoggingEvent> appender = new ListAppender<>();
        appender.start();
        logger.addAppender(appender);
        try {
            WsTicketData data = service(60, 30, SECRET).issueTicket(7L, ORIGIN, FIXED_NOW);
            String jti = String.valueOf(payloadOf(data.getTicket()).get("jti"));
            assertTrue(appender.list.stream()
                            .map(ILoggingEvent::getFormattedMessage)
                            .noneMatch(message -> message.contains(data.getTicket())
                                    || message.contains(jti)),
                    "日志不得包含 ticket 或 jti 明文");
        } finally {
            logger.detachAppender(appender);
        }
    }

    @Test
    @DisplayName("跨语言固定向量：Python 侧同算法票据可被 Java 独立复算")
    void python_style_fixed_vector_has_same_hmac() throws Exception {
        // 由 Python 测试 helper（同 header/payload/secret）生成，见 A6 报告「原始测试」。
        String fixed = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
                + ".eyJzY29wZSI6IndzIiwidXNlcl9pZCI6NywianRpIjoiZml4ZWRqdGkiLCJpYXQiOjE3MDAwMDAwMDAsImV4cCI6MTcwMDAwMDA2MH0"
                + ".tF3sloWCRCZZTzsT1b6dOzQ3a-QqmABqakGPxv97fSM";
        String[] parts = fixed.split("\\.");
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(SECRET.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        String expected = Base64.getUrlEncoder().withoutPadding().encodeToString(
                mac.doFinal((parts[0] + "." + parts[1]).getBytes(StandardCharsets.US_ASCII)));
        // 占位签名不匹配时本断言失败：仅当固定向量由同一算法生成才通过。
        assertEquals(expected, parts[2]);
    }
}