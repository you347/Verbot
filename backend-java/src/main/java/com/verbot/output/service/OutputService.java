package com.verbot.output.service;

import com.verbot.common.api.PageResult;
import com.verbot.output.dto.request.OutputUpdateRequest;
import com.verbot.output.dto.response.OutputDeleteData;
import com.verbot.output.dto.response.OutputDetail;
import com.verbot.output.dto.response.OutputListItem;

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
    PageResult<OutputListItem> list(int page, int size, Long agentId, String fileType);

    /** 产出详情；不存在或越权抛 40401。 */
    OutputDetail getDetail(long outputId);

    /** 更新产出可编辑字段（file_name / tags）。 */
    OutputDetail update(long outputId, OutputUpdateRequest request);

    /** 软删除产出（is_deleted=1）。 */
    OutputDeleteData delete(long outputId);
}
