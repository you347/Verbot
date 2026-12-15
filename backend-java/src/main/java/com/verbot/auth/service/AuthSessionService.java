package com.verbot.auth.service;

import com.verbot.auth.dto.response.LoginSessionData;
import com.verbot.common.security.ClientIpResolver;
import com.verbot.common.util.HashUtils;

import jakarta.servlet.http.HttpServletRequest;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;

import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 登录会话与刷新凭证的 Redis 存储。
 *
 * <p>用途：Sa-Token 的服务端会话有效期为 2 小时，过期后 Token 无法再通过
 * {@code StpUtil.getLoginIdByToken} 校验。为支持「过期后在宽限期内刷新」，
 * 在签发 Token 时额外记录一条一次性刷新凭证（仅存 Token 的 SHA-256 摘要）；
 * 刷新时校验 JWT 签名并消费旧记录、签发新 Token（轮换），改密/重置/注销时按用户全部清除，
 * 确保已吊销会话无法借宽限期续命。</p>
 *
 * <p>会话管理：同一用户的每个 Token 摘要还会记录一条会话元数据（创建/最近活跃/过期时间、IP、UA），
 * 供会话列表展示与单会话踢出使用；会话 ID 即 Token 摘要，不额外持久化明文 Token。</p>
 */
@Service
public class AuthSessionService {

    /** 单个 Token 刷新记录的 Redis key 前缀（后接 Token 摘要）。 */
    private static final String REFRESH_TOKEN_KEY_PREFIX = "verbot:auth:refresh:token:";

    /** 同一 Token 并发刷新互斥锁前缀。 */
    private static final String REFRESH_LOCK_KEY_PREFIX = "verbot:auth:refresh:lock:";

    /** 并发刷新互斥锁时长（秒）。 */
    private static final Duration REFRESH_LOCK_TTL = Duration.ofSeconds(10);

    /** 用户维度刷新记录集合的 Redis key 前缀（后接 userId），用于批量吊销。 */
    private static final String USER_REFRESH_SET_KEY_PREFIX = "verbot:auth:refresh:user:";

    /** 用户维度会话元数据 Hash 前缀（后接 userId；field=会话ID，value=JSON 元数据）。 */
    private static final String USER_SESSIONS_KEY_PREFIX = "verbot:auth:sessions:";

    private static final TypeReference<Map<String, Object>> MAP_TYPE = new TypeReference<>() {};

    private final StringRedisTemplate redis;

    /** 刷新宽限期：Token 过期后仍可换取新 Token 的最长时间。 */
    private final Duration refreshGrace;

    private final ObjectMapper objectMapper;

    private final ClientIpResolver clientIpResolver;

    public AuthSessionService(StringRedisTemplate redis,
                              @Value("${verbot.auth.refresh-grace-hours:24}") long refreshGraceHours,
                              ObjectMapper objectMapper,
                              ClientIpResolver clientIpResolver) {
        this.redis = redis;
        this.refreshGrace = Duration.ofHours(Math.max(refreshGraceHours, 1));
        this.objectMapper = objectMapper;
        this.clientIpResolver = clientIpResolver;
    }

    /** 记录新签发 Token 的刷新凭证（一次性，宽限期内有效）与会话元数据。 */
    public void recordToken(String token, long userId) {
        String digest = digest(token);
        String tokenKey = REFRESH_TOKEN_KEY_PREFIX + digest;
        String userSetKey = USER_REFRESH_SET_KEY_PREFIX + userId;
        redis.opsForValue().set(tokenKey, String.valueOf(userId), refreshGrace);
        redis.opsForSet().add(userSetKey, digest);
        // 集合过期时间略长于单条记录，避免集合提前消失导致批量吊销遗漏
        redis.expire(userSetKey, refreshGrace.plusHours(1));

        String sessionsKey = USER_SESSIONS_KEY_PREFIX + userId;
        long now = System.currentTimeMillis();
        Map<String, Object> meta = new LinkedHashMap<>();
        meta.put("created_at", now);
        meta.put("last_active_at", now);
        meta.put("expires_at", now + refreshGrace.toMillis());
        meta.put("ip", resolveClientIp());
        meta.put("user_agent", resolveUserAgent());
        try {
            redis.opsForHash().put(sessionsKey, digest, objectMapper.writeValueAsString(meta));
            redis.expire(sessionsKey, refreshGrace.plusHours(1));
        } catch (Exception ignored) {
            // 会话元数据仅用于列表/管理展示，写入失败不影响登录态签发
        }
    }

