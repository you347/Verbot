package com.verbot.common.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.SmartInitializingSingleton;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.mail.javamail.JavaMailSenderImpl;
import org.springframework.util.StringUtils;

/**
 * 邮件验证码发件凭据装配。
 *
 * <p>2026-12-21 安全改造：发布包不再内置任何 SMTP 账号/授权码，也不再使用硬编码密钥混淆的
 * {@code mail-secret.dat}（该文件与解密器已移除）。凭据只从部署侧环境变量注入：</p>
 * <ul>
 *   <li>{@code VERBOT_MAIL_USERNAME}（或 {@code spring.mail.username}）— 发件邮箱；</li>
 *   <li>{@code VERBOT_MAIL_AUTH_CODE}（兼容 {@code QQ_Mail}）— SMTP 授权码；</li>
 * </ul>
 *
 * <p>便携单机版没有 SMTP 时使用本机验证码回显（{@code VERBOT_AUTH_LOCAL_CODE_ENABLED=true}，
 * 仅回环访问）与随安装包提供的默认登录账号，不依赖邮件通道。</p>
 */
@Configuration
public class MailConfig {

    private static final Logger log = LoggerFactory.getLogger(MailConfig.class);

    /** 解析后的发件凭据（邮箱 + 授权码）；未配置时两者为空。 */
    public record MailCredentials(String username, String password) {

        public boolean usable() {
            return StringUtils.hasText(username) && StringUtils.hasText(password);
        }
    }

    /**
     * 解析发件凭据：仅从环境变量 / Spring 配置读取。
     *
     * <p>缺失不阻断启动（发验证码时会给出明确业务错误）。</p>
     */
    @Bean
    public MailCredentials mailCredentials(
            @Value("${spring.mail.username:}") String username,
            @Value("${spring.mail.password:}") String password) {
        return new MailCredentials(username, password);
    }

    /**
     * 把解析出的凭据写入 Spring Boot 自动装配的 {@link JavaMailSenderImpl}。
     *
     * <p>放在单例初始化完成后执行，避免与 MailSenderAutoConfiguration 争抢 Bean 定义；
     * 发送发生在用户注册时，早于首次发信已完成注入。</p>
     */
    @Bean
    public MailCredentialApplier mailCredentialApplier(
            ObjectProvider<JavaMailSender> senders, MailCredentials credentials) {
        return new MailCredentialApplier(senders, credentials);
    }

    /** 启动期把凭据应用到邮件发送器；日志只输出掩码后的邮箱。 */
    static final class MailCredentialApplier implements SmartInitializingSingleton {

        private final ObjectProvider<JavaMailSender> senders;

        private final MailCredentials credentials;

        MailCredentialApplier(ObjectProvider<JavaMailSender> senders, MailCredentials credentials) {
            this.senders = senders;
            this.credentials = credentials;
        }

        @Override
        public void afterSingletonsInstantiated() {
            if (!credentials.usable()) {
                log.info("邮件发件凭据未配置：注册邮件验证码不可用（部署侧可通过 VERBOT_MAIL_USERNAME / VERBOT_MAIL_AUTH_CODE 注入）");
                return;
            }
            JavaMailSender sender = senders.getIfAvailable();
            if (sender instanceof JavaMailSenderImpl impl) {
                impl.setUsername(credentials.username());
                impl.setPassword(credentials.password());
                log.info("邮件发件凭据已应用: username={}", mask(credentials.username()));
            }
        }
    }

    private static String mask(String username) {
        int at = username.indexOf('@');
        if (at > 0) {
            return username.charAt(0) + "***" + username.substring(at);
        }
        return "***";
    }
}
