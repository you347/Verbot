package com.verbot.auth.service;

import com.verbot.auth.enums.VerificationScene;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.HashUtils;

import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.time.Duration;

/**
 * 认证接口防滥用守卫。
 *
 * <p>用途：基于 Redis 原子计数/互斥锁实现密码登录失败锁定、登录 IP 限流、
 * 验证码发送间隔锁与配额、手机号检查限流，避免暴力枚举与短信/邮件轰炸。</p>
 *
 * <p>说明：键名中的手机号/邮箱/IP 统一做 SHA-256 摘要，避免 PII 直接出现在 Redis 键中。</p>
 */
@Service
public class AuthAbuseGuard {

    /** 密码登录：单账号连续失败上限。 */
    static final int LOGIN_MAX_FAILURES = 5;

    /** 密码登录：单账号失败计数/锁定窗口。 */
    static final Duration LOGIN_LOCK_WINDOW = Duration.ofMinutes(15);

    /** 密码登录：单 IP 失败上限（窗口内）。 */
    static final int LOGIN_IP_MAX_FAILURES = 20;

    /** 验证码：同一 target 每日发送上限。 */
    static final int CODE_TARGET_DAILY_LIMIT = 10;

    /** 验证码：单 IP 每小时发送上限。 */
    static final int CODE_IP_HOURLY_LIMIT = 20;

    /** 验证码：单 IP 每日发送上限。 */
    static final int CODE_IP_DAILY_LIMIT = 50;

    /** 验证码：同一 target+scene 发送互斥锁时长（与 60 秒最小间隔一致）。 */
    static final Duration CODE_SEND_LOCK_TTL = Duration.ofSeconds(60);

    /** 手机号注册状态检查：单 IP 每分钟上限。 */
    static final int PHONE_CHECK_PER_MINUTE_LIMIT = 60;

    /** 设备码申请：单 IP 每分钟上限（安全加固 12.3）。 */
    static final int DEVICE_CODE_IP_MINUTE_LIMIT = 20;

    private static final String LOGIN_FAIL_ACCOUNT_PREFIX = "verbot:auth:fail:login:acct:";
    private static final String LOGIN_FAIL_IP_PREFIX = "verbot:auth:fail:login:ip:";
    private static final String CODE_SEND_LOCK_PREFIX = "verbot:auth:code:lock:";
    private static final String CODE_SEND_TARGET_DAY_PREFIX = "verbot:auth:code:day:target:";
    private static final String CODE_SEND_IP_HOUR_PREFIX = "verbot:auth:code:hour:ip:";
    private static final String CODE_SEND_IP_DAY_PREFIX = "verbot:auth:code:day:ip:";
    private static final String PHONE_CHECK_MINUTE_PREFIX = "verbot:auth:phone-check:min:ip:";
    private static final String DEVICE_CODE_IP_MINUTE_PREFIX = "verbot:auth:device-code:min:ip:";

    private final StringRedisTemplate redis;

    public AuthAbuseGuard(StringRedisTemplate redis) {
        this.redis = redis;
    }

    /**
     * 密码登录前置检查：账号或来源 IP 失败次数达到上限时直接拒绝（42901）。
     */
    public void checkPasswordLoginAllowed(String username, String ip) {
        if (currentCount(accountFailKey(username)) >= LOGIN_MAX_FAILURES) {
            throw new BusinessException(ResultCode.TOO_MANY_REQUESTS, "登录失败次数过多，请 15 分钟后再试");
        }
        if (currentCount(loginIpFailKey(ip)) >= LOGIN_IP_MAX_FAILURES) {
            throw new BusinessException(ResultCode.TOO_MANY_REQUESTS, "登录请求过于频繁，请稍后再试");
        }
    }

    /** 记录一次密码登录失败（同时累计账号维度与 IP 维度）。 */
    public void recordPasswordLoginFailure(String username, String ip) {
        increment(accountFailKey(username), LOGIN_LOCK_WINDOW);
        increment(loginIpFailKey(ip), LOGIN_LOCK_WINDOW);
    }

    /** 密码登录成功后清除账号维度的失败计数（IP 维度保留，用于抑制分布式撞库）。 */
    public void clearPasswordLoginFailures(String username) {
        redis.delete(accountFailKey(username));
    }

