package com.verbot.auth.service;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.test.util.ReflectionTestUtils;

import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 便携包默认账号凭据文件清理测试：仅默认账号本人、且文件名固定为 default-account.txt 时才删除。
 */
class AuthServiceImplDefaultAccountTest {

    private static AuthServiceImpl service(String file, String user) {
        AuthServiceImpl svc = new AuthServiceImpl(null, null, null, null, null, "");
        ReflectionTestUtils.setField(svc, "defaultAccountFile", file);
        ReflectionTestUtils.setField(svc, "defaultAccountUser", user);
        return svc;
    }

    @Test
    @DisplayName("默认账号首次登录/改密：删除 default-account.txt")
    void deletesCredentialFileForDefaultAccount(@TempDir Path dir) throws Exception {
        Path file = dir.resolve("default-account.txt");
        Files.writeString(file, "用户名: verbot\n密码: secret\n");
        service(file.toString(), "verbot").clearDefaultAccountCredentialFile("verbot");
        assertFalse(Files.exists(file));
    }

    @Test
    @DisplayName("非默认账号 / 非固定文件名 / 未配置：不删除任何文件")
    void ignoresOtherUsersAndUnsafePaths(@TempDir Path dir) throws Exception {
        Path file = dir.resolve("default-account.txt");
        Files.writeString(file, "x");
        service(file.toString(), "verbot").clearDefaultAccountCredentialFile("alice");
        assertTrue(Files.exists(file));

        Path other = dir.resolve("important.txt");
        Files.writeString(other, "x");
        service(other.toString(), "verbot").clearDefaultAccountCredentialFile("verbot");
        assertTrue(Files.exists(other));

        service("", "verbot").clearDefaultAccountCredentialFile("verbot");
        assertTrue(Files.exists(file));
    }
}
