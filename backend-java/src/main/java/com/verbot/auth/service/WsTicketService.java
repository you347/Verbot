package com.verbot.auth.service;

import com.verbot.auth.dto.response.WsTicketData;
import com.verbot.auth.entity.User;
import com.verbot.auth.mapper.UserMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import tools.jackson.databind.ObjectMapper;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.Base64;
import java.util.Deque;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

/**
 * WebSocket 短期一次性 ticket 签发（V2-A6）。
 *
 * <p>背景：此前前端把用户 JWT 直接放在 WS URL 的 {@code ?token=} 上，容易被代理/网关/
 * 浏览器历史记录留存。本服务签发一个绑定当前用户、短 TTL（≤60s）、带 {@code jti}
 * 的 ticket；Python WS 端验签后用 Redis {@code SET NX EX} 原子消费 jti，做到一次性。</p>
 *
 * <p>方案选择：<b>复用 {@code JWT_SECRET} 的 HS256 签名 ticket</b>（而不是 Java 写 Redis
 * 的不透明随机值）。理由：</p>
 * <ul>
 *   <li>Python 已有 fail-closed 的 HS256 验签路径可复用（{@code app/routers/ws.py}），
 *       无需第二套 JWT 解析，也不需要 Java 与 Python 共享 Redis 值格式；</li>
 *   <li>本机 Redis 5.0 不支持 {@code GETDEL}（6.2+），而 {@code SET NX EX} 在 5.0 可用；</li>
 *   <li>不新增依赖/共享密钥：与用户 JWT 使用同一 {@code JWT_SECRET}。</li>
 * </ul>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code POST /api/v1/ws-ticket}；
 * {@code contracts/ws/events.md} §2；{@code doc/电子规划/ag/cards/V2-A6-WS-TICKET-PRIVACY.md} §4.1。</p>
 *
 * <p>安全约束：</p>
 * <ul>
 *   <li>owner-only：调用方已由 Sa-Token 拦截器校验登录；本服务再复核用户存在/未注销/未禁用；</li>
 *   <li>ticket 明文只出现在 HTTP 响应与内存局部变量中，<b>不写日志</b>；</li>
 *   <li>密钥缺失时 fail-closed（50001），绝不签发无签名 ticket；</li>
 *   <li>轻量进程内限流（单用户每分钟签发次数），多实例不共享——见 A6 报告「未实测/边界」。</li>
 * </ul>
 */
@Service
public class WsTicketService {

    private static final Logger log = LoggerFactory.getLogger(WsTicketService.class);

    /** ticket 硬上限（秒）：即使配置更大也按 60 秒签发（卡 §1.2 / §4.1）。 */
    public static final int MAX_TTL_SECONDS = 60;

    /** ticket 作用域：Python 只接受 scope=ws 的 ticket，防止把用户 JWT 当 ticket 用。 */
    public static final String SCOPE_WS = "ws";

    /** 语音流独立短票作用域（#2：与 agent_status 的 ws scope 分离，不可互换）。 */
    public static final String SCOPE_VOICE = "voice_stream";

    /** 限流窗口（秒）。 */
    private static final long RATE_WINDOW_SECONDS = 60L;

    /** 限流表超过该规模时清理过期用户，避免长时间运行后无界增长。 */
    private static final int RATE_MAP_PRUNE_THRESHOLD = 1024;

    private final String jwtSecret;
    private final long ttlSeconds;
    private final int maxPerMinute;
    private final UserMapper userMapper;
    private final ObjectMapper objectMapper;

    /** 单用户签发时间窗口（进程内；只用于轻量防滥用，不是安全边界）。 */
    private final ConcurrentHashMap<Long, Deque<Long>> issueWindows = new ConcurrentHashMap<>();

    public WsTicketService(@Value("${sa-token.jwt-secret-key:}") String jwtSecret,
                           @Value("${verbot.ws-ticket.ttl-seconds:60}") long ttlSeconds,
                           @Value("${verbot.ws-ticket.max-per-minute:30}") int maxPerMinute,
                           UserMapper userMapper,
                           ObjectMapper objectMapper) {
        this.jwtSecret = jwtSecret;
        this.ttlSeconds = ttlSeconds;
        this.maxPerMinute = maxPerMinute;
        this.userMapper = userMapper;
        this.objectMapper = objectMapper;
    }

    /**
     * 为当前登录用户签发一个短期一次性 WS ticket。
     *
     * @param userId 已登录用户 ID（来自 Sa-Token，不接受请求体传入）
     * @param origin 申请时的 Origin 头（可空；非空时写入 ticket，Python 连接时校验一致）
     * @return ticket + 有效期（秒）
     * @throws BusinessException 用户不存在/已注销（40101）、被禁用（40301）、
     *                           申请过频（42901）、签名密钥缺失或签名失败（50001）
     */
    public WsTicketData issueTicket(long userId, String origin) {
        return issueTicket(userId, origin, Instant.now().getEpochSecond());
    }

    /** 供单测注入固定时间；生产只走 {@link #issueTicket(long, String)}。 */
    WsTicketData issueTicket(long userId, String origin, long nowEpochSeconds) {
        return issueTicket(userId, origin, SCOPE_WS, nowEpochSeconds);
    }

    /** 签发语音流独立短票（#2）：scope=voice_stream，与 ws ticket 不可互换。 */
    public WsTicketData issueVoiceTicket(long userId, String origin) {
        return issueVoiceTicket(userId, origin, Instant.now().getEpochSecond());
    }

