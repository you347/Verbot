package com.verbot.common.web;

import com.verbot.common.api.ApiResponse;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import java.time.LocalDateTime;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * 健康检查接口。
 *
 * <p>用途：供 {@code scripts/dev.ps1} 端口检查与联调自检使用
 * （{@code README.md} 验证清单要求访问 {@code http://localhost:8080/health}）。</p>
 *
 * <p>依据契约：{@code doc/架构决策记录.md §三 服务拓扑}；{@code README.md} 验证清单。</p>
 *
 * <p>说明：本接口免鉴权（已在 {@link com.verbot.common.config.SaTokenConfig} 放行）。
 * 只回显服务名/端口/时间等非敏感信息，绝不探测或回显数据库、Redis、密钥状态。</p>
 */
@RestController
public class HealthController {

    private final String applicationName;
    private final String serverPort;

    public HealthController(@Value("${spring.application.name:verbot-backend}") String applicationName,
                            @Value("${server.port:8080}") String serverPort) {
        this.applicationName = applicationName;
        this.serverPort = serverPort;
    }

    @GetMapping("/health")
    public ApiResponse<Map<String, Object>> health() {
        Map<String, Object> data = new LinkedHashMap<>();
        data.put("service", applicationName);
        data.put("port", serverPort);
        data.put("status", "UP");
        data.put("timestamp", LocalDateTime.now());
        return ApiResponse.ok(data);
    }
}