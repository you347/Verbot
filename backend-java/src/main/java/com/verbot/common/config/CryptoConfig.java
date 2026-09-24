package com.verbot.common.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;

/**
 * 密码学工具配置。
 *
 * <p>用途：提供密码哈希器。安全基线要求 <b>密码使用 BCrypt（cost=10）</b>，
 * 禁止明文或可逆加密存储。</p>
 *
 * <p>依据契约：{@code scaffold_spec.md §10.2 安全基线}；
 * {@code database/schema.sql} users.password_hash 列注释（BCrypt cost=10）。</p>
 *
 * <p>说明：仅引入 {@code spring-security-crypto} 的 BCrypt 实现，不引入 Spring Security
 * 过滤器链，以免与 Sa-Token 的鉴权体系冲突。</p>
 *
 * <p>TODO(P1)：API Key 的 AES-256-GCM 加解密工具（{@code verbot.common.util} 下新增）待实现；
 * 其主密钥同样必须从环境变量注入。</p>
 */
@Configuration
public class CryptoConfig {

    /** BCrypt cost=10（BCrypt 强度因子）。 */
    private static final int BCRYPT_STRENGTH = 10;

    @Bean
    public BCryptPasswordEncoder bcryptPasswordEncoder() {
        return new BCryptPasswordEncoder(BCRYPT_STRENGTH);
    }
}