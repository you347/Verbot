package com.verbot.common.config;

import com.verbot.common.security.MailSecretCipher;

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

import java.nio.file.Files;
import java.nio.file.Path;

/**
 * 邮件验证码发件凭据装配。
 *
 * <p>凭据来源优先级：</p>
 * <ol>
 *   <li>发布包内置的加密文件（{@code verbot.mail.secret-file}，便携安装由打包脚本生成）；</li>
 *   <li>开发机环境变量（{@code VERBOT_MAIL_USERNAME} / {@code VERBOT_MAIL_AUTH_CODE}，兼容 {@code QQ_Mail}）。</li>
 * </ol>
 *
 * <p>加密文件只由 Java 进程解密，launcher 脚本只传路径，脚本里不出现明文授权码。</p>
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
     * 解析发件凭据：优先内置加密文件，缺失或解密失败时回退环境变量。
     *
     * <p>解密失败不阻断启动（回退后若仍为空，发验证码时会给出明确业务错误）。</p>
     */
    @Bean
    public MailCredentials mailCredentials(
            @Value("${spring.mail.username:}") String username,
            @Value("${spring.mail.password:}") String password,
            @Value("${verbot.mail.secret-file:}") String secretFile) {
        if (StringUtils.hasText(secretFile)) {
            Path path = Path.of(secretFile);
            if (Files.isRegularFile(path)) {
                try {
                    String[] pair = MailSecretCipher.decrypt(path);
                    log.info("邮件发件凭据已从内置加密文件加载: username={}", mask(pair[0]));
                    return new MailCredentials(pair[0], pair[1]);
                } catch (RuntimeException e) {
                    log.warn("邮件凭据文件解密失败，回退环境变量: file={} reason={}",
                            path.getFileName(), e.getClass().getSimpleName());
                }
            } else {
                log.warn("邮件凭据文件不存在，回退环境变量: {}", secretFile);
            }
        }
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
                log.info("邮件发件凭据未配置：注册邮件验证码不可用（可配置 VERBOT_MAIL_* 或内置加密文件）");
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
