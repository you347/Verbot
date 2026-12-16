package com.verbot.common.security;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

/**
 * 便携发布包内置邮件凭据的解密测试。
 *
 * <p>fixture 由打包脚本同款算法（Python AES-GCM）生成，用于锁定「Python 加密 ↔ Java 解密」
 * 的格式与密钥材料一致；修改任一侧都必须同步更新本用例。</p>
 */
class MailSecretCipherTest {

    /** 明文：test@qq.com\nABCDEFGHIJKLMNOP */
    private static final String FIXTURE =
            "VcJnmBbcjM4uAOSDInGh2R6gMHeYq6/ogfzBJfR0uhwCPGX9bmGauEDrtWHgayUgZJJf80P0X0M=";

    @Test
    @DisplayName("解密打包脚本生成的密文：返回邮箱与授权码")
    void decryptsBundledFixture(@TempDir Path dir) throws Exception {
        Path file = dir.resolve("mail-secret.dat");
        Files.writeString(file, FIXTURE, StandardCharsets.US_ASCII);

        String[] pair = MailSecretCipher.decrypt(file);

        assertEquals("test@qq.com", pair[0]);
        assertEquals("ABCDEFGHIJKLMNOP", pair[1]);
    }

    @Test
    @DisplayName("密文被篡改时按 GCM 认证失败，不返回错误凭据")
    void rejectsTamperedPayload(@TempDir Path dir) throws Exception {
        Path file = dir.resolve("mail-secret.dat");
        Files.writeString(file, "AAAA" + FIXTURE.substring(4), StandardCharsets.US_ASCII);

        assertThrows(IllegalStateException.class, () -> MailSecretCipher.decrypt(file));
    }
}
