package com.verbot.output.service;

import com.verbot.common.api.PageResult;
import com.verbot.output.dto.request.OutputUpdateRequest;
import com.verbot.output.dto.response.OutputContentData;
import com.verbot.output.dto.response.OutputDeleteData;
import com.verbot.output.dto.response.OutputDetail;
import com.verbot.output.dto.response.OutputDownload;
import com.verbot.output.dto.response.OutputListItem;
import com.verbot.output.dto.response.OutputPreviewData;

/**
 * 产出服务接口。
 *
 * <p>用途：产出文件记录的查询、可编辑字段更新与软删除，对应表 {@code outputs}。
 * 写入侧（新建产出记录）由 Python 回调 {@code POST /api/v1/callback/outputs} 完成，不属本模块。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第九节（tag: output）。</p>
 *
 * <p>隔离约束：一切查询/更新强制带 {@code user_id} 过滤；软删除仅置 {@code is_deleted=1}，
 * <b>不物理删除磁盘文件</b>。</p>
 */
public interface OutputService {

    /** 分页查询产出列表（可按 agent_id / file_type 过滤），默认不含已软删记录。 */
    default PageResult<OutputListItem> list(int page, int size, Long agentId, String fileType) {
        return list(page, size, agentId, fileType, null);
    }

    /**
     * 分页查询产出列表（R-07 additive：额外按 {@code task_id} 过滤）。
     *
     * <p>归属校验：{@code taskId} 非空时先确认该任务属于当前用户且未删除，越权/不存在一律
     * 40401；查询仍强制带 {@code user_id}（双重隔离，避免只按 task_id 查的 IDOR）。
     * {@code job_id} 属 Harness Phase 1（H1），本阶段不提供参数。</p>
     */
    PageResult<OutputListItem> list(int page, int size, Long agentId, String fileType, Long taskId);

    /** 产出详情；不存在或越权抛 40401。 */
    OutputDetail getDetail(long outputId);

    /** 更新产出可编辑字段（file_name / tags）。 */
    OutputDetail update(long outputId, OutputUpdateRequest request);

    /** 软删除产出（is_deleted=1）。 */
    OutputDeleteData delete(long outputId);

    /**
     * 读取产出文件的文本内容（用于预览与版本对比）。
     *
     * <p>只支持文本类扩展名；二进制类型抛 40001，由前端改走下载。
     * 超过上限时截断并置 {@code truncated=true}，不静默返回半截却声称完整。</p>
     */
    OutputContentData readContent(long outputId);

    /**
     * 准备产出文件下载（任意类型，不限文本白名单）。
     *
     * <p>与 {@link #readContent(long)} 共用同一套路径解析：快照优先，否则读登记路径；
     * 越权 / 已软删 / 路径非法 / 文件丢失均按既有错误码抛错。</p>
     */
    OutputDownload prepareDownload(long outputId);

    /**
     * Office（docx/xlsx）结构化只读预览（D1-3 additive）。
     *
     * <p>文件解析与 content/download 一致：快照优先，否则当前文件；响应带
     * {@code from_snapshot} / {@code source}。非 word/excel 类型抛 40001（前端仍走既有
     * text/image/pdf 路径）；损坏、旧版 doc/xls、超限同样 40001 并给可读原因。</p>
     */
    OutputPreviewData preview(long outputId);
}
