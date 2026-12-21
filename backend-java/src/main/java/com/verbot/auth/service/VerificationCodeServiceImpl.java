package com.verbot.auth.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.auth.entity.VerificationCode;
import com.verbot.auth.enums.TargetType;
import com.verbot.auth.enums.VerificationScene;
import com.verbot.auth.mapper.VerificationCodeMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.HashUtils;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.time.Duration;
import java.time.LocalDateTime;

/**
 * 验证码服务实现。
 *
 * <p>用途：完整实现验证码的签发与校验规则（doc/架构决策记录.md §十五 第 8 条）。
 * 已实现部分：格式校验、发送间隔限制、6 位码生成、SHA-256 摘要入库、过期/次数/摘要校验。</p>
 *
 * <p>投递通道：由 {@link VerificationCodeSender} 完成（P1 邮箱；短信属 P3）。本类仅负责
 * 调用投递通道，渠道实现与安全约束分离。</p>
 *
 * <p>安全：日志不打印验证码明文；target 仅以掩码形式记录。</p>
 */
@Service
public class VerificationCodeServiceImpl implements VerificationCodeService {

    private static final Logger log = LoggerFactory.getLogger(VerificationCodeServiceImpl.class);

    /** 验证码位数（6 位数字）。 */
    private static final int CODE_LENGTH = 6;

    /** 6 位数字的上界（10^6）。 */
    private static final int CODE_BOUND = 1_000_000;

    /** 有效期 5 分钟。 */
    private static final Duration CODE_TTL = Duration.ofMinutes(5);

    /** 同一 target+scene 的最小发送间隔 60 秒。 */
    private static final Duration SEND_INTERVAL = Duration.ofSeconds(60);

    /** 最大校验失败次数，达到即作废。 */
    private static final int MAX_ATTEMPTS = 5;

    private static final SecureRandom RANDOM = new SecureRandom();

    private final VerificationCodeMapper verificationCodeMapper;

    /** 验证码投递通道（P1=邮箱；短信属 P3）。新增依赖，不改变既有校验逻辑。 */
    private final VerificationCodeSender verificationCodeSender;

    /** 发送频次/配额守卫（Redis 原子锁 + 计数）。 */
    private final AuthAbuseGuard authAbuseGuard;

    /** 个人单机部署：无短信网关/未配置 SMTP 时，验证码直接返回给本机前端（默认关闭）。 */
    @Value("${verbot.auth.local-code-enabled:false}")
    private boolean localCodeEnabled;

    /**
     * 验证码 HMAC 密钥（#6）：默认复用 {@code JWT_SECRET}，可用
     * {@code VERBOT_VERIFICATION_CODE_SECRET} 独立配置；未配置时拒绝收发验证码（fail-closed）。
     */
    @Value("${verbot.auth.code-hmac-secret:${JWT_SECRET:}}")
    private String codeHmacSecret = "";

    public VerificationCodeServiceImpl(VerificationCodeMapper verificationCodeMapper,
                                       VerificationCodeSender verificationCodeSender,
                                       AuthAbuseGuard authAbuseGuard) {
        this.verificationCodeMapper = verificationCodeMapper;
        this.verificationCodeSender = verificationCodeSender;
        this.authAbuseGuard = authAbuseGuard;
    }

    @Override
    public String sendCode(String target, VerificationScene scene, String areaCode, String sendIp) {
        verifyTargetFormat(target);
        TargetType targetType = TargetType.detect(target);
        // 个人单机部署：手机号无短信网关、邮箱未配置 SMTP 时，本机请求直接回显验证码
        boolean localEcho = localCodeEnabled && isLoopback(sendIp);
        // 通道可用性前置校验：非本地模式且 PHONE 时沿用既有 P3 提示。
        if (!localEcho) {
            verificationCodeSender.ensureSupported(targetType);
        }
        LocalDateTime now = LocalDateTime.now();
        // 数据库间隔检查作为兜底；Redis 原子互斥锁负责并发下的 60 秒间隔与总量配额
        ensureSendInterval(target, scene, now);
        authAbuseGuard.acquireVerificationSendLock(target, scene, sendIp);

        String code = generateCode();
        VerificationCode entity = new VerificationCode();
        entity.setTarget(target);
        entity.setTargetType(targetType.getValue());
        entity.setScene(scene.getValue());
        // 只存 HMAC-SHA256 摘要（服务端密钥），不存明文也不存无盐裸哈希
        entity.setCodeHash(hashCode(code));
        entity.setExpiresAt(now.plus(CODE_TTL));
        entity.setUsed(false);
        entity.setAttempts(0);
        entity.setSendIp(sendIp);
        try {
            verificationCodeMapper.insert(entity);
            if (!localEcho) {
                // 接入实际发送渠道：P1 邮箱（D38）；短信通道属 P3，见 SmtpVerificationCodeSender。
                verificationCodeSender.send(target, code, scene);
            }
        } catch (RuntimeException e) {
            // 入库或投递失败时释放互斥锁，允许用户立即重试
            authAbuseGuard.releaseVerificationSendLock(target, scene);
            throw e;
        }
        log.info("验证码已生成并入库: scene={} target={} areaCode={} local={}（日志不打印验证码）",
                scene.getValue(), maskTarget(target), areaCode == null ? "+86" : areaCode, localEcho);
        return localEcho ? code : null;
    }

