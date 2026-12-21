package com.verbot.common.util;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;

/**
 * 摘要工具。
 *
 * <p>用途：计算 SHA-256 十六进制摘要。当前用于验证码入库
 * （安全基线要求：验证码库内只存 SHA-256 摘要，不存明文，doc/架构决策记录.md §十五 第 8 条）。</p>
 *
 * <p>依据契约：{@code doc/架构决策记录.md §十五 第 8 条}、{@code doc/安全沙箱设计.md §五（API Key 安全策略）}。</p>
 *
 * <p>说明：本类为纯函数工具，无外部依赖，可直接复用（如后续 API Key 校验摘要）。</p>
 */
public final class HashUtils {

    private static final char[] HEX_LOWER = "0123456789abcdef".toCharArray();

    private HashUtils() {
    }

    /**
     * 计算字符串的 SHA-256 十六进制摘要（小写）。
     *
     * @param raw 原文，允许为非空字符串
     * @return 64 字符的小写十六进制摘要，与 verification_codes.code_hash CHAR(64) 对齐
     */
    public static String sha256Hex(String raw) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] hash = digest.digest(raw.getBytes(StandardCharsets.UTF_8));
            return toHex(hash);
        } catch (NoSuchAlgorithmException e) {
            // JDK 必然内置 SHA-256，走到这里说明运行环境异常
            throw new IllegalStateException("SHA-256 algorithm not available", e);
        }
    }

    /**
     * 计算字符串的 HMAC-SHA256 十六进制摘要（小写）。
     *
     * <p>用于验证码等低熵秘密的入库摘要（#6）：带服务端密钥的 HMAC 使库泄露后无法仅凭
     * 10^6 空间离线穷举（攻击者还需拿到服务端密钥）。</p>
     */
    public static String hmacSha256Hex(String secret, String raw) {
        if (secret == null || secret.isEmpty()) {
            throw new IllegalArgumentException("HMAC secret must not be empty");
        }
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            byte[] hash = mac.doFinal((raw == null ? "" : raw).getBytes(StandardCharsets.UTF_8));
            return toHex(hash);
        } catch (GeneralSecurityException e) {
            throw new IllegalStateException("HmacSHA256 algorithm not available", e);
        }
    }

    private static String toHex(byte[] bytes) {
        char[] out = new char[bytes.length * 2];
        for (int i = 0; i < bytes.length; i++) {
            int v = bytes[i] & 0xFF;
            out[i * 2] = HEX_LOWER[v >>> 4];
            out[i * 2 + 1] = HEX_LOWER[v & 0x0F];
        }
        return new String(out);
    }
}