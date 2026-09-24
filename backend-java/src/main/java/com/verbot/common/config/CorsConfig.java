package com.verbot.common.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.servlet.config.annotation.CorsRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

/**
 * 跨域（CORS）配置。
 *
 * <p>用途：仅放行前端开发服务器来源，支撑 {@code Vue(:5173) --HTTP--> Java(:8080)} 的数据流。</p>
 *
 * <p>依据契约：{@code scaffold_spec.md §1 架构与端口}（前端固定 5173）、
 * {@code README.md}「前端跨端口请求被拦」说明。</p>
 *
 * <p>安全说明：生产环境须把 {@code verbot.cors.allowed-origins} 收敛为真实前端域名，
 * 严禁使用 {@code *} 通配并同时放行凭据。</p>
 */
@Configuration
public class CorsConfig implements WebMvcConfigurer {

    /** 允许的来源列表，逗号分隔；默认来自 application.yml。 */
    private final String allowedOrigins;

    public CorsConfig(@Value("${verbot.cors.allowed-origins:http://localhost:5173}") String allowedOrigins) {
        this.allowedOrigins = allowedOrigins;
    }

    @Override
    public void addCorsMappings(CorsRegistry registry) {
        registry.addMapping("/api/**")
                .allowedOrigins(splitOrigins())
                .allowedMethods("GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS")
                .allowedHeaders("*")
                // User 侧鉴权走 Authorization: Bearer <JWT>
                .exposedHeaders("Authorization")
                .allowCredentials(true)
                .maxAge(3600);
    }

    private String[] splitOrigins() {
        return allowedOrigins.split("\\s*,\\s*");
    }
}