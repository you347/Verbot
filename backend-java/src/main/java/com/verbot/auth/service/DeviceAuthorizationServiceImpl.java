package com.verbot.auth.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.auth.dto.request.DeviceApproveRequest;
import com.verbot.auth.dto.request.DeviceCodeRequest;
import com.verbot.auth.dto.request.DeviceTokenRequest;
import com.verbot.auth.dto.response.DeviceCodeData;
import com.verbot.auth.dto.response.DeviceInfoData;
import com.verbot.auth.dto.response.DeviceTokenData;
import com.verbot.auth.entity.DeviceAuthorization;
import com.verbot.auth.entity.User;
import com.verbot.auth.mapper.DeviceAuthorizationMapper;
import com.verbot.auth.mapper.UserMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.security.ClientIpResolver;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import jakarta.servlet.http.HttpServletRequest;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;

import java.security.SecureRandom;
import java.time.LocalDateTime;
import java.time.temporal.ChronoUnit;

/**
 * 设备授权服务实现（P2.5）。
 *
 * <p>流程（RFC 8628 精简版）：</p>
 * <ol>
 *   <li>本地客户端 POST /device/code → 得 device_code + user_code；</li>
 *   <li>用户在网页端登录后 POST /device/approve（带 JWT）绑定账号；</li>
 *   <li>本地按 interval 轮询 POST /device/token → 领取 JWT Token。</li>
 * </ol>
 *
 * <p>安全要点：device_code 为长随机串仅客户端持有；user_code 一次性、10 分钟过期；
 * 授权 Token 领取一次后即置 consumed 防重放；错误码仅复用冻结的 {@link ResultCode}。</p>
 */
@Service
public class DeviceAuthorizationServiceImpl implements DeviceAuthorizationService {

    /** 设备码有效期（秒）。 */
    private static final int DEVICE_CODE_TTL_SECONDS = 600;

    /** 客户端轮询间隔（秒）。 */
    private static final int POLL_INTERVAL_SECONDS = 5;

    /** user_code 主体长度（形如 ABCD-EFGH 共 8 位）。 */
    private static final int USER_CODE_LENGTH = 8;

    /** user_code 字母表：去掉易混淆的 I/O/0/1。 */
    private static final String USER_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";

    /** Token 有效期回退值（秒），与 AuthServiceImpl 一致。 */
    private static final int TOKEN_TIMEOUT_SECONDS = 7200;

    /** 过期行保留宽限后再清理（安全加固 12.3），避免刚过期客户端收到 404 而不是 expired。 */
    private static final long PURGE_GRACE_HOURS = 24;

    /** 清理单批上限（防止长事务）。 */
    private static final int PURGE_BATCH_LIMIT = 200;

    private static final String STATUS_PENDING = "pending";

    private static final String STATUS_APPROVED = "approved";

    private static final String STATUS_DENIED = "denied";

    private static final String STATUS_EXPIRED = "expired";

    private static final String STATUS_CONSUMED = "consumed";

    private final DeviceAuthorizationMapper deviceAuthorizationMapper;

    private final UserMapper userMapper;

    private final AuthSessionService authSessionService;

    private final AuthAbuseGuard authAbuseGuard;

    private final ClientIpResolver clientIpResolver;

    private final SecureRandom random = new SecureRandom();

    /** 网页端授权地址（可配置；默认指向 Java 静态托管的登录确认页）。 */
    @Value("${verbot.device.verification-uri:http://localhost:8082/web-login.html}")
    private String verificationUri;

    public DeviceAuthorizationServiceImpl(DeviceAuthorizationMapper deviceAuthorizationMapper,
                                          UserMapper userMapper,
                                          AuthSessionService authSessionService,
                                          AuthAbuseGuard authAbuseGuard,
                                          ClientIpResolver clientIpResolver) {
        this.deviceAuthorizationMapper = deviceAuthorizationMapper;
        this.userMapper = userMapper;
        this.authSessionService = authSessionService;
        this.authAbuseGuard = authAbuseGuard;
        this.clientIpResolver = clientIpResolver;
    }

