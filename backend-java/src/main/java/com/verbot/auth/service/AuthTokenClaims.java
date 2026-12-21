package com.verbot.auth.service;

import cn.dev33.satoken.stp.parameter.SaLoginParameter;

import java.time.Instant;

/**
 * 用户侧 JWT 签发参数（#1 安全修复：把 {@code exp} 写入 JWT 载荷）。
 *
 * <p>Sa-Token {@code StpLogicJwtForSimple} 默认只写 {@code loginType/loginId/rnStr}，
 * 不写 {@code exp}；Python 语音通道因此无法判断过期。这里通过
 * {@link SaLoginParameter#setExtra(String, Object)} 把 Java 侧同一 2 小时超时对应的
 * Unix 秒级过期时间写入载荷，供 Python 侧 fail-closed 校验（缺失即拒绝）。</p>
 *
 * <p>说明：该 {@code exp} 只是令牌自身的过期声明；登出/改密/禁用等即时吊销状态由
 * {@code /api/v1/internal/auth/introspect} 回查 Sa-Token 服务端会话与用户状态。</p>
 */
public final class AuthTokenClaims {

    public static final String EXP_CLAIM = "exp";

    /** 与契约 {@code expires_in=7200} 及 {@code sa-token.timeout} 保持一致（秒）。 */
    public static final long TOKEN_TIMEOUT_SECONDS = 7200L;

    private AuthTokenClaims() {
    }

    public static SaLoginParameter loginParameter() {
        return loginParameter(Instant.now().getEpochSecond());
    }

    public static SaLoginParameter loginParameter(long nowEpochSeconds) {
        return SaLoginParameter.create()
                .setExtra(EXP_CLAIM, nowEpochSeconds + TOKEN_TIMEOUT_SECONDS);
    }
}
