package com.verbot.common.crash;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 前端崩溃上报请求体（{@code POST /api/v1/telemetry/crash}）。
 *
 * <p>只接收最小必要字段；服务端仍会再次脱敏、白名单过滤与截断。</p>
 */
public record CrashReportRequest(
        @NotBlank @Size(max = 500) String message,
        @Size(max = 4000) String stack,
        @Size(max = 32) String source,
        @Size(max = 200) String route,
        @Size(max = 300) String user_agent,
        @Size(max = 40) String app_version,
        @Size(max = 40) String occurred_at
) {
}
