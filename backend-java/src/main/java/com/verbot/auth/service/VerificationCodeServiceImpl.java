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
import org.springframework.stereotype.Service;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.time.Duration;
import java.time.LocalDateTime;

/**
 * 验证码服务实现。
 *
 * <p>用途：完整实现验证码的签发与校验规则（doc/架构决策记录.md D22 / §15 第 8 条）。
 * 已实现部分：格式校验、发送间隔限制、6 位码生成、SHA-256 摘要入库、过期/次数/摘要校验。</p>
 *
 * <p>待实现部分（TODO(P1)）：短信与邮箱的实际投递渠道（阿里云百炼 / 短信服务），
 * 该方法已把验证码生成并入库，仅缺少「把明文送达用户」这一外部集成。</p>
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

    public VerificationCodeServiceImpl(VerificationCodeMapper verificationCodeMapper) {
        this.verificationCodeMapper = verificationCodeMapper;
    }

    @Override
    public void sendCode(String target, VerificationScene scene, String areaCode, String sendIp) {
        verifyTargetFormat(target);
        LocalDateTime now = LocalDateTime.now();
        ensureSendInterval(target, scene, now);

        String code = generateCode();
        VerificationCode entity = new VerificationCode();
        entity.setTarget(target);
        entity.setTargetType(TargetType.detect(target).getValue());
        entity.setScene(scene.getValue());
        // 只存 SHA-256 摘要，不存明文
        entity.setCodeHash(HashUtils.sha256Hex(code));
        entity.setExpiresAt(now.plus(CODE_TTL));
        entity.setUsed(false);
        entity.setAttempts(0);
        entity.setSendIp(sendIp);
        verificationCodeMapper.insert(entity);

        // TODO(P1): 接入实际发送渠道（短信 / 邮箱）后，把 code 明文投递给用户。
        //           在此之前，验证码已生成入库，但无法送达用户，属预期中的未完成项。
        log.info("验证码已生成并入库: scene={} target={} areaCode={}（发送渠道待接入，日志不打印验证码）",
                scene.getValue(), maskTarget(target), areaCode == null ? "+86" : areaCode);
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
                && constantTimeEquals(record.getCodeHash(), HashUtils.sha256Hex(code));
        if (!matched) {
            attempts++;
            record.setAttempts(attempts);
            if (attempts >= MAX_ATTEMPTS) {
                // 达到失败上限即作废，避免暴力枚举
                record.setUsed(true);
                record.setUsedAt(now);
            }
            verificationCodeMapper.updateById(record);
            throw new BusinessException(ResultCode.CODE_INVALID);
        }

        // 一次性核销，同一码不可复用
        record.setUsed(true);
        record.setUsedAt(now);
        verificationCodeMapper.updateById(record);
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