package com.verbot.workspace.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.service.WorkspacePathGuard;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDateTime;
import java.util.List;
import java.util.stream.Stream;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 工作区选择卡 {@link WorkspacePathResolver} 定向测试（真实临时目录，无 mock 文件系统）。
 *
 * <p>覆盖：空路径只读解析（不建目录）、空路径懒创建时间戳目录、同名目录重复创建幂等、
 * 宿主根 → 容器根相对映射、宿主根越界拒绝（403）、容器路径透传、相对/UNC 拒绝，
 * 以及「映射结果仍过 WorkspacePathGuard 白名单」这条安全边界。</p>
 */
class WorkspacePathResolverTest {

    @TempDir
    Path tempRoot;

    /** 宿主根（模拟 bind mount 的源目录）。 */
    private Path hostRoot;

    /** 容器根（模拟 /workspaces 在本机的真实目录；测试里用临时目录代替）。 */
    private Path containerRoot;

    /** 默认工作区根（懒创建父目录）。 */
    private Path defaultRoot;

    private WorkspacePathGuard guard;

    private WorkspacePathResolver resolver;

    @BeforeEach
    void setUp() throws IOException {
        hostRoot = Files.createDirectories(tempRoot.resolve("host-workspaces"));
        containerRoot = Files.createDirectories(tempRoot.resolve("container-workspaces"));
        defaultRoot = Files.createDirectories(tempRoot.resolve("default-workspaces"));
        guard = new WorkspacePathGuard(List.of(containerRoot.toString(), defaultRoot.toString()),
                List.of(), Path.of(System.getProperty("user.home")));
        resolver = new WorkspacePathResolver(guard, hostRoot, containerRoot.toString(), defaultRoot);
    }

    private static int dirCount(Path dir) {
        try (Stream<Path> children = Files.list(dir)) {
            return (int) children.filter(Files::isDirectory).count();
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
    }

    /**
     * 模拟 bind mount：同一目录在宿主侧与容器侧都存在，返回用户在选择器里看到的宿主路径。
     */
    private Path mount(String name) throws IOException {
        Files.createDirectories(containerRoot.resolve(name));
        return Files.createDirectories(hostRoot.resolve(name));
    }

    // ---------------------------------------------------------------------
    // 只读解析
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("空路径：只读解析返回空 normalized，且默认根下不建任何目录")
    void resolve_blank_returnsUnselectedWithoutCreating() {
        WorkspacePathResolver.Resolved resolved = resolver.resolve("   ");

        assertTrue(resolved.isEmpty());
        assertEquals("", resolved.normalizedPath());
        assertEquals("", resolved.displayPath());
        assertTrue(resolved.lazyDefault());
        assertEquals(0, dirCount(defaultRoot));
    }

    @Test
    @DisplayName("宿主根内路径 → 映射为 containerRoot/<relative>")
    void resolve_mapsHostPathIntoContainerRoot() throws IOException {
        Path picked = mount("proj-a");

        WorkspacePathResolver.Resolved resolved = resolver.resolve(picked.toString());

        assertEquals(picked.toString(), resolved.inputPath());
        assertEquals(containerRoot.resolve("proj-a").toRealPath().toString(), resolved.normalizedPath());
        assertFalse(resolved.lazyDefault());
        // 只读：默认根下不建目录
        assertEquals(0, dirCount(defaultRoot));
    }

    @Test
    @DisplayName("宿主根本身 → 40001：必须选择具体项目文件夹")
    void resolve_hostRootItselfIsRejected() throws IOException {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> resolver.resolve(hostRoot.toString()));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("宿主根之外 → 40301，且报错信息不含宿主根配置")
    void resolve_rejectsHostPathOutsideHostRoot() throws IOException {
        Path outside = Files.createDirectories(tempRoot.resolve("outside-host"));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> resolver.resolve(outside.toString()));

        assertEquals(ResultCode.FORBIDDEN.getCode(), ex.getCode());
        assertFalse(ex.getMessage().contains(hostRoot.toString()));
        assertFalse(ex.getMessage().contains(containerRoot.toString()));
    }

    @Test
    @DisplayName("容器路径（已是 /workspaces/…）→ 透传并规范化")
    void resolve_passesThroughContainerPath() throws IOException {
        Path containerSub = Files.createDirectories(containerRoot.resolve("proj-b"));

        WorkspacePathResolver.Resolved resolved = resolver.resolve(containerSub.toString());

        assertEquals(containerSub.toRealPath().toString(), resolved.normalizedPath());
        assertFalse(resolved.lazyDefault());
    }