    /** 尝试获取同一 Token 的刷新互斥锁（SETNX，保证并发刷新只有一个成功）。 */
    public boolean tryAcquireRefreshLock(String token) {
        Boolean acquired = redis.opsForValue().setIfAbsent(
                REFRESH_LOCK_KEY_PREFIX + digest(token), "1", REFRESH_LOCK_TTL);
        return Boolean.TRUE.equals(acquired);
    }

    /** 释放刷新互斥锁。 */
    public void releaseRefreshLock(String token) {
        redis.delete(REFRESH_LOCK_KEY_PREFIX + digest(token));
    }

    /** 判断 Token 是否存在且属于指定用户（仅用于过期宽限期刷新）。 */
    public boolean isRefreshable(String token, long userId) {
        String stored = redis.opsForValue().get(REFRESH_TOKEN_KEY_PREFIX + digest(token));
        return String.valueOf(userId).equals(stored);
    }

    /** 消费（作废）旧 Token 的刷新凭证与会话元数据，配合轮换防止重放。 */
    public void consumeToken(String token, long userId) {
        String digest = digest(token);
        redis.delete(REFRESH_TOKEN_KEY_PREFIX + digest);
        redis.opsForSet().remove(USER_REFRESH_SET_KEY_PREFIX + userId, digest);
        redis.opsForHash().delete(USER_SESSIONS_KEY_PREFIX + userId, digest);
    }

    /** 吊销指定用户的全部刷新凭证与会话元数据（改密/重置密码/注销/全部下线时调用）。 */
    public void revokeAllForUser(long userId) {
        String userSetKey = USER_REFRESH_SET_KEY_PREFIX + userId;
        Set<String> digests = redis.opsForSet().members(userSetKey);
        if (digests != null && !digests.isEmpty()) {
            List<String> keys = digests.stream()
                    .map(digest -> REFRESH_TOKEN_KEY_PREFIX + digest)
                    .toList();
            redis.delete(keys);
        }
        redis.delete(userSetKey);
        redis.delete(USER_SESSIONS_KEY_PREFIX + userId);
    }

    /** 计算 Token 对应的会话 ID（SHA-256 摘要）。 */
    public String sessionIdOf(String token) {
        return digest(token);
    }

