package com.verbot.harness.recovery.execution;

import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityService;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * H3-02 资格评估器装配（执行层接线）。
 *
 * <p>评估器本身保持纯 POJO（H3-02 明确不加 {@code @Service}）；这里用 {@code @Bean}
 * 把它接到真实 {@link RecoveryEligibilityPorts}（JDBC + Python checkpoint 客户端），
 * 不改变评估逻辑与单测构造方式。</p>
 */
@Configuration
public class RecoveryEligibilityConfig {

    @Bean
    public RecoveryEligibilityService recoveryEligibilityService(
            RecoveryEligibilityPorts recoveryEligibilityPorts) {
        return new RecoveryEligibilityService(recoveryEligibilityPorts);
    }
}