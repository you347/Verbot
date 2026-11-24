package com.verbot.output.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.callback.entity.Output;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.output.dto.response.OutputPreviewData;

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
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.when;

/**
 * {@link OutputServiceImpl#preview} 单测（D1-3）：快照优先、回退 live、类型/越权错误口径。
 */
@ExtendWith(MockitoExtension.class)
class OutputServiceImplPreviewTest {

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

    private Path docx(String name, String text) throws IOException {
        Path path = tempDir.resolve(name);
        String xml = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>"
                + "<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\">"
                + "<w:body><w:p><w:r><w:t>" + text + "</w:t></w:r></w:p></w:body></w:document>";
        try (OutputStream file = Files.newOutputStream(path);
             ZipOutputStream zip = new ZipOutputStream(file, StandardCharsets.UTF_8)) {
            zip.putNextEntry(new ZipEntry("word/document.xml"));
            zip.write(xml.getBytes(StandardCharsets.UTF_8));
            zip.closeEntry();
        }
        return path;
    }

    private Path xlsx(String name, String cellText) throws IOException {
        Path path = tempDir.resolve(name);
        Map<String, String> entries = new LinkedHashMap<>();
        entries.put("xl/workbook.xml",
                "<?xml version=\"1.0\" encoding=\"UTF-8\"?>"
                        + "<workbook xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\""
                        + " xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\">"
                        + "<sheets><sheet name=\"数据\" sheetId=\"1\" r:id=\"rId1\"/></sheets></workbook>");
        entries.put("xl/_rels/workbook.xml.rels",
                "<?xml version=\"1.0\" encoding=\"UTF-8\"?>"
                        + "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">"
                        + "<Relationship Id=\"rId1\" Target=\"/xl/worksheets/sheet1.xml\"/>"
                        + "</Relationships>");
        entries.put("xl/worksheets/sheet1.xml",
                "<?xml version=\"1.0\" encoding=\"UTF-8\"?>"
                        + "<worksheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">"
                        + "<sheetData><row r=\"1\"><c r=\"A1\" t=\"inlineStr\"><is><t>" + cellText
                        + "</t></is></c></row></sheetData></worksheet>");
        try (OutputStream file = Files.newOutputStream(path);
             ZipOutputStream zip = new ZipOutputStream(file, StandardCharsets.UTF_8)) {
            for (Map.Entry<String, String> entry : entries.entrySet()) {
                zip.putNextEntry(new ZipEntry(entry.getKey()));
                zip.write(entry.getValue().getBytes(StandardCharsets.UTF_8));
                zip.closeEntry();
            }
        }
        return path;
    }

    @Test
    @DisplayName("预览：快照存在时优先读快照（from_snapshot=true/source=snapshot）")
    void preview_prefersSnapshot() throws IOException {
        Path live = docx("live.docx", "当前内容");
        Path snapshot = docx("7.snap", "快照历史内容");
        when(outputMapper.selectOne(any())).thenReturn(output("报告.docx", "word", live.toString()));
        when(snapshotStore.exists(OUTPUT_ID)).thenReturn(true);
        when(snapshotStore.pathOf(OUTPUT_ID)).thenReturn(snapshot);

        OutputPreviewData data = service.preview(OUTPUT_ID);

        assertEquals("docx", data.kind());
        assertEquals("snapshot", data.source());
        assertTrue(data.fromSnapshot());
        assertEquals("快照历史内容", data.docx().blocks().get(0).text());
        assertEquals("报告.docx", data.fileName());
    }

    @Test
    @DisplayName("预览：无快照时回退当前文件（from_snapshot=false/source=live）")
    void preview_fallsBackToLiveFile() throws IOException {
        Path live = docx("live.docx", "当前内容");
        when(outputMapper.selectOne(any())).thenReturn(output("报告.docx", "word", live.toString()));
        when(snapshotStore.exists(OUTPUT_ID)).thenReturn(false);

        OutputPreviewData data = service.preview(OUTPUT_ID);

        assertEquals("live", data.source());
        assertFalse(data.fromSnapshot());
        assertEquals("当前内容", data.docx().blocks().get(0).text());
    }

    @Test
    @DisplayName("预览：file_type=excel 解析 xlsx；word=docx 别名均接受")
    void preview_acceptsEnumTypes() throws IOException {
        Path excel = xlsx("表.xlsx", "数值");
        when(outputMapper.selectOne(any())).thenReturn(output("表.xlsx", "excel", excel.toString()));
        when(snapshotStore.exists(OUTPUT_ID)).thenReturn(false);

        OutputPreviewData data = service.preview(OUTPUT_ID);

        assertEquals("xlsx", data.kind());
        assertEquals("数据", data.xlsx().sheets().get(0).name());
        assertEquals("数值", data.xlsx().sheets().get(0).rows().get(0).get(0));
        assertEquals("excel", data.fileType());
    }

    @Test
    @DisplayName("预览：非 word/excel 类型 → 40001（前端仍走既有 text/image/pdf 路径）")
    void preview_rejectsUnsupportedType() {
        when(outputMapper.selectOne(any())).thenReturn(output("报告.pdf", "pdf", tempDir.resolve("a.pdf").toString()));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.preview(OUTPUT_ID));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        assertTrue(ex.getMessage().contains("不支持 Office 预览"), ex.getMessage());
    }

    @Test
    @DisplayName("预览：旧版 .doc/.xls 明确失败，不伪装成 OOXML")
    void preview_rejectsLegacyBinaryFormats() {
        when(outputMapper.selectOne(any())).thenReturn(output("老报告.doc", "word", tempDir.resolve("a.doc").toString()));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.preview(OUTPUT_ID));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        assertTrue(ex.getMessage().contains("旧版 .doc"), ex.getMessage());
    }

    @Test
    @DisplayName("预览：越权/已软删/不存在 → 40401；不触达文件解析")
    void preview_notOwnedIs404() {
        when(outputMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.preview(OUTPUT_ID));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("预览：损坏 zip → 40001 可读失败（不返回伪造内容）")
    void preview_corruptFileFailsClearly() throws IOException {
        Path corrupt = tempDir.resolve("corrupt.docx");
        Files.writeString(corrupt, "not a zip");
        when(outputMapper.selectOne(any())).thenReturn(output("坏.docx", "word", corrupt.toString()));
        when(snapshotStore.exists(OUTPUT_ID)).thenReturn(false);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.preview(OUTPUT_ID));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        assertTrue(ex.getMessage().startsWith("预览失败："), ex.getMessage());
    }

    @Test
    @DisplayName("预览：无快照且磁盘文件丢失 → 40401")
    void preview_missingFileIs404() {
        when(outputMapper.selectOne(any()))
                .thenReturn(output("缺失.docx", "word", tempDir.resolve("missing.docx").toString()));
        when(snapshotStore.exists(OUTPUT_ID)).thenReturn(false);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.preview(OUTPUT_ID));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("预览：docx 无表格时 xlsx 为空、反之亦然（响应只带相关分支）")
    void preview_onlyRelevantBranchPresent() throws IOException {
        Path live = docx("only.docx", "段落");
        when(outputMapper.selectOne(any())).thenReturn(output("only.docx", "docx", live.toString()));
        when(snapshotStore.exists(OUTPUT_ID)).thenReturn(false);

        OutputPreviewData data = service.preview(OUTPUT_ID);

        assertEquals("docx", data.kind());
        assertNull(data.xlsx());
        assertFalse(data.truncated());
        assertEquals(OfficePreviewParser.MAX_BLOCKS, data.limits().maxBlocks());
    }
}