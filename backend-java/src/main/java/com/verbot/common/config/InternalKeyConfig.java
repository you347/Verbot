package com.verbot.common.config;

import com.verbot.common.security.InternalKeyInterceptor;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Configuration;
import org.springframework.util.StringUtils;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

/**
 * X-Internal-Key 拦截器注册。
 *
 * <p>用途：把 {@link InternalKeyInterceptor} 挂载到 {@code /api/v1/callback/**} 与
 * {@code /api/v1/internal/**}，与 Sa-Token 的用户侧 JWT 通道彻底分离（两条鉴权通道互不干涉）。</p>
 *
 * <p>依据契约：{@code doc/架构决策记录.md §八（D1：回调统一收敛 + X-Internal-Key 鉴权）}、
 * {@code contracts/openapi/java-api.yaml} 第十五节「Python -> Java 回调接口汇总」。</p>
 */
@Configuration
public class InternalKeyConfig implements WebMvcConfigurer {

    /** 主密钥（兼容旧部署；域密钥未配置时作为两者兜底）。 */
    private final String internalKey;

    /** 内部命令域密钥（/api/v1/internal/**）；留空回退 internalKey。 */
    private final String internalTaskKey;

    /** 回调域密钥（/api/v1/callback/**）；留空回退 internalKey。 */
    private final String internalCallbackKey;

    public InternalKeyConfig(@Value("${verbot.internal-key:}") String internalKey,
                             @Value("${verbot.internal-task-key:}") String internalTaskKey,
                             @Value("${verbot.internal-callback-key:}") String internalCallbackKey) {
        this.internalKey = internalKey;
        this.internalTaskKey = internalTaskKey;
        this.internalCallbackKey = internalCallbackKey;
    }

    @Override
    public void addInterceptors(InterceptorRegistry registry) {
        // 安全加固 12.3：入站内部通道按域分钥；域钥配置后主钥不再万能
        String callbackKey = StringUtils.hasText(internalCallbackKey) ? internalCallbackKey : internalKey;
        String taskKey = StringUtils.hasText(internalTaskKey) ? internalTaskKey : internalKey;
        registry.addInterceptor(new InternalKeyInterceptor(callbackKey))
                .addPathPatterns("/api/v1/callback/**");
        registry.addInterceptor(new InternalKeyInterceptor(taskKey))
                .addPathPatterns("/api/v1/internal/**");
    }
}