    /** 供单测注入固定时间；生产只走 {@link #issueVoiceTicket(long, String)}。 */
    WsTicketData issueVoiceTicket(long userId, String origin, long nowEpochSeconds) {
        return issueTicket(userId, origin, SCOPE_VOICE, nowEpochSeconds);
    }

    private WsTicketData issueTicket(long userId, String origin, String scope, long nowEpochSeconds) {
        long ttl = normalizedTtlSeconds();
        enforceRateLimit(userId, nowEpochSeconds);
        requireActiveUser(userId);

        String jti = UUID.randomUUID().toString().replace("-", "");
        long expiresAt = nowEpochSeconds + ttl;
        String ticket = signTicket(userId, jti, nowEpochSeconds, expiresAt, normalizeOrigin(origin), scope);

        // 只记录用户、作用域与 TTL；ticket/jti 均不进日志。
        log.info("签发短期连接 ticket：user_id={}，scope={}，ttl={}s", userId, scope, ttl);
        return new WsTicketData(ticket, (int) ttl);
    }

    /** 配置的 TTL 钳制到 [1, 60]，保证「≤60 秒」不依赖部署配置正确。 */
    long normalizedTtlSeconds() {
        return Math.max(1L, Math.min(MAX_TTL_SECONDS, ttlSeconds));
    }

    private void requireActiveUser(long userId) {
        User user = userMapper.selectById(userId);
        if (user == null || Boolean.TRUE.equals(user.getIsDeleted())) {
            throw new BusinessException(ResultCode.UNAUTHORIZED, "用户不存在或已注销");
        }
        if (user.getStatus() == null || user.getStatus() != 1) {
            throw new BusinessException(ResultCode.FORBIDDEN, "账号已被禁用");
        }
    }

    private void enforceRateLimit(long userId, long nowEpochSeconds) {
        int limit = Math.max(1, maxPerMinute);
        Deque<Long> window = issueWindows.computeIfAbsent(userId, key -> new ArrayDeque<>());
        synchronized (window) {
            while (!window.isEmpty() && window.peekFirst() <= nowEpochSeconds - RATE_WINDOW_SECONDS) {
                window.pollFirst();
            }
            if (window.size() >= limit) {
                log.warn("WebSocket ticket 申请过频：user_id={}，窗口内={}，上限={}", userId, window.size(), limit);
                throw new BusinessException(ResultCode.TOO_MANY_REQUESTS, "WS ticket 申请过于频繁，请稍后重试");
            }
            window.addLast(nowEpochSeconds);
        }
        pruneRateWindows(nowEpochSeconds);
    }

    private void pruneRateWindows(long nowEpochSeconds) {
        if (issueWindows.size() <= RATE_MAP_PRUNE_THRESHOLD) {
            return;
        }
        issueWindows.entrySet().removeIf(entry -> {
            Deque<Long> window = entry.getValue();
            synchronized (window) {
                return window.isEmpty()
                        || window.peekLast() <= nowEpochSeconds - RATE_WINDOW_SECONDS;
            }
        });
    }

    /** Origin 只做去空白/去尾斜杠；空值表示不绑定 Origin（非浏览器客户端）。 */
    private static String normalizeOrigin(String origin) {
        if (!StringUtils.hasText(origin)) {
            return null;
        }
        return origin.trim().replaceAll("/+$", "");
    }

    /**
     * 生成 HS256 JWT：header 固定 {@code {"alg":"HS256","typ":"JWT"}}，
     * payload 含 {@code scope/user_id/jti/iat/exp}（有 Origin 时加 {@code origin}）。
     *
     * <p>与 Python {@code app/routers/ws.py} 的 HMAC 校验逐字节兼容：
     * base64url 无 padding，签名输入为 {@code header.payload} 的 ASCII 字节，
     * 密钥为 {@code JWT_SECRET} 的 UTF-8 字节。</p>
     */
    private String signTicket(long userId, String jti, long issuedAt, long expiresAt, String origin,
                              String scope) {
        if (!StringUtils.hasText(jwtSecret)) {
            // fail-closed：没有密钥绝不签发无签名/弱签名 ticket
            log.error("WebSocket ticket 签发失败：JWT_SECRET 未配置（user_id={}）", userId);
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "服务端未配置 JWT 签名密钥");
        }

        Map<String, Object> header = new LinkedHashMap<>();
        header.put("alg", "HS256");
        header.put("typ", "JWT");

        Map<String, Object> claims = new LinkedHashMap<>();
        claims.put("scope", scope);
        claims.put("user_id", userId);
        claims.put("jti", jti);
        claims.put("iat", issuedAt);
        claims.put("exp", expiresAt);
        if (origin != null) {
            claims.put("origin", origin);
        }

        try {
            String headerSegment = base64Url(objectMapper.writeValueAsBytes(header));
            String payloadSegment = base64Url(objectMapper.writeValueAsBytes(claims));
            String signingInput = headerSegment + "." + payloadSegment;

            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(jwtSecret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            String signature = base64Url(mac.doFinal(signingInput.getBytes(StandardCharsets.US_ASCII)));
            return signingInput + "." + signature;
        } catch (GeneralSecurityException | RuntimeException ex) {
            // 只记录异常类型，避免异常文本意外带出密钥/载荷
            log.error("WebSocket ticket 签名失败：user_id={}，异常={}", userId, ex.getClass().getSimpleName());
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "WS ticket 签发失败");
        }
    }

    private static String base64Url(byte[] data) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(data);
    }
}