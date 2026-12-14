package com.verbot.auth.service;

import com.verbot.auth.enums.VerificationScene;
import com.verbot.common.exception.BusinessException;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.mockito.junit.jupiter.MockitoSettings;
import org.mockito.quality.Strictness;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.ValueOperations;

import java.time.Duration;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.when;

/**
 * {@link AuthAbuseGuard} 单元测试：用内存 Map 模拟 Redis 计数/锁语义。
 */
@ExtendWith(MockitoExtension.class)
@MockitoSettings(strictness = Strictness.LENIENT)
class AuthAbuseGuardTest {

    @Mock
    private StringRedisTemplate redis;

    @Mock
    private ValueOperations<String, String> valueOps;

    private final Map<String, Long> counters = new ConcurrentHashMap<>();
    private final Map<String, Long> ttlSeconds = new ConcurrentHashMap<>();
    private final Set<String> locks = ConcurrentHashMap.newKeySet();

    private AuthAbuseGuard guard;

    @BeforeEach
    void setUp() {
        when(redis.opsForValue()).thenReturn(valueOps);
        when(valueOps.increment(anyString())).thenAnswer(inv -> {
            String key = inv.getArgument(0);
            return counters.merge(key, 1L, Long::sum);
        });
        when(valueOps.get(anyString())).thenAnswer(inv -> {
            Long value = counters.get(inv.<String>getArgument(0));
            return value == null ? null : String.valueOf(value);
        });
        when(valueOps.setIfAbsent(anyString(), anyString(), any(Duration.class))).thenAnswer(inv -> {
            String key = inv.getArgument(0);
            return locks.add(key);
        });
        when(redis.expire(anyString(), any(Duration.class))).thenAnswer(inv -> {
            ttlSeconds.put(inv.getArgument(0), ((Duration) inv.getArgument(1)).toSeconds());
            return true;
        });
        when(redis.delete(anyString())).thenAnswer(inv -> {
            String key = inv.getArgument(0);
            locks.remove(key);
            counters.remove(key);
            return true;
        });
        guard = new AuthAbuseGuard(redis);
    }

    @Test
    void password_login_locks_account_after_five_failures() {
        String ip = "10.0.0.1";
        for (int i = 0; i < AuthAbuseGuard.LOGIN_MAX_FAILURES - 1; i++) {
            guard.recordPasswordLoginFailure("alice", ip);
        }
        assertDoesNotThrow(() -> guard.checkPasswordLoginAllowed("alice", ip));

        guard.recordPasswordLoginFailure("alice", ip);
        BusinessException ex = assertThrows(BusinessException.class,
                () -> guard.checkPasswordLoginAllowed("alice", ip));
        assertTrue(ex.getCode() == 42901);
    }

    @Test
    void password_login_success_clears_account_failures() {
        String ip = "10.0.0.1";
        for (int i = 0; i < AuthAbuseGuard.LOGIN_MAX_FAILURES; i++) {
            guard.recordPasswordLoginFailure("alice", ip);
        }
        guard.clearPasswordLoginFailures("alice");
        assertDoesNotThrow(() -> guard.checkPasswordLoginAllowed("alice", ip));
    }

    @Test
    void password_login_limits_ip_across_usernames() {
        String ip = "10.0.0.2";
        for (int i = 0; i < AuthAbuseGuard.LOGIN_IP_MAX_FAILURES; i++) {
            guard.recordPasswordLoginFailure("user-" + i, ip);
        }
        BusinessException ex = assertThrows(BusinessException.class,
                () -> guard.checkPasswordLoginAllowed("fresh-user", ip));
        assertTrue(ex.getCode() == 42901);
    }

    @Test
    void send_code_interval_lock_is_atomic_and_releasable() {
        guard.acquireVerificationSendLock("a@example.com", VerificationScene.LOGIN, "10.0.0.3");
        BusinessException ex = assertThrows(BusinessException.class,
                () -> guard.acquireVerificationSendLock("a@example.com", VerificationScene.LOGIN, "10.0.0.3"));
        assertTrue(ex.getCode() == 42901);

        guard.releaseVerificationSendLock("a@example.com", VerificationScene.LOGIN);
        assertDoesNotThrow(
                () -> guard.acquireVerificationSendLock("a@example.com", VerificationScene.LOGIN, "10.0.0.3"));
    }

    @Test
    void send_code_limits_target_daily_quota() {
        for (int i = 0; i < AuthAbuseGuard.CODE_TARGET_DAILY_LIMIT; i++) {
            guard.acquireVerificationSendLock("b@example.com", VerificationScene.LOGIN, "10.0.0.4");
            guard.releaseVerificationSendLock("b@example.com", VerificationScene.LOGIN);
        }
        BusinessException ex = assertThrows(BusinessException.class,
                () -> guard.acquireVerificationSendLock("b@example.com", VerificationScene.LOGIN, "10.0.0.4"));
        assertTrue(ex.getCode() == 42901);
    }

    @Test
    void send_code_limits_ip_hourly_quota() {
        for (int i = 0; i < AuthAbuseGuard.CODE_IP_HOURLY_LIMIT; i++) {
            guard.acquireVerificationSendLock("target-" + i + "@example.com", VerificationScene.LOGIN, "10.0.0.5");
        }
        BusinessException ex = assertThrows(BusinessException.class,
                () -> guard.acquireVerificationSendLock("target-new@example.com", VerificationScene.LOGIN, "10.0.0.5"));
        assertTrue(ex.getCode() == 42901);
    }

    @Test
    void check_phone_is_rate_limited_per_ip() {
        for (int i = 0; i < AuthAbuseGuard.PHONE_CHECK_PER_MINUTE_LIMIT; i++) {
            guard.consumePhoneCheck("10.0.0.6");
        }
        BusinessException ex = assertThrows(BusinessException.class, () -> guard.consumePhoneCheck("10.0.0.6"));
        assertTrue(ex.getCode() == 42901);
    }
}
