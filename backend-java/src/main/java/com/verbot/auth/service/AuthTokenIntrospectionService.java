package com.verbot.auth.service;

import com.verbot.auth.entity.User;
import com.verbot.auth.mapper.UserMapper;

import cn.dev33.satoken.stp.StpUtil;

import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

/**
 * 登录态回查服务（#1 吊销状态回查）。
 *
 * <p>Python 侧本地验签 + exp 只能保证令牌未过期；登出、改密、重置、踢出会话、账号禁用
 * 等即时吊销由本服务回查 Sa-Token 服务端会话（Redis 存储）与用户状态确认。仅在
 * {@code /api/v1/internal/auth/introspect}（X-Internal-Key 内部通道）使用，不对外暴露。</p>
 */
@Service
public class AuthTokenIntrospectionService {

    private final UserMapper userMapper;

    public AuthTokenIntrospectionService(UserMapper userMapper) {
        this.userMapper = userMapper;
    }

    public boolean isActive(long userId, String token) {
        if (userId <= 0 || !StringUtils.hasText(token)) {
            return false;
        }
        try {
            Object loginId = StpUtil.getLoginIdByToken(token.trim());
            if (loginId == null) {
                return false;
            }
            long resolved;
            try {
                resolved = Long.parseLong(String.valueOf(loginId));
            } catch (NumberFormatException ex) {
                return false;
            }
            if (resolved != userId) {
                return false;
            }
        } catch (RuntimeException ex) {
            // 令牌非法 / 服务端会话不存在或已过期：统一按非活跃处理，不泄露细节
            return false;
        }
        User user = userMapper.selectById(userId);
        return user != null
                && !Boolean.TRUE.equals(user.getIsDeleted())
                && user.getStatus() != null
                && user.getStatus() == 1;
    }
}
