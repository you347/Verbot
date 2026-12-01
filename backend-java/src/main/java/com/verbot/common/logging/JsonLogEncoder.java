package com.verbot.common.logging;

import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.classic.spi.ThrowableProxyUtil;
import ch.qos.logback.core.encoder.EncoderBase;

import tools.jackson.databind.json.JsonMapper;

import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.regex.Pattern;

/**
 * Logback JSON Lines 编码器（W6，可选启用）。
 *
 * <p><b>为什么不用 logstash-encoder</b>：项目已依赖 Jackson 3（Spring Boot 4），
 * 直接用它序列化即可，不新增 Maven 依赖。</p>
 *
 * <p><b>固定字段（9 个，缺失一律空串）</b>：
 * {@code time} / {@code level} / {@code logger} / {@code message} /
 * {@code run_id} / {@code task_id} / {@code tool} / {@code event} / {@code exception}。
 * 关联字段从 MDC 读取（当前业务层未注入 MDC 时为 {@code ""}，不伪造值）。</p>
 *
 * <p><b>不输出的内容</b>：线程名、参数数组、MDC 全量、上下文属性等额外字段一律不写，
 * 避免把工具参数正文/密钥带进结构化日志；需要正文时走工具结果账本，不走日志。</p>
 *
 * <p><b>失败语义</b>：编码异常不抛出，返回一条固定兜底 JSON，绝不因日志序列化拖垮业务线程。</p>
 *
 * <p>启用方式：{@code --logging.config=classpath:logback-json.xml}；
 * 默认 {@code logback-spring.xml} 的可读文本格式保持不变。</p>
 */
public class JsonLogEncoder extends EncoderBase<ILoggingEvent> {

    /** 时间格式与 Java 文本日志/Python JSON 日志对齐：本地时区 ISO-8601（毫秒 + 偏移）。 */
    private static final DateTimeFormatter TIME_FORMAT =
            DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss.SSSXXX");

    private static final byte[] EMPTY = new byte[0];

    /** 内容级脱敏占位符：只替换敏感值，不改变 JSON 字段集合。 */
    private static final String REDACTED = "<redacted>";

    /**
     * {@code Authorization: Bearer/Basic <credential>}。
     *
     * <p>保留方案名（Bearer/Basic）便于排查，凭据整体替换。</p>
     */
    private static final Pattern AUTHORIZATION = Pattern.compile(
            "(?i)\\b(authorization\\s*[:=]\\s*(?:bearer|basic))\\s+"
                    + "(\"[^\"]*\"|'[^']*'|[^\\s,;]+)");

    /**
     * {@code token=... / ticket=... / password=... / api_key=...} 等键值对。
     *
     * <p>保留键名（诊断需要），值支持裸值、单引号、双引号三种形式；
     * 裸值在 {@code & , ;} 与引号处截断，避免吞掉同一行后续字段。</p>
     */
    private static final Pattern KEY_VALUE_SECRET = Pattern.compile(
            "(?i)\\b(token|ticket|password|passwd|pwd|api[_-]?key|apikey|secret|"
                    + "client[_-]?secret|access[_-]?token|refresh[_-]?token|auth[_-]?token)\\b"
                    + "(\"?\\s*[:=]\\s*)"
                    + "(\"[^\"]*\"|'[^']*'|[^\\s&,;\"']+)");

    /** Verbot 自有 API Key 前缀（{@code dmak_}）。 */
    private static final Pattern DMAK_KEY = Pattern.compile("\\bdmak_[A-Za-z0-9._-]+");

    /** OpenAI 风格密钥（{@code sk-...}）。 */
    private static final Pattern SK_KEY = Pattern.compile("\\bsk-[A-Za-z0-9_-]+");

    /** JWT：header.payload.signature（header 的 Base64URL 通常以 eyJ 开头）。 */
    private static final Pattern JWT = Pattern.compile(
            "\\beyJ[A-Za-z0-9_-]{8,}\\.[A-Za-z0-9_-]{8,}\\.[A-Za-z0-9_-]{8,}\\b");

    /** 长 hex（32 字符以上，覆盖 AES 密钥 / SHA-256 / HMAC 的常见十六进制形态）。 */
    private static final Pattern LONG_HEX = Pattern.compile("\\b[0-9a-fA-F]{32,}\\b");

    /**
     * 通用「密钥样式」长串：40 字符以上、仅由字母/数字/下划线/连字符组成，
     * 且同时含字母与数字（避免误伤长英文单词或纯数字）。
     */
    private static final Pattern LONG_KEY = Pattern.compile(
            "\\b(?=[A-Za-z0-9_-]{40,}\\b)(?=[A-Za-z0-9_-]*[0-9])(?=[A-Za-z0-9_-]*[A-Za-z])"
                    + "[A-Za-z0-9_-]{40,}\\b");

