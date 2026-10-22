package com.verbot.output.dto.response;

/**
 * 产出文件文本内容（GET /api/v1/outputs/{output_id}/content）。
 *
 * <p>只服务"预览与对比"这一个用途：返回解码后的文本，不是二进制流。
 * 二进制类型（pdf/docx/xlsx/图片）不在此接口范围内，调用方应走下载。</p>
 *
 * @param id        产出 ID
 * @param fileName  文件名
 * @param fileType  文件类型（小写扩展名）
 * @param content   文本内容；超过上限时只返回前 {@code limitBytes} 字节
 * @param sizeBytes 文件实际字节数（非返回内容长度）
 * @param truncated 是否因超出上限被截断
 * @param source    内容来源：{@code snapshot}（登记产出时的快照）或 {@code live}（磁盘当前内容）。
 *                  对比时必须区分 —— 两条记录指向同一路径且都是 live 时，读到的是同一份字节，
 *                  得出的"完全一致"是假的。
 */
public record OutputContentData(
        Long id,
        String fileName,
        String fileType,
        String content,
        Long sizeBytes,
        Boolean truncated,
        String source) {
}
