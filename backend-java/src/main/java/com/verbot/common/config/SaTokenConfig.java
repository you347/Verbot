package com.verbot.common.config;

import cn.dev33.satoken.dao.SaTokenDao;
import cn.dev33.satoken.dao.SaTokenDaoForRedisTemplate;
import cn.dev33.satoken.interceptor.SaInterceptor;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.data.redis.connection.RedisConnectionFactory;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;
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

    /**
     * 将 Sa-Token 会话存储切换为 Redis：登录态不再仅保存在 JVM 内存，
     * 应用重启或多实例部署时不会丢失，踢人/注销也能全局生效。
     */
    @Bean
    public SaTokenDao saTokenDao(RedisConnectionFactory connectionFactory) {
        SaTokenDaoForRedisTemplate dao = new SaTokenDaoForRedisTemplate();
        dao.init(connectionFactory);
        return dao;
    }

    @Override
    public void addInterceptors(InterceptorRegistry registry) {
        registry.addInterceptor(new SaInterceptor(handle -> {
                    // 防御性放行 CORS 预检（OPTIONS）：正常路径下预检已由 CorsConfig 的
                    // CorsFilter 在最前端短路应答；此处兜底，避免任何遗漏的 OPTIONS 请求
                    // 落入登录校验而抛 NotLoginException → 500。
                    ServletRequestAttributes attributes =
                            (ServletRequestAttributes) RequestContextHolder.getRequestAttributes();
                    if (attributes != null && "OPTIONS".equalsIgnoreCase(attributes.getRequest().getMethod())) {
                        return;
                    }
                    StpUtil.checkLogin();
                }))
                // 用户侧接口统一鉴权
                .addPathPatterns("/api/v1/**")
                // 放行：认证类接口（登录/注册/验证码等本身免登录）
                .excludePathPatterns("/api/v1/auth/**")
                // 放行：内部回调（由 X-Internal-Key 拦截器负责）
                .excludePathPatterns("/api/v1/callback/**")
                // 放行：内部命令通道（唤醒回落等，由 X-Internal-Key 拦截器负责）
                .excludePathPatterns("/api/v1/internal/**")
                // 放行：健康检查与接口文档
                .excludePathPatterns("/health")
                // 放行：工作区/站点公开渲染（iframe 无法带 Bearer；分别用 HMAC 票据与站点 token 鉴权）
                .excludePathPatterns("/api/v1/public-workspace/**")
                .excludePathPatterns("/api/v1/public-sites/**")
                .excludePathPatterns("/v3/api-docs/**")
                .excludePathPatterns("/swagger-ui/**")
                .excludePathPatterns("/swagger-ui.html");
    }
}