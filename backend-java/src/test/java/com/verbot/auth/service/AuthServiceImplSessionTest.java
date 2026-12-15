package com.verbot.auth.service;

import com.verbot.auth.dto.request.ChangePasswordRequest;
import com.verbot.auth.dto.response.TokenData;
import com.verbot.auth.entity.User;
import com.verbot.auth.mapper.UserMapper;
import com.verbot.common.exception.BusinessException;

import cn.dev33.satoken.SaManager;
import cn.dev33.satoken.config.SaTokenConfig;
import cn.dev33.satoken.context.mock.SaTokenContextMockUtil;
import cn.dev33.satoken.jwt.StpLogicJwtForSimple;
import cn.dev33.satoken.stp.StpLogic;
import cn.dev33.satoken.stp.StpUtil;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link AuthServiceImpl} 会话安全单测。
 *
 * <p>覆盖：改密/注销后吊销全部 Token；有效登录态刷新轮换旧 Token；
 * 服务端会话过期后经 Redis 宽限期刷新凭证可换取新 Token；无刷新凭证时拒绝。</p>
 */
class AuthServiceImplSessionTest {

    private static final String JWT_SECRET = "unit-test-jwt-secret-key-0123456789abcdef";

    private StpLogic originalLogic;

    private SaTokenConfig originalConfig;

    @BeforeEach
    void setUp() {
        originalLogic = StpUtil.stpLogic;
        originalConfig = SaManager.getConfig();
        SaTokenConfig config = new SaTokenConfig();
        config.setTokenName("Authorization");
        config.setTokenPrefix("Bearer");
        config.setTimeout(7200);
        config.setJwtSecretKey(JWT_SECRET);
        config.setIsConcurrent(true);
        config.setIsShare(false);
        config.setIsReadHeader(true);
        config.setIsReadCookie(false);
        SaManager.setConfig(config);
        StpUtil.setStpLogic(new StpLogicJwtForSimple());
    }

    @AfterEach
    void tearDown() {
        SaTokenContextMockUtil.clearContext();
        SaManager.setConfig(originalConfig);
        StpUtil.setStpLogic(originalLogic);
    }

    @Test
    @DisplayName("登出：吊销当前 Token 并消费刷新凭证")
    void logout_revokes_current_token_and_refresh_credential() {
        UserMapper userMapper = mock(UserMapper.class);
        AuthSessionService sessions = mock(AuthSessionService.class);
        AuthServiceImpl service = new AuthServiceImpl(
                mock(VerificationCodeService.class), userMapper, mock(BCryptPasswordEncoder.class),
                sessions, mock(AuthAbuseGuard.class), JWT_SECRET);

        SaTokenContextMockUtil.setMockContext(() -> {
            StpUtil.login(7L);
            String token = StpUtil.getTokenValue();
            service.logout();
            assertNull(StpUtil.getLoginIdByToken(token), "登出后旧 Token 应失效");
            verify(sessions).consumeToken(token, 7L);
        });
    }

    @Test
    @DisplayName("并发刷新：同一 Token 未抢到互斥锁时拒绝（42901）")
    void refresh_concurrent_lock_rejected() {
        UserMapper userMapper = mock(UserMapper.class);
        AuthSessionService sessions = mock(AuthSessionService.class);
        AuthServiceImpl service = new AuthServiceImpl(
                mock(VerificationCodeService.class), userMapper, mock(BCryptPasswordEncoder.class),
                sessions, mock(AuthAbuseGuard.class), JWT_SECRET);
        when(sessions.tryAcquireRefreshLock(anyString())).thenReturn(false);

        SaTokenContextMockUtil.setMockContext(() -> {
            StpUtil.login(7L);
            BusinessException ex = assertThrows(BusinessException.class, service::refreshToken);
            assertEquals(42901, ex.getCode());
        });
        verify(sessions, never()).recordToken(anyString(), anyLong());
    }

    @Test
    @DisplayName("改密后吊销该账号全部 Token 并清除刷新凭证")
    void change_password_revokes_all_sessions() {
        UserMapper userMapper = mock(UserMapper.class);
        AuthSessionService sessions = mock(AuthSessionService.class);
        BCryptPasswordEncoder encoder = mock(BCryptPasswordEncoder.class);
        AuthServiceImpl service = new AuthServiceImpl(
                mock(VerificationCodeService.class), userMapper, encoder, sessions, mock(AuthAbuseGuard.class), JWT_SECRET);

        User user = activeUser(7L);
        user.setPasswordHash("old-hash");
        when(userMapper.selectOne(any())).thenReturn(user);
        when(encoder.matches(eq("old-pass"), eq("old-hash"))).thenReturn(true);
        when(encoder.encode(anyString())).thenReturn("new-hash");

        ChangePasswordRequest request = new ChangePasswordRequest();
        request.setOldPassword("old-pass");
        request.setNewPassword("new-pass");

        SaTokenContextMockUtil.setMockContext(() -> {
            StpUtil.login(7L);
            String token = StpUtil.getTokenValue();
            service.changePassword(request);
            assertNull(StpUtil.getLoginIdByToken(token), "改密后旧 Token 应失效");
        });
        verify(sessions).revokeAllForUser(7L);
        verify(sessions, never()).recordToken(anyString(), anyLong());
    }

