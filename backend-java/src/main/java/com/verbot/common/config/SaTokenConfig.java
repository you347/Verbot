package com.verbot.common.config;

import cn.dev33.satoken.interceptor.SaInterceptor;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.context.annotation.Configuration;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

/**
 * Sa-Token 认证配置（用户侧 JWT 通道）。
 *
 * <p>用途：对 {@code /api/v1/**} 的用户侧接口统一做登录校验
 * （请求头 {@code Authorization: Bearer <JWT>}，Token 有效期 2 小时）。</p>
 *
 * <p>依据契约：{@code doc/架构决策记录.md §八（D1：用户侧 JWT 与回调 X-Internal-Key 两条通道彻底分离）}、
 * {@code contracts/openapi/java-api.yaml} securityScheme {@code bearerAuth}。</p>
 *
 * <p>通道分离：内部回调 {@code /api/v1/callback/**} 不走本拦截器，
 * 而是由 {@link InternalKeyConfig} 注册的 X-Internal-Key 拦截器单独校验。</p>
 */
@Configuration
public class SaTokenConfig implements WebMvcConfigurer {

    @Override
    public void addInterceptors(InterceptorRegistry registry) {
        registry.addInterceptor(new SaInterceptor(handle -> StpUtil.checkLogin()))
                // 用户侧接口统一鉴权
                .addPathPatterns("/api/v1/**")
                // 放行：认证类接口（登录/注册/验证码等本身免登录）
                .excludePathPatterns("/api/v1/auth/**")
                // 放行：内部回调（由 X-Internal-Key 拦截器负责）
                .excludePathPatterns("/api/v1/callback/**")
                // 放行：健康检查与接口文档
                .excludePathPatterns("/health")
                .excludePathPatterns("/v3/api-docs/**")
                .excludePathPatterns("/swagger-ui/**")
                .excludePathPatterns("/swagger-ui.html");
    }
}