    @Override
    public void verifyCode(String target, VerificationScene scene, String code) {
        if (code == null || code.isBlank()) {
            throw new BusinessException(ResultCode.CODE_INVALID);
        }
        VerificationCode record = findLatestActive(target, scene);
        if (record == null) {
            throw new BusinessException(ResultCode.CODE_INVALID);
        }
        LocalDateTime now = LocalDateTime.now();
        if (record.getExpiresAt() == null || record.getExpiresAt().isBefore(now)) {
            throw new BusinessException(ResultCode.CODE_INVALID);
        }
        int attempts = record.getAttempts() == null ? 0 : record.getAttempts();
        if (attempts >= MAX_ATTEMPTS) {
            throw new BusinessException(ResultCode.CODE_INVALID);
        }

        boolean matched = record.getCodeHash() != null
                && constantTimeEquals(record.getCodeHash(), hashCode(code));
        if (!matched) {
            // 原子累计失败次数；达到上限即作废，避免暴力枚举与并发绕过
            verificationCodeMapper.recordFailure(record.getId(), MAX_ATTEMPTS, now);
            throw new BusinessException(ResultCode.CODE_INVALID);
        }

        // 一次性核销（条件更新 used=0），并发校验同一码时只有一个请求成功
        int consumed = verificationCodeMapper.consumeIfUnused(record.getId(), now);
        if (consumed != 1) {
            throw new BusinessException(ResultCode.CODE_INVALID);
        }
    }

    /** 验证码入库/校验摘要：HMAC-SHA256(server_secret, code)；密钥缺失 fail-closed。 */
    private String hashCode(String code) {
        String secret = codeHmacSecret == null ? "" : codeHmacSecret.trim();
        if (secret.isEmpty()) {
            log.error("验证码 HMAC 密钥未配置（verbot.auth.code-hmac-secret / JWT_SECRET），拒绝处理验证码");
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "服务端验证码配置缺失");
        }
        return HashUtils.hmacSha256Hex(secret, code);
    }

    private void verifyTargetFormat(String target) {
        if (!TargetType.isPhone(target) && !TargetType.isEmail(target)) {
            throw new BusinessException(ResultCode.PHONE_FORMAT_ERROR);
        }
    }

    private void ensureSendInterval(String target, VerificationScene scene, LocalDateTime now) {
        VerificationCode latest = verificationCodeMapper.selectOne(
                Wrappers.<VerificationCode>lambdaQuery()
                        .eq(VerificationCode::getTarget, target)
                        .eq(VerificationCode::getScene, scene.getValue())
                        .orderByDesc(VerificationCode::getCreatedAt)
                        .last("LIMIT 1"));
        if (latest != null && latest.getCreatedAt() != null
                && Duration.between(latest.getCreatedAt(), now).compareTo(SEND_INTERVAL) < 0) {
            throw new BusinessException(ResultCode.TOO_MANY_REQUESTS, "验证码发送过于频繁，请 60 秒后再试");
        }
    }

    private VerificationCode findLatestActive(String target, VerificationScene scene) {
        return verificationCodeMapper.selectOne(
                Wrappers.<VerificationCode>lambdaQuery()
                        .eq(VerificationCode::getTarget, target)
                        .eq(VerificationCode::getScene, scene.getValue())
                        .eq(VerificationCode::getUsed, false)
                        .orderByDesc(VerificationCode::getCreatedAt)
                        .last("LIMIT 1"));
    }

    /** 生成定长数字验证码（不足位补前导 0）。 */
    private String generateCode() {
        return String.format("%0" + CODE_LENGTH + "d", RANDOM.nextInt(CODE_BOUND));
    }

    /**
     * 本地验证码只面向本机部署：回环或私有/容器桥接网段。
     *
     * <p>Docker Desktop 把 127.0.0.1 端口映射进容器时，容器看到的来源通常是
     * 172.17+/10.x/192.168.x 网关，而非回环地址；compose 已把端口绑定在 127.0.0.1。</p>
     */
    private static boolean isLoopback(String ip) {
        if (ip == null) return false;
        String addr = ip.startsWith("::ffff:") ? ip.substring(7) : ip;
        if ("127.0.0.1".equals(addr) || "::1".equals(addr)
                || "0:0:0:0:0:0:0:1".equals(addr) || addr.startsWith("127.")) {
            return true;
        }
        if (addr.startsWith("10.") || addr.startsWith("192.168.")) {
            return true;
        }
        if (addr.startsWith("172.")) {
            int dot = addr.indexOf('.', 4);
            if (dot > 4) {
                try {
                    int second = Integer.parseInt(addr.substring(4, dot));
                    return second >= 16 && second <= 31;
                } catch (NumberFormatException ignored) {
                    return false;
                }
            }
        }
        return false;
    }

    private boolean constantTimeEquals(String expected, String actual) {
        return MessageDigest.isEqual(
                expected.getBytes(StandardCharsets.UTF_8),
                actual.getBytes(StandardCharsets.UTF_8));
    }

    /** 日志用掩码，避免把完整手机号/邮箱写入日志。 */
    private String maskTarget(String target) {
        if (TargetType.isPhone(target)) {
            return target.substring(0, 3) + "****" + target.substring(target.length() - 4);
        }
        int at = target.indexOf('@');
        if (at > 0) {
            return target.charAt(0) + "***" + target.substring(at);
        }
        return "***";
    }
}