package com.verbot.output.dto.response;

import java.util.List;

/**
 * Office 产出结构化预览（GET /api/v1/outputs/{output_id}/preview，D1-3 additive）。
 *
 * <p>仅服务 docx/xlsx：用 JDK 自带 {@code java.util.zip} + XML 解析，不引 POI/Tika。
 * 文本/图片/PDF 仍走既有 content/下载路径，本接口对它们明确返回 40001。</p>
 *
 * <p>字段经全局 Jackson snake_case 映射为
 * {@code id / file_name / file_type / kind / source / from_snapshot / size_bytes /
 * truncated / limits / docx / xlsx}。</p>
 *
 * <p>失败口径：不伪造内容。损坏/加密/旧版 doc/xls/超大一律 40001 并给出可读原因；
 * 越权/不存在/文件丢失沿用 40401。</p>
 *
 * @param id          产出 ID
 * @param fileName    文件名
 * @param fileType    归一化文件类型（word/docx/excel/xlsx 等小写）
 * @param kind        预览种类：{@code docx} / {@code xlsx}
 * @param source      内容来源：{@code snapshot}（登记时快照）或 {@code live}（磁盘当前文件）
 * @param fromSnapshot 是否来自快照（与 {@code source} 同义，显式布尔便于前端判断）
 * @param sizeBytes   文件实际字节数
 * @param truncated   是否因预览上限被截断（任一部分超限即为 true）
 * @param limits      本次生效的预览上限（前端据此解释截断）
 * @param docx        docx 解析结果；仅 kind=docx 时存在
 * @param xlsx        xlsx 解析结果；仅 kind=xlsx 时存在
 */
public record OutputPreviewData(
        Long id,
        String fileName,
        String fileType,
        String kind,
        String source,
        Boolean fromSnapshot,
        Long sizeBytes,
        Boolean truncated,
        Limits limits,
        DocxPreview docx,
        XlsxPreview xlsx) {

    /** 预览上限（与服务端常量同源，前端只展示不自行放宽）。 */
    public record Limits(
            int maxBlocks,
            int maxTableRows,
            int maxTableCols,
            int maxSheets,
            int maxSheetRows,
            int maxSheetCols,
            int maxCellChars) {
    }

    /** docx 预览：按正文顺序的块序列 + 是否截断。 */
    public record DocxPreview(List<DocxBlock> blocks, Boolean truncated) {
    }

    /**
     * docx 正文块。
     *
     * @param type  {@code paragraph} 或 {@code table}
     * @param text  段落文本（type=paragraph 时）
     * @param style 段落样式名（如 Heading1；无样式为 null）
     * @param rows  表格单元格矩阵（type=table 时；已按行/列上限截断）
     */
    public record DocxBlock(String type, String text, String style, List<List<String>> rows) {
    }

    /** xlsx 预览：sheet 列表 + 是否截断（sheet 数超限）。 */
    public record XlsxPreview(List<XlsxSheet> sheets, Boolean truncated) {
    }

    /**
     * 单个 sheet。
     *
     * @param name      sheet 名
     * @param rows      单元格矩阵（字符串；公式以 {@code =公式原文} 呈现，不求值）
     * @param truncated 该 sheet 是否因行/列/单元格字符上限被截断
     */
    public record XlsxSheet(String name, List<List<String>> rows, Boolean truncated) {
    }
}