    /** 编码失败兜底行：字段集合与正常行一致，避免下游解析器遇到异构结构。 */
    private static final String FALLBACK_LINE = "{\"time\":\"\",\"level\":\"ERROR\","
            + "\"logger\":\"com.verbot.common.logging.JsonLogEncoder\","
            + "\"message\":\"log event encoding failed\",\"run_id\":\"\",\"task_id\":\"\","
            + "\"tool\":\"\",\"event\":\"\",\"exception\":\"\"}\n";

    /** Jackson 3 的 ObjectMapper 线程安全，可在多线程日志写入中复用。 */
    private final JsonMapper mapper = JsonMapper.builder().build();

    @Override
    public byte[] encode(ILoggingEvent event) {
        if (event == null) {
            return EMPTY;
        }
        try {
            Map<String, String> payload = toPayload(event);
            return (mapper.writeValueAsString(payload) + "\n").getBytes(StandardCharsets.UTF_8);
        } catch (RuntimeException ex) {
            // Jackson 3 的异常是 unchecked；编码失败只降级，不再向上抛（否则会打断业务线程）。
            return FALLBACK_LINE.getBytes(StandardCharsets.UTF_8);
        }
    }

    /** 固定 9 字段；所有值都是字符串，缺失为空串。 */
    private Map<String, String> toPayload(ILoggingEvent event) {
        Map<String, String> mdc = mdcOf(event);
        Map<String, String> payload = new LinkedHashMap<>(16);
        payload.put("time", formatTime(event.getTimeStamp()));
        payload.put("level", event.getLevel() == null ? "" : event.getLevel().toString());
        payload.put("logger", nullToEmpty(event.getLoggerName()));
        payload.put("message", redact(messageOf(event)));
        payload.put("run_id", mdcValue(mdc, "run_id"));
        payload.put("task_id", mdcValue(mdc, "task_id"));
        payload.put("tool", mdcValue(mdc, "tool"));
        payload.put("event", mdcValue(mdc, "event"));
        payload.put("exception", redact(exceptionOf(event)));
        return payload;
    }

    /**
     * 内容级脱敏：只处理正文（message / exception），字段结构保持不变。
     *
     * <p>顺序很重要：先处理 {@code key=value} 与 Authorization，再处理独立密钥形态，
     * 最后兜底长 hex / 长密钥样式，确保已替换的 {@code <redacted>} 不会被二次匹配。</p>
     */
    static String redact(String value) {
        if (value == null || value.isEmpty()) {
            return nullToEmpty(value);
        }
        String out = AUTHORIZATION.matcher(value).replaceAll("$1 " + REDACTED);
        out = KEY_VALUE_SECRET.matcher(out).replaceAll("$1$2" + REDACTED);
        out = DMAK_KEY.matcher(out).replaceAll(REDACTED);
        out = SK_KEY.matcher(out).replaceAll(REDACTED);
        out = JWT.matcher(out).replaceAll(REDACTED);
        out = LONG_HEX.matcher(out).replaceAll(REDACTED);
        out = LONG_KEY.matcher(out).replaceAll(REDACTED);
        return out;
    }

    private static String formatTime(long timestamp) {
        try {
            return Instant.ofEpochMilli(timestamp)
                    .atZone(ZoneId.systemDefault())
                    .format(TIME_FORMAT);
        } catch (RuntimeException ex) {
            return "";
        }
    }

    private static String messageOf(ILoggingEvent event) {
        try {
            return nullToEmpty(event.getFormattedMessage());
        } catch (RuntimeException ex) {
            return nullToEmpty(String.valueOf(event.getMessage()));
        }
    }

    private static String exceptionOf(ILoggingEvent event) {
        if (event.getThrowableProxy() == null) {
            return "";
        }
        try {
            return nullToEmpty(ThrowableProxyUtil.asString(event.getThrowableProxy()));
        } catch (RuntimeException ex) {
            return "<unavailable>";
        }
    }

    private static Map<String, String> mdcOf(ILoggingEvent event) {
        try {
            Map<String, String> mdc = event.getMDCPropertyMap();
            return mdc == null ? Map.of() : mdc;
        } catch (RuntimeException ex) {
            return Map.of();
        }
    }

    private static String mdcValue(Map<String, String> mdc, String key) {
        return nullToEmpty(mdc.get(key));
    }

    private static String nullToEmpty(String value) {
        return value == null ? "" : value;
    }

    @Override
    public byte[] headerBytes() {
        return EMPTY;
    }

    @Override
    public byte[] footerBytes() {
        return EMPTY;
    }
}