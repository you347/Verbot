package com.verbot.common.crash;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.security.ClientIpResolver;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

import java.util.ArrayDeque;
import java.util.Deque;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/**
 * 前端崩溃上报入口（{@code POST /api/v1/telemetry/crash}）。
 *
 * <p>免登录（登录页崩溃也要能上报）、按 IP 轻量限流（60 次/分钟）、请求体大小受 DTO 校验约束；
 * 服务端统一脱敏并写本地崩溃包，配置远端 URL 时异步转发。响应只返回 report_id。</p>
 */
@RestController
public class CrashReportController {

    private static final int MAX_PER_MINUTE = 60;

    private final CrashReportService crashReportService;

    private final ClientIpResolver clientIpResolver;

    private final ConcurrentHashMap<String, Deque<Long>> hits = new ConcurrentHashMap<>();

    public CrashReportController(CrashReportService crashReportService,
                                 ClientIpResolver clientIpResolver) {
        this.crashReportService = crashReportService;
        this.clientIpResolver = clientIpResolver;
    }

    @PostMapping("/api/v1/telemetry/crash")
    public ApiResponse<Map<String, Object>> report(@Valid @RequestBody CrashReportRequest request,
                                                   HttpServletRequest httpRequest) {
        String ip = clientIpResolver.resolve(httpRequest);
        if (!allow(ip)) {
            throw new BusinessException(ResultCode.TOO_MANY_REQUESTS);
        }
        String source = request.source() == null || request.source().isBlank()
                ? "frontend" : request.source().trim();
        Map<String, Object> context = new LinkedHashMap<>();
        if (request.route() != null) {
            context.put("route", request.route());
        }
        if (request.user_agent() != null) {
            context.put("user_agent", request.user_agent());
        }
        if (request.app_version() != null) {
            context.put("app_version", request.app_version());
        }
        String kind = "frontend_error";
        if (source.toLowerCase().contains("vue")) {
            kind = "vue_error";
        } else if (source.toLowerCase().contains("unhandled")) {
            kind = "unhandled_rejection";
        }
        String reportId = crashReportService.record(
                "frontend", kind, request.message(), request.stack(), context);
        Map<String, Object> data = new LinkedHashMap<>();
        data.put("report_id", reportId);
        return ApiResponse.ok(data);
    }

    private boolean allow(String ip) {
        long now = System.currentTimeMillis();
        if (hits.size() > 2048) {
            hits.clear();
        }
        Deque<Long> queue = hits.computeIfAbsent(ip == null ? "unknown" : ip,
                key -> new ArrayDeque<>());
        synchronized (queue) {
            while (!queue.isEmpty() && now - queue.peekFirst() > 60_000L) {
                queue.pollFirst();
            }
            if (queue.size() >= MAX_PER_MINUTE) {
                return false;
            }
            queue.addLast(now);
            return true;
        }
    }
}
