package com.verbot.common.config;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.mail.javamail.JavaMailSenderImpl;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

/**
 * 邮件发件凭据装配测试：内置加密文件优先、环境变量回退、凭据写入发送器。
 */
class MailConfigTest {

    /** 明文：test@qq.com\nABCDEFGHIJKLMNOP（与 MailSecretCipherTest 同一 fixture）。 */
    private static final String FIXTURE =
            "VcJnmBbcjM4uAOSDInGh2R6gMHeYq6/ogfzBJfR0uhwCPGX9bmGauEDrtWHgayUgZJJf80P0X0M=";

    @Test
    @DisplayName("存在内置加密文件时优先使用文件中的邮箱与授权码")
    void prefersEncryptedSecretFile(@TempDir Path dir) throws Exception {
        Path file = dir.resolve("mail-secret.dat");
        Files.writeString(file, FIXTURE, StandardCharsets.US_ASCII);

        MailConfig.MailCredentials credentials =
                new MailConfig().mailCredentials("env@qq.com", "env-code", file.toString());

        assertEquals("test@qq.com", credentials.username());
        assertEquals("ABCDEFGHIJKLMNOP", credentials.password());
    }

    @Test
    @DisplayName("未提供文件时回退环境变量凭据")
    void fallsBackToEnvironment() {
        MailConfig.MailCredentials credentials =
                new MailConfig().mailCredentials("env@qq.com", "env-code", "");

        assertEquals("env@qq.com", credentials.username());
        assertEquals("env-code", credentials.password());
    }

    @Test
    @DisplayName("启动期把凭据写入 JavaMailSenderImpl")
    @SuppressWarnings("unchecked")
    void appliesCredentialsToMailSender() {
        JavaMailSenderImpl sender = new JavaMailSenderImpl();
        ObjectProvider<JavaMailSender> provider = mock(ObjectProvider.class);
        when(provider.getIfAvailable()).thenReturn(sender);
        MailConfig.MailCredentials credentials =
                new MailConfig.MailCredentials("test@qq.com", "ABCDEFGHIJKLMNOP");

        new MailConfig.MailCredentialApplier(provider, credentials).afterSingletonsInstantiated();

        assertEquals("test@qq.com", sender.getUsername());
        assertEquals("ABCDEFGHIJKLMNOP", sender.getPassword());
    }
}
