package com.verbot.report.service;

import com.verbot.common.api.PageResult;
import com.verbot.report.dto.response.WorkReportItem;

/**
 * 结构化工作报告只读查询服务（M1-F）。
 *
 * <p>写入侧为 Python 回调 {@code POST /api/v1/callback/reports}（落 {@code work_reports}）。</p>
 *
 * <p><b>契约缺口</b>：用户侧 {@code GET /api/v1/reports} 尚未在
 * {@code contracts/openapi/java-api.yaml} 定义；本服务按其应有语义实现只读分页查询，
 * 字段以落库实体 {@code WorkReport} 为准，待契约补齐后核对。</p>
 *
 * <p>隔离约束：{@code work_reports} 无 {@code user_id} 列，以「当前登录用户的 Agent 集合」
 * 作为隔离边界（仅返回 agent_id 属于当前用户的报告）。</p>
 */
public interface ReportService {

    /**
     * 分页查询当前用户的结构化工作报告。
     *
     * @param workspaceId 按工作区 ID 过滤（可选）
     * @param taskId      按任务 ID 过滤（可选）
     * @param agentId     按 Agent ID 过滤（可选）
     * @param status      按报告状态过滤（可选）
     * @param page        页码（&lt;1 归一为 1）
     * @param size        每页条数（&lt;1 取默认 20，上限 100）
     */
    PageResult<WorkReportItem> list(Long workspaceId, Long taskId, Long agentId,
                                    String status, int page, int size);
}