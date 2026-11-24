package com.verbot.output.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.output.dto.response.OutputPreviewData.DocxPreview;
import com.verbot.output.dto.response.OutputPreviewData.XlsxPreview;
import com.verbot.output.dto.response.OutputPreviewData.XlsxSheet;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * {@link OfficePreviewParser} 单测（D1-3）：正常解析、限制截断、损坏/XXE/zip 防护。
 *
 * <p>fixture 全部用 JDK zip + 手写 OOXML，不引任何新依赖；另用仓库
 * {@code demo-workspace/sample-doc.docx / sample-data.xlsx} 做真实文件冒烟。</p>
 */
class OfficePreviewParserTest {

    @TempDir
    Path tempDir;

    // ---------------------------------------------------------------------
    // fixture
    // ---------------------------------------------------------------------

    private Path zip(String fileName, Map<String, String> entries) throws IOException {
        Path path = tempDir.resolve(fileName);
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

    private static final String W_HEADER =
            "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
                    + "<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\">";

    private static final String S_HEADER =
            "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
                    + "<worksheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">";

    private Path docx(String bodyXml) throws IOException {
        Map<String, String> entries = new LinkedHashMap<>();
        entries.put("[Content_Types].xml", "<Types/>");
        entries.put("word/document.xml", W_HEADER + "<w:body>" + bodyXml + "</w:body></w:document>");
        return zip("preview.docx", entries);
    }

    private Path simpleDocx() throws IOException {
        return docx("""
                <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>第一章 总览</w:t></w:r></w:p>
                <w:p><w:r><w:t>这是</w:t></w:r><w:r><w:t>段落</w:t></w:r></w:p>
                <w:tbl>
                  <w:tr><w:tc><w:p><w:r><w:t>A1</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>B1</w:t></w:r></w:p></w:tc></w:tr>
                  <w:tr><w:tc><w:p><w:r><w:t>A2</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>B2</w:t></w:r></w:p></w:tc></w:tr>
                </w:tbl>
                <w:p/>
                """);
    }

    private static final String WORKBOOK_XML =
            "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
                    + "<workbook xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\""
                    + " xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\">"
                    + "<sheets>%s</sheets></workbook>";

    private static final String RELS_HEADER =
            "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
                    + "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">";

    private Path xlsx(Map<String, String> sheetsByName, String sharedStringsXml) throws IOException {
        StringBuilder sheetTags = new StringBuilder();
        StringBuilder relationships = new StringBuilder();
        Map<String, String> entries = new LinkedHashMap<>();
        int index = 0;
        for (Map.Entry<String, String> sheet : sheetsByName.entrySet()) {
            index++;
            sheetTags.append("<sheet name=\"").append(sheet.getKey())
                    .append("\" sheetId=\"").append(index)
                    .append("\" r:id=\"rId").append(index).append("\"/>");
            relationships.append("<Relationship Id=\"rId").append(index)
                    .append("\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet\"")
                    .append(" Target=\"/xl/worksheets/sheet").append(index).append(".xml\"/>");
            entries.put("xl/worksheets/sheet" + index + ".xml", S_HEADER + sheet.getValue() + "</worksheet>");
        }
        entries.put("[Content_Types].xml", "<Types/>");
        entries.put("xl/workbook.xml", WORKBOOK_XML.formatted(sheetTags));
        entries.put("xl/_rels/workbook.xml.rels", RELS_HEADER + relationships + "</Relationships>");
        if (sharedStringsXml != null) {
            entries.put("xl/sharedStrings.xml", sharedStringsXml);
        }
        return zip("preview.xlsx", entries);
    }

    private Path simpleXlsx() throws IOException {
        Map<String, String> sheets = new LinkedHashMap<>();
        sheets.put("汇总", """
                <sheetData>
                  <row r="1"><c r="A1" t="inlineStr"><is><t>姓名</t></is></c><c r="B1" t="inlineStr"><is><t>分数</t></is></c></row>
                  <row r="2"><c r="A2" t="inlineStr"><is><t>张三</t></is></c><c r="B2"><v>90</v></c></row>
                  <row r="3"><c r="A3" t="inlineStr"><is><t>合计</t></is></c><c r="B3"><f>SUM(B2:B2)</f><v>90</v></c></row>
                </sheetData>
                """);
        return xlsx(sheets, null);
    }

    private static void assertInvalid(Runnable action) {
        BusinessException ex = assertThrows(BusinessException.class, action::run);
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        assertTrue(ex.getMessage().startsWith("预览失败："), ex.getMessage());
    }

    // ---------------------------------------------------------------------
    // docx
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("docx：标题/段落文本 + 样式 + 表格矩阵按正文顺序返回")
    void docx_parsesParagraphsAndTable() throws IOException {
        DocxPreview preview = OfficePreviewParser.parseDocx(simpleDocx());

        assertFalse(preview.truncated());
        assertEquals(3, preview.blocks().size());
        assertEquals("paragraph", preview.blocks().get(0).type());
        assertEquals("第一章 总览", preview.blocks().get(0).text());
        assertEquals("Heading1", preview.blocks().get(0).style());
        assertEquals("这是段落", preview.blocks().get(1).text());
        assertEquals("table", preview.blocks().get(2).type());
        assertEquals(List.of("A1", "B1"), preview.blocks().get(2).rows().get(0));
        assertEquals(List.of("A2", "B2"), preview.blocks().get(2).rows().get(1));
    }

    @Test
    @DisplayName("docx：段落数超过 max_blocks → truncated=true 且只返回上限内块")
    void docx_truncatesTooManyBlocks() throws IOException {
        String paragraph = "<w:p><w:r><w:t>x</w:t></w:r></w:p>";
        DocxPreview preview = OfficePreviewParser.parseDocx(
                docx(paragraph.repeat(OfficePreviewParser.MAX_BLOCKS + 5)));

        assertTrue(preview.truncated());
        assertEquals(OfficePreviewParser.MAX_BLOCKS, preview.blocks().size());
    }

    @Test
    @DisplayName("docx：表格行/列超限 → truncated，且行列不超过上限")
    void docx_truncatesTableRowsAndColumns() throws IOException {
        StringBuilder row = new StringBuilder("<w:tr>");
        for (int c = 0; c < OfficePreviewParser.MAX_TABLE_COLS + 3; c++) {
            row.append("<w:tc><w:p><w:r><w:t>c").append(c).append("</w:t></w:r></w:p></w:tc>");
        }
        row.append("</w:tr>");
        DocxPreview preview = OfficePreviewParser.parseDocx(
                docx("<w:tbl>" + row.toString().repeat(OfficePreviewParser.MAX_TABLE_ROWS + 2) + "</w:tbl>"));

        assertTrue(preview.truncated());
        List<List<String>> rows = preview.blocks().get(0).rows();
        assertEquals(OfficePreviewParser.MAX_TABLE_ROWS, rows.size());
        assertEquals(OfficePreviewParser.MAX_TABLE_COLS, rows.get(0).size());
    }

    @Test
    @DisplayName("docx：DOCTYPE/外部实体被拒绝（XXE 防护，不读取文件）")
    void docx_rejectsDoctypeAndExternalEntities() throws IOException {
        Path path = zip("xxe.docx", Map.of(
                "word/document.xml",
                "<?xml version=\"1.0\"?>"
                        + "<!DOCTYPE w:document [<!ENTITY xxe SYSTEM \"file:///c:/windows/win.ini\">]>"
                        + "<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\">"
                        + "<w:body><w:p><w:r><w:t>&xxe;</w:t></w:r></w:p></w:body></w:document>"));

        assertInvalid(() -> OfficePreviewParser.parseDocx(path));
    }

    @Test
    @DisplayName("docx：非 zip / 缺少 document.xml / 条目过大均明确失败")
    void docx_corruptInputsFailClearly() throws IOException {
        Path notZip = tempDir.resolve("bad.docx");
        Files.writeString(notZip, "this is not a zip");
        assertInvalid(() -> OfficePreviewParser.parseDocx(notZip));

        Path missingPart = zip("missing.docx", Map.of("[Content_Types].xml", "<Types/>"));
        assertInvalid(() -> OfficePreviewParser.parseDocx(missingPart));

        String huge = "<w:p><w:r><w:t>" + "a".repeat((int) OfficePreviewParser.MAX_ENTRY_BYTES + 1024)
                + "</w:t></w:r></w:p>";
        Path bomb = docx(huge);
        assertInvalid(() -> OfficePreviewParser.parseDocx(bomb));
    }

    @Test
    @DisplayName("docx：zip 条目数超过上限 → 拒绝")
    void docx_rejectsTooManyZipEntries() throws IOException {
        Map<String, String> entries = new LinkedHashMap<>();
        entries.put("word/document.xml", W_HEADER + "<w:body/></w:document>");
        for (int i = 0; i < OfficePreviewParser.MAX_ZIP_ENTRIES + 5; i++) {
            entries.put("junk/" + i + ".xml", "<x/>");
        }
        Path many = zip("many.docx", entries);
        assertInvalid(() -> OfficePreviewParser.parseDocx(many));
    }

    // ---------------------------------------------------------------------
    // xlsx
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("xlsx：sheet 名 + 单元格矩阵；公式保留 =原文 不求值")
    void xlsx_parsesSheetsAndFormula() throws IOException {
        XlsxPreview preview = OfficePreviewParser.parseXlsx(simpleXlsx());

        assertFalse(preview.truncated());
        assertEquals(1, preview.sheets().size());
        XlsxSheet sheet = preview.sheets().get(0);
        assertEquals("汇总", sheet.name());
        assertFalse(sheet.truncated());
        assertEquals(List.of("姓名", "分数"), sheet.rows().get(0));
        assertEquals(List.of("张三", "90"), sheet.rows().get(1));
        assertEquals(List.of("合计", "=SUM(B2:B2)"), sheet.rows().get(2));
    }

    @Test
    @DisplayName("xlsx：sharedStrings 索引解析 + 列 ref 对齐（B 列留空）")
    void xlsx_resolvesSharedStringsAndColumnRefs() throws IOException {
        Map<String, String> sheets = new LinkedHashMap<>();
        sheets.put("S1", """
                <sheetData>
                  <row r="1"><c r="A1" t="s"><v>0</v></c><c r="C1" t="s"><v>1</v></c></row>
                </sheetData>
                """);
        String sharedStrings = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>"
                + "<sst xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">"
                + "<si><t>甲</t></si><si><r><t>乙</t></r></si></sst>";

        XlsxPreview preview = OfficePreviewParser.parseXlsx(xlsx(sheets, sharedStrings));

        assertEquals(List.of("甲", "", "乙"), preview.sheets().get(0).rows().get(0));
    }

    @Test
    @DisplayName("xlsx：行/列超限 → truncated=true；sheet 数超限 → sheets_truncated")
    void xlsx_truncatesRowsColumnsAndSheets() throws IOException {
        StringBuilder rows = new StringBuilder("<sheetData>");
        for (int r = 1; r <= OfficePreviewParser.MAX_SHEET_ROWS + 2; r++) {
            rows.append("<row r=\"").append(r).append("\"><c r=\"A").append(r)
                    .append("\"><v>").append(r).append("</v></c></row>");
        }
        rows.append("</sheetData>");

        Map<String, String> manySheets = new LinkedHashMap<>();
        for (int i = 1; i <= OfficePreviewParser.MAX_SHEETS + 2; i++) {
            manySheets.put("S" + i, i == 1 ? rows.toString() : "<sheetData/>");
        }
        XlsxPreview preview = OfficePreviewParser.parseXlsx(xlsx(manySheets, null));

        assertTrue(preview.truncated());
        assertEquals(OfficePreviewParser.MAX_SHEETS, preview.sheets().size());
        XlsxSheet first = preview.sheets().get(0);
        assertTrue(first.truncated());
        assertEquals(OfficePreviewParser.MAX_SHEET_ROWS, first.rows().size());

        Map<String, String> wide = new LinkedHashMap<>();
        wide.put("W", "<sheetData><row r=\"1\"><c r=\"AA1\"><v>1</v></c></row></sheetData>");
        XlsxSheet wideSheet = OfficePreviewParser.parseXlsx(xlsx(wide, null)).sheets().get(0);
        assertTrue(wideSheet.truncated());
    }

    @Test
    @DisplayName("xlsx：缺少 workbook / rels 目标穿越 → 明确失败")
    void xlsx_rejectsMissingPartsAndTraversalTargets() throws IOException {
        Path noWorkbook = zip("empty.xlsx", Map.of("[Content_Types].xml", "<Types/>"));
        assertInvalid(() -> OfficePreviewParser.parseXlsx(noWorkbook));

        Map<String, String> entries = new LinkedHashMap<>();
        entries.put("xl/workbook.xml", WORKBOOK_XML.formatted(
                "<sheet name=\"S\" sheetId=\"1\" r:id=\"rId1\"/>"));
        entries.put("xl/_rels/workbook.xml.rels", RELS_HEADER
                + "<Relationship Id=\"rId1\" Target=\"/xl/../../evil.xml\"/></Relationships>");
        Path traversal = zip("traversal.xlsx", entries);
        assertInvalid(() -> OfficePreviewParser.parseXlsx(traversal));
    }

    // ---------------------------------------------------------------------
    // 真实文件冒烟（D1-1 产物风格）
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("真实文件：demo-workspace/sample-doc.docx 与 sample-data.xlsx 可解析")
    void parsesRealDemoOfficeFiles() {
        Path docx = Path.of("..", "demo-workspace", "sample-doc.docx");
        Path xlsx = Path.of("..", "demo-workspace", "sample-data.xlsx");
        assumeTrue(Files.isRegularFile(docx) && Files.isRegularFile(xlsx),
                "demo-workspace 样例文件不在预期位置");

        DocxPreview docxPreview = OfficePreviewParser.parseDocx(docx);
        assertFalse(docxPreview.blocks().isEmpty());
        assertTrue(docxPreview.blocks().stream()
                .anyMatch(block -> "paragraph".equals(block.type())
                        && block.text().contains("Verbot P1 Demo Document")));

        XlsxPreview xlsxPreview = OfficePreviewParser.parseXlsx(xlsx);
        assertEquals(1, xlsxPreview.sheets().size());
        XlsxSheet sheet = xlsxPreview.sheets().get(0);
        assertEquals("Demo", sheet.name());
        assertNotNull(sheet.rows());
        assertEquals("item", sheet.rows().get(0).get(0));
        assertEquals("placeholder_a", sheet.rows().get(1).get(0));
    }
}