    @Override
    @Transactional
    public DeviceCodeData createDeviceCode(DeviceCodeRequest request) {
        LocalDateTime now = LocalDateTime.now();
        // 安全加固 12.3：免登录端点按 IP 限流 + 顺带清理过期行（防止刷表）
        authAbuseGuard.consumeDeviceCodeRequest(resolveClientIp());
        deviceAuthorizationMapper.purgeExpired(
                now.minusHours(PURGE_GRACE_HOURS), PURGE_BATCH_LIMIT);

        String deviceCode = randomHex(32);
        String userCode = generateUserCode();

        DeviceAuthorization entity = new DeviceAuthorization();
        entity.setDeviceCode(deviceCode);
        entity.setUserCode(userCode);
        entity.setClientName(request == null ? null : request.getClientName());
        entity.setStatus(STATUS_PENDING);
        entity.setIntervalSecs(POLL_INTERVAL_SECONDS);
        entity.setExpiresAt(now.plusSeconds(DEVICE_CODE_TTL_SECONDS));
        deviceAuthorizationMapper.insert(entity);

        String complete = verificationUri + "?user_code=" + userCode;
        return new DeviceCodeData(deviceCode, userCode, verificationUri, complete,
                DEVICE_CODE_TTL_SECONDS, POLL_INTERVAL_SECONDS);
    }

