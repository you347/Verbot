package com.verbot.auth.service;

import com.verbot.auth.dto.request.LoginRequest;
import com.verbot.auth.dto.response.CheckPhoneData;
import com.verbot.auth.entity.User;
import com.verbot.auth.enums.VerificationScene;
import com.verbot.auth.mapper.UserMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * 登录/手机号检查防滥用与防账号枚举行为测试。
 */
@ExtendWith(MockitoExtension.class)
class AuthServiceImplLoginSecurityTest {

    @Mock
    private VerificationCodeService verificationCodeService;

    @Mock
    private UserMapper userMapper;

    @Mock
    private BCryptPasswordEncoder passwordEncoder;

    @Mock
    private AuthSessionService authSessionService;

    @Mock
    private AuthAbuseGuard authAbuseGuard;

    private AuthServiceImpl service;

    @BeforeEach
    void setUp() {
        service = new AuthServiceImpl(verificationCodeService, userMapper, passwordEncoder,
                authSessionService, authAbuseGuard, "unit-test-secret");
    }

    @Test
    void password_login_unknown_user_returns_unified_unauthorized() {
        LoginRequest request = passwordRequest("ghost", "whatever-pass");
        when(userMapper.selectOne(org.mockito.ArgumentMatchers.any())).thenReturn(null);
        when(passwordEncoder.matches(eq("whatever-pass"), anyString())).thenReturn(false);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.login(request, "10.0.0.1"));

        assertEquals(ResultCode.UNAUTHORIZED.getCode(), ex.getCode());
        verify(passwordEncoder).matches(eq("whatever-pass"), anyString());
        verify(authAbuseGuard).recordPasswordLoginFailure("ghost", "10.0.0.1");
    }

    @Test
    void password_login_wrong_password_returns_unified_unauthorized() {
        LoginRequest request = passwordRequest("alice", "bad-pass");
        User user = new User();
        user.setId(1L);
        user.setUsername("alice");
        user.setPasswordHash("bcrypt-hash");
        when(userMapper.selectOne(org.mockito.ArgumentMatchers.any())).thenReturn(user);
        when(passwordEncoder.matches("bad-pass", "bcrypt-hash")).thenReturn(false);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.login(request, "10.0.0.1"));

        assertEquals(ResultCode.UNAUTHORIZED.getCode(), ex.getCode());
        verify(authAbuseGuard).recordPasswordLoginFailure("alice", "10.0.0.1");
    }

    @Test
    void password_login_locked_returns_too_many_requests_without_query() {
        LoginRequest request = passwordRequest("alice", "pass-123");
        BusinessException locked = new BusinessException(ResultCode.TOO_MANY_REQUESTS, "锁定");
        doThrow(locked).when(authAbuseGuard).checkPasswordLoginAllowed("alice", "10.0.0.1");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.login(request, "10.0.0.1"));

        assertEquals(ResultCode.TOO_MANY_REQUESTS.getCode(), ex.getCode());
        verify(userMapper, never()).selectOne(org.mockito.ArgumentMatchers.any());
    }

    @Test
    void phone_login_verifies_code_before_user_lookup_and_hides_unknown_user() {
        LoginRequest request = new LoginRequest();
        request.setMethod("phone");
        request.setPhone("13800000000");
        request.setPhoneCode("123456");
        when(userMapper.selectOne(org.mockito.ArgumentMatchers.any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.login(request, "10.0.0.1"));

        assertEquals(ResultCode.UNAUTHORIZED.getCode(), ex.getCode());
        verify(verificationCodeService).verifyCode("13800000000", VerificationScene.LOGIN, "123456");
    }

    @Test
    void check_phone_consumes_ip_rate_limit() {
        when(userMapper.selectOne(org.mockito.ArgumentMatchers.any())).thenReturn(null);

        CheckPhoneData data = service.checkPhone("13800000000", "10.0.0.9");

        assertFalse(data.getRegistered());
        verify(authAbuseGuard).consumePhoneCheck("10.0.0.9");
    }

    @Test
    void check_phone_rate_limited_propagates() {
        doThrow(new BusinessException(ResultCode.TOO_MANY_REQUESTS, "频繁"))
                .when(authAbuseGuard).consumePhoneCheck("10.0.0.9");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.checkPhone("13800000000", "10.0.0.9"));

        assertTrue(ex.getCode() == 42901);
    }

    private static LoginRequest passwordRequest(String username, String password) {
        LoginRequest request = new LoginRequest();
        request.setMethod("password");
        request.setUsername(username);
        request.setPassword(password);
        return request;
    }
}
