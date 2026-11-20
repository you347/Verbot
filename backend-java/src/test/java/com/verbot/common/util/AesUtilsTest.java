package com.verbot.common.util;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.slf4j.LoggerFactory;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Arrays;
import java.util.Base64;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * {@link AesUtils} 单元测试（SE-1 · API Key 可诊断性）。
 *
 * <p>依据：{@code doc/电子规划/se/cards/SE-1-APIKEY.md §3 动作 5}、{@code §4 V-1/V-2/V-3/V-4}。</p>
 *
 * <p>覆盖：</p>
 * <ul>
 *   <li>根因复现：密钥 A 加密 → 密钥 B 解密 → 对外原文「API Key 解密失败」；</li>
 *   <li>指纹不可逆：SHA-256 前 4 字节的 8 位 hex，不含密钥 hex/Base64 材料；未配置 → unconfigured；</li>
 *   <li>对外错误消息逐字冻结（解密失败 / 未配置 / 空密文）；</li>
 *   <li>解密失败仅落服务端 WARN：含 keyFp/cipherFp 与处置指引，不含密钥、明文、完整密文。</li>
 * </ul>
 *
 * <p>测试密钥每次运行时随机生成，与真实环境变量无关，且任何断言/输出都不打印密钥材料。</p>
 */
class AesUtilsTest {

    private static final SecureRandom RANDOM = new SecureRandom();

    private Logger aesLogger;

    private ListAppender<ILoggingEvent> appender;

    @AfterEach
    void detach_log_capture() {
        if (aesLogger != null && appender != null) {
            aesLogger.detachAppender(appender);
            appender.stop();
            aesLogger = null;
            appender = null;
        }
    }

    /** 运行时随机生成 32 字节测试密钥（非真实环境密钥，绝不打印）。 */
    private static String random_test_key() {
        byte[] raw = new byte[32];
        RANDOM.nextBytes(raw);
        return Base64.getEncoder().encodeToString(raw);
    }

    private ListAppender<ILoggingEvent> capture_logs() {
        aesLogger = (Logger) LoggerFactory.getLogger(AesUtils.class);
        appender = new ListAppender<>();
        appender.start();
        aesLogger.addAppender(appender);
        return appender;
    }

    private static String sha256_hex8(byte[] material) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(material);
            StringBuilder out = new StringBuilder();
            for (byte b : Arrays.copyOf(digest, 4)) {
                out.append(String.format("%02x", b & 0xFF));
            }
            return out.toString();
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    private static String to_hex(byte[] raw) {
        StringBuilder out = new StringBuilder();
        for (byte b : raw) {
            out.append(String.format("%02x", b & 0xFF));
        }
        return out.toString();
    }

    @Test
    @DisplayName("V-2 指纹：8 位 hex、SHA-256 前 4 字节、不含密钥材料；未配置 → unconfigured")
    void key_fingerprint_is_irreversible() {
        String key = random_test_key();
        byte[] raw = Base64.getDecoder().decode(key);
        AesUtils aes = new AesUtils(key);

        String fp = aes.keyFingerprint();
        assertTrue(fp.matches("^[0-9a-f]{8}$"), "指纹必须是 8 位小写十六进制");
        assertEquals(sha256_hex8(raw), fp, "指纹必须等于 SHA-256(密钥字节) 前 4 字节的 hex");
        assertFalse(key.contains(fp), "指纹不得出现在 Base64 密钥串中");
        assertFalse(to_hex(raw).contains(fp), "指纹不得出现在密钥 hex 串中");
        assertNotEquals(key.substring(0, 8), fp, "指纹不得是密钥编码的前缀");

        assertEquals("unconfigured", new AesUtils("   ").keyFingerprint());
        assertEquals("unconfigured", new AesUtils(null).keyFingerprint());
    }

    @Test
    @DisplayName("V-1 根因复现：密钥 A 加密 → 密钥 B 解密 → 抛原文「API Key 解密失败」")
    void encrypt_with_a_decrypt_with_b_fails_with_frozen_message() {
        String keyA = random_test_key();
        String keyB = random_test_key();
        String cipher = new AesUtils(keyA).encrypt("sk-test-root-cause-plaintext");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> new AesUtils(keyB).decrypt(cipher));
        assertEquals("API Key 解密失败", ex.getMessage());
        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("同一密钥 encrypt → decrypt 往返成功")
    void same_key_roundtrip_succeeds() {
        AesUtils aes = new AesUtils(random_test_key());
        String plain = "sk-test-roundtrip-plaintext";
        assertEquals(plain, aes.decrypt(aes.encrypt(plain)));
    }

    @Test
    @DisplayName("V-3 未配置消息逐字冻结（加密/解密同文案）")
    void unconfigured_keeps_frozen_message() {
        AesUtils aes = new AesUtils(null);
        String expected = "API Key 加密密钥未配置（请通过环境变量注入 256 位密钥）";

        BusinessException enc = assertThrows(BusinessException.class, () -> aes.encrypt("sk-test-value"));
        assertEquals(expected, enc.getMessage());

        BusinessException dec = assertThrows(BusinessException.class, () -> aes.decrypt("anything"));
        assertEquals(expected, dec.getMessage());
    }

    @Test
    @DisplayName("V-3 空密文消息逐字冻结（PARAM_INVALID）")
    void blank_ciphertext_keeps_frozen_message() {
        AesUtils aes = new AesUtils(random_test_key());
        BusinessException ex = assertThrows(BusinessException.class, () -> aes.decrypt("   "));
        assertEquals("待解密内容不能为空", ex.getMessage());
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("V-4 解密失败仅落服务端 WARN：含 keyFp/cipherFp/处置指引，不含密钥、明文或完整密文")
    void decrypt_failure_warns_with_fingerprints_only() {
        ListAppender<ILoggingEvent> logs = capture_logs();

        String keyA = random_test_key();
        String keyB = random_test_key();
        String plain = "sk-test-diagnostic-plaintext";
        String cipher = new AesUtils(keyA).encrypt(plain);

        assertThrows(BusinessException.class, () -> new AesUtils(keyB).decrypt(cipher));

        List<ILoggingEvent> warns = logs.list.stream()
                .filter(e -> e.getLevel() == Level.WARN)
                .toList();
        assertEquals(1, warns.size(), "解密失败应恰好产生一条 WARN");
        String line = warns.get(0).getFormattedMessage();

        assertTrue(line.contains("keyFp=" + new AesUtils(keyB).keyFingerprint()),
                "WARN 应含当前（解密方）密钥指纹");
        assertTrue(line.contains("cipherFp=" + sha256_hex8(cipher.getBytes(StandardCharsets.UTF_8))),
                "WARN 应含密文 Base64 的 SHA-256 前 8 hex");
        assertTrue(line.contains("provision-api-key-secret.ps1"), "WARN 应含固定密钥的处置指引");

        assertFalse(line.contains(keyA), "WARN 不得含密钥 A 的 Base64");
        assertFalse(line.contains(keyB), "WARN 不得含密钥 B 的 Base64");
        assertFalse(line.contains(to_hex(Base64.getDecoder().decode(keyA))), "WARN 不得含密钥 A 的 hex");
        assertFalse(line.contains(to_hex(Base64.getDecoder().decode(keyB))), "WARN 不得含密钥 B 的 hex");
        assertFalse(line.contains(plain), "WARN 不得含明文");
        assertFalse(line.contains(cipher), "WARN 不得含完整密文");
    }
}