    /**
     * 获取验证码发送互斥锁并校验配额（42901）。
     *
     * <p>互斥锁使用 SETNX 原子写入，修复「先查后插」在并发下的 60 秒间隔竞态；
     * 同时校验同一 target 日上限与来源 IP 的小时/日上限。</p>
     */
    public void acquireVerificationSendLock(String target, VerificationScene scene, String ip) {
        String lockKey = codeSendLockKey(target, scene);
        Boolean acquired = redis.opsForValue().setIfAbsent(lockKey, "1", CODE_SEND_LOCK_TTL);
        if (!Boolean.TRUE.equals(acquired)) {
            throw new BusinessException(ResultCode.TOO_MANY_REQUESTS, "验证码发送过于频繁，请 60 秒后再试");
        }
        long targetDay = increment(CODE_SEND_TARGET_DAY_PREFIX + HashUtils.sha256Hex(target), Duration.ofHours(24));
        long ipHour = increment(CODE_SEND_IP_HOUR_PREFIX + HashUtils.sha256Hex(normalizeIp(ip)), Duration.ofHours(1));
        long ipDay = increment(CODE_SEND_IP_DAY_PREFIX + HashUtils.sha256Hex(normalizeIp(ip)), Duration.ofHours(24));
        if (targetDay > CODE_TARGET_DAILY_LIMIT
                || ipHour > CODE_IP_HOURLY_LIMIT
                || ipDay > CODE_IP_DAILY_LIMIT) {
            redis.delete(lockKey);
            throw new BusinessException(ResultCode.TOO_MANY_REQUESTS, "验证码发送次数已达上限，请稍后再试");
        }
    }

    /** 释放验证码发送互斥锁（入库或投递失败时回滚，避免用户被白锁 60 秒）。 */
    public void releaseVerificationSendLock(String target, VerificationScene scene) {
        redis.delete(codeSendLockKey(target, scene));
    }

    /** 手机号注册状态检查按来源 IP 限流（42901），提高批量枚举成本。 */
    public void consumePhoneCheck(String ip) {
        long count = increment(PHONE_CHECK_MINUTE_PREFIX + HashUtils.sha256Hex(normalizeIp(ip)),
                Duration.ofMinutes(1));
        if (count > PHONE_CHECK_PER_MINUTE_LIMIT) {
            throw new BusinessException(ResultCode.TOO_MANY_REQUESTS, "请求过于频繁，请稍后再试");
        }
    }

    /** 设备码申请按来源 IP 限流（42901）：防免登录端点被刷表。 */
    public void consumeDeviceCodeRequest(String ip) {
        long count = increment(
                DEVICE_CODE_IP_MINUTE_PREFIX + HashUtils.sha256Hex(normalizeIp(ip)),
                Duration.ofMinutes(1));
        if (count > DEVICE_CODE_IP_MINUTE_LIMIT) {
            throw new BusinessException(ResultCode.TOO_MANY_REQUESTS, "设备码申请过于频繁，请稍后再试");
        }
    }

    private String accountFailKey(String username) {
        return LOGIN_FAIL_ACCOUNT_PREFIX + HashUtils.sha256Hex(username == null ? "" : username);
    }

    private String loginIpFailKey(String ip) {
        return LOGIN_FAIL_IP_PREFIX + HashUtils.sha256Hex(normalizeIp(ip));
    }

    private String codeSendLockKey(String target, VerificationScene scene) {
        return CODE_SEND_LOCK_PREFIX + scene.getValue() + ":" + HashUtils.sha256Hex(target);
    }

    private static String normalizeIp(String ip) {
        return StringUtils.hasText(ip) ? ip : "unknown";
    }

    /** 原子自增并在首次写入时设置过期时间。 */
    private long increment(String key, Duration ttl) {
        Long count = redis.opsForValue().increment(key);
        long value = count == null ? 0L : count;
        if (value == 1L) {
            redis.expire(key, ttl);
        }
        return value;
    }

    private long currentCount(String key) {
        String raw = redis.opsForValue().get(key);
        if (raw == null) {
            return 0L;
        }
        try {
            return Long.parseLong(raw);
        } catch (NumberFormatException e) {
            return 0L;
        }
    }
}
