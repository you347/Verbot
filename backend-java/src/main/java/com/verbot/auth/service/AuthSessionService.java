package com.verbot.auth.service;

import com.verbot.common.util.HashUtils;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;

import java.time.Duration;
import java.util.List;
import java.util.Set;

/**
 * 登录会话刷新记录的 Redis 存储。
 *
 * <p>用途：Sa-Token 的服务端会话有效期为 2 小时，过期后 Token 无法再通过
 * {@code StpUtil.getLoginIdByToken} 校验。为支持「过期后在宽限期内刷新」，
 * 在签发 Token 时额外记录一条一次性刷新凭证（仅存 Token 的 SHA-256 摘要）；
 * 刷新时校验 JWT 签名并消费旧记录、签发新 Token（轮换），改密/重置/注销时按用户全部清除，
 * 确保已吊销会话无法借宽限期续命。</p>
 */
@Service
public class AuthSessionService {

    /** 单个 Token 刷新记录的 Redis key 前缀（后接 Token 摘要）。 */
    private static final String REFRESH_TOKEN_KEY_PREFIX = "verbot:auth:refresh:token:";

    /** 用户维度刷新记录集合的 Redis key 前缀（后接 userId），用于批量吊销。 */
    private static final String USER_REFRESH_SET_KEY_PREFIX = "verbot:auth:refresh:user:";

    private final StringRedisTemplate redis;

    /** 刷新宽限期：Token 过期后仍可换取新 Token 的最长时间。 */
    private final Duration refreshGrace;

    public AuthSessionService(StringRedisTemplate redis,
                              @Value("${verbot.auth.refresh-grace-hours:24}") long refreshGraceHours) {
        this.redis = redis;
        this.refreshGrace = Duration.ofHours(Math.max(refreshGraceHours, 1));
    }

    /** 记录新签发 Token 的刷新凭证（一次性，宽限期内有效）。 */
    public void recordToken(String token, long userId) {
        String digest = digest(token);
        String tokenKey = REFRESH_TOKEN_KEY_PREFIX + digest;
        String userSetKey = USER_REFRESH_SET_KEY_PREFIX + userId;
        redis.opsForValue().set(tokenKey, String.valueOf(userId), refreshGrace);
        redis.opsForSet().add(userSetKey, digest);
        // 集合过期时间略长于单条记录，避免集合提前消失导致批量吊销遗漏
        redis.expire(userSetKey, refreshGrace.plusHours(1));
    }

    /** 判断 Token 是否存在且属于指定用户（仅用于过期宽限期刷新）。 */
    public boolean isRefreshable(String token, long userId) {
        String stored = redis.opsForValue().get(REFRESH_TOKEN_KEY_PREFIX + digest(token));
        return String.valueOf(userId).equals(stored);
    }

    /** 消费（作废）旧 Token 的刷新凭证，配合轮换防止重放。 */
    public void consumeToken(String token, long userId) {
        String digest = digest(token);
        redis.delete(REFRESH_TOKEN_KEY_PREFIX + digest);
        redis.opsForSet().remove(USER_REFRESH_SET_KEY_PREFIX + userId, digest);
    }

    /** 吊销指定用户的全部刷新凭证（改密/重置密码/注销账号时调用）。 */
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
    }

    private static String digest(String token) {
        return HashUtils.sha256Hex(token);
    }
}
