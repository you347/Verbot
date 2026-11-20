package com.verbot.common.util;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

import javax.crypto.Cipher;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.util.Arrays;
import java.util.Base64;

/**
 * API Key 加解密工具（AES-256-GCM）。
 *
 * <p>用途：对 {@code api_keys.encrypted_key} 列做对称加密/解密。
 * 明文只在内存中短暂存在，<b>不落盘、不写日志、不返回前端</b>。</p>
 *
 * <p>依据契约：{@code doc/安全沙箱设计.md §五（API Key 安全策略）}
 * ——「Java 用 AES-256-GCM 加密后存入 api_keys」，密钥来自环境变量，
 * 禁止硬编码。{@link com.verbot.common.config.CryptoConfig} 以本类注册 Bean。</p>
 *
 * <p>算法/编码约定：</p>
 * <ul>
 *   <li>算法 {@code AES}，模式 {@code GCM}，填充 {@code NoPadding}（{@code AES/GCM/NoPadding}）；</li>
 *   <li>密钥长度 <b>256 位</b>（32 字节），由外部以 64 位十六进制或 Base64 形式注入；</li>
 *   <li>每次加密使用 {@link SecureRandom} 生成 <b>12 字节随机 IV</b>（GCM 推荐的 96 bit）；</li>
 *   <li>认证标签 <b>128 位</b>（16 字节），随密文一并输出；</li>
 *   <li>输出为 {@code Base64(IV(12) || 密文 || 认证标签(16))}，密文本身已含标签。</li>
 * </ul>
 *
 * <p>安全说明：解密失败（密文被篡改、Base64 非法、密钥不匹配）一律抛
 * {@link BusinessException}，<b>绝不静默返回明文或空串</b>；异常文案不含任何密钥或明文。</p>
 */
public class AesUtils {

    private static final Logger log = LoggerFactory.getLogger(AesUtils.class);

    /** 变换名（算法/模式/填充）。 */
    private static final String TRANSFORMATION = "AES/GCM/NoPadding";

    /** 密钥算法名。 */
    private static final String KEY_ALGORITHM = "AES";

    /** 密钥长度：256 位 = 32 字节。 */
    private static final int KEY_LENGTH_BYTES = 32;

    /** GCM IV 长度：12 字节（96 bit，NIST 推荐值）。 */
    private static final int IV_LENGTH_BYTES = 12;

    /** GCM 认证标签长度：128 位。 */
    private static final int TAG_LENGTH_BITS = 128;

    /** 64 位十六进制密钥的形态。 */
    private static final String HEX_32_BYTES = "^[0-9a-fA-F]{64}$";

    private static final SecureRandom SECURE_RANDOM = new SecureRandom();
    private static final Base64.Encoder BASE64_ENCODER = Base64.getEncoder();
    private static final Base64.Decoder BASE64_DECODER = Base64.getDecoder();

    /** 解析后的对称密钥；为 {@code null} 表示未注入密钥（未配置状态）。 */
    private final SecretKey secretKey;

    /** 密钥指纹（SHA-256 前 8 hex，不可逆）；未配置时为 {@code "unconfigured"}。构造期计算一次。 */
    private final String keyFp;

    /**
     * 构造加解密器。
     *
     * @param keyMaterial 主密钥，须为 64 位十六进制或 Base64 编码的 32 字节；
     *                    传 {@code null}/空白表示未配置（此时 {@link #isConfigured()} 为 false，
     *                    加解密调用将抛业务异常，但不会阻断应用启动）
     * @throws IllegalStateException 密钥已提供但格式非法（长度/编码不符）
     */
    public AesUtils(String keyMaterial) {
        this.secretKey = parseKey(keyMaterial);
        this.keyFp = this.secretKey == null
                ? "unconfigured"
                : fingerprintOf(this.secretKey.getEncoded());
    }

    /** 是否已成功注入合法密钥。 */
    public boolean isConfigured() {
        return secretKey != null;
    }

    /**
     * 密钥指纹：对 {@code secretKey.getEncoded()} 做 SHA-256 后取前 8 位十六进制，
     * <b>不可逆</b>，供日志跨重启比对是否同一密钥；未配置时返回 {@code "unconfigured"}。
     * 绝不返回密钥原文或可逆编码。
     */
    public String keyFingerprint() {
        return keyFp;
    }

