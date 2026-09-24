package com.verbot.common.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.data.redis.connection.RedisConnectionFactory;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.data.redis.serializer.StringRedisSerializer;

/**
 * Redis 配置。
 *
 * <p>用途：Agent 实时状态与任务进度的读取通道。按架构决策，<b>Redis 中的实时状态由 Python 写入、
 * Java 只读</b>（Java 不提供 WebSocket，实时推送由 Python 直连前端）。</p>
 *
 * <p>依据契约：{@code scaffold_spec.md §1 数据流}、{@code doc/架构决策记录.md D2/D6}；
 * Redis 键规范（snake_case + 冒号分层，如 {@code agent:status:{user_id}:{agent_id}}）
 * 见 {@code database/schema.sql} 第十节备注。</p>
 *
 * <p>序列化说明：键与值统一使用 {@link StringRedisSerializer}（纯文本 Redis 协议），
 * 与 Python 端（redis-py / 字符串/Hash 命令）保持互操作，避免 Java/Python 序列化格式不一致。</p>
 */
@Configuration
public class RedisConfig {

    /**
     * 通用字符串 RedisTemplate。
     *
     * <p>用于读取 {@code agent:status:*}、{@code task:progress:*} 等 Hash 结构
     * （对应契约 GET /api/v1/agents/status 的实时状态查询）。</p>
     */
    @Bean
    public RedisTemplate<String, String> verbotRedisTemplate(RedisConnectionFactory connectionFactory) {
        RedisTemplate<String, String> template = new RedisTemplate<>();
        template.setConnectionFactory(connectionFactory);

        StringRedisSerializer serializer = new StringRedisSerializer();
        template.setKeySerializer(serializer);
        template.setHashKeySerializer(serializer);
        template.setValueSerializer(serializer);
        template.setHashValueSerializer(serializer);
        template.afterPropertiesSet();
        return template;
    }
}