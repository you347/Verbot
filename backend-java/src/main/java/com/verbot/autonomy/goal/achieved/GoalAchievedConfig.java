package com.verbot.autonomy.goal.achieved;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * 基线修复（非 CLC-R1 产品逻辑）：P2-01 的 {@link GoalAchievedEvaluator} 是纯函数类，
 * 没有注册为 Spring Bean，而 {@link GoalAchievedService} 的构造器依赖它，导致完整
 * Spring 上下文无法启动。此配置只补一个无状态 Bean，不改 evaluator/服务行为。
 */
@Configuration
public class GoalAchievedConfig {

    @Bean
    public GoalAchievedEvaluator goalAchievedEvaluator() {
        return new GoalAchievedEvaluator();
    }
}