    /**
     * 加密明文字符串。
     *
     * @param plaintext 待加密明文（如 API Key）
     * @return Base64(IV || 密文 || 认证标签)
     * @throws BusinessException 未配置密钥(50001) 或明文为空(40001)
     */
    public String encrypt(String plaintext) {
        requireConfigured();
        if (plaintext == null || plaintext.isEmpty()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "待加密内容不能为空");
        }
        try {
            byte[] iv = new byte[IV_LENGTH_BYTES];
            SECURE_RANDOM.nextBytes(iv);
            Cipher cipher = Cipher.getInstance(TRANSFORMATION);
            cipher.init(Cipher.ENCRYPT_MODE, secretKey, new GCMParameterSpec(TAG_LENGTH_BITS, iv));
            byte[] cipherText = cipher.doFinal(plaintext.getBytes(StandardCharsets.UTF_8));

            byte[] combined = new byte[iv.length + cipherText.length];
            System.arraycopy(iv, 0, combined, 0, iv.length);
            System.arraycopy(cipherText, 0, combined, iv.length, cipherText.length);
            return BASE64_ENCODER.encodeToString(combined);
        } catch (GeneralSecurityException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "API Key 加密失败");
        }
    }

    /**
     * 解密由 {@link #encrypt(String)} 产出的密文。
     *
     * @param cipherTextBase64 Base64(IV || 密文 || 认证标签)
     * @return 还原后的明文
     * @throws BusinessException 未配置密钥、密文为空或格式非法(40001)、解密失败(50001)
     */
    public String decrypt(String cipherTextBase64) {
        requireConfigured();
        if (cipherTextBase64 == null || cipherTextBase64.isBlank()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "待解密内容不能为空");
        }
        byte[] combined;
        try {
            combined = BASE64_DECODER.decode(cipherTextBase64.trim());
        } catch (IllegalArgumentException e) {
            throw decryptFailed(cipherTextBase64);
        }
        // 密文至少要比 IV 长（且须包含 16 字节标签），否则不可能合法
        if (combined.length <= IV_LENGTH_BYTES + TAG_LENGTH_BITS / 8) {
            throw decryptFailed(cipherTextBase64);
        }
        try {
            byte[] iv = Arrays.copyOfRange(combined, 0, IV_LENGTH_BYTES);
            Cipher cipher = Cipher.getInstance(TRANSFORMATION);
            cipher.init(Cipher.DECRYPT_MODE, secretKey, new GCMParameterSpec(TAG_LENGTH_BITS, iv));
            byte[] plain = cipher.doFinal(combined, IV_LENGTH_BYTES, combined.length - IV_LENGTH_BYTES);
            return new String(plain, StandardCharsets.UTF_8);
        } catch (GeneralSecurityException e) {
            // 认证标签校验失败、密钥不匹配等统一收敛，不泄漏失败细节
            throw decryptFailed(cipherTextBase64);
        }
    }

    private void requireConfigured() {
        if (secretKey == null) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "API Key 加密密钥未配置（请通过环境变量注入 256 位密钥）");
        }
    }

    /**
     * 解密失败的统一出口：对外异常消息保持原文不变；诊断只落服务端 WARN，
     * 仅含不可逆指纹（keyFp/cipherFp），不含密钥、明文或完整密文。
     *
     * <p>keyFp/cipherFp 只用于关联排查（例如跨重启比对两次失败的密钥是否变化），
     * <b>不</b>据此把「密钥不匹配 vs 密文损坏」区分回显给客户端（侧信道）。</p>
     */
    private BusinessException decryptFailed(String cipherTextBase64) {
        log.warn("API Key 解密失败 keyFp={} cipherFp={}（可能因加密密钥与当前 API_KEY_SECRET 不一致，"
                        + "如重启后密钥变化；请用 provision-api-key-secret.ps1 固定密钥后重建 api_keys）",
                keyFingerprint(), cipherFingerprint(cipherTextBase64));
        return new BusinessException(ResultCode.INTERNAL_ERROR, "API Key 解密失败");
    }

    /** 密文指纹：对密文 Base64 字符串做 SHA-256 前 8 hex，仅供日志关联，不输出密文全文。 */
    private static String cipherFingerprint(String cipherTextBase64) {
        if (cipherTextBase64 == null) {
            return "unavailable";
        }
        return fingerprintOf(cipherTextBase64.trim().getBytes(StandardCharsets.UTF_8));
    }

    /** SHA-256 前 4 字节的 8 位小写十六进制；{@code null} 材料返回 {@code "unavailable"}。 */
    private static String fingerprintOf(byte[] material) {
        if (material == null) {
            return "unavailable";
        }
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(material);
            char[] hex = "0123456789abcdef".toCharArray();
            char[] out = new char[8];
            for (int i = 0; i < 4; i++) {
                int b = digest[i] & 0xFF;
                out[i * 2] = hex[b >>> 4];
                out[i * 2 + 1] = hex[b & 0x0F];
            }
            return new String(out);
        } catch (NoSuchAlgorithmException e) {
            // SHA-256 为 JDK 必备算法；此分支仅防御性兜底，不输出任何密钥材料
            return "unavailable";
        }
    }

    /**
     * 解析主密钥：空白 -> 未配置；64 位十六进制或 Base64(32 字节) -> 有效；否则报错。
     */
    private static SecretKey parseKey(String keyMaterial) {
        if (keyMaterial == null || keyMaterial.isBlank()) {
            return null;
        }
        String trimmed = keyMaterial.trim();
        byte[] keyBytes;
        if (trimmed.matches(HEX_32_BYTES)) {
            keyBytes = hexToBytes(trimmed);
        } else {
            try {
                keyBytes = BASE64_DECODER.decode(trimmed);
            } catch (IllegalArgumentException e) {
                keyBytes = null;
            }
        }
        if (keyBytes == null || keyBytes.length != KEY_LENGTH_BYTES) {
            throw new IllegalStateException(
                    "API Key 加密密钥格式非法：需为 64 位十六进制或 Base64 编码的 32 字节（AES-256）");
        }
        return new SecretKeySpec(keyBytes, KEY_ALGORITHM);
    }

    private static byte[] hexToBytes(String hex) {
        byte[] out = new byte[hex.length() / 2];
        for (int i = 0; i < out.length; i++) {
            int hi = Character.digit(hex.charAt(i * 2), 16);
            int lo = Character.digit(hex.charAt(i * 2 + 1), 16);
            out[i] = (byte) ((hi << 4) | lo);
        }
        return out;
    }
}