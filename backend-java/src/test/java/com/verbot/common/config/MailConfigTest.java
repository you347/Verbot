package com.verbot.common.config;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.mail.javamail.JavaMailSenderImpl;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

/**
 * 邮件发件凭据装配测试：仅从环境变量读取（发布包不再内置加密凭据文件）。
 */
class MailConfigTest {

    @Test
    @DisplayName("凭据来自环境变量配置（不再有内置加密文件）")
    void readsFromEnvironmentConfig() {
        MailConfig.MailCredentials credentials =
                new MailConfig().mailCredentials("env@qq.com", "env-code");

        assertTrue(credentials.usable());
        assertEquals("env@qq.com", credentials.username());
        assertEquals("env-code", credentials.password());
    }

    @Test
    @DisplayName("未配置凭据时 usable=false（发信不可用但不阻断启动）")
    void emptyCredentialsAreUnusable() {
        MailConfig.MailCredentials credentials = new MailConfig().mailCredentials("", "");
        assertFalse(credentials.usable());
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
