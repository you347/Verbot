package com.verbot.file.support;

import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * 上传/下载的文件类型策略（P1 / L-03：类型白名单 + 魔数校验 + 非白名单强制 attachment）。
 *
 * <p>存在的理由：上传时原先直接信任客户端声明的 {@code Content-Type}，
 * 一个 {@code .html} 或伪造 {@code image/png} 的文件可以在同源下被 inline 打开。
 * 这里把「类型判定」收敛到服务端：先按扩展名取期望 MIME，再对二进制格式做魔数校验，
 * 任何不认识/对不上的类型一律 {@code application/octet-stream}，下载时因此变成附件。</p>
 *
 * <p>边界：只覆盖产品实际需要的预览类型（常见图片 / PDF / 纯文本类）；
 * Office、压缩包等一律下载为附件，不在后端解析。</p>
 */
public final class FileTypePolicy {

    /** 无法识别或校验失败时的兜底类型（浏览器会按附件处理）。 */
    public static final String OCTET_STREAM = "application/octet-stream";

    /** 允许 inline 打开的类型：图片 / PDF / 纯文本类。SVG、HTML 刻意不在列表里。 */
    private static final Set<String> INLINE_MIME = Set.of(
            "image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp",
            "application/pdf",
            "text/plain", "text/markdown", "text/csv", "application/json"
    );

    /** 扩展名 → 期望 MIME。 */
    private static final Map<String, String> EXT_MIME = Map.ofEntries(
            Map.entry("png", "image/png"),
            Map.entry("jpg", "image/jpeg"),
            Map.entry("jpeg", "image/jpeg"),
            Map.entry("gif", "image/gif"),
            Map.entry("webp", "image/webp"),
            Map.entry("bmp", "image/bmp"),
            Map.entry("pdf", "application/pdf"),
            Map.entry("txt", "text/plain"),
            Map.entry("log", "text/plain"),
            Map.entry("md", "text/markdown"),
            Map.entry("csv", "text/csv"),
            Map.entry("json", "application/json")
    );

    /** 需要魔数校验的二进制扩展名（文本类不做，避免 UTF-8 BOM 等误判）。 */
    private static final Set<String> BINARY_EXT = Set.of(
            "png", "jpg", "jpeg", "gif", "webp", "bmp", "pdf"
    );

    private FileTypePolicy() {
    }

    /**
     * 服务端判定上传文件的 MIME。
     *
     * @param path         已落盘的文件
     * @param originalName 原始文件名（只取扩展名）
     * @return 白名单内且魔数匹配的 MIME；否则 {@link #OCTET_STREAM}
     */
    public static String detect(Path path, String originalName) {
        String ext = extensionOf(originalName);
        String expected = EXT_MIME.get(ext);
        if (expected == null) {
            return OCTET_STREAM;
        }
        if (BINARY_EXT.contains(ext)) {
            String sniffed = sniff(path);
            if (sniffed == null || !sniffed.equals(expected)) {
                // 扩展名说图片、内容却不是：按附件处理，绝不 inline
                return OCTET_STREAM;
            }
        }
        return expected;
    }

    /** 该 MIME 是否允许 inline 打开；不认识/null 一律 false。 */
    public static boolean inlineAllowed(String mime) {
        if (mime == null) {
            return false;
        }
        return INLINE_MIME.contains(mime.toLowerCase(Locale.ROOT));
    }

    private static String extensionOf(String name) {
        if (name == null) {
            return "";
        }
        int dot = name.lastIndexOf('.');
        if (dot < 0 || dot == name.length() - 1) {
            return "";
        }
        return name.substring(dot + 1).toLowerCase(Locale.ROOT);
    }

    /** 读取文件头做魔数识别；只识别本策略关心的二进制格式，其余返回 null。 */
    private static String sniff(Path path) {
        byte[] head = new byte[12];
        int read;
        try (InputStream in = Files.newInputStream(path)) {
            read = in.readNBytes(head, 0, head.length);
        } catch (IOException e) {
            return null;
        }
        if (read < 4) {
            return null;
        }
        if ((head[0] & 0xFF) == 0x89 && head[1] == 'P' && head[2] == 'N' && head[3] == 'G') {
            return "image/png";
        }
        if ((head[0] & 0xFF) == 0xFF && (head[1] & 0xFF) == 0xD8 && (head[2] & 0xFF) == 0xFF) {
            return "image/jpeg";
        }
        if (head[0] == 'G' && head[1] == 'I' && head[2] == 'F' && head[3] == '8') {
            return "image/gif";
        }
        if (head[0] == 'B' && head[1] == 'M') {
            return "image/bmp";
        }
        if (head[0] == '%' && head[1] == 'P' && head[2] == 'D' && head[3] == 'F') {
            return "application/pdf";
        }
        if (read >= 12
                && head[0] == 'R' && head[1] == 'I' && head[2] == 'F' && head[3] == 'F'
                && head[8] == 'W' && head[9] == 'E' && head[10] == 'B' && head[11] == 'P') {
            return "image/webp";
        }
        return null;
    }
}
