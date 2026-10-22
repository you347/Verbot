package com.verbot.file.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.file.dto.response.FileBrowseData;
import com.verbot.file.dto.response.FileBrowseEntry;

import cn.dev33.satoken.stp.StpUtil;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.MockedStatic;
import org.mockito.Mockito;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Comparator;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * {@code GET /api/v1/files/browse} 的服务层单测。
 *
 * <p>覆盖点：</p>
 * <ul>
 *   <li>根列表非空（Windows 盘符 / Unix {@code /}）；</li>
 *   <li>只返回**子目录**，排除文件与隐藏目录（以 {@code .} 开头）；</li>
 *   <li>按名称升序、{@code parentPath} 正确；</li>
 *   <li>路径不存在 / 不是目录 → 40001。</li>
 * </ul>
 *
 * <p>说明：{@code StpUtil} 为静态工具，用 {@link MockedStatic} 注入登录态，
 * 避免依赖真实 Sa-Token 会话（也就无需 MySQL/Redis）。</p>
 */
@DisplayName("FileService.browse 目录浏览")
class FileBrowseTest {

    private FileServiceImpl service;

    private MockedStatic<StpUtil> stpUtilMock;

    /** 临时根目录（每个用例独立，用完递归删除）。 */
    private Path tempRoot;

    @BeforeEach
    void setUp() throws IOException {
        // uploadDir 传临时目录即可：browse 不使用 uploadRoot
        service = new FileServiceImpl(null, System.getProperty("java.io.tmpdir"));
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(1L);
        tempRoot = Files.createTempDirectory("verbot-browse-test");
    }

    @AfterEach
    void tearDown() throws IOException {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
        if (tempRoot != null && Files.exists(tempRoot)) {
            try (var walk = Files.walk(tempRoot)) {
                walk.sorted(Comparator.reverseOrder()).forEach(p -> {
                    try {
                        Files.deleteIfExists(p);
                    } catch (IOException ignored) {
                        // 清理失败不影响断言结果
                    }
                });
            }
        }
    }

    @Test
    @DisplayName("根列表：返回至少一个盘符/根目录，currentPath 为空串，parentPath 为 null")
    void browseRoots() {
        FileBrowseData data = service.browse(null);

        assertNotNull(data);
        assertEquals("", data.getCurrentPath(), "根列表场景 currentPath 应为空串");
        assertNull(data.getParentPath(), "根列表场景 parentPath 应为 null");
        assertNotNull(data.getEntries());
        assertFalse(data.getEntries().isEmpty(), "至少应有一个盘符或根目录");
        assertFalse(Boolean.TRUE.equals(data.getTruncated()));
        // 根项应标记 is_drive
        assertTrue(data.getEntries().stream().anyMatch(e -> Boolean.TRUE.equals(e.getIsDrive())));
    }

    @Test
    @DisplayName("空白 path 等价于根列表")
    void browseBlankPathEqualsRoots() {
        FileBrowseData data = service.browse("   ");
        assertEquals("", data.getCurrentPath());
        assertFalse(data.getEntries().isEmpty());
    }

    @Test
    @DisplayName("只返回子目录：排除普通文件与隐藏目录")
    void browseOnlyDirectories() throws IOException {
        Files.createDirectory(tempRoot.resolve("alpha"));
        Files.createDirectory(tempRoot.resolve("beta"));
        Files.createDirectory(tempRoot.resolve(".hidden"));
        Files.writeString(tempRoot.resolve("note.txt"), "hello");

        FileBrowseData data = service.browse(tempRoot.toString());

        List<String> names = data.getEntries().stream().map(FileBrowseEntry::getName).toList();
        assertEquals(List.of("alpha", "beta"), names, "应只返回非隐藏子目录，且按名称升序");
        assertEquals(tempRoot.toAbsolutePath().normalize().toString(), data.getCurrentPath());
        assertEquals(tempRoot.getParent().toAbsolutePath().normalize().toString(), data.getParentPath());
        assertFalse(Boolean.TRUE.equals(data.getTruncated()));
    }

    @Test
    @DisplayName("空目录：entries 为空但不报错")
    void browseEmptyDirectory() {
        FileBrowseData data = service.browse(tempRoot.toString());
        assertNotNull(data.getEntries());
        assertTrue(data.getEntries().isEmpty());
    }

    @Test
    @DisplayName("子目录项的 path 为绝对路径")
    void browseEntryPathIsAbsolute() throws IOException {
        Files.createDirectory(tempRoot.resolve("child"));
        FileBrowseData data = service.browse(tempRoot.toString());

        assertEquals(1, data.getEntries().size());
        FileBrowseEntry entry = data.getEntries().get(0);
        assertTrue(Path.of(entry.getPath()).isAbsolute(), "目录项 path 必须是绝对路径");
        assertTrue(entry.getPath().endsWith("child"));
        assertEquals(Boolean.FALSE, entry.getIsDrive());
    }

    @Test
    @DisplayName("路径不存在 → 40001")
    void browseMissingPath() {
        String missing = tempRoot.resolve("not-exists").toString();
        BusinessException ex = assertThrows(BusinessException.class, () -> service.browse(missing));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("路径是文件而非目录 → 40001")
    void browseFilePath() throws IOException {
        Path file = tempRoot.resolve("a.txt");
        Files.writeString(file, "x");

        BusinessException ex = assertThrows(BusinessException.class, () -> service.browse(file.toString()));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }
}
