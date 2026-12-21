package com.verbot.common.crash;

import jakarta.annotation.PostConstruct;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.util.Map;

/**
 * 安装 JVM 默认未捕获异常处理器：后台线程崩溃写入本地崩溃包（+ 可选远端），
 * 随后继续调用原有处理器，保持控制台输出不变。
 */
@Component
public class CrashReportHooks {

    private static final Logger log = LoggerFactory.getLogger(CrashReportHooks.class);

    private final CrashReportService crashReportService;

    public CrashReportHooks(CrashReportService crashReportService) {
        this.crashReportService = crashReportService;
    }

    @PostConstruct
    public void install() {
        try {
            Thread.UncaughtExceptionHandler previous = Thread.getDefaultUncaughtExceptionHandler();
            Thread.setDefaultUncaughtExceptionHandler((thread, error) -> {
                try {
                    crashReportService.record(
                            "java-thread",
                            "uncaught_exception",
                            error,
                            Map.of("thread", thread.getName()));
                } catch (Exception ignored) {
                    // 崩溃上报旁路不得再次抛出
                }
                if (previous != null) {
                    previous.uncaughtException(thread, error);
                } else {
                    log.error("线程未捕获异常：thread={}", thread.getName(), error);
                }
            });
        } catch (Exception e) {
            log.debug("安装 JVM 崩溃上报钩子失败：{}", e.getClass().getSimpleName());
        }
    }
}
