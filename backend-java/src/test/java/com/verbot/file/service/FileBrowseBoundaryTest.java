package com.verbot.file.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.file.dto.response.FileBrowseData;

import cn.dev33.satoken.stp.StpUtil;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.MockedStatic;
import org.mockito.Mockito;

import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 目录浏览边界收敛测试：默认不暴露服务端 user.home；仅显式配置允许根或显式开启 allow-home 时可浏览。
 */
@DisplayName("FileService.browse 用户边界收敛")
class FileBrowseBoundaryTest {

    private MockedStatic<StpUtil> stpUtilMock;

    @BeforeEach
    void setUp() {
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(1L);
    }

    @org.junit.jupiter.api.AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    private static FileServiceImpl service(String uploadDir, String roots, boolean allowHome) {
        return new FileServiceImpl(null, null, uploadDir, roots, allowHome);
    }

    @Test
    @DisplayName("默认未配置：根列表为空，任意目录浏览被拒绝")
    void defaultExposesNothing(@TempDir Path dir) throws Exception {
        Path child = Files.createDirectory(dir.resolve("child"));
        FileServiceImpl svc = service(dir.toString(), "", false);

        FileBrowseData roots = svc.browse(null);
        assertTrue(roots.getEntries().isEmpty());

        BusinessException ex = assertThrows(BusinessException.class, () -> svc.browse(child.toString()));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("显式配置 browse-roots：仅允许根内目录，根外拒绝")
    void configuredRootsOnly(@TempDir Path allowed, @TempDir Path outside) throws Exception {
        Path insideDir = Files.createDirectory(allowed.resolve("inside"));
        Path outsideDir = Files.createDirectory(outside.resolve("outside"));
        FileServiceImpl svc = service(allowed.toString(), allowed.toString(), false);

        FileBrowseData data = svc.browse(insideDir.toString());
        assertFalse(Boolean.TRUE.equals(data.getTruncated()));
        assertEquals(insideDir.toRealPath().toString(), data.getCurrentPath());

        BusinessException ex = assertThrows(BusinessException.class, () -> svc.browse(outsideDir.toString()));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("显式开启 browse-allow-home：仅允许 user.home 内目录")
    void allowHomeBoundary(@TempDir Path base) throws Exception {
        Path fakeHome = Files.createDirectory(base.resolve("home"));
        Path outsideDir = Files.createDirectory(base.resolve("outside"));
        String previousHome = System.getProperty("user.home");
        try {
            System.setProperty("user.home", fakeHome.toString());
            FileServiceImpl svc = service(base.toString(), "", true);

            FileBrowseData roots = svc.browse(null);
            assertFalse(roots.getEntries().isEmpty(), "开启 allow-home 后应至少返回 user.home 根");
            assertTrue(
                    roots.getEntries().stream().anyMatch(e -> Path.of(e.getPath()).toAbsolutePath().normalize()
                            .equals(fakeHome.toAbsolutePath().normalize())),
                    "根列表应包含 user.home");

            // 允许根内可浏览
            assertEquals(
                    fakeHome.toRealPath().toString(),
                    svc.browse(fakeHome.toString()).getCurrentPath());

            BusinessException ex = assertThrows(BusinessException.class, () -> svc.browse(outsideDir.toString()));
            assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        } finally {
            if (previousHome != null) {
                System.setProperty("user.home", previousHome);
            }
        }
    }
}
