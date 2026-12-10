package com.verbot.integration.dto;

/**
 * 单个外部生态的连接状态。
 *
 * @param configured 配置是否齐全（token/base_url）
 * @param reachable  是否实际可达
 * @param detail     可读说明（不包含密钥）
 */
public record IntegrationTargetStatus(
        Boolean configured,
        Boolean reachable,
        String detail) {

    public static IntegrationTargetStatus unreachable(String detail) {
        return new IntegrationTargetStatus(false, false, detail);
    }
}
