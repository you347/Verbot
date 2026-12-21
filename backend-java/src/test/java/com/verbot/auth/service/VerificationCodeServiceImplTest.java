package com.verbot.auth.service;

import com.verbot.auth.entity.VerificationCode;
import com.verbot.auth.enums.TargetType;
import com.verbot.auth.enums.VerificationScene;
import com.verbot.auth.mapper.VerificationCodeMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.HashUtils;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.test.util.ReflectionTestUtils;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link VerificationCodeServiceImpl} 通道接入验证（证明"只接发信通道、未动安全约束"）。
 *
 * <p>断言：EMAIL 走发送通道且入库为 SHA-256 摘要（非明文）；PHONE 在入库前即被通道
 * 前置校验拦下（不产生记录）。</p>
 */
@ExtendWith(MockitoExtension.class)
class VerificationCodeServiceImplTest {

    @Mock
    private VerificationCodeMapper verificationCodeMapper;

    @Mock
    private VerificationCodeSender verificationCodeSender;

    @Mock
    private AuthAbuseGuard authAbuseGuard;

    private static final String CODE_HMAC_SECRET = "unit-code-hmac-secret";

    private VerificationCodeServiceImpl service;

    @BeforeEach
    void setUp() {
        service = new VerificationCodeServiceImpl(
                verificationCodeMapper, verificationCodeSender, authAbuseGuard);
        ReflectionTestUtils.setField(service, "codeHmacSecret", CODE_HMAC_SECRET);
    }

    @Test
    @DisplayName("EMAIL：生成 6 位码 → 入库 SHA-256 摘要 → 交给发送通道")
    void sendCode_email_hashesAndDispatches() {
        when(verificationCodeMapper.selectOne(any())).thenReturn(null);

        service.sendCode("user@qq.com", VerificationScene.REGISTER, "+86", "127.0.0.1");

        ArgumentCaptor<String> codeCaptor = ArgumentCaptor.forClass(String.class);
        verify(verificationCodeSender).send(eq("user@qq.com"), codeCaptor.capture(), eq(VerificationScene.REGISTER));
        String plainCode = codeCaptor.getValue();
        assertEquals(6, plainCode.length());

        ArgumentCaptor<VerificationCode> entityCaptor = ArgumentCaptor.forClass(VerificationCode.class);
        verify(verificationCodeMapper).insert(entityCaptor.capture());
        VerificationCode saved = entityCaptor.getValue();
        assertEquals("email", saved.getTargetType());
        assertEquals(HashUtils.hmacSha256Hex(CODE_HMAC_SECRET, plainCode), saved.getCodeHash(),
                "入库必须是 HMAC-SHA256 摘要");
        assertNotEquals(plainCode, saved.getCodeHash(), "严禁入库明文");
        assertNotEquals(HashUtils.sha256Hex(plainCode), saved.getCodeHash(),
                "不得使用无盐裸 SHA-256");
    }

    @Test
    @DisplayName("PHONE：通道前置校验拦截，入库前即返回未实现")
    void sendCode_phone_rejectedBeforeInsert() {
        doThrow(new BusinessException(ResultCode.INTERNAL_ERROR, "短信通道 P3"))
                .when(verificationCodeSender).ensureSupported(TargetType.PHONE);

        assertThrows(BusinessException.class,
                () -> service.sendCode("13800138000", VerificationScene.REGISTER, "+86", "127.0.0.1"));

        verify(verificationCodeMapper, never()).insert(any(VerificationCode.class));
        verify(verificationCodeSender, never()).send(any(), any(), any());
    }

    @Test
    @DisplayName("PHONE 本地模式：Docker 私有桥接网段也允许返回明文码")
    void sendCode_phone_localModeAllowsDockerBridgeIp() {
        ReflectionTestUtils.setField(service, "localCodeEnabled", true);
        when(verificationCodeMapper.selectOne(any())).thenReturn(null);

        String code = service.sendCode(
                "13800138001", VerificationScene.LOGIN, "+86", "172.18.0.1");

        assertEquals(6, code.length());
        verify(verificationCodeSender, never()).send(any(), any(), any());
    }

    @Test
    @DisplayName("校验成功：条件更新原子核销；并发下已被消费则拒绝")
    void verifyCode_success_consumes_atomically() {
        VerificationCode record = new VerificationCode();
        record.setId(11L);
        record.setCodeHash(HashUtils.hmacSha256Hex(CODE_HMAC_SECRET, "123456"));
        record.setAttempts(0);
        record.setUsed(false);
        record.setExpiresAt(java.time.LocalDateTime.now().plusMinutes(3));
        when(verificationCodeMapper.selectOne(any())).thenReturn(record);
        when(verificationCodeMapper.consumeIfUnused(eq(11L), any())).thenReturn(1);

        service.verifyCode("13800138000", VerificationScene.LOGIN, "123456");
        verify(verificationCodeMapper).consumeIfUnused(eq(11L), any());
    }

    @Test
    @DisplayName("校验成功但已被并发请求核销：返回验证码无效")
    void verifyCode_concurrent_consumption_rejected() {
        VerificationCode record = new VerificationCode();
        record.setId(11L);
        record.setCodeHash(HashUtils.hmacSha256Hex(CODE_HMAC_SECRET, "123456"));
        record.setAttempts(0);
        record.setUsed(false);
        record.setExpiresAt(java.time.LocalDateTime.now().plusMinutes(3));
        when(verificationCodeMapper.selectOne(any())).thenReturn(record);
        when(verificationCodeMapper.consumeIfUnused(eq(11L), any())).thenReturn(0);

        assertThrows(BusinessException.class,
                () -> service.verifyCode("13800138000", VerificationScene.LOGIN, "123456"));
    }

    @Test
    @DisplayName("PHONE 本地模式：不调短信通道，入库摘要并返回明文码")
    void sendCode_phone_localModeReturnsCode() {
        ReflectionTestUtils.setField(service, "localCodeEnabled", true);
        when(verificationCodeMapper.selectOne(any())).thenReturn(null);

        String code = service.sendCode(
                "13800138000", VerificationScene.LOGIN, "+86", "127.0.0.1");

        assertEquals(6, code.length());
        verify(verificationCodeSender, never()).ensureSupported(any());
        verify(verificationCodeSender, never()).send(any(), any(), any());
        ArgumentCaptor<VerificationCode> entityCaptor = ArgumentCaptor.forClass(VerificationCode.class);
        verify(verificationCodeMapper).insert(entityCaptor.capture());
        assertEquals("phone", entityCaptor.getValue().getTargetType());
        assertEquals(HashUtils.hmacSha256Hex(CODE_HMAC_SECRET, code),
                entityCaptor.getValue().getCodeHash());
    }
}