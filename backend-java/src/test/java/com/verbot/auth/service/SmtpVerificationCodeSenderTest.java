package com.verbot.auth.service;

import com.verbot.auth.enums.TargetType;
import com.verbot.auth.enums.VerificationScene;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

import jakarta.mail.Session;
import jakarta.mail.internet.MimeMessage;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.mail.MailSendException;
import org.springframework.mail.javamail.JavaMailSender;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link SmtpVerificationCodeSender} 单元测试：发信必须 mock，不得真实发信。
 *
 * <p>覆盖 T4 卡动作 16：EMAIL 正常发送、发送失败重试、PHONE 分支返回未实现提示。</p>
 */
@ExtendWith(MockitoExtension.class)
class SmtpVerificationCodeSenderTest {

    @Mock
    private JavaMailSender mailSender;

    private SmtpVerificationCodeSender sender;

    @BeforeEach
    void setUp() {
        sender = new SmtpVerificationCodeSender(mailSender, "noreply@qq.com", "[Verbot] 邮箱验证码");
    }

    @Test
    @DisplayName("通道支持：EMAIL 通过，PHONE 返回 P3 未实现（明确错误）")
    void ensureSupported_routesByTargetType() {
        assertDoesNotThrow(() -> sender.ensureSupported(TargetType.EMAIL));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> sender.ensureSupported(TargetType.PHONE));
        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("发送：EMAIL 正常一次成功")
    void send_email_success() {
        when(mailSender.createMimeMessage()).thenReturn(new MimeMessage((Session) null));

        assertDoesNotThrow(() -> sender.send("user@qq.com", "123456", VerificationScene.REGISTER));

        verify(mailSender, times(1)).send(any(MimeMessage.class));
    }

    @Test
    @DisplayName("发送：EMAIL 失败重试 1 次后抛错（共 2 次尝试）")
    void send_email_retriesOnceThenThrows() {
        when(mailSender.createMimeMessage()).thenReturn(new MimeMessage((Session) null));
        doThrow(new MailSendException("smtp down")).when(mailSender).send(any(MimeMessage.class));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> sender.send("user@qq.com", "123456", VerificationScene.REGISTER));

        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
        verify(mailSender, times(2)).send(any(MimeMessage.class));
    }

    @Test
    @DisplayName("发送：PHONE 分支直接抛未实现，不触碰 SMTP")
    void send_phone_notImplemented() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> sender.send("13800138000", "123456", VerificationScene.REGISTER));

        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
        verify(mailSender, times(0)).send(any(MimeMessage.class));
    }
}