    /**
     * 列出用户当前有效登录会话（最近活跃优先，当前 Token 标记 current）。
     *
     * <p>顺带清理已过期的会话元数据与对应刷新凭证；元数据损坏时跳过该条，不影响其它会话。</p>
     */
    public List<LoginSessionData> listSessions(long userId, String currentToken) {
        String currentDigest = currentToken == null ? null : digest(currentToken);
        String sessionsKey = USER_SESSIONS_KEY_PREFIX + userId;
        Map<Object, Object> entries = redis.opsForHash().entries(sessionsKey);
        long now = System.currentTimeMillis();
        List<LoginSessionData> result = new ArrayList<>();
        if (entries == null || entries.isEmpty()) {
            return result;
        }
        for (Map.Entry<Object, Object> entry : entries.entrySet()) {
            String sessionId = String.valueOf(entry.getKey());
            Map<String, Object> meta = parseMeta(entry.getValue());
            long expiresAt = asLong(meta.get("expires_at"));
            if (expiresAt > 0 && expiresAt < now) {
                redis.opsForHash().delete(sessionsKey, sessionId);
                redis.delete(REFRESH_TOKEN_KEY_PREFIX + sessionId);
                redis.opsForSet().remove(USER_REFRESH_SET_KEY_PREFIX + userId, sessionId);
                continue;
            }
            boolean current = currentDigest != null && currentDigest.equals(sessionId);
            long created = asLong(meta.get("created_at"));
            long lastActive = asLong(meta.get("last_active_at"));
            if (current) {
                lastActive = now;
                meta.put("last_active_at", now);
                try {
                    redis.opsForHash().put(sessionsKey, sessionId, objectMapper.writeValueAsString(meta));
                } catch (Exception ignored) {
                    // 活跃时间更新失败不影响列表返回
                }
            }
            LoginSessionData data = new LoginSessionData();
            data.setSessionId(sessionId);
            data.setCurrent(current);
            data.setCreatedAt(toIso(created));
            data.setLastActiveAt(toIso(lastActive));
            data.setExpiresAt(toIso(expiresAt));
            data.setIp(meta.get("ip") == null ? null : String.valueOf(meta.get("ip")));
            data.setUserAgent(meta.get("user_agent") == null ? null : String.valueOf(meta.get("user_agent")));
            result.add(data);
        }
        result.sort(Comparator.comparing(LoginSessionData::getLastActiveAt,
                Comparator.nullsLast(Comparator.reverseOrder())));
        return result;
    }

    /**
     * 吊销指定用户的单个会话（移除会话元数据与刷新凭证）。
     *
     * @return true=该会话存在并已移除；false=不存在
     */
    public boolean revokeSession(long userId, String sessionId) {
        String sessionsKey = USER_SESSIONS_KEY_PREFIX + userId;
        Boolean existed = redis.opsForHash().hasKey(sessionsKey, sessionId);
        redis.opsForHash().delete(sessionsKey, sessionId);
        redis.delete(REFRESH_TOKEN_KEY_PREFIX + sessionId);
        redis.opsForSet().remove(USER_REFRESH_SET_KEY_PREFIX + userId, sessionId);
        return Boolean.TRUE.equals(existed);
    }

    private Map<String, Object> parseMeta(Object raw) {
        if (raw == null) {
            return Map.of();
        }
        try {
            Map<String, Object> parsed = objectMapper.readValue(String.valueOf(raw), MAP_TYPE);
            return parsed == null ? Map.of() : parsed;
        } catch (Exception ignored) {
            return Map.of();
        }
    }

    private static long asLong(Object value) {
        if (value instanceof Number number) {
            return number.longValue();
        }
        if (value == null) {
            return 0L;
        }
        try {
            return Long.parseLong(String.valueOf(value));
        } catch (NumberFormatException ignored) {
            return 0L;
        }
    }

    private static String toIso(long epochMillis) {
        return epochMillis > 0 ? Instant.ofEpochMilli(epochMillis).toString() : null;
    }

    private String resolveClientIp() {
        try {
            HttpServletRequest request = currentRequest();
            return request == null ? null : clientIpResolver.resolve(request);
        } catch (RuntimeException ignored) {
            return null;
        }
    }

    private String resolveUserAgent() {
        try {
            HttpServletRequest request = currentRequest();
            if (request == null) {
                return null;
            }
            String ua = request.getHeader("User-Agent");
            if (ua != null && ua.length() > 255) {
                return ua.substring(0, 255);
            }
            return ua;
        } catch (RuntimeException ignored) {
            return null;
        }
    }

    private static HttpServletRequest currentRequest() {
        if (RequestContextHolder.getRequestAttributes() instanceof ServletRequestAttributes attrs) {
            return attrs.getRequest();
        }
        return null;
    }

    private static String digest(String token) {
        return HashUtils.sha256Hex(token);
    }
}