    @Override
    @Transactional
    public void approve(DeviceApproveRequest request) {
        long userId = requireLoginUserId();
        DeviceAuthorization entity = findByUserCode(request.getUserCode());
        if (entity == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "授权码不存在");
        }
        if (isExpired(entity)) {
            markExpired(entity);
            throw new BusinessException(ResultCode.NOT_FOUND, "授权码已过期");
        }
        if (STATUS_CONSUMED.equals(entity.getStatus())) {
            throw new BusinessException(ResultCode.NOT_FOUND, "授权码已使用");
        }
        // 幂等：同一用户重复确认直接成功
        if (STATUS_APPROVED.equals(entity.getStatus()) && userId == entity.getUserId()) {
            return;
        }
        if (!STATUS_PENDING.equals(entity.getStatus())) {
            throw new BusinessException(ResultCode.NOT_FOUND, "授权码不可用");
        }
        // 条件更新：并发确认时只有一个请求生效，且过期后不能再确认
        LocalDateTime now = LocalDateTime.now();
        int updated = deviceAuthorizationMapper.approveIfPending(entity.getId(), userId, now);
        if (updated == 0) {
            DeviceAuthorization latest = deviceAuthorizationMapper.selectById(entity.getId());
            if (latest != null && STATUS_APPROVED.equals(latest.getStatus())
                    && latest.getUserId() != null && latest.getUserId() == userId) {
                return;
            }
            throw new BusinessException(ResultCode.NOT_FOUND, "授权码已失效");
        }
    }

    @Override
    public DeviceInfoData info(String userCode) {
        DeviceAuthorization entity = findByUserCode(userCode);
        if (entity == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "授权码不存在");
        }
        if (isExpired(entity) && STATUS_PENDING.equals(entity.getStatus())) {
            markExpired(entity);
        }
        return new DeviceInfoData(entity.getUserCode(), effectiveStatus(entity),
                entity.getClientName(), remainingSeconds(entity));
    }

    @Override
    @Transactional
    public DeviceTokenData poll(DeviceTokenRequest request) {
        DeviceAuthorization entity = deviceAuthorizationMapper.selectOne(
                Wrappers.<DeviceAuthorization>lambdaQuery()
                        .eq(DeviceAuthorization::getDeviceCode, request.getDeviceCode())
                        .last("LIMIT 1"));
        if (entity == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "设备码不存在");
        }

        String status = entity.getStatus();
        if (STATUS_DENIED.equals(status)) {
            return DeviceTokenData.of(STATUS_DENIED);
        }
        if (STATUS_EXPIRED.equals(status) || STATUS_CONSUMED.equals(status)) {
            return DeviceTokenData.of(STATUS_EXPIRED);
        }
        if (STATUS_PENDING.equals(status)) {
            if (isExpired(entity)) {
                markExpired(entity);
                return DeviceTokenData.of(STATUS_EXPIRED);
            }
            return DeviceTokenData.of(STATUS_PENDING);
        }

        // status = approved
        if (isExpired(entity)) {
            markExpired(entity);
            return DeviceTokenData.of(STATUS_EXPIRED);
        }
        User user = userMapper.selectOne(
                Wrappers.<User>lambdaQuery()
                        .eq(User::getId, entity.getUserId())
                        .eq(User::getIsDeleted, false)
                        .last("LIMIT 1"));
        if (user == null || user.getStatus() == null || user.getStatus() != 1) {
            return DeviceTokenData.of(STATUS_DENIED);
        }

        // 先原子消费授权码，再签发 Token：并发轮询只有一个请求能成功
        LocalDateTime now = LocalDateTime.now();
        int consumed = deviceAuthorizationMapper.consumeIfApproved(entity.getId(), now);
        if (consumed != 1) {
            return DeviceTokenData.of(STATUS_EXPIRED);
        }
        StpUtil.login(user.getId(), AuthTokenClaims.loginParameter());
        String token = StpUtil.getTokenValue();
        authSessionService.recordToken(token, user.getId());
        return DeviceTokenData.approved(token, user.getId(), user.getUsername(), resolveExpiresIn());
    }

    // ---------------------------------------------------------------------
    // 内部方法
    // ---------------------------------------------------------------------

    private String resolveClientIp() {
        try {
            HttpServletRequest request = RequestContextHolder.getRequestAttributes()
                    instanceof ServletRequestAttributes attrs ? attrs.getRequest() : null;
            return request == null ? "unknown" : clientIpResolver.resolve(request);
        } catch (RuntimeException ignored) {
            return "unknown";
        }
    }

    private DeviceAuthorization findByUserCode(String userCode) {
        String normalized = normalizeUserCode(userCode);
        if (!StringUtils.hasText(normalized)) {
            return null;
        }
        return deviceAuthorizationMapper.selectOne(
                Wrappers.<DeviceAuthorization>lambdaQuery()
                        .eq(DeviceAuthorization::getUserCode, normalized)
                        .last("LIMIT 1"));
    }

    /** 生成全局唯一的 user_code（形如 ABCD-EFGH）。 */
    private String generateUserCode() {
        for (int attempt = 0; attempt < 10; attempt++) {
            StringBuilder sb = new StringBuilder(USER_CODE_LENGTH);
            for (int i = 0; i < USER_CODE_LENGTH; i++) {
                sb.append(USER_CODE_ALPHABET.charAt(random.nextInt(USER_CODE_ALPHABET.length())));
            }
            String body = sb.toString();
            String formatted = body.substring(0, 4) + "-" + body.substring(4);
            Long exists = deviceAuthorizationMapper.selectCount(
                    Wrappers.<DeviceAuthorization>lambdaQuery()
                            .eq(DeviceAuthorization::getUserCode, formatted));
            if (exists == null || exists == 0) {
                return formatted;
            }
        }
        throw new BusinessException(ResultCode.INTERNAL_ERROR, "生成用户码失败，请重试");
    }

    /** 归一化 user_code：去分隔符、转大写，并在 8 位主体中补回分隔符。 */
    private String normalizeUserCode(String raw) {
        if (raw == null) {
            return null;
        }
        String s = raw.trim().toUpperCase().replaceAll("[^A-Z0-9]", "");
        if (s.length() == USER_CODE_LENGTH) {
            return s.substring(0, 4) + "-" + s.substring(4);
        }
        return s;
    }

    private String randomHex(int byteLength) {
        byte[] buf = new byte[byteLength];
        random.nextBytes(buf);
        StringBuilder sb = new StringBuilder(byteLength * 2);
        for (byte b : buf) {
            sb.append(Character.forDigit((b >> 4) & 0xF, 16));
            sb.append(Character.forDigit(b & 0xF, 16));
        }
        return sb.toString();
    }

    private boolean isExpired(DeviceAuthorization entity) {
        return entity.getExpiresAt() != null && LocalDateTime.now().isAfter(entity.getExpiresAt());
    }

    private void markExpired(DeviceAuthorization entity) {
        entity.setStatus(STATUS_EXPIRED);
        deviceAuthorizationMapper.updateById(entity);
    }

    /** 对外状态：过期时间已到（无论原状态）一律视为 expired。 */
    private String effectiveStatus(DeviceAuthorization entity) {
        if (isExpired(entity)) {
            return STATUS_EXPIRED;
        }
        if (STATUS_CONSUMED.equals(entity.getStatus())) {
            return STATUS_EXPIRED;
        }
        return entity.getStatus();
    }

    private Integer remainingSeconds(DeviceAuthorization entity) {
        if (entity.getExpiresAt() == null) {
            return 0;
        }
        long remain = ChronoUnit.SECONDS.between(LocalDateTime.now(), entity.getExpiresAt());
        return (int) Math.max(remain, 0);
    }

    /** 取当前登录用户 ID（网页端 approve 时使用）；未登录转统一业务码 40101。 */
    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    /** Token 剩余有效期（秒）；无法取得时回落到契约值 7200。 */
    private int resolveExpiresIn() {
        try {
            long timeout = StpUtil.getTokenTimeout();
            if (timeout > 0 && timeout <= Integer.MAX_VALUE) {
                return (int) timeout;
            }
        } catch (RuntimeException ignored) {
            // 仅影响 expires_in 展示，不影响安全，回落到契约默认值
        }
        return TOKEN_TIMEOUT_SECONDS;
    }
}