package com.verbot.common.config;

import com.verbot.common.security.InternalKeyInterceptor;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Configuration;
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

    /** 回调共享密钥，来自环境变量 VERBOT_INTERNAL_KEY（默认空，空则拒绝全部回调）。 */
    private final String internalKey;

    public InternalKeyConfig(@Value("${verbot.internal-key:}") String internalKey) {
        this.internalKey = internalKey;
    }

    @Override
    public void addInterceptors(InterceptorRegistry registry) {
        registry.addInterceptor(new InternalKeyInterceptor(internalKey))
                .addPathPatterns("/api/v1/callback/**")
                .addPathPatterns("/api/v1/internal/**");
    }
}