    @Test
    @DisplayName("注销账号后吊销该账号全部 Token 并清除刷新凭证")
    void delete_account_revokes_all_sessions() {
        UserMapper userMapper = mock(UserMapper.class);
        AuthSessionService sessions = mock(AuthSessionService.class);
        AuthServiceImpl service = new AuthServiceImpl(
                mock(VerificationCodeService.class), userMapper, mock(BCryptPasswordEncoder.class),
                sessions, mock(AuthAbuseGuard.class), JWT_SECRET);

        when(userMapper.selectOne(any())).thenReturn(activeUser(9L));

        SaTokenContextMockUtil.setMockContext(() -> {
            StpUtil.login(9L);
            String token = StpUtil.getTokenValue();
            service.deleteAccount();
            assertNull(StpUtil.getLoginIdByToken(token), "注销后旧 Token 应失效");
        });
        verify(sessions).revokeAllForUser(9L);
    }

    @Test
    @DisplayName("有效登录态刷新：轮换旧 Token 并为新 Token 记录刷新凭证")
    void refresh_rotates_valid_token() {
        UserMapper userMapper = mock(UserMapper.class);
        AuthSessionService sessions = mock(AuthSessionService.class);
        AuthServiceImpl service = new AuthServiceImpl(
                mock(VerificationCodeService.class), userMapper, mock(BCryptPasswordEncoder.class),
                sessions, mock(AuthAbuseGuard.class), JWT_SECRET);
        when(userMapper.selectOne(any())).thenReturn(activeUser(7L));
        when(sessions.tryAcquireRefreshLock(anyString())).thenReturn(true);

        SaTokenContextMockUtil.setMockContext(() -> {
            StpUtil.login(7L);
            String oldToken = StpUtil.getTokenValue();
            TokenData data = service.refreshToken();
            assertNotNull(data.getToken());
            assertNotEquals(oldToken, data.getToken());
            verify(sessions).consumeToken(oldToken, 7L);
            verify(sessions).recordToken(data.getToken(), 7L);
            assertNull(StpUtil.getLoginIdByToken(oldToken), "刷新后旧 Token 应失效");
        });
    }

    @Test
    @DisplayName("服务端会话过期后：宽限期刷新凭证有效则允许换取新 Token")
    void refresh_after_expiry_uses_grace_record() {
        UserMapper userMapper = mock(UserMapper.class);
        AuthSessionService sessions = mock(AuthSessionService.class);
        AuthServiceImpl service = new AuthServiceImpl(
                mock(VerificationCodeService.class), userMapper, mock(BCryptPasswordEncoder.class),
                sessions, mock(AuthAbuseGuard.class), JWT_SECRET);
        when(userMapper.selectOne(any())).thenReturn(activeUser(7L));
        when(sessions.tryAcquireRefreshLock(anyString())).thenReturn(true);

        SaTokenContextMockUtil.setMockContext(() -> {
            StpUtil.login(7L);
            String expiredToken = StpUtil.getTokenValue();
            // 模拟服务端会话过期：移除 token -> loginId 映射
            StpUtil.logoutByTokenValue(expiredToken);
            assertNull(StpUtil.getLoginIdByToken(expiredToken));
            when(sessions.isRefreshable(expiredToken, 7L)).thenReturn(true);

            TokenData data = service.refreshToken();
            assertNotEquals(expiredToken, data.getToken());
            verify(sessions).consumeToken(expiredToken, 7L);
            verify(sessions).recordToken(data.getToken(), 7L);
        });
    }

    @Test
    @DisplayName("服务端会话过期且无刷新凭证：拒绝刷新（40101）")
    void refresh_after_expiry_without_grace_record_is_rejected() {
        UserMapper userMapper = mock(UserMapper.class);
        AuthSessionService sessions = mock(AuthSessionService.class);
        AuthServiceImpl service = new AuthServiceImpl(
                mock(VerificationCodeService.class), userMapper, mock(BCryptPasswordEncoder.class),
                sessions, mock(AuthAbuseGuard.class), JWT_SECRET);
        when(userMapper.selectOne(any())).thenReturn(activeUser(7L));
        when(sessions.tryAcquireRefreshLock(anyString())).thenReturn(true);

        SaTokenContextMockUtil.setMockContext(() -> {
            StpUtil.login(7L);
            String expiredToken = StpUtil.getTokenValue();
            StpUtil.logoutByTokenValue(expiredToken);
            when(sessions.isRefreshable(expiredToken, 7L)).thenReturn(false);

            BusinessException ex = assertThrows(BusinessException.class, service::refreshToken);
            assertEquals(40101, ex.getCode());
        });
    }

    @Test
    @DisplayName("被禁用账号不可刷新 Token")
    void refresh_rejects_disabled_user() {
        UserMapper userMapper = mock(UserMapper.class);
        AuthSessionService sessions = mock(AuthSessionService.class);
        AuthServiceImpl service = new AuthServiceImpl(
                mock(VerificationCodeService.class), userMapper, mock(BCryptPasswordEncoder.class),
                sessions, mock(AuthAbuseGuard.class), JWT_SECRET);
        User disabled = activeUser(7L);
        disabled.setStatus(0);
        when(userMapper.selectOne(any())).thenReturn(disabled);
        when(sessions.tryAcquireRefreshLock(anyString())).thenReturn(true);

        SaTokenContextMockUtil.setMockContext(() -> {
            StpUtil.login(7L);
            BusinessException ex = assertThrows(BusinessException.class, service::refreshToken);
            assertEquals(40101, ex.getCode());
        });
        verify(sessions).revokeAllForUser(7L);
    }

    private static User activeUser(long id) {
        User user = new User();
        user.setId(id);
        user.setStatus(1);
        user.setIsDeleted(false);
        return user;
    }
}
