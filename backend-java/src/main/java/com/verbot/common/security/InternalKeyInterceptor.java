package com.verbot.common.security;

import com.verbot.common.api.ResultCode;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.MediaType;
import org.springframework.util.StringUtils;
import org.springframework.web.servlet.HandlerInterceptor;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

/**
 * 内部回调鉴权拦截器（X-Internal-Key 通道）。
 *
 * <p>用途：校验 Python -> Java 回调请求头 {@code X-Internal-Key} 是否为约定的共享密钥，
 * 仅作用于 {@code /api/v1/callback/**}（由 {@link com.verbot.common.config.InternalKeyConfig} 注册）。</p>
 *
 * <p>依据契约：{@code doc/架构决策记录.md §八（D1：用户侧 JWT 与回调 X-Internal-Key 两条通道彻底分离）}，
 * {@code contracts/openapi/java-api.yaml} securityScheme {@code internalKey}（ADR R1/D1）。</p>
 *
 * <p>安全说明：</p>
 * <ul>
 *   <li>密钥只从配置/环境变量读取（{@code verbot.internal-key}），不硬编码；</li>
 *   <li>密钥为空时一律拒绝访问（安全优先），并在服务端日志给出配置提示；</li>
 *   <li>使用常量时间比较（{@link MessageDigest#isEqual}）降低时序侧信道风险；</li>
 *   <li>日志绝不打印密钥明文。</li>
 * </ul>
 */
public class InternalKeyInterceptor implements HandlerInterceptor {

    private static final Logger log = LoggerFactory.getLogger(InternalKeyInterceptor.class);

    /** 回调请求头名称（契约冻结，不得改名）。 */
    public static final String INTERNAL_KEY_HEADER = "X-Internal-Key";

    private final String expectedKey;

    /** 记录一次「密钥未配置」的提示，避免每次请求刷屏。 */
    private volatile boolean blankKeyWarned = false;

    public InternalKeyInterceptor(String expectedKey) {
        this.expectedKey = expectedKey;
    }

    @Override
    public boolean preHandle(HttpServletRequest request, HttpServletResponse response, Object handler)
            throws Exception {
        if (!StringUtils.hasText(expectedKey)) {
            if (!blankKeyWarned) {
                blankKeyWarned = true;
                log.error("verbot.internal-key 未配置，所有 /api/v1/callback/** 与 /api/v1/internal/** 请求将被拒绝。"
                        + "请通过环境变量 VERBOT_INTERNAL_KEY 注入共享密钥。");
            }
            writeUnauthorized(response);
            return false;
        }

        String providedKey = request.getHeader(INTERNAL_KEY_HEADER);
        if (!StringUtils.hasText(providedKey) || !constantTimeEquals(expectedKey, providedKey)) {
            log.warn("内部回调鉴权失败: {} {} (header {} 缺失或不匹配)",
                    request.getMethod(), request.getRequestURI(), INTERNAL_KEY_HEADER);
            writeUnauthorized(response);
            return false;
        }
        return true;
    }

    private boolean constantTimeEquals(String expected, String actual) {
        return MessageDigest.isEqual(
                expected.getBytes(StandardCharsets.UTF_8),
                actual.getBytes(StandardCharsets.UTF_8));
    }

    /** 直接回写统一响应体，避免异常处理器参与导致状态码语义偏差。 */
    private void writeUnauthorized(HttpServletResponse response) throws Exception {
        response.setStatus(HttpServletResponse.SC_UNAUTHORIZED);
        response.setContentType(MediaType.APPLICATION_JSON_VALUE);
        response.setCharacterEncoding(StandardCharsets.UTF_8.name());
        String body = String.format("{\"code\":%d,\"message\":\"%s\"}",
                ResultCode.UNAUTHORIZED.getCode(), ResultCode.UNAUTHORIZED.getMessage());
        response.getWriter().write(body);
    }
}