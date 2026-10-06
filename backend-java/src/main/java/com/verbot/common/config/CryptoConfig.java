package com.verbot.common.config;

import com.verbot.common.util.AesUtils;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.util.StringUtils;

/**
 * 密码学工具配置。
 *
 * <p>用途：提供密码哈希器与 API Key 加解密器。安全基线要求 <b>密码使用 BCrypt（cost=10）</b>，
 * 禁止明文或可逆加密存储；<b>API Key 使用 AES-256-GCM</b> 加密后落库。</p>
 *
 * <p>依据契约：{@code doc/安全沙箱设计.md §五（API Key 安全策略）}；
 * {@code database/schema.sql} users.password_hash 列注释（BCrypt cost=10）、
 * api_keys.encrypted_key 列注释（AES-256-GCM）。</p>
 *
 * <p>说明：仅引入 {@code spring-security-crypto} 的 BCrypt 实现，不引入 Spring Security
 * 过滤器链，以免与 Sa-Token 的鉴权体系冲突。</p>
 *
 * <p>主密钥注入：按《安全沙箱设计》§五「密钥来自 {@code ${API_KEY_SECRET}}」，
 * 优先读取环境变量 {@code API_KEY_SECRET}；兼容备用名 {@code VERBOT_API_KEY_AES_KEY}。
 * 两者皆为空时 Bean 仍可创建（未配置状态），仅在实际加解密时抛业务异常，
 * 以免因本地未注入密钥而阻断服务启动。密钥绝不出现在源码、yml 或日志中。</p>
 */
@Configuration
public class CryptoConfig {

    /** BCrypt cost=10（BCrypt 强度因子）。 */
    private static final int BCRYPT_STRENGTH = 10;

    @Bean
    public BCryptPasswordEncoder bcryptPasswordEncoder() {
        return new BCryptPasswordEncoder(BCRYPT_STRENGTH);
    }

    /**
     * API Key 加解密器（AES-256-GCM）。
     *
     * @param apiKeySecret       文档约定的环境变量 {@code API_KEY_SECRET}（64 位 hex 或 Base64）
     * @param apiKeySecretAlt    备用环境变量 {@code VERBOT_API_KEY_AES_KEY}（当上者为空时使用）
     */
    @Bean
    public AesUtils aesUtils(@Value("${API_KEY_SECRET:}") String apiKeySecret,
                             @Value("${VERBOT_API_KEY_AES_KEY:}") String apiKeySecretAlt) {
        String keyMaterial = StringUtils.hasText(apiKeySecret) ? apiKeySecret : apiKeySecretAlt;
        return new AesUtils(keyMaterial);
    }
}