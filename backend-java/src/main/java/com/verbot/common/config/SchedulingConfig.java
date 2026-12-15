package com.verbot.common.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.TaskScheduler;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.concurrent.ThreadPoolTaskScheduler;

/**
 * 开启 Spring 定时调度（定时任务模块依赖）。
 *
 * <p>单独一个配置类而不是把 {@code @EnableScheduling} 塞在启动类上：
 * 调度是一项独立能力，将来若要换成分布式调度，只需替换这一处。</p>
 *
 * <p>使用有界线程池而非默认单线程调度器，避免个别耗时扫描任务阻塞其他定时任务。</p>
 */
@Configuration
@EnableScheduling
public class SchedulingConfig {

    @Bean
    public TaskScheduler taskScheduler(
            @Value("${verbot.scheduling.pool-size:4}") int poolSize) {
        ThreadPoolTaskScheduler scheduler = new ThreadPoolTaskScheduler();
        scheduler.setPoolSize(Math.max(1, poolSize));
        scheduler.setThreadNamePrefix("verbot-sched-");
        scheduler.setWaitForTasksToCompleteOnShutdown(true);
        scheduler.setAwaitTerminationSeconds(15);
        scheduler.initialize();
        return scheduler;
    }
}