    @Test
    @DisplayName("宿主根内但映射后容器侧不存在 → 40001（不泄露宿主根）")
    void resolve_mapsToMissingContainerSide() throws IOException {
        // 宿主侧建了目录，容器侧没有对应目录（模拟挂载不一致）
        Path picked = Files.createDirectories(hostRoot.resolve("ghost"));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> resolver.resolve(picked.toString()));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("相对路径 / UNC → 40001")
    void resolve_rejectsRelativeAndUnc() {
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class, () -> resolver.resolve("relative/ws")).getCode());
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class, () -> resolver.resolve("\\\\server\\share")).getCode());
    }

    @Test
    @DisplayName("跨 OS：Linux 容器内也能映射 Windows 盘符宿主路径（大小写不敏感）")
    void resolve_mapsWindowsHostPathWithoutLocalHostFs() throws IOException {
        Path containerSub = Files.createDirectories(containerRoot.resolve("proj-win"));
        // 文本构造：宿主根只在字符串层匹配，不要求本机（Linux）存在 D:\Host\Work
        WorkspacePathResolver crossOs = WorkspacePathResolver.forPortableHostRoot(guard,
                "D:\\Host\\Work", containerRoot.toString(), defaultRoot);

        WorkspacePathResolver.Resolved resolved =
                crossOs.resolve("d:/host/work/proj-win");

        assertEquals(containerSub.toRealPath().toString(), resolved.normalizedPath());
        assertEquals("d:/host/work/proj-win", resolved.inputPath());
    }

    @Test
    @DisplayName("跨 OS：Windows 宿主路径带 .. 也不能穿透宿主根")
    void resolve_windowsHostPathTraversalRejected() {
        WorkspacePathResolver crossOs = WorkspacePathResolver.forPortableHostRoot(guard,
                "D:\\Host\\Work", containerRoot.toString(), defaultRoot);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> crossOs.resolve("D:\\Host\\Work\\..\\..\\Windows"));

        assertEquals(ResultCode.FORBIDDEN.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("未配置宿主根：路径原样交给 Guard（仍受 allowed-roots 约束）")
    void resolve_withoutHostRoot_usesGuardOnly() throws IOException {
        WorkspacePathResolver plain = new WorkspacePathResolver(guard, null,
                containerRoot.toString(), defaultRoot);
        Path inContainer = Files.createDirectories(containerRoot.resolve("proj-c"));

        assertEquals(inContainer.toRealPath().toString(),
                plain.resolve(inContainer.toString()).normalizedPath());
        assertNull(plain.hostRoot());

        Path outside = Files.createDirectories(tempRoot.resolve("outside-plain"));
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class, () -> plain.resolve(outside.toString())).getCode());
    }

    // ---------------------------------------------------------------------
    // 默认工作区懒创建
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("空路径建任务 → 在默认根下建 yyyyMMdd-HHmmss-xxxx 并返回 canonical")
    void resolveForCreate_blank_createsTimestampDir() throws IOException {
        WorkspacePathResolver.Resolved resolved = resolver.resolveForCreate(null);

        assertFalse(resolved.isEmpty());
        assertTrue(resolved.lazyDefault());
        Path created = Path.of(resolved.normalizedPath());
        assertTrue(Files.isDirectory(created));
        assertEquals(defaultRoot.toRealPath(), created.getParent());
        assertTrue(created.getFileName().toString()
                        .matches("\\d{8}-\\d{6}-[0-9a-z]{4}"),
                "默认工作区目录名应为 yyyyMMdd-HHmmss-xxxx，实际：" + created.getFileName());
        assertEquals(1, dirCount(defaultRoot));
    }

    @Test
    @DisplayName("同名目录重复创建幂等：同一路径、只建一个目录、不抛异常")
    void createDefaultWorkspace_isIdempotentForSameName() {
        LocalDateTime at = LocalDateTime.of(2026, 12, 31, 23, 59, 58);

        WorkspacePathResolver.Resolved first = resolver.createDefaultWorkspace(at, "ab12");
        WorkspacePathResolver.Resolved second = resolver.createDefaultWorkspace(at, "ab12");

        assertEquals("20261231-235958-ab12", Path.of(first.normalizedPath()).getFileName().toString());
        assertEquals(first.normalizedPath(), second.normalizedPath());
        assertEquals(1, dirCount(defaultRoot));
        // 两次都在默认根下，且第一次创建出的目录仍然存在
        assertTrue(Files.isDirectory(Path.of(first.normalizedPath())));
    }

    @Test
    @DisplayName("后缀净化：非法字符被去掉，空后缀回落随机 4 位")
    void defaultWorkspaceName_sanitizesSuffix() {
        LocalDateTime at = LocalDateTime.of(2026, 1, 2, 3, 4, 5);

        assertEquals("20260102-030405-ab12", WorkspacePathResolver.defaultWorkspaceName(at, "AB-12"));
        String fallback = WorkspacePathResolver.defaultWorkspaceName(at, "  ");
        assertTrue(fallback.startsWith("20260102-030405-"));
        assertEquals(20, fallback.length());
    }

    @Test
    @DisplayName("非空路径建任务：走同一套映射，不碰默认根")
    void resolveForCreate_withPath_doesNotCreateDefault() throws IOException {
        Path picked = mount("proj-d");

        WorkspacePathResolver.Resolved resolved = resolver.resolveForCreate(picked.toString());

        assertFalse(resolved.lazyDefault());
        assertEquals(containerRoot.resolve("proj-d").toRealPath().toString(), resolved.normalizedPath());
        assertEquals(0, dirCount(defaultRoot));
    }

    @Test
    @DisplayName("默认根同样过 Guard：allowed-roots 不含默认根时拒绝（选择器不能绕过白名单）")
    void defaultWorkspace_stillConstrainedByAllowedRoots() throws IOException {
        Path isolatedDefault = Files.createDirectories(tempRoot.resolve("not-allowed"));
        WorkspacePathGuard strict = new WorkspacePathGuard(List.of(containerRoot.toString()),
                List.of(), Path.of(System.getProperty("user.home")));
        WorkspacePathResolver strictResolver = new WorkspacePathResolver(strict, hostRoot,
                containerRoot.toString(), isolatedDefault);

        BusinessException ex = assertThrows(BusinessException.class, strictResolver::createDefaultWorkspace);

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("配置读取：host-root 空白 → 不做宿主映射；容器根归一化去尾斜杠")
    void constructor_readsBlankHostRootAsDisabled() {
        WorkspacePathResolver blankHost = new WorkspacePathResolver(guard, "   ",
                containerRoot + "/", defaultRoot.toString());

        assertNull(blankHost.hostRoot());
        assertEquals(containerRoot.toString().replace('\\', '/'), blankHost.containerRoot());
        assertNotNull(blankHost.defaultRoot());
    }
}