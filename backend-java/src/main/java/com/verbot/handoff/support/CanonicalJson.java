package com.verbot.handoff.support;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Map;

/**
 * Handoff Contract 的 canonical JSON 序列化（CLC-R1 / H1，03 §4.1/§4.3）。
 *
 * <p>口径与 Python {@code app.context.handoff.HandoffContract.to_canonical_json()}
 * 逐字节对齐（{@code json.dumps(..., ensure_ascii=False, sort_keys=True,
 * separators=(",", ":"))}）：</p>
 * <ul>
 *   <li>对象键按 Unicode 码点升序，递归到每一层；</li>
 *   <li>无多余空白（{@code ,}/{@code :} 后无空格）；</li>
 *   <li>非 ASCII 字符原样输出（UTF-8），不转义；</li>
 *   <li>数字不使用科学计数法（浮点去冗余尾零，但至少保留一位小数）。</li>
 * </ul>
 *
 * <p><b>边界</b>：只接受 JSON 映射树（{@code Map/List/String/Number/Boolean/null}）；
 * 其他类型直接拒绝，避免把 Java 对象隐式序列化进交接契约。</p>
 */
public final class CanonicalJson {

    /** Unicode 码点顺序（与 Python {@code sort_keys} 对字符串的排序一致）。 */
    private static final Comparator<String> CODE_POINT_ORDER = CanonicalJson::compareCodePoints;

    private static final char[] HEX = "0123456789abcdef".toCharArray();

    private CanonicalJson() {
    }

    /** 规范化 JSON 文本。 */
    public static String canonicalize(Object value) {
        StringBuilder out = new StringBuilder(256);
        writeValue(value, out);
        return out.toString();
    }

    /** 规范化 JSON 的 UTF-8 字节（长度上限/hash 均以此为准）。 */
    public static byte[] canonicalBytes(Object value) {
        return canonicalize(value).getBytes(StandardCharsets.UTF_8);
    }

    private static void writeValue(Object value, StringBuilder out) {
        if (value == null) {
            out.append("null");
            return;
        }
        if (value instanceof String text) {
            writeString(text, out);
            return;
        }
        if (value instanceof Boolean flag) {
            out.append(flag ? "true" : "false");
            return;
        }
        if (value instanceof BigDecimal decimal) {
            out.append(decimal.toPlainString());
            return;
        }
        if (value instanceof BigInteger integer) {
            out.append(integer.toString());
            return;
        }
        if (value instanceof Double floating) {
            if (!Double.isFinite(floating)) {
                throw new IllegalArgumentException("canonical JSON 不接受非有限浮点数");
            }
            out.append(formatFloating(BigDecimal.valueOf(floating)));
            return;
        }
        if (value instanceof Float floating) {
            if (!Float.isFinite(floating)) {
                throw new IllegalArgumentException("canonical JSON 不接受非有限浮点数");
            }
            out.append(formatFloating(new BigDecimal(floating.toString())));
            return;
        }
        if (value instanceof Number number) {
            // Integer / Long / Short / Byte 等整数类型
            out.append(number.toString());
            return;
        }
        if (value instanceof Map<?, ?> map) {
            writeObject(map, out);
            return;
        }
        if (value instanceof Iterable<?> iterable) {
            writeArray(iterable, out);
            return;
        }
        if (value instanceof Object[] array) {
            writeArray(List.of(array), out);
            return;
        }
        throw new IllegalArgumentException(
                "canonical JSON 不支持的类型：" + value.getClass().getName());
    }

    private static void writeObject(Map<?, ?> map, StringBuilder out) {
        List<String> keys = new ArrayList<>(map.size());
        for (Object key : map.keySet()) {
            if (!(key instanceof String text)) {
                throw new IllegalArgumentException("canonical JSON 对象的键必须是字符串");
            }
            keys.add(text);
        }
        keys.sort(CODE_POINT_ORDER);
        out.append('{');
        for (int index = 0; index < keys.size(); index++) {
            if (index > 0) {
                out.append(',');
            }
            String key = keys.get(index);
            writeString(key, out);
            out.append(':');
            writeValue(map.get(key), out);
        }
        out.append('}');
    }

    private static void writeArray(Iterable<?> iterable, StringBuilder out) {
        out.append('[');
        boolean first = true;
        for (Object element : iterable) {
            if (!first) {
                out.append(',');
            }
            first = false;
            writeValue(element, out);
        }
        out.append(']');
    }

    /**
     * 浮点数的规范化文本：去冗余尾零，但至少保留一位小数（{@code 1.0} 不写成 {@code 1}）。
     *
     * <p>与 Python 在契约实际取值域（{@code debt.ratio ∈ [0,1]}）逐字节一致；
     * 对极小/极大值，Python 会用科学计数法，本实现遵循契约「数字不使用科学计数法」
     * 输出 plain 形式（例如 {@code 1e-7 → 0.0000001}）。</p>
     */
    private static String formatFloating(BigDecimal decimal) {
        String plain = decimal.stripTrailingZeros().toPlainString();
        return plain.indexOf('.') >= 0 ? plain : plain + ".0";
    }

    /**
     * 字符串转义：仅转义 {@code "}、{@code \} 与 U+0000–U+001F。
     *
     * <p>与 Python {@code ensure_ascii=False} 一致：非 ASCII（含 emoji/U+2028）
     * 原样输出；控制字符用小写十六进制 {@code \\u00xx}。</p>
     */
    private static void writeString(String text, StringBuilder out) {
        out.append('"');
        for (int index = 0; index < text.length(); index++) {
            char ch = text.charAt(index);
            switch (ch) {
                case '"' -> out.append("\\\"");
                case '\\' -> out.append("\\\\");
                case '\b' -> out.append("\\b");
                case '\f' -> out.append("\\f");
                case '\n' -> out.append("\\n");
                case '\r' -> out.append("\\r");
                case '\t' -> out.append("\\t");
                default -> {
                    if (ch < 0x20) {
                        out.append("\\u")
                                .append(HEX[(ch >> 12) & 0xF])
                                .append(HEX[(ch >> 8) & 0xF])
                                .append(HEX[(ch >> 4) & 0xF])
                                .append(HEX[ch & 0xF]);
                    } else {
                        out.append(ch);
                    }
                }
            }
        }
        out.append('"');
    }

    private static int compareCodePoints(String left, String right) {
        int leftIndex = 0;
        int rightIndex = 0;
        while (leftIndex < left.length() && rightIndex < right.length()) {
            int leftCodePoint = left.codePointAt(leftIndex);
            int rightCodePoint = right.codePointAt(rightIndex);
            if (leftCodePoint != rightCodePoint) {
                return Integer.compare(leftCodePoint, rightCodePoint);
            }
            leftIndex += Character.charCount(leftCodePoint);
            rightIndex += Character.charCount(rightCodePoint);
        }
        if (leftIndex == left.length() && rightIndex == right.length()) {
            return 0;
        }
        return leftIndex == left.length() ? -1 : 1;
    }
}
