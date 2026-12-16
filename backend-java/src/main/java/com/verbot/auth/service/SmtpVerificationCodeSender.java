package com.verbot.auth.service;

import com.verbot.auth.enums.TargetType;
import com.verbot.auth.enums.VerificationScene;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

import jakarta.mail.MessagingException;
import jakarta.mail.internet.MimeMessage;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.mail.MailException;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.mail.javamail.JavaMailSenderImpl;
import org.springframework.mail.javamail.MimeMessageHelper;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

/**
 * 验证码投递通道的 SMTP（QQ 邮箱）实现。
 *
 * <p>范围（ADR D38）：只处理 EMAIL 分支；PHONE 分支保持「未实现」并抛出明确业务异常
 * （短信通道属 P3），绝不静默成功、绝不回显验证码（ADR D22）。</p>
 *
 * <p>配置（{@code application.yml} → {@code spring.mail.*}）：host / port / username 与
 * 「授权码」占位；授权码实际值只从环境变量注入（{@code VERBOT_MAIL_AUTH_CODE}，兼容本机
 * 既有的 {@code QQ_Mail}），仓库文件内不得出现真实口令。</p>
 *
 * <p>安全约束：邮件正文只含验证码本身、有效期与一句安全提示；日志不记录验证码明文，
 * 收件地址一律掩码（{@code a***@qq.com}）。</p>
 */
@Component
public class SmtpVerificationCodeSender implements VerificationCodeSender {

    private static final Logger log = LoggerFactory.getLogger(SmtpVerificationCodeSender.class);

    /** 发送失败后的重试次数（简单重试 1 次；队列化属 P3）。 */
    private static final int MAX_RETRY = 1;

    private static final int CODE_TTL_MINUTES = 5;

    private final JavaMailSender mailSender;

    private final String from;

    private final String subject;

    public SmtpVerificationCodeSender(JavaMailSender mailSender,
                                      @Value("${verbot.mail.from:}") String from,
                                      @Value("${verbot.mail.subject:[Verbot] 邮箱验证码}") String subject) {
        this.mailSender = mailSender;
        this.from = from;
        this.subject = subject;
    }

    @Override
    public void ensureSupported(TargetType targetType) {
        if (targetType != TargetType.EMAIL) {
            // 参照 Python 侧 NotImplementedYetError 思路：明确告知未实现，而非静默成功。
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "短信验证码通道属 P3 阶段，P1 暂未开放；请使用邮箱验证码");
        }
    }

    @Override
    public void send(String target, String code, VerificationScene scene) {
        ensureSupported(TargetType.detect(target));
        String sender = resolveFrom();
        if (!StringUtils.hasText(sender)) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "邮件发件人未配置（请提供内置发件凭据，或设置 VERBOT_MAIL_FROM / VERBOT_MAIL_USERNAME）");
        }

        int attempt = 0;
        while (true) {
            try {
                MimeMessage message = mailSender.createMimeMessage();
                MimeMessageHelper helper = new MimeMessageHelper(message, false, "UTF-8");
                helper.setFrom(sender);
                helper.setTo(target);
                helper.setSubject(subject);
                helper.setText(buildBody(code), false);
                mailSender.send(message);
                log.info("验证码邮件已发送: scene={} to={}", scene.getValue(), maskTarget(target));
                return;
            } catch (MailException | MessagingException e) {
                attempt++;
                if (attempt > MAX_RETRY) {
                    log.warn("验证码邮件发送失败（已重试 {} 次）: scene={} to={}",
                            MAX_RETRY, scene.getValue(), maskTarget(target));
                    throw new BusinessException(ResultCode.INTERNAL_ERROR, "验证码邮件发送失败，请稍后重试");
                }
                log.warn("验证码邮件发送失败，准备重试（第 {} 次）: scene={} to={}",
                        attempt, scene.getValue(), maskTarget(target));
            }
        }
    }

    /**
     * 发件人地址：显式配置优先；否则用 SMTP 登录账号本身。
     *
     * <p>QQ 邮箱要求 {@code From} 与授权码所属账号一致，便携安装内置凭据后
     * 无需再单独配置 {@code VERBOT_MAIL_FROM}。</p>
     */
    private String resolveFrom() {
        if (StringUtils.hasText(from)) {
            return from;
        }
        if (mailSender instanceof JavaMailSenderImpl impl) {
            return impl.getUsername();
        }
        return "";
    }

    /** 邮件正文：仅含验证码、有效期与一句安全提示。 */
    private String buildBody(String code) {
        return "您的 Verbot 验证码为：" + code + "\n\n"
                + "该验证码 " + CODE_TTL_MINUTES + " 分钟内有效。\n"
                + "如非本人操作，请勿将此验证码提供给任何人。";
    }

    /** 日志脱敏：邮箱只保留首字符与域名。 */
    private String maskTarget(String target) {
        int at = target.indexOf('@');
        if (at > 0) {
            return target.charAt(0) + "***" + target.substring(at);
        }
        return "***";
    }
}