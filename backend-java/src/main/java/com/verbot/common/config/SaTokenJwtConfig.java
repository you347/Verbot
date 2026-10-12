package com.verbot.common.config;

import cn.dev33.satoken.jwt.StpLogicJwtForSimple;
import cn.dev33.satoken.stp.StpLogic;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * Sa-Token JWT 模式配置。
 *
 * <p>背景：Python 侧 WebSocket 鉴权（{@code app/routers/ws.py}）在 T7 改为 fail-closed，
 * 要求以共享密钥（{@code JWT_SECRET}）校验三段式 HS256 JWT。而 Sa-Token 默认
 * {@code token-style=uuid} 签发的是单段 UUID，导致真实登录 token 无法通过 Python 校验
 * （握手 403）。此处将 tokens 的签发逻辑切换为 JWT，使 Java 签发、Python 可校验，
 * 满足 ADR §5「身份来源为 Java 已校验的 JWT」。
 *
 * <p>{@link StpLogicJwtForSimple}：token 为 JWT，同时保留 Sa-Token 的服务端 Session
 * 语义（登录态、踢人、续签等），是对既有行为改动最小的模式。
 */
@Configuration
public class SaTokenJwtConfig {

    @Bean
    public StpLogic stpLogicJwt() {
        return new StpLogicJwtForSimple();
    }
}