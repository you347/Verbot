package com.verbot.common.security;

import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.util.Base64;

/**
 * 发布包内置邮件凭据的解密器（便携分发用）。
 *
 * <p>文件格式：Base64(nonce[12] || AES-256-GCM 密文)，明文为 {@code 发件邮箱\n授权码}。
 * 加密由打包脚本 {@code scripts/pack-portable.ps1} 完成，密钥材料只存在于编译后的
 * class 中，发布包不出现明文授权码。</p>
 *
 * <p><b>安全边界</b>：这是「提高 casual 提取成本」的混淆，不是强保密——密钥在字节码里，
 * 有能力的逆向者仍可取出。邮箱授权码随包分发属产品决策，须配合发信频率限制使用。</p>
 */
public final class MailSecretCipher {

    /** 与打包脚本保持一致的密钥材料（改任一侧都会导致解密失败）。 */
    private static final String KEY_MATERIAL = "verbot-mail-secret-v1|portable-mailbox";

    private static final int NONCE_LENGTH = 12;

    private MailSecretCipher() {
    }

    /**
     * 解密凭据文件。
     *
     * @param file 打包脚本生成的 {@code mail-secret.dat}
     * @return 长度 2 的数组：[发件邮箱, 授权码]
     * @throws IllegalStateException 文件读取、Base64 或解密失败
     */
    public static String[] decrypt(Path file) {
        try {
            byte[] payload = Base64.getDecoder()
                    .decode(Files.readString(file, StandardCharsets.UTF_8).trim());
            if (payload.length <= NONCE_LENGTH) {
                throw new IllegalArgumentException("密文长度不合法");
            }
            byte[] key = MessageDigest.getInstance("SHA-256")
                    .digest(KEY_MATERIAL.getBytes(StandardCharsets.UTF_8));
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE, new SecretKeySpec(key, "AES"),
                    new GCMParameterSpec(128, payload, 0, NONCE_LENGTH));
            byte[] plain = cipher.doFinal(payload, NONCE_LENGTH, payload.length - NONCE_LENGTH);
            String[] pair = new String(plain, StandardCharsets.UTF_8).split("\n", 2);
            if (pair.length != 2 || pair[0].isBlank() || pair[1].isBlank()) {
                throw new IllegalArgumentException("凭据格式不合法");
            }
            return new String[]{pair[0].trim(), pair[1].trim()};
        } catch (GeneralSecurityException | IOException e) {
            throw new IllegalStateException("邮件凭据解密失败", e);
        }
    }
}
