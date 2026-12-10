package com.verbot.file.dto.response;

import com.verbot.output.dto.response.OutputPreviewData.DocxPreview;
import com.verbot.output.dto.response.OutputPreviewData.Limits;
import com.verbot.output.dto.response.OutputPreviewData.XlsxPreview;

/**
 * 工作区 Office 文件（docx/xlsx）结构化预览。
 *
 * <p>复用产出预览的解析器与上限；不复制内容、不落盘。</p>
 *
 * @param fileName   文件名
 * @param fileType   归一化类型：docx / xlsx
 * @param kind       预览种类
 * @param sizeBytes  文件字节数
 * @param truncated  是否被截断
 * @param limits     本次生效上限
 * @param docx       docx 结果（kind=docx）
 * @param xlsx       xlsx 结果（kind=xlsx）
 */
public record WorkspaceFilePreviewData(
        String fileName,
        String fileType,
        String kind,
        Long sizeBytes,
        Boolean truncated,
        Limits limits,
        DocxPreview docx,
        XlsxPreview xlsx) {
}
