package com.verbot.handoff.support;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * 交接契约敏感信息扫描（CLC-R1 / H1，03 §4.1/§5.2）。
 *
 * <p>对齐 Python {@code app.context.security.scrub_secrets} 的固定启发式：
 * Bearer token、{@code token/password/api_key/authorization=...} 赋值、
 * {@code sk-}/{@code AKIA}/{@code gh[psu]_}/{@code xox[abprs]-}/JWT 形态。
 * 另外拒绝把工具正文/完整对话塞进契约的字段名（如 {@code tool_result}、
 * {@code stdout}、{@code messages}、{@code transcript}）。</p>
 *
 * <p><b>失败口径</b>：命中即 fail-closed；返回值只含字段路径，<b>不含命中值</b>，
 * 供调用方写日志/返回错误时避免二次泄漏。</p>
 */
public final class HandoffSensitiveScanner {

    /** {@code Bearer <token>}。 */
    private static final Pattern BEARER = Pattern.compile(
            "(?i)\\b(bearer)\\s+([A-Za-z0-9._\\-]{8,})");

    /** {@code api_key = "..."} / {@code token: ...} 一类赋值（值至少 4 字符）。 */
    private static final Pattern SECRET_ASSIGN = Pattern.compile(
            "(?i)\\b(api[_-]?key|apikey|access[_-]?key|secret|token|password|passwd|authorization)\\b"
                    + "(\\s*[:=]\\s*)(['\"]?)([^\\s'\",;]{4,})\\3");

    /** 常见厂商 token 形状。 */
    private static final List<Pattern> TOKEN_SHAPES = List.of(
            Pattern.compile("\\bsk-[A-Za-z0-9_-]{8,}"),
            Pattern.compile("\\bAKIA[0-9A-Z]{12,}"),
            Pattern.compile("\\bgh[psu]_[A-Za-z0-9]{16,}"),
            Pattern.compile("\\bxox[abprs]-[A-Za-z0-9-]{10,}"),
            Pattern.compile("\\beyJ[A-Za-z0-9_-]{5,}\\.[A-Za-z0-9_-]{5,}\\.[A-Za-z0-9_-]{5,}"));

    /** 契约不得携带的正文/会话字段名（小写比较）。 */
    private static final Set<String> FORBIDDEN_KEYS = Set.of(
            "tool_result", "tool_results", "tool_result_content", "tool_content",
            "tool_output", "tool_body", "stdout", "stderr", "raw_trace", "trace",
            "conversation", "conversation_history", "messages", "transcript");

    private HandoffSensitiveScanner() {
    }

    /** 扫描结果：{@code hit=true} 表示应拒绝写入。 */
    public record Result(boolean hit, List<String> fieldPaths) {

        static Result clean() {
            return new Result(false, List.of());
        }
    }

    /** 递归扫描 JSON 映射树。 */
    public static Result scan(Object payload) {
        List<String> hits = new ArrayList<>();
        walk(payload, "$", hits);
        return hits.isEmpty() ? Result.clean() : new Result(true, List.copyOf(hits));
    }

    /** 文本是否命中密钥/token 形态（erased 后与原值不同即命中）。 */
    public static boolean containsSecret(String text) {
        if (text == null || text.isEmpty()) {
            return false;
        }
        return !scrubSecrets(text).equals(text);
    }

    /** 与 Python {@code scrub_secrets} 同义的启发式擦除（仅供判定/单测）。 */
    public static String scrubSecrets(String text) {
        if (text == null || text.isEmpty()) {
            return "";
        }
        String cleaned = BEARER.matcher(text).replaceAll("$1 <redacted>");
        cleaned = SECRET_ASSIGN.matcher(cleaned).replaceAll("$1$2<redacted>");
        for (Pattern pattern : TOKEN_SHAPES) {
            cleaned = pattern.matcher(cleaned).replaceAll("<redacted>");
        }
        return cleaned;
    }

    private static void walk(Object value, String path, List<String> hits) {
        if (value instanceof Map<?, ?> map) {
            for (Map.Entry<?, ?> entry : map.entrySet()) {
                String key = String.valueOf(entry.getKey());
                String childPath = path + "." + key;
                if (FORBIDDEN_KEYS.contains(key.toLowerCase(Locale.ROOT))) {
                    hits.add(childPath);
                }
                walk(entry.getValue(), childPath, hits);
            }
            return;
        }
        if (value instanceof Iterable<?> iterable) {
            int index = 0;
            for (Object element : iterable) {
                walk(element, path + "[" + index + "]", hits);
                index++;
            }
            return;
        }
        if (value instanceof Object[] array) {
            for (int index = 0; index < array.length; index++) {
                walk(array[index], path + "[" + index + "]", hits);
            }
            return;
        }
        if (value instanceof String text && containsSecret(text)) {
            hits.add(path);
        }
    }
}
