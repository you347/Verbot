package com.verbot.output.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.callback.entity.Output;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.output.dto.response.OutputContentData;
import com.verbot.output.dto.response.OutputDownload;

import cn.dev33.satoken.stp.StpUtil;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.when;

/**
 * {@link OutputServiceImpl#prepareDownload} 与共用文件解析的单元测试（W3-A，纯 Mockito）。
 */
@ExtendWith(MockitoExtension.class)
class OutputServiceImplDownloadTest {

    private static final long USER_ID = 1L;

    private static final long OUTPUT_ID = 7L;

    @Mock
    private OutputMapper outputMapper;

    @Mock
    private OutputSnapshotStore snapshotStore;

    private final ObjectMapper objectMapper = new ObjectMapper();

    private OutputServiceImpl service;

    private MockedStatic<StpUtil> stpUtilMock;

    @TempDir
    Path tempDir;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Output.class);
    }

    @BeforeEach
    void setUp() {
        service = new OutputServiceImpl(outputMapper, objectMapper, snapshotStore);
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    private Output output(String fileName, String fileType, String filePath) {
        Output output = new Output();
        output.setId(OUTPUT_ID);
        output.setUserId(USER_ID);
        output.setFileName(fileName);
        output.setFileType(fileType);
        output.setFilePath(filePath);
        output.setIsDeleted(false);
        return output;
    }

    private Path write(String name, String text) throws IOException {
        Path path = tempDir.resolve(name);
        Files.writeString(path, text);
        return path;
    }

    // ---------------------------------------------------------------------
    // 路径解析：快照优先 / live 回退
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("下载：快照存在时优先读快照（历史版本），不读被覆盖的 live 文件")
    void prepareDownload_prefersSnapshot() throws IOException {
        Path live = write("live.txt", "NEW");
        Path snapshot = write("7.snap", "OLD-SNAPSHOT");
        when(outputMapper.selectOne(any())).thenReturn(output("报告.txt", "txt", live.toString()));
        when(snapshotStore.exists(OUTPUT_ID)).thenReturn(true);
        when(snapshotStore.pathOf(OUTPUT_ID)).thenReturn(snapshot);

        OutputDownload download = service.prepareDownload(OUTPUT_ID);

        assertEquals(snapshot, download.path());
        assertTrue(download.fromSnapshot());
        assertEquals("OLD-SNAPSHOT".length(), download.size());
        assertEquals("报告.txt", download.fileName());
    }

    @Test
    @DisplayName("下载：无快照时回退到登记的绝对路径")
    void prepareDownload_fallsBackToLiveFile() throws IOException {
        Path live = write("live.txt", "LIVE-BYTES");
        when(outputMapper.selectOne(any())).thenReturn(output("报告.txt", "txt", live.toString()));
        when(snapshotStore.exists(OUTPUT_ID)).thenReturn(false);

        OutputDownload download = service.prepareDownload(OUTPUT_ID);

        assertEquals(live, download.path());
        assertFalse(download.fromSnapshot());
        assertEquals("LIVE-BYTES".length(), download.size());
    }

    // ---------------------------------------------------------------------
    // 错误路径
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("下载：相对路径 → 40001")
    void prepareDownload_relativePathRejected() {
        when(outputMapper.selectOne(any()))
                .thenReturn(output("a.txt", "txt", "relative/a.txt"));
        when(snapshotStore.exists(OUTPUT_ID)).thenReturn(false);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.prepareDownload(OUTPUT_ID));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("下载：磁盘文件丢失 → 40401")
    void prepareDownload_missingFileIs404() {
        when(outputMapper.selectOne(any()))
                .thenReturn(output("a.txt", "txt", tempDir.resolve("missing.txt").toString()));
        when(snapshotStore.exists(OUTPUT_ID)).thenReturn(false);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.prepareDownload(OUTPUT_ID));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("下载：越权 / 已软删（查询为空）→ 40401")
    void prepareDownload_notOwnedOrDeletedIs404() {
        when(outputMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.prepareDownload(OUTPUT_ID));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    // ---------------------------------------------------------------------
    // MIME 与文本预览共用规则
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("下载：已知扩展名给具体 MIME，无扩展名回落 octet-stream")
    void prepareDownload_contentType() throws IOException {
        Path md = write("报告.md", "hello");
        when(outputMapper.selectOne(any())).thenReturn(output("报告.md", "md", md.toString()));
        when(snapshotStore.exists(OUTPUT_ID)).thenReturn(false);
        assertEquals("text/markdown", service.prepareDownload(OUTPUT_ID).contentType());

        Path noExt = write("README", "hello");
        when(outputMapper.selectOne(any())).thenReturn(output("README", "", noExt.toString()));
        when(snapshotStore.exists(OUTPUT_ID)).thenReturn(false);
        assertEquals("application/octet-stream", service.prepareDownload(OUTPUT_ID).contentType());
    }

    @Test
    @DisplayName("文本预览与下载共用解析：快照存在时 readContent 也读快照")
    void readContent_usesSameSnapshotRule() throws IOException {
        Path live = write("live.txt", "NEW");
        Path snapshot = write("7.snap", "OLD-SNAPSHOT");
        when(outputMapper.selectOne(any())).thenReturn(output("报告.txt", "txt", live.toString()));
        when(snapshotStore.exists(OUTPUT_ID)).thenReturn(true);
        when(snapshotStore.pathOf(OUTPUT_ID)).thenReturn(snapshot);

        OutputContentData data = service.readContent(OUTPUT_ID);

        assertEquals("OLD-SNAPSHOT", data.content());
        assertEquals("snapshot", data.source());
    }
}
