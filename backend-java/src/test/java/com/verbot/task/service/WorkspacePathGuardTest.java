package com.verbot.task.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * V2-A2 {@link WorkspacePathGuard} 定向测试：Windows 路径变体、链接逃逸、允许根、
 * 跨用户目录与产出文件登记。
 */
class WorkspacePathGuardTest {

    @TempDir
    Path tempRoot;

    private Path userHome;

    @BeforeEach
    void setUp() throws IOException {
        // 合成 user.home：tempRoot/home/<user>，父目录名 home 以触发跨用户判定。
        userHome = Files.createDirectories(tempRoot.resolve("home").resolve("alice"));
    }

    private WorkspacePathGuard guard(String... workspaceRoots) {
        return new WorkspacePathGuard(List.of(workspaceRoots), List.of(), userHome);
    }

    private WorkspacePathGuard guardWithOutput(String outputRoot) {
        return new WorkspacePathGuard(List.of(), List.of(outputRoot), userHome);
    }

    private BusinessException invalid(Runnable action) {
        return assertThrows(BusinessException.class, action::run);
    }

    private static void assertInvalid(BusinessException ex) {
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    // ---------------------------------------------------------------------
    // 工作区
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("空白 / null / 相对路径 → 40001")
    void rejectsBlankAndRelative() {
        WorkspacePathGuard guard = guard();
        assertInvalid(invalid(() -> guard.normalizeWorkspace(null)));
        assertInvalid(invalid(() -> guard.normalizeWorkspace("   ")));
        assertInvalid(invalid(() -> guard.normalizeWorkspace("relative/ws")));
    }

    @Test
    @DisplayName("不存在 / 非目录 → 40001")
    void rejectsMissingOrFile() throws IOException {
        WorkspacePathGuard guard = guard();
        Path missing = tempRoot.resolve("missing-ws");
        assertInvalid(invalid(() -> guard.normalizeWorkspace(missing.toString())));

        Path file = Files.writeString(tempRoot.resolve("not-a-dir.txt"), "x");
        assertInvalid(invalid(() -> guard.normalizeWorkspace(file.toString())));
    }

    @Test
    @DisplayName("文件系统根 → 40001")
    void rejectsFileSystemRoot() {
        WorkspacePathGuard guard = guard();
        Path root = tempRoot.getRoot();
        assumeTrue(root != null, "当前平台无文件系统根概念");
        assertInvalid(invalid(() -> guard.normalizeWorkspace(root.toString())));
    }

    @Test
    @DisplayName("UNC / 网络路径 → 40001（不触碰远端文件系统）")
    void rejectsUnc() {
        WorkspacePathGuard guard = guard();
        assertInvalid(invalid(() -> guard.normalizeWorkspace("\\\\server\\share\\ws")));
        assertInvalid(invalid(() -> guard.normalizeWorkspace("//server/share/ws")));
    }

    @Test
    @DisplayName("系统根目录（Windows SystemRoot / Unix /etc）→ 40001")
    void rejectsSystemRoot() {
        WorkspacePathGuard guard = guard();
        String systemRoot = System.getenv("SystemRoot");
        if (systemRoot != null && Files.isDirectory(Path.of(systemRoot))) {
            assertInvalid(invalid(() -> guard.normalizeWorkspace(systemRoot)));
            assertInvalid(invalid(() -> guard.normalizeWorkspace(systemRoot + "\\System32")));
        } else if (Files.isDirectory(Path.of("/etc"))) {
            assertInvalid(invalid(() -> guard.normalizeWorkspace("/etc")));
        }
    }

    @Test
    @DisplayName("用户主目录本身 → 40001；其子目录允许")
    void rejectsUserHomeItself() throws IOException {
        WorkspacePathGuard guard = guard();
        assertInvalid(invalid(() -> guard.normalizeWorkspace(userHome.toString())));
        Path child = Files.createDirectories(userHome.resolve("demo-workspace"));
        assertEquals(child.toRealPath().toString(), guard.normalizeWorkspace(child.toString()));
    }

    @Test
    @DisplayName("其他用户主目录 → 40001（即使配置了允许根）")
    void rejectsCrossUserHome() throws IOException {
        Path other = Files.createDirectories(userHome.getParent().resolve("bob"));
        WorkspacePathGuard guard = guard(tempRoot.toString());
        assertInvalid(invalid(() -> guard.normalizeWorkspace(other.toString())));
    }

    @Test
    @DisplayName("allowed-roots：根外拒绝，根内放行（canonical）")
    void enforcesAllowedRoots() throws IOException {
        Path allowed = Files.createDirectories(tempRoot.resolve("allowed"));
        Path inside = Files.createDirectories(allowed.resolve("ws"));
        Path outside = Files.createDirectories(tempRoot.resolve("outside"));
        WorkspacePathGuard guard = guard(allowed.toString());

        assertEquals(inside.toRealPath().toString(), guard.normalizeWorkspace(inside.toString()));
        assertInvalid(invalid(() -> guard.normalizeWorkspace(outside.toString())));
    }

    @Test
    @DisplayName("`..` 归一到系统根 → 40001")
    void rejectsDotDotToSystemRoot() {
        String systemRoot = System.getenv("SystemRoot");
        assumeTrue(systemRoot != null && Files.isDirectory(Path.of(systemRoot)),
                "无 Windows SystemRoot，跳过 .. 变体");
        WorkspacePathGuard guard = guard();
        assertInvalid(invalid(() -> guard.normalizeWorkspace(systemRoot + "\\System32\\..")));
    }

    @Test
    @DisplayName("symlink/junction 逃逸 → 40001（无法创建则如实 skip）")
    void rejectsLinkEscape() throws IOException {
        Path allowed = Files.createDirectories(tempRoot.resolve("allowed"));
        Path outside = Files.createDirectories(tempRoot.resolve("outside"));
        Path link = allowed.resolve("escape");
        assumeTrue(createDirectoryLink(link, outside),
                "当前环境无法创建符号链接/junction（需开发者模式或权限），未实测");
        WorkspacePathGuard guard = guard(allowed.toString());
        assertInvalid(invalid(() -> guard.normalizeWorkspace(link.toString())));
    }

    @Test
    @DisplayName("同一 canonical 路径大小写变体视为一致")
    void sameCanonicalCaseInsensitive() {
        WorkspacePathGuard guard = guard();
        assumeTrue(System.getProperty("os.name", "").toLowerCase().contains("win"),
                "仅 Windows 断言大小写不敏感");
        assertTrue(guard.sameCanonical(tempRoot.toString(), tempRoot.toString().toUpperCase()));
    }

    // ---------------------------------------------------------------------
    // 产出文件
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("产出登记：任务 workspace 内文件放行，返回 canonical")
    void registeredOutputInsideWorkspace() throws IOException {
        Path ws = Files.createDirectories(tempRoot.resolve("ws"));
        Path file = Files.writeString(ws.resolve("a.txt"), "x");
        WorkspacePathGuard guard = guard();

        assertEquals(file.toRealPath().toString(),
                guard.normalizeRegisteredOutput(file.toString(), ws.toString()));
    }

    @Test
    @DisplayName("产出登记：workspace 外文件拒绝；系统目录文件拒绝")
    void registeredOutputOutsideWorkspaceRejected() throws IOException {
        Path ws = Files.createDirectories(tempRoot.resolve("ws"));
        Path outside = Files.writeString(tempRoot.resolve("secret.txt"), "x");
        WorkspacePathGuard guard = guard();
        assertInvalid(invalid(() -> guard.normalizeRegisteredOutput(outside.toString(), ws.toString())));

        String systemRoot = System.getenv("SystemRoot");
        if (systemRoot != null) {
            Path hosts = Path.of(systemRoot, "System32", "drivers", "etc", "hosts");
            if (Files.isRegularFile(hosts)) {
                assertInvalid(invalid(() -> guard.normalizeRegisteredOutput(hosts.toString(), null)));
            }
        }
    }

    @Test
    @DisplayName("产出登记：task 缺失时仅 output 允许根；未配置则拒绝")
    void registeredOutputWithoutTaskUsesOutputRoots() throws IOException {
        Path out = Files.createDirectories(tempRoot.resolve("output"));
        Path file = Files.writeString(out.resolve("a.txt"), "x");

        assertInvalid(invalid(() -> guardWithOutput(tempRoot.resolve("other").toString())
                .normalizeRegisteredOutput(file.toString(), null)));
        assertEquals(file.toRealPath().toString(),
                guardWithOutput(out.toString()).normalizeRegisteredOutput(file.toString(), null));
    }

    @Test
    @DisplayName("产出登记：symlink 指向 workspace 内也拒绝（不信任链接）")
    void registeredOutputRejectsLink() throws IOException {
        Path ws = Files.createDirectories(tempRoot.resolve("ws"));
        Path target = Files.writeString(ws.resolve("real.txt"), "x");
        Path link = ws.resolve("link.txt");
        assumeTrue(createFileLink(link, target),
                "当前环境无法创建文件符号链接，未实测");
        WorkspacePathGuard guard = guard();
        assertInvalid(invalid(() -> guard.normalizeRegisteredOutput(link.toString(), ws.toString())));
    }

    // ---------------------------------------------------------------------
    // 链接创建（Windows 优先 junction，失败再 symlink）
    // ---------------------------------------------------------------------

    private static boolean createDirectoryLink(Path link, Path target) {
        try {
            Files.createSymbolicLink(link, target);
            if (link.toRealPath().equals(target.toRealPath())) {
                return true;
            }
        } catch (IOException | UnsupportedOperationException ignored) {
            deleteQuietly(link);
        }
        try {
            Process process = new ProcessBuilder("cmd", "/c", "mklink", "/J",
                    link.toString(), target.toString())
                    .redirectErrorStream(true)
                    .start();
            if (!process.waitFor(5, TimeUnit.SECONDS)) {
                process.destroyForcibly();
                return false;
            }
            return process.exitValue() == 0
                    && link.toRealPath().equals(target.toRealPath());
        } catch (IOException | InterruptedException e) {
            Thread.currentThread().interrupt();
            return false;
        }
    }

    private static boolean createFileLink(Path link, Path target) {
        try {
            Files.createSymbolicLink(link, target);
            return Files.exists(link) && link.toRealPath().equals(target.toRealPath());
        } catch (IOException | UnsupportedOperationException e) {
            return false;
        }
    }

    private static void deleteQuietly(Path path) {
        try {
            Files.deleteIfExists(path);
        } catch (IOException ignored) {
            // 清理失败不影响断言
        }
    }
}