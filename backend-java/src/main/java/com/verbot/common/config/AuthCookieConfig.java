package com.verbot.common.config;

import com.verbot.common.security.AuthCookieFilter;
import com.verbot.common.security.AuthCookieService;

import org.springframework.boot.web.servlet.FilterRegistrationBean;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.Ordered;

/**
 * 注册 {@link AuthCookieFilter}：在 CORS Filter（HIGHEST_PRECEDENCE）之后、
 * 其余业务/鉴权过滤器之前执行，把 HttpOnly Cookie 提升为 Bearer 头并做 CSRF 校验。
 */
@Configuration
public class AuthCookieConfig {

    @Bean
    public FilterRegistrationBean<AuthCookieFilter> authCookieFilter(AuthCookieService cookieService) {
        FilterRegistrationBean<AuthCookieFilter> registration =
                new FilterRegistrationBean<>(new AuthCookieFilter(cookieService));
        registration.setOrder(Ordered.HIGHEST_PRECEDENCE + 10);
        registration.addUrlPatterns("/*");
        return registration;
    }
}
