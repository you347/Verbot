package com.verbot.common.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.web.servlet.FilterRegistrationBean;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.Ordered;
import org.springframework.web.cors.CorsConfiguration;
import org.springframework.web.cors.UrlBasedCorsConfigurationSource;
import org.springframework.web.filter.CorsFilter;

import java.util.Arrays;
import java.util.List;

/**
 * 跨域（CORS）配置。
 *
 * <p>用途：放行前端开发服务器来源，支撑 {@code Vue(:5173) --HTTP--> Java(:8080)} 的数据流。</p>
 *
 * <p>依据契约：{@code doc/架构决策记录.md §三 服务拓扑}（前端固定 5173）、
 * {@code README.md}「前端跨端口请求被拦」说明。</p>
 *
 * <p><b>实现方式（重要）</b>：采用 <b>Filter 级</b> {@link CorsFilter}（注册为最高优先级），
 * 而非 {@code WebMvcConfigurer#addCorsMappings}。原因：预检 {@code OPTIONS} 请求必须在
 * 进入 DispatcherServlet / Sa-Token 拦截器<b>之前</b>被短路应答；若走 MVC 层，
 * 预检会落到 {@code SaInterceptor} 的登录校验上，被抛出的 NotLoginException 变成 500，
 * 导致浏览器所有跨源带 {@code Authorization} 的请求预检失败（{@code net::ERR_FAILED}）。</p>
 *
 * <p>安全说明：生产环境须把 {@code verbot.cors.allowed-origins} 收敛为真实前端域名，
 * 严禁使用 {@code *} 通配并同时放行凭据。</p>
 */
@Configuration
public class CorsConfig {

    /** 允许的来源列表，逗号分隔；默认来自 application.yml。 */
    private final String allowedOrigins;

    public CorsConfig(@Value("${verbot.cors.allowed-origins:http://localhost:5173}") String allowedOrigins) {
        this.allowedOrigins = allowedOrigins;
    }

    /**
     * 注册最高优先级的 {@link CorsFilter}。
     *
     * <p>预检请求由该过滤器在 Servlet 链最前端直接应答（返回 200 + CORS 头），
     * 不会进入 Sa-Token 鉴权；实际请求则统一附带 CORS 响应头后继续放行。</p>
     */
    @Bean
    public FilterRegistrationBean<CorsFilter> corsFilter() {
        CorsConfiguration config = new CorsConfiguration();
        config.setAllowedOrigins(splitOrigins());
        config.setAllowedMethods(List.of("GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"));
        config.setAllowedHeaders(List.of("*"));
        // User 侧鉴权走 Authorization: Bearer <JWT>
        config.setExposedHeaders(List.of("Authorization"));
        config.setAllowCredentials(true);
        config.setMaxAge(3600L);

        UrlBasedCorsConfigurationSource source = new UrlBasedCorsConfigurationSource();
        source.registerCorsConfiguration("/api/**", config);

        FilterRegistrationBean<CorsFilter> registration = new FilterRegistrationBean<>(new CorsFilter(source));
        registration.setOrder(Ordered.HIGHEST_PRECEDENCE);
        registration.addUrlPatterns("/*");
        return registration;
    }

    private List<String> splitOrigins() {
        return Arrays.stream(allowedOrigins.split("\\s*,\\s*")).filter(s -> !s.isBlank()).toList();
    }
}