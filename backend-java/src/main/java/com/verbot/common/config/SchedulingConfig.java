package com.verbot.common.config;

import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableScheduling;

/**
 * 开启 Spring 定时调度（定时任务模块依赖）。
 *
 * <p>单独一个配置类而不是把 {@code @EnableScheduling} 塞在启动类上：
 * 调度是一项独立能力，将来若要换成分布式调度，只需替换这一处。</p>
 */
@Configuration
@EnableScheduling
public class SchedulingConfig {
}
