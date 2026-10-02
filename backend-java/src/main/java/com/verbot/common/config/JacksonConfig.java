package com.verbot.common.config;

import org.springframework.boot.jackson.autoconfigure.JsonMapperBuilderCustomizer;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import tools.jackson.databind.PropertyNamingStrategies;

/**
 * Jackson 序列化配置 —— 全局 snake_case。
 *
 * <p>用途：Java 实体/DTO 字段一律保持 camelCase（硬约束），对外 JSON 由 Jackson
 * 全局映射为 snake_case（如类内 {@code agentId} → 对外 {@code agent_id}）。</p>
 *
 * <p>依据契约：{@code doc/架构决策记录.md §7 命名规范（D5）}、
 * {@code contracts/openapi/java-api.yaml} 文档 1.6 字段命名约定。</p>
 *
 * <p>版本背景：Spring Boot 4 默认使用 <b>Jackson 3</b>（包名 {@code tools.jackson.*}），
 * 其定制入口为 {@code org.springframework.boot.jackson.autoconfigure.JsonMapperBuilderCustomizer}
 * （Spring Boot 4 新增，取代 Jackson 2 时代的 {@code Jackson2ObjectMapperBuilderCustomizer}）。</p>
 *
 * <p><b>双保险</b>：snake_case 同时由 {@code application.yml} 的
 * {@code spring.jackson.property-naming-strategy: SNAKE_CASE} 声明式保证。
 * 若联调时 Jackson 3 的 Builder API 名称有变，本 Bean 可直接删除——yml 配置依然生效。</p>
 */
@Configuration
public class JacksonConfig {

    /**
     * 将全局属性命名策略设为 SNAKE_CASE（与 yml 配置等价，二者取其一即可生效）。
     *
     * <p>TODO(P1)：若出现个别字段需保留原名的场景，使用 {@code @JsonProperty} 局部覆盖，
     * 不要改为全局 camelCase。</p>
     */
    @Bean
    public JsonMapperBuilderCustomizer jacksonSnakeCaseCustomizer() {
        return builder -> builder.propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